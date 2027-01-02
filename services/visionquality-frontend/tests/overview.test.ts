import assert from 'node:assert/strict';
import test from 'node:test';
import type { Inspection, Kpi } from '../src/domain.ts';
import {
  ageLabel, alertCause, alertTitle, decisionBreakdown, decisionLabel, decisionOf, filterInspections, matchesStatus, milliseconds,
  periodHours, productRows, provenance, reconciles, reviewLabel, score, severityLabel, sortAlerts, summarise, timeSeries,
} from '../src/overview.ts';

const NOW = new Date('2026-12-26T14:00:00Z');
const row = (over: Partial<Inspection> & { decision?: string | null; above?: boolean } = {}): Inspection => {
  const { decision = 'experimental_no_anomaly', above = false, ...rest } = over;
  return { id: 'i', owner: 'o', product: 'bottle', source: 'operational', created_at: '2026-12-26T12:00:00Z', revision: 1, verdict: null,
    sha256: 'a', result: { decision, above_threshold: above } as unknown as Inspection['result'], ...rest };
};
const kpi = (product: string, over: Record<string, unknown> = {}): Kpi => ({ product, source: 'operational', window_hours: 168,
  kpis: { inspections: 10, pending_review: 6, unresolved: 1, model_flagged_rate: { count: 2, total: 10 }, review_coverage: { count: 3, total: 10 },
    human_defect_rate: { count: 1, total: 3 }, human_review_required_rate: { count: 4, total: 10 }, inference_ms: { p50: 500, p95: 900 },
    oldest_pending_hours: 12, first_pass_yield: null, ...over } } as unknown as Kpi);

test('filters keep source, window, product and status, and ignore the status on demand', () => {
  const rows = [row(), row({ created_at: '2026-12-20T12:00:00Z' }), row({ source: 'qualification' }), row({ product: 'screw', verdict: 'defect' })];
  const base = { source: 'operational', period: '7d', product: 'all', status: 'all' } as const;
  assert.equal(filterInspections(rows, base, NOW).length, 3);
  assert.equal(filterInspections(rows, { ...base, period: '24h' }, NOW).length, 2);
  assert.equal(filterInspections(rows, { ...base, product: 'screw' }, NOW).length, 1);
  assert.equal(filterInspections(rows, { ...base, status: 'pending' }, NOW).length, 2);
  assert.equal(filterInspections(rows, { ...base, status: 'pending' }, NOW, true).length, 3);
  assert.equal(filterInspections(rows, { ...base, source: 'qualification' }, NOW).length, 1);
});

test('status matching follows the verdict, the threshold and the review obligation', () => {
  assert.equal(matchesStatus(row(), 'pending'), true);
  assert.equal(matchesStatus(row({ verdict: 'normal' }), 'pending'), false);
  assert.equal(matchesStatus(row({ verdict: 'defect' }), 'defect'), true);
  assert.equal(matchesStatus(row({ above: true }), 'flagged'), true);
  assert.equal(matchesStatus(row({ decision: 'human_review_required' }), 'review_required'), true);
  assert.equal(matchesStatus(row(), 'review_required'), false);
});

test('time series: one bucket per hour or day, last one holds now, rows outside are ignored', () => {
  const rows = [row(), row({ above: true, verdict: 'normal' }), row({ created_at: '2026-12-26T13:30:00Z' }), row({ created_at: '2026-12-01T00:00:00Z' })];
  const hours = timeSeries(rows, '24h', NOW);
  assert.equal(hours.length, 24);
  assert.equal(hours.reduce((n, b) => n + b.total, 0), 3);
  const days = timeSeries(rows, '7d', NOW);
  assert.equal(days.length, 7);
  const last = days[days.length - 1];
  assert.deepEqual([last.total, last.flagged, last.reviewed, last.pending], [3, 1, 1, 2]);
  assert.equal(timeSeries(rows, '30d', NOW).length, 30);
  assert.equal(timeSeries(rows, '30d', NOW).reduce((n, b) => n + b.total, 0), 4);
  const weeks = timeSeries(rows, '90d', NOW);
  assert.equal(weeks.length, 13);
  assert.equal(weeks.reduce((n, b) => n + b.total, 0), 4);
  assert.equal(periodHours('90d'), 2160);
});

test('Screw is always a mandatory human review and a sub-threshold score is never called conformity', () => {
  assert.equal(decisionOf(row({ product: 'screw', decision: 'experimental_no_anomaly' })), 'review_required');
  assert.equal(decisionOf(row({ decision: 'experimental_anomaly' })), 'flagged');
  assert.equal(decisionOf(row({ decision: 'experimental_no_anomaly' })), 'below');
  assert.equal(decisionOf(row({ decision: 'mystery' })), 'other');
  const below = decisionBreakdown([row()]).find((item) => item.id === 'below');
  assert.match(below?.note ?? '', /pas une conformité confirmée/);
  for (const label of [decisionLabel(row()), decisionLabel(row({ decision: 'experimental_anomaly' }))]) assert.doesNotMatch(label, /conforme|OK|valide/i);
  assert.deepEqual(decisionBreakdown([row(), row(), row({ product: 'screw' })]).map((item) => [item.id, item.count]), [['review_required', 1], ['below', 2]]);
  assert.equal(reviewLabel(null), 'En attente');
  assert.equal(reviewLabel('defect'), 'Défaut');
});

test('summary adds the counts, keeps an unavailable figure unavailable and says when the P95 is not exact', () => {
  assert.equal(summarise([]), null);
  const one = summarise([kpi('bottle')]);
  assert.ok(one);
  assert.deepEqual([one.inspections, one.pending, one.unresolved, one.reviewed, one.defects], [10, 6, 1, 3, 1]);
  assert.equal(one.coverage, 0.3);
  assert.equal(one.p95, 900);
  assert.equal(one.p95Exact, true);
  assert.equal(reconciles(one), true);
  const two = summarise([kpi('bottle'), kpi('screw', { inference_ms: { p50: 700, p95: 1500 }, human_defect_rate: null, oldest_pending_hours: 150 })]);
  assert.ok(two);
  assert.equal(two.inspections, 20);
  assert.equal(two.p95, 1500);
  assert.equal(two.p95Exact, false);
  assert.equal(two.oldestPendingHours, 150);
  assert.deepEqual(two.flagged, { count: 4, total: 20 });
  const none = summarise([kpi('bottle', { inference_ms: null, review_coverage: null, human_defect_rate: null, model_flagged_rate: null, oldest_pending_hours: null })]);
  assert.ok(none);
  assert.equal(none.p95, null);
  assert.equal(none.coverage, null);
  assert.equal(none.flagged, null);
  assert.equal(reconciles({ ...one, pending: 1 }), false);
});

test('product rows are sorted by volume then name', () => {
  const rows = productRows([kpi('screw', { inspections: 5 }), kpi('bottle'), kpi('alpha', { inspections: 5 })]);
  assert.deepEqual(rows.map((item) => item.product), ['bottle', 'alpha', 'screw']);
  assert.equal(rows[0].flagged, 2);
});

test('provenance counts repeated analyses of one image and flags a gap with MS05', () => {
  const rows = [row({ sha256: 'a' }), row({ sha256: 'a' }), row({ sha256: 'b' })];
  assert.deepEqual(provenance(rows, 3, true), { loaded: 3, distinctImages: 2, repeated: 1, reference: 3, complete: true, mismatch: false });
  assert.equal(provenance(rows, 5, false).mismatch, true);
  assert.equal(provenance(rows, null, true).mismatch, false);
});

test('alerts are titled in French, explained by their cause, aged and sorted by severity then age', () => {
  assert.equal(alertTitle({ kind: 'review_backlog', title: 'Human review backlog' }), 'Retard de revue humaine');
  assert.equal(alertTitle({ kind: 'other', title: 'Titre' }), 'Titre');
  assert.equal(severityLabel('warning'), 'Avertissement');
  const cause = alertCause({ kind: 'review_backlog', detail: { pending_review: 75, oldest_pending_hours: 150.4, limits: { count: 50, hours: 72 } } });
  assert.equal(cause, '75 inspections en attente de révision, la plus ancienne depuis 150 h (limites : 50 inspections ou 72 h).');
  assert.equal(alertCause({ kind: 'review_backlog' }), null);
  assert.equal(ageLabel('2026-12-26T13:59:50Z', NOW), 'à l’instant');
  assert.equal(ageLabel('2026-12-26T13:20:00Z', NOW), '40 min');
  assert.equal(ageLabel('2026-12-26T08:00:00Z', NOW), '6 h');
  assert.equal(ageLabel('2026-12-20T14:00:00Z', NOW), '6 j');
  assert.equal(ageLabel('not a date', NOW), '—');
  const sorted = sortAlerts([{ severity: 'warning', first_seen: '2026-12-20T00:00:00Z' }, { severity: 'critical', first_seen: '2026-12-25T00:00:00Z' },
    { severity: 'warning', first_seen: '2026-12-10T00:00:00Z' }]);
  assert.deepEqual(sorted.map((alert) => [alert.severity, alert.first_seen.slice(0, 10)]), [['critical', '2026-12-25'], ['warning', '2026-12-10'], ['warning', '2026-12-20']]);
});

test('numbers are formatted in French and a missing value stays a dash', () => {
  assert.equal(score(null), '—');
  assert.equal(milliseconds(undefined), '—');
  assert.match(score(2.1114), /^2,11$/);
  assert.match(milliseconds(1234.4), /^1\s?234 ms$/);
});
