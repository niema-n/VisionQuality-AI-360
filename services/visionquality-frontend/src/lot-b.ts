// LOT B (CORR.6 to CORR.9): pure helpers of Quality Intelligence, predictive quality, Data Studio and ML Studio.
// Every figure comes from an API payload; nothing here invents a statistic, a version or a reason. A score under a threshold is never a conformity.
import type { Alert, Model, Source } from './domain';
import type { DatasetResult, Experiment, ModelMetrics, Reference } from './predictive';

export type Ci = [number, number];
const num = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) ? value : null;
const record = (value: unknown): Record<string, unknown> => value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};

// ---- CORR.6 Quality Intelligence -------------------------------------------------------------------------------------------------------

export const SCOPE_NOTE: Record<Source, string> = {
  operational: 'Source « Opérationnel » : inspections enregistrées dans MS01. La simulation n’apparaît que dans la série de prévision simulée '
    + '(case à cocher) et dans les flux vidéo : elle n’est jamais comptée dans ces chiffres.',
  qualification: 'Source « Qualification » : données de test, jamais mélangées aux données opérationnelles.',
};

export const ALERT_STATUS_FR: Record<string, string> = { open: 'Ouverte', acknowledged: 'Acquittée', resolved: 'Résolue' };

export type Advice = { cause: string; action: string };
/** Cause and recommended action of an alert, built only from its own kind and detail. Unknown kinds say so instead of guessing. */
export function alertAdvice(alert: Pick<Alert, 'kind' | 'title'> & { detail?: Record<string, unknown> }): Advice {
  const detail = record(alert.detail);
  if (alert.kind === 'review_backlog') {
    const pending = num(detail.pending_review); const hours = num(detail.oldest_pending_hours); const limits = record(detail.limits);
    const limit = num(limits.count) !== null && num(limits.hours) !== null ? ` Limites : ${limits.count} inspections ou ${limits.hours} h.` : '';
    return {
      cause: `${pending ?? 'Des'} inspections attendent une révision humaine${hours !== null ? `, la plus ancienne depuis ${Math.round(hours)} h` : ''}.${limit}`,
      action: 'Réviser les inspections en attente dans « Historique & révisions ». Aucune action automatique n’est déclenchée.',
    };
  }
  if (alert.kind === 'source_unavailable') {
    const last = typeof detail.last_success_at === 'string' ? detail.last_success_at : null;
    return {
      cause: `MS05 n’a pas pu joindre la source d’inspections ; ses rapports reposent sur des faits en cache${last ? ` (dernière lecture réussie : ${last.slice(0, 10)})` : ' (aucune lecture réussie enregistrée)'}.`,
      action: 'Vérifier l’état de MS01. L’alerte se résout d’elle-même au retour de la source.',
    };
  }
  return { cause: `Cause non détaillée par MS05 pour ce type d’alerte (${alert.kind.replaceAll('_', ' ')}).`, action: 'Consulter le détail de l’alerte avant toute décision.' };
}

/** Alerts of the chosen scope. System alerts (source « all ») concern every source and are kept. Closed ones are listed apart. */
export function splitAlerts(alerts: Alert[], source: Source, product: string) {
  const inScope = alerts.filter((item) => (item.source === source || (item.source as string) === 'all') && (!product || item.product === product || item.product === 'all'));
  const open = inScope.filter((item) => item.status === 'open');
  return { open, closed: inScope.filter((item) => item.status !== 'open') };
}

export function forecastNote(forecast: { status: string; observed_days: number; experimental?: boolean }) {
  if (forecast.status === 'insufficient_data') {
    return `Données insuffisantes : ${forecast.observed_days} jour${forecast.observed_days > 1 ? 's' : ''} observé${forecast.observed_days > 1 ? 's' : ''}. `
      + 'MS05 s’abstient : aucune prévision n’est affichée plutôt qu’une valeur peu fiable.';
  }
  return forecast.experimental ? 'Prévision expérimentale, non qualifiée.' : '';
}

export type DriftColumn = { name: string; drifted: boolean; p: number | null };
export function driftColumns(payload: unknown): DriftColumn[] {
  const columns = record(record(payload).columns);
  return Object.entries(columns).map(([name, value]) => ({ name, drifted: record(value).drifted === true, p: num(record(value).p_value) }))
    .sort((a, b) => Number(b.drifted) - Number(a.drifted) || (a.p ?? 1) - (b.p ?? 1));
}

export const DRIFT_STATUS_FR: Record<string, string> = { ok: 'Analyse réalisée', insufficient_data: 'Données insuffisantes', abstained: 'Abstention' };

// ---- CORR.7 Predictive quality ---------------------------------------------------------------------------------------------------------

export type MetricId = 'pr_auc' | 'recall' | 'precision' | 'f1' | 'mcc' | 'brier' | 'ece10';
export const METRICS: { id: MetricId; label: string; better: 'high' | 'low'; help: string }[] = [
  { id: 'pr_auc', label: 'PR-AUC', better: 'high', help: 'Aire sous la courbe précision-rappel : à comparer à la prévalence (ligne pointillée), pas à 0,5.' },
  { id: 'recall', label: 'Rappel', better: 'high', help: 'Part des cas positifs réellement signalés.' },
  { id: 'precision', label: 'Précision', better: 'high', help: 'Part des alertes qui visent un vrai positif.' },
  { id: 'f1', label: 'F1', better: 'high', help: 'Compromis entre précision et rappel.' },
  { id: 'mcc', label: 'MCC', better: 'high', help: 'Corrélation de Matthews : de −1 à 1, robuste au déséquilibre.' },
  { id: 'brier', label: 'Brier', better: 'low', help: 'Erreur quadratique des probabilités : plus c’est bas, mieux c’est.' },
  { id: 'ece10', label: 'Erreur de calibration', better: 'low', help: 'Écart moyen entre probabilité prédite et fréquence observée.' },
];

export type BarRow = { id: string; label: string; value: number | null; ci?: Ci; best?: boolean; star?: boolean; note?: string };
/** One bar per model for the chosen metric. The best model (highest, or lowest for Brier and calibration) is marked; ties mark all of them. */
export function modelRows(dataset: DatasetResult, metric: MetricId, order: readonly string[], labels: Record<string, string>, candidate: string): BarRow[] {
  const better = METRICS.find((entry) => entry.id === metric)?.better ?? 'high';
  const rows = order.filter((name) => dataset.models[name]).map((name): BarRow => {
    const data = dataset.models[name] as ModelMetrics;
    return { id: name, label: labels[name] ?? name, value: num(data[metric]), star: name === candidate,
      ...(metric === 'pr_auc' && data.pr_auc_ci95 ? { ci: data.pr_auc_ci95 } : {}) };
  });
  const values = rows.map((row) => row.value).filter((value): value is number => value !== null);
  const target = values.length ? (better === 'high' ? Math.max(...values) : Math.min(...values)) : null;
  return rows.map((row) => ({ ...row, best: target !== null && row.value === target }));
}

export type DeltaRow = { id: string; label: string; delta: number; ci: Ci; rows: number; positives: number; significant: boolean };
/** Candidate minus best baseline, per scenario. « Significant » only when the whole IC95 is on one side of zero. */
export function robustnessRows(datasets: Record<string, DatasetResult>, labels: Record<string, string>): DeltaRow[] {
  return Object.entries(datasets).map(([name, item]) => {
    const { pr_auc, ci95 } = item.candidate_minus_best_baseline;
    return { id: name, label: labels[name] ?? name, delta: pr_auc, ci: ci95, rows: item.rows, positives: item.positives, significant: ci95[0] > 0 || ci95[1] < 0 };
  });
}

export type Condition = { text: string; met: boolean | null; detail?: string };
/** Why the model is NO-GO and what would have to change: the registered reasons first, then the eligibility of the real reference. */
export type Words = { reason: (item: { code: string; text: string }) => string; abstention: (code: string) => string };
export function promotionConditions(experiment: Experiment, reference: Reference | undefined, words: Words): Condition[] {
  const list: Condition[] = experiment.non_promotion_reasons.map((reason) => ({ text: words.reason(reason), met: false }));
  if (reference) {
    const e = reference.eligibility;
    list.push({ text: 'Assez d’inspections sur les dernières 24 h', met: e.window_inspections >= e.required_window_inspections,
      detail: `${e.window_inspections} / ${e.required_window_inspections}` });
    list.push({ text: 'Historique suffisant', met: e.history_days >= e.required_history_days, detail: `${e.history_days.toFixed(1).replace('.', ',')} / ${e.required_history_days} jours` });
    list.push({ text: 'Source de production et produit autorisé', met: e.production_source && e.product_allowed });
    for (const code of reference.abstention_reasons) if (!list.some((item) => item.text === words.abstention(code))) list.push({ text: words.abstention(code), met: false });
  }
  return list;
}

// ---- CORR.8 Data Studio ----------------------------------------------------------------------------------------------------------------

export type DatasetLike = { dataset_id: string; dataset_name: string; product_category: string; description?: string; license: string };
/** Synthetic qualification sets are not business datasets: they are announced as such by MS03 itself (name or description). */
export const datasetKind = (dataset: DatasetLike): 'business' | 'qualification' =>
  /synthetic/i.test(dataset.dataset_name) || /synthetic|not a real product/i.test(dataset.description ?? '') ? 'qualification' : 'business';

const SPLIT_LABEL: Record<string, string> = { train: 'Entraînement', validation: 'Validation', test: 'Test', evaluation: 'Évaluation' };
const CATEGORY_LABEL: Record<string, string> = { good: 'Normales', normal: 'Normales' };
export type Split = { id: string; label: string; total: number; parts: { name: string; label: string; count: number }[] };
/** Splits from the profile tree (« train/good », « test/scratch »…). The ground-truth masks are counted apart: they are not images. */
export function splitsOf(tree: Record<string, number>) {
  const splits = new Map<string, Split>();
  let masks = 0;
  for (const [path, count] of Object.entries(tree)) {
    const [head, ...rest] = path.split('/');
    if (!rest.length) { if (head === 'ground_truth') masks += count; continue; }
    const name = rest.join('/');
    const split = splits.get(head) ?? { id: head, label: SPLIT_LABEL[head] ?? head, total: 0, parts: [] };
    split.total += count; split.parts.push({ name, label: CATEGORY_LABEL[name] ?? name.replaceAll('_', ' '), count }); splits.set(head, split);
  }
  return { splits: ['train', 'validation', 'test', 'evaluation'].flatMap((id) => splits.get(id) ?? []).concat([...splits.values()].filter((item) => !SPLIT_LABEL[item.id])), masks };
}

export const bytesLabel = (value: number) => value >= 1_073_741_824 ? `${(value / 1_073_741_824).toFixed(2).replace('.', ',')} Gio`
  : value >= 1_048_576 ? `${(value / 1_048_576).toFixed(1).replace('.', ',')} Mio` : value >= 1024 ? `${Math.round(value / 1024)} Kio` : `${value} o`;

export const CHECK_LABEL: Record<string, string> = {
  expected_counts: 'Effectifs conformes à la référence', all_images_decoded: 'Toutes les images se décodent', unique_image_ids: 'Identifiants d’image uniques',
  every_defect_has_valid_mask: 'Chaque défaut a un masque valide', no_orphan_masks: 'Aucun masque orphelin', normal_images_have_no_mask: 'Aucune image normale avec masque',
  no_train_test_duplicates: 'Aucun doublon entre entraînement et test', no_exact_duplicates: 'Aucun doublon exact', no_pixel_duplicates: 'Aucun doublon de pixels',
  consistent_dimensions: 'Dimensions homogènes', dataset_not_empty: 'Jeu non vide', license_present: 'Licence présente', no_train_test_pixel_duplicates: 'Aucun doublon de pixels entre entraînement et test',
};
export type Check = { name: string; label: string; status: string };
export function checksOf(report: unknown): Check[] {
  const list = Array.isArray(record(report).checks) ? record(report).checks as unknown[] : [];
  return list.map((entry) => record(entry)).filter((entry) => typeof entry.name === 'string').map((entry) => ({
    name: String(entry.name), label: CHECK_LABEL[String(entry.name)] ?? String(entry.name).replaceAll('_', ' '), status: String(entry.status ?? '') }))
    .sort((a, b) => Number(a.status === 'pass') - Number(b.status === 'pass'));
}

export type Version = { version: string; parent_version?: string | null };
/** Lineage from the root to the newest version, following parent links; versions whose parent is unknown are kept as extra roots. */
export function lineageOf(versions: Version[]): Version[] {
  const byParent = new Map<string, Version[]>();
  for (const item of versions) byParent.set(item.parent_version ?? '', [...(byParent.get(item.parent_version ?? '') ?? []), item]);
  const seen = new Set<string>(); const ordered: Version[] = [];
  const walk = (parent: string) => { for (const item of byParent.get(parent) ?? []) if (!seen.has(item.version)) { seen.add(item.version); ordered.push(item); walk(item.version); } };
  walk('');
  for (const item of versions) if (!seen.has(item.version)) { seen.add(item.version); ordered.push(item); walk(item.version); }
  return ordered;
}

/** Registry models built on this dataset: the same Gold version as a catalogue version, or else the same product category. */
export function modelsOfDataset(dataset: DatasetLike, versions: Version[], models: Model[]) {
  const published = new Set(versions.map((item) => item.version));
  return models.filter((model) => {
    const gold = record(model.evidence).gold_version;
    return typeof gold === 'string' && (published.has(gold) || (!model.fixture && model.product === dataset.product_category));
  }).map((model) => ({ model, gold: String(record(model.evidence).gold_version), dvc: String(record(model.evidence).gold_dvc ?? ''), published: published.has(String(record(model.evidence).gold_version)) }));
}

/** Import form checks done before any upload, with the message the user needs to correct the field. */
export function importProblem(input: { product: string; license: string; file: File | null | undefined; maxBytes?: number }): string {
  if (!/^[a-z0-9][a-z0-9_-]{0,39}$/.test(input.product)) return 'Produit invalide : 1 à 40 caractères en minuscules, chiffres, « _ » ou « - », sans espace (exemple : disque_test).';
  if (input.license.trim().length < 2) return 'Indiquez la licence du jeu (exemple : CC0-1.0).';
  if (!input.file || !input.file.size) return 'Choisissez une archive ZIP non vide.';
  if (!/\.zip$/i.test(input.file.name)) return 'Le fichier doit être une archive .zip.';
  if (input.maxBytes && input.file.size > input.maxBytes) return 'L’archive dépasse la taille autorisée.';
  return '';
}

// ---- CORR.9 ML Studio ------------------------------------------------------------------------------------------------------------------

export const ALGO_LABEL: Record<string, string> = { patchcore: 'PatchCore', padim: 'PaDiM', baseline: 'Baseline classique (histogramme, HOG, voisins)' };
export const algoLabel = (name: string) => ALGO_LABEL[name] ?? name;
const LIMIT_FR: [RegExp, string][] = [
  [/Independent confirmation and industrial criteria absent/g, 'Confirmation indépendante et critères industriels absents'],
  [/human review required and experimental deployment blocked/g, 'revue humaine obligatoire et déploiement expérimental bloqué'],
  [/primary FPR exceeds (\d+)\.(\d+)/g, 'le FPR de la cohorte primaire dépasse $1,$2'],
];
/** The registry stores its limitations in English; the interface owns the language. Unknown wording is kept as is. */
export const limitationFr = (text: string) => LIMIT_FR.reduce((out, [pattern, replacement]) => out.replace(pattern, replacement), text);
export const QUALIFICATION_FR: Record<string, string> = {
  diagnostic_only: 'Diagnostic seulement : aucune décision automatique', retrospective_evidence: 'Preuves rétrospectives : confirmation indépendante absente',
  experimental_evaluation: 'Évaluation expérimentale sur données synthétiques de qualification',
};
export const STAGES = [{ id: 'EVALUATED', label: 'Évalué' }, { id: 'APPROVED', label: 'Approuvé' }, { id: 'DEPLOYED', label: 'Déployé (expérimental)' }] as const;
export const stageIndex = (status: string) => STAGES.findIndex((stage) => stage.id === status);

export type Cohort = { ap?: number; auroc?: number; f1?: number; fpr?: number; precision?: number; recall?: number; p95_ms?: number;
  confusion?: { tp: number; fp: number; tn: number; fn: number }; ci95?: Record<string, Ci> };
export type Cohorts = { official?: Cohort; primary?: Cohort; evaluation?: Cohort };
export function cohortsOf(model: Pick<Model, 'evidence'>): Cohorts {
  const metrics = record(record(model.evidence).metrics);
  const pick = (key: string) => metrics[key] && typeof metrics[key] === 'object' ? metrics[key] as Cohort : undefined;
  return { official: pick('official'), primary: pick('primary'), evaluation: pick('evaluation') };
}

export const COHORT_LABEL = { official: 'Évaluation officielle', primary: 'Cohorte primaire', evaluation: 'Évaluation de qualification (synthétique)' } as const;
export const COHORT_HELP = {
  official: 'Jeu de test de référence du fournisseur du jeu de données.',
  primary: 'Cohorte primaire du protocole du projet, calculée à part de l’évaluation officielle.',
  evaluation: 'Petit jeu synthétique de qualification : il prouve la chaîne technique, pas une performance industrielle.',
} as const;

export type Criterion = { id: string; label: string; value: number | null; limit: number; ok: boolean | null; unit: string; op: '≥' | '≤' };
/** The registry objectives compared to the measured cohort. An absent measurement stays « unknown », never a pass. */
export function criteriaOf(cohort: Cohort | undefined, objectives: unknown): Criterion[] {
  const goals = record(objectives);
  const specs: [string, string, keyof Cohort, '≥' | '≤', string][] = [
    ['auroc_min', 'AUROC', 'auroc', '≥', ''], ['recall_min', 'Rappel', 'recall', '≥', ''], ['fpr_max', 'Taux de faux positifs', 'fpr', '≤', ''], ['p95_ms_max', 'Latence P95', 'p95_ms', '≤', ' ms'],
  ];
  return specs.flatMap(([key, label, field, op, unit]) => {
    const limit = num(goals[key]); if (limit === null) return [];
    const value = cohort ? num(cohort[field]) : null;
    return [{ id: key, label, value, limit, unit, op, ok: value === null ? null : op === '≥' ? value >= limit : value <= limit }];
  });
}

/** Why a model is the candidate, told only with registry facts (measured AUROC, candidate flag, status, limits). */
export function candidateSummary(models: Model[]) {
  const real = models.filter((model) => !model.fixture);
  const lines = real.map((model) => {
    const auroc = cohortsOf(model).official?.auroc;
    return { id: model.id, algorithm: algoLabel(model.algorithm), auroc: typeof auroc === 'number' ? auroc : null, candidate: record(model.evidence).candidate === true };
  }).sort((a, b) => (b.auroc ?? -1) - (a.auroc ?? -1));
  const chosen = real.find((model) => record(model.evidence).candidate === true);
  const limits = [...new Set(real.map((model) => String(record(model.evidence).limitations ?? '')).filter(Boolean))];
  const qualification = [...new Set(real.map((model) => String(record(model.evidence).scientific_qualification ?? '')).filter(Boolean))];
  return { lines, chosen, limits, qualification };
}
