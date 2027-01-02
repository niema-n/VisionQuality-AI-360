// CORR.1: pure logic of the overview page (filters, aggregations, wording). No network, no React: unit-tested in tests/overview.test.ts.
// Nothing here invents a value: every figure comes from a MS01 inspection row or a MS05 KPI / alert, and a missing figure stays null.
import type { Alert, Inspection, Kpi, Rate, Source } from './domain';

export const PERIODS = [
  { id: '24h', label: '24 heures', hours: 24 },
  { id: '7d', label: '7 jours', hours: 168 },
  { id: '30d', label: '30 jours', hours: 720 },
  { id: '90d', label: '90 jours', hours: 2160 },
] as const;
export type PeriodId = (typeof PERIODS)[number]['id'];
export const DEFAULT_PERIOD: PeriodId = '7d';
export const periodHours = (id: PeriodId) => PERIODS.find((period) => period.id === id)?.hours ?? 168;
export const periodLabel = (id: PeriodId) => PERIODS.find((period) => period.id === id)?.label ?? '7 jours';

export const STATUSES = [
  { id: 'all', label: 'Tous les statuts' },
  { id: 'pending', label: 'En attente de révision' },
  { id: 'normal', label: 'Révisé : normal' },
  { id: 'defect', label: 'Révisé : défaut' },
  { id: 'unresolved', label: 'Révisé : indécidable' },
  { id: 'flagged', label: 'Au-dessus du seuil' },
  { id: 'review_required', label: 'Revue humaine obligatoire' },
] as const;
export type StatusId = (typeof STATUSES)[number]['id'];

export const PAGE_SIZE = 100; // MS01 caps one page at 100 rows
export const MAX_LOADED = 1000; // ten pages: beyond this the page says that the list is partial

export function matchesStatus(row: Inspection, status: StatusId) {
  switch (status) {
    case 'all': return true;
    case 'pending': return row.verdict === null;
    case 'normal': case 'defect': case 'unresolved': return row.verdict === status;
    case 'flagged': return row.result.above_threshold;
    case 'review_required': return row.result.decision === 'human_review_required';
  }
}

export type Filters = { source: Source; period: PeriodId; product: string; status: StatusId };

export function filterInspections(rows: Inspection[], filters: Filters, now = new Date(), ignoreStatus = false) {
  const since = now.getTime() - periodHours(filters.period) * 3_600_000;
  return rows.filter((row) => row.source === filters.source && Date.parse(row.created_at) >= since
    && (filters.product === 'all' || row.product === filters.product) && (ignoreStatus || matchesStatus(row, filters.status)));
}

// ---- time series -------------------------------------------------------------------------------------------------------------------

const ZONE = 'Africa/Casablanca'; // same zone as dateTime() in domain.ts
function zoned(date: Date) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: ZONE, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', hourCycle: 'h23' }).formatToParts(date).map((part) => [part.type, part.value]));
  return { day: `${parts.year}-${parts.month}-${parts.day}`, hour: parts.hour };
}

export type Bucket = { id: string; label: string; total: number; flagged: number; reviewed: number; pending: number };
const blank = (id: string, label: string): Bucket => ({ id, label, total: 0, flagged: 0, reviewed: 0, pending: 0 });

/** 24 h: 24 hourly buckets; 7 d and 30 d: daily; 90 d: 13 weekly buckets ending today. The last bucket always contains `now`. */
export function timeSeries(rows: Inspection[], period: PeriodId, now = new Date()): Bucket[] {
  const hourly = period === '24h';
  const step = hourly ? 3_600_000 : 86_400_000;
  const buckets = new Map<string, Bucket>();
  const count = hourly ? 24 : period === '7d' ? 7 : period === '30d' ? 30 : 91;
  const order: string[] = [];
  for (let i = count - 1; i >= 0; i -= 1) {
    const moment = new Date(now.getTime() - i * step);
    const zone = zoned(moment);
    const id = hourly ? `${zone.day}T${zone.hour}` : zone.day;
    if (!buckets.has(id)) {
      buckets.set(id, blank(id, hourly ? `${zone.hour} h` : new Intl.DateTimeFormat('fr-FR', { day: '2-digit', month: '2-digit', timeZone: ZONE }).format(moment)));
      order.push(id);
    }
  }
  for (const row of rows) {
    const zone = zoned(new Date(row.created_at));
    const bucket = buckets.get(hourly ? `${zone.day}T${zone.hour}` : zone.day);
    if (!bucket) continue;
    bucket.total += 1;
    if (row.result.above_threshold) bucket.flagged += 1;
    if (row.verdict === null) bucket.pending += 1; else bucket.reviewed += 1;
  }
  const days = order.map((id) => buckets.get(id) as Bucket);
  if (period !== '90d') return days;
  const weeks: Bucket[] = [];
  for (let i = 0; i < days.length; i += 7) {
    const slice = days.slice(i, i + 7);
    const week = blank(slice[0].id, `${slice[0].label}`);
    for (const day of slice) { week.total += day.total; week.flagged += day.flagged; week.reviewed += day.reviewed; week.pending += day.pending; }
    weeks.push(week);
  }
  return weeks;
}

// ---- model decisions ---------------------------------------------------------------------------------------------------------------

export const DECISIONS = [
  { id: 'review_required', label: 'Revue humaine obligatoire', note: 'modèle non qualifié : aucune décision automatique', tone: 'amber' },
  { id: 'flagged', label: 'Anomalie signalée', note: 'au-dessus du seuil, à confirmer par un humain', tone: 'rose' },
  { id: 'below', label: 'Sous le seuil du modèle', note: 'ce n’est pas une conformité confirmée', tone: 'mint' },
  { id: 'other', label: 'Autre décision', note: 'décision non répertoriée', tone: 'grey' },
] as const;
export type DecisionId = (typeof DECISIONS)[number]['id'];

export function decisionOf(row: Inspection): DecisionId {
  const { decision, above_threshold: above } = row.result;
  if (decision === 'human_review_required' || row.product === 'screw') return 'review_required';
  if (decision === 'experimental_anomaly' || (decision == null && above)) return 'flagged';
  if (decision === 'experimental_no_anomaly' || (decision == null && !above)) return 'below';
  return 'other';
}
export const decisionLabel = (row: Inspection) => DECISIONS.find((item) => item.id === decisionOf(row))?.label ?? 'Autre décision';

export function decisionBreakdown(rows: Inspection[]) {
  const counts = new Map<DecisionId, number>();
  for (const row of rows) counts.set(decisionOf(row), (counts.get(decisionOf(row)) ?? 0) + 1);
  return DECISIONS.map((item) => ({ ...item, count: counts.get(item.id) ?? 0 })).filter((item) => item.count > 0);
}

export function reviewLabel(verdict: string | null) {
  if (verdict === null) return 'En attente';
  return ({ normal: 'Normal', defect: 'Défaut', unresolved: 'Indécidable' } as Record<string, string>)[verdict] ?? verdict;
}

// ---- MS05 KPIs ---------------------------------------------------------------------------------------------------------------------

const sumRate = (rates: (Rate | null | undefined)[]) => {
  const eligible = rates.filter((rate): rate is Rate => Boolean(rate));
  return eligible.length ? { count: eligible.reduce((n, rate) => n + rate.count, 0), total: eligible.reduce((n, rate) => n + rate.total, 0) } : null;
};

export type Summary = {
  inspections: number; pending: number; unresolved: number; reviewed: number; defects: number;
  flagged: { count: number; total: number } | null; reviewRequired: { count: number; total: number } | null;
  coverage: number | null; p95: number | null; p95Exact: boolean; oldestPendingHours: number | null;
};

export function summarise(entries: Kpi[]): Summary | null {
  if (!entries.length) return null;
  const sum = (key: 'inspections' | 'pending_review' | 'unresolved') => entries.reduce((n, entry) => n + entry.kpis[key], 0);
  const coverage = sumRate(entries.map((entry) => entry.kpis.review_coverage));
  const defects = sumRate(entries.map((entry) => entry.kpis.human_defect_rate));
  const p95s = entries.map((entry) => entry.kpis.inference_ms?.p95).filter((value): value is number => typeof value === 'number');
  const oldest = entries.map((entry) => entry.kpis.oldest_pending_hours).filter((value): value is number => typeof value === 'number');
  return {
    inspections: sum('inspections'), pending: sum('pending_review'), unresolved: sum('unresolved'),
    reviewed: coverage?.count ?? 0, defects: defects?.count ?? 0,
    flagged: sumRate(entries.map((entry) => entry.kpis.model_flagged_rate)),
    reviewRequired: sumRate(entries.map((entry) => entry.kpis.human_review_required_rate)),
    coverage: coverage && coverage.total > 0 ? coverage.count / coverage.total : null,
    // A P95 of several products cannot be recomputed from their P95: with several products the worst one is shown and labelled so.
    p95: p95s.length ? Math.max(...p95s) : null, p95Exact: entries.length === 1 && p95s.length === 1,
    oldestPendingHours: oldest.length ? Math.max(...oldest) : null,
  };
}

/** pending + unresolved + reviewed must equal the inspections of the same MS05 scope: false means the KPI payload is inconsistent. */
export const reconciles = (summary: Summary) => summary.pending + summary.unresolved + summary.reviewed === summary.inspections;

export function productRows(entries: Kpi[]) {
  return entries.map((entry) => {
    const reviewed = entry.kpis.review_coverage?.count ?? 0;
    return { product: entry.product, inspections: entry.kpis.inspections, flagged: entry.kpis.model_flagged_rate?.count ?? 0, reviewed,
      pending: entry.kpis.pending_review, unresolved: entry.kpis.unresolved };
  }).sort((a, b) => b.inspections - a.inspections || a.product.localeCompare(b.product));
}

// ---- data provenance ---------------------------------------------------------------------------------------------------------------

export type Provenance = { loaded: number; distinctImages: number; repeated: number; reference: number | null; complete: boolean; mismatch: boolean };

/** Compares what MS01 delivered to the page with the MS05 count of the same scope, and counts repeated analyses of one image (same SHA-256). */
export function provenance(rows: Inspection[], reference: number | null, complete: boolean): Provenance {
  const distinct = new Set(rows.map((row) => row.sha256)).size;
  return { loaded: rows.length, distinctImages: distinct, repeated: rows.length - distinct, reference, complete,
    mismatch: reference !== null && reference !== rows.length };
}

// ---- alerts ------------------------------------------------------------------------------------------------------------------------

const SEVERITY_RANK: Record<string, number> = { critical: 0, warning: 1, info: 2 };
export const severityLabel = (severity: string) => ({ critical: 'Critique', warning: 'Avertissement', info: 'Information' } as Record<string, string>)[severity] ?? severity;
export const severityTone = (severity: string) => severity === 'critical' ? 'red' as const : severity === 'warning' ? 'amber' as const : 'neutral' as const;
const KIND_TITLES: Record<string, string> = { review_backlog: 'Retard de revue humaine', source_unavailable: 'Source de données indisponible',
  drift: 'Dérive des données', flag_rate: 'Taux d’anomalies élevé' };
export const alertTitle = (alert: Pick<Alert, 'kind' | 'title'>) => KIND_TITLES[alert.kind] ?? alert.title;

export function alertCause(alert: Pick<Alert, 'kind'> & { detail?: Record<string, unknown> }) {
  const detail = alert.detail ?? {};
  const limits = (detail.limits ?? {}) as Record<string, unknown>;
  if (alert.kind === 'review_backlog' && typeof detail.pending_review === 'number') {
    const oldest = typeof detail.oldest_pending_hours === 'number' ? `, la plus ancienne depuis ${Math.round(detail.oldest_pending_hours)} h` : '';
    const limit = typeof limits.count === 'number' && typeof limits.hours === 'number' ? ` (limites : ${limits.count} inspections ou ${limits.hours} h)` : '';
    return `${detail.pending_review} inspections en attente de révision${oldest}${limit}.`;
  }
  return null;
}

export function ageLabel(iso: string, now = new Date()) {
  const minutes = Math.max(0, Math.round((now.getTime() - Date.parse(iso)) / 60_000));
  if (Number.isNaN(minutes)) return '—';
  if (minutes < 1) return 'à l’instant';
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 2880) return `${Math.round(minutes / 60)} h`;
  return `${Math.round(minutes / 1440)} j`;
}

export function sortAlerts<T extends Pick<Alert, 'severity' | 'first_seen'>>(alerts: T[]) {
  return [...alerts].sort((a, b) => (SEVERITY_RANK[a.severity] ?? 3) - (SEVERITY_RANK[b.severity] ?? 3) || Date.parse(a.first_seen) - Date.parse(b.first_seen));
}

export const score = (value: number | null | undefined) => typeof value === 'number' ? value.toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '—';
export const milliseconds = (value: number | null | undefined) => typeof value === 'number' ? `${Math.round(value).toLocaleString('fr-FR')} ms` : '—';
