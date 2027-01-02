import assert from 'node:assert/strict';
import { test } from 'node:test';
import { alertAdvice, bytesLabel, candidateSummary, checksOf, cohortsOf, criteriaOf, datasetKind, driftColumns, forecastNote, importProblem, lineageOf, modelRows,
  limitationFr, modelsOfDataset, promotionConditions, robustnessRows, splitAlerts, splitsOf, METRICS } from '../src/lot-b.ts';
import type { Alert, Model } from '../src/domain.ts';

const alert = (over: Partial<Alert>): Alert => ({ id: 'a', kind: 'review_backlog', severity: 'warning', title: 't', product: 'screw', source: 'operational', status: 'open',
  first_seen: '', last_seen: '', occurrences: 1, note: null, ...over });

test('alert advice: cause and action come from the alert itself, and an unknown kind says so', () => {
  const advice = alertAdvice({ kind: 'review_backlog', title: 'x', detail: { pending_review: 75, oldest_pending_hours: 151.07, limits: { count: 50, hours: 72 } } });
  assert.match(advice.cause, /75 inspections attendent une révision humaine, la plus ancienne depuis 151 h/);
  assert.match(advice.cause, /50 inspections ou 72 h/); assert.match(advice.action, /Historique & révisions/);
  assert.match(alertAdvice({ kind: 'source_unavailable', title: 'x', detail: { last_success_at: '2026-12-27T20:47:35Z' } }).cause, /2026-12-27/);
  assert.match(alertAdvice({ kind: 'source_unavailable', title: 'x', detail: { last_success_at: null } }).cause, /aucune lecture réussie/);
  assert.match(alertAdvice({ kind: 'mystere', title: 'x' }).cause, /non détaillée/);
});

test('alerts of a scope keep system alerts and list closed ones apart', () => {
  const list = [alert({ id: '1' }), alert({ id: '2', product: 'bottle' }), alert({ id: '3', source: 'all' as never, product: 'all', status: 'resolved' }), alert({ id: '4', source: 'qualification' })];
  const scope = splitAlerts(list, 'operational', 'screw');
  assert.deepEqual(scope.open.map((item) => item.id), ['1']); assert.deepEqual(scope.closed.map((item) => item.id), ['3']);
});

test('forecast and drift: insufficient data is an explicit abstention, never a number', () => {
  assert.match(forecastNote({ status: 'insufficient_data', observed_days: 0 }), /0 jour observé.*s’abstient/);
  assert.match(forecastNote({ status: 'insufficient_data', observed_days: 3 }), /3 jours observés/);
  assert.deepEqual(driftColumns({ columns: { a: { drifted: false, p_value: 0.4 }, b: { drifted: true, p_value: 0.01 } } }).map((item) => item.name), ['b', 'a']);
  assert.deepEqual(driftColumns(undefined), []);
});

const metrics = (pr_auc: number, brier: number) => ({ pr_auc, recall: 0.5, precision: 0.5, f1: 0.5, mcc: 0.1, brier, ece10: 0.1, alerts: 1, false_alerts: 1, threshold: 0.5, pr_auc_ci95: [pr_auc - 0.1, pr_auc + 0.1] as [number, number] });
test('model comparison marks the best model, the lowest for Brier, and keeps the IC95 only for PR-AUC', () => {
  const dataset = { rows: 10, positives: 2, prevalence: 0.2, models: { B0: metrics(0.2, 0.3), RF: metrics(0.4, 0.2) }, candidate_minus_best_baseline: { pr_auc: 0.2, ci95: [0.1, 0.3] as [number, number] }, prevalence_gap_candidate: 0 };
  const labels = { B0: 'Base', RF: 'Forêt' };
  const pr = modelRows(dataset, 'pr_auc', ['B0', 'RF'], labels, 'RF');
  assert.deepEqual(pr.map((row) => row.best), [false, true]); assert.ok(pr[1].ci); assert.equal(pr[1].star, true);
  const brier = modelRows(dataset, 'brier', ['B0', 'RF'], labels, 'RF');
  assert.deepEqual(brier.map((row) => row.best), [false, true]); assert.equal(brier[0].ci, undefined);
  assert.equal(METRICS.find((entry) => entry.id === 'brier')?.better, 'low');
  assert.equal(robustnessRows({ a: dataset }, { a: 'A' })[0].significant, true);
  assert.equal(robustnessRows({ a: { ...dataset, candidate_minus_best_baseline: { pr_auc: 0.01, ci95: [-0.1, 0.1] } } }, {})[0].significant, false);
});

test('promotion conditions: registered reasons are unmet and eligibility compares measured to required', () => {
  const experiment = { non_promotion_reasons: [{ code: 'synthetic_only', text: 'x' }] } as never;
  const reference = { eligibility: { window_inspections: 0, required_window_inspections: 20, history_days: 6.08, required_history_days: 14, production_source: true, product_allowed: true }, abstention_reasons: ['history_too_short'] } as never;
  const words = { reason: (item: { text: string }) => item.text, abstention: (code: string) => code };
  const list = promotionConditions(experiment, reference, words);
  assert.equal(list[0].met, false); assert.ok(list.some((item) => item.text === 'history_too_short')); assert.equal(list.find((item) => /24 h/.test(item.text))?.detail, '0 / 20');
  assert.equal(list.find((item) => /Historique suffisant/.test(item.text))?.detail, '6,1 / 14 jours');
  assert.equal(list.find((item) => /Source de production/.test(item.text))?.met, true);
  assert.equal(promotionConditions(experiment, undefined, words).length, 1);
});

test('data studio: splits, masks, dataset kind, checks, sizes and lineage', () => {
  const tree = { ground_truth: 63, 'test/broken_large': 20, 'test/good': 20, 'train/good': 209 };
  const { splits, masks } = splitsOf(tree);
  assert.equal(masks, 63); assert.deepEqual(splits.map((split) => [split.id, split.total]), [['train', 209], ['test', 40]]);
  assert.equal(splits[1].parts[0].label, 'broken large'); assert.equal(splits[1].parts[1].label, 'Normales');
  assert.equal(datasetKind({ dataset_id: 'a', dataset_name: 'vq360_synthetic', product_category: 'disc', license: 'CC0-1.0' }), 'qualification');
  assert.equal(datasetKind({ dataset_id: 'a', dataset_name: 'mvtec_ad', product_category: 'bottle', description: 'MVTec AD - bottle', license: 'x' }), 'business');
  assert.equal(datasetKind({ dataset_id: 'a', dataset_name: 'x', product_category: 'y', description: 'Not a real product.', license: 'x' }), 'qualification');
  const checks = checksOf({ checks: [{ name: 'license_present', status: 'pass' }, { name: 'dataset_not_empty', status: 'fail' }] });
  assert.equal(checks[0].status, 'fail'); assert.equal(checks[1].label, 'Licence présente');
  assert.equal(bytesLabel(156570806), '149,3 Mio'); assert.equal(bytesLabel(900), '900 o');
  const lineage = lineageOf([{ version: 'c', parent_version: 'b' }, { version: 'a', parent_version: null }, { version: 'b', parent_version: 'a' }]);
  assert.deepEqual(lineage.map((item) => item.version), ['a', 'b', 'c']);
  assert.deepEqual(lineageOf([]), []);
});

const model = (over: Partial<Model> & { evidence: Record<string, unknown> }): Model => ({ id: 'm', name: 'n', version: 1, product: 'bottle', algorithm: 'patchcore', status: 'EVALUATED', fixture: false, sha256: 's', ...over });
test('models built on a dataset: same Gold version, or same product for non-fixtures', () => {
  const dataset = { dataset_id: 'mvtec_ad-bottle', dataset_name: 'mvtec_ad', product_category: 'bottle', license: 'x' };
  const list = [model({ id: '1', evidence: { gold_version: 'g1' } }), model({ id: '2', product: 'screw', evidence: { gold_version: 'g2' } }), model({ id: '3', product: 'disc', fixture: true, evidence: { gold_version: 'g3' } }), model({ id: '4', evidence: {} })];
  assert.deepEqual(modelsOfDataset(dataset, [], list).map((item) => item.model.id), ['1']);
  assert.deepEqual(modelsOfDataset(dataset, [{ version: 'g3' }], list).map((item) => item.model.id), ['1', '3']);
});

test('import form: each field has its own correction message', () => {
  const file = (name: string, size = 10) => ({ name, size }) as File;
  assert.match(importProblem({ product: 'Mon produit', license: 'CC0', file: file('a.zip') }), /Produit invalide/);
  assert.match(importProblem({ product: 'ok', license: ' ', file: file('a.zip') }), /licence/);
  assert.match(importProblem({ product: 'ok', license: 'CC0', file: null }), /archive ZIP/);
  assert.match(importProblem({ product: 'ok', license: 'CC0', file: file('a.tar') }), /\.zip/);
  assert.equal(importProblem({ product: 'ok', license: 'CC0', file: file('a.zip') }), '');
});

test('ml studio: cohorts, objectives compared to measures, and the candidate summary uses registry facts only', () => {
  const official = { auroc: 0.967, recall: 0.95, fpr: 0.15, p95_ms: 92, confusion: { tp: 60, fp: 3, tn: 17, fn: 3 } };
  const bottle = model({ id: 'p', evidence: { candidate: true, metrics: { official, primary: { auroc: 0.96 } }, objectives: { auroc_min: 0.9, recall_min: 0.9, fpr_max: 0.1, p95_ms_max: 2000 }, limitations: 'L', scientific_qualification: 'retrospective_evidence' } });
  assert.equal(cohortsOf(bottle).official?.auroc, 0.967); assert.equal(cohortsOf(bottle).evaluation, undefined);
  const criteria = criteriaOf(official, bottle.evidence.objectives);
  assert.deepEqual(criteria.map((item) => [item.id, item.ok]), [['auroc_min', true], ['recall_min', true], ['fpr_max', false], ['p95_ms_max', true]]);
  assert.equal(criteriaOf({}, { auroc_min: 0.9 })[0].ok, null); assert.deepEqual(criteriaOf(official, null), []);
  const other = model({ id: 'q', algorithm: 'padim', evidence: { metrics: { official: { auroc: 0.9 } } } });
  const summary = candidateSummary([other, bottle, model({ id: 'f', fixture: true, evidence: {} })]);
  assert.equal(summary.chosen?.id, 'p'); assert.deepEqual(summary.lines.map((line) => line.algorithm), ['PatchCore', 'PaDiM']);
  assert.deepEqual(summary.limits, ['L']); assert.deepEqual(summary.qualification, ['retrospective_evidence']);
});

test('registry limitations are shown in French and unknown wording is kept', () => {
  assert.equal(limitationFr('Independent confirmation and industrial criteria absent; primary FPR exceeds 0.10'), 'Confirmation indépendante et critères industriels absents; le FPR de la cohorte primaire dépasse 0,10');
  assert.equal(limitationFr('autre texte'), 'autre texte');
});
