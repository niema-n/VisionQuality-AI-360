// Experimental predictive-quality module (L15ter). Pure helpers: types, labels and wording rules.
// Nothing here may suggest that a part, a batch or a product is conforming.

export type Interval = [number, number];
export type ModelMetrics = { pr_auc: number; pr_auc_ci95?: Interval; recall: number; precision: number; f1: number; mcc: number;
  brier: number; ece10: number; alerts: number; false_alerts: number; threshold: number };
export type DatasetResult = { rows: number; positives: number; prevalence: number; models: Record<string, ModelMetrics>;
  candidate_minus_best_baseline: { pr_auc: number; ci95: Interval }; prevalence_gap_candidate: number;
  refit_on_own_train?: { pr_auc: number; prevalence: number } | null };
export type MlflowRun = { run_id: string; run_name: string; status: string; metrics: number; params: number; tags: Record<string, string> };
export type Experiment = {
  bundle: string; origin: 'synthetic'; promotable: false; scientific_verdict: string; exploratory_verdict: string;
  protocol_sha256: string; locked_at: string; candidate: string; best_baseline: string;
  reference_rule: { id: string; feature: string; threshold: number; calibrated_on: string; status: string; meaning: string };
  datasets: Record<string, DatasetResult>;
  decision: Record<string, unknown> & { exploratory_go: boolean };
  calibration_candidate: { bin: number; n: number; mean_predicted: number; observed: number }[];
  pr_curve_candidate: { precision: number[]; recall: number[] };
  shap_mean_abs: Record<string, number>;
  non_promotion_reasons: { code: string; text: string }[];
  mlflow: { experiment: string; tracking: string; registered_models: number; runs: Record<string, MlflowRun> | { unavailable: string };
    central?: { tracking: string; experiment: string; experiment_id: string; runs: Record<string, MlflowRun>; key_tag: string; keys: Record<string, string> } };
  artifacts: Record<string, { sha256: string; bytes: number }>;
  integrity: { content_sha256: string; verified: boolean };
};
export type Reference = {
  origin: string; product: string; status: 'reference_computed' | 'abstained'; abstention_reasons: string[];
  signal: 'above_rule_threshold' | 'below_rule_threshold' | null; flag_rate_24h: number | null;
  qualified: false; promotable: false; experimental: true; automatic_action: 'none'; meaning: string;
  rule: { id: string; feature: string; threshold: number; calibrated_on: string };
  eligibility: { window_inspections: number; required_window_inspections: number; history_days: number;
    required_history_days: number; production_source: boolean; product_allowed: boolean };
};
export type PredictiveReport = { id: string; created_at: string; status: string; payload: { monitoring?: Monitoring } };
export type Monitoring = { status: string; engine: string; hours: number; minimum_hours: number; drifted_columns?: number;
  dataset_drift?: boolean; interpretation: string; columns: Record<string, { drifted: boolean; p_value: number }> };

export const MODEL_ORDER = ['B0', 'B1', 'B2', 'B3', 'RF', 'XGB', 'LGBM'] as const;
export const MODEL_LABEL: Record<string, string> = {
  B0: 'B0 · prévalence', B1: 'B1 · persistance', B2: 'B2 · taux de drapeaux (référence)', B3: 'B3 · régression logistique',
  RF: 'Random Forest', XGB: 'XGBoost', LGBM: 'LightGBM',
};
export const DATASET_LABEL: Record<string, string> = {
  'synthetic-campaign-A': 'Campagne A (dégradations simulées)', 'synthetic-control-0': 'Contrôle négatif (aucune dégradation)',
  'synthetic-stress-B': 'Stress B (12 positifs, faible puissance)',
};
export const REASON_LABEL: Record<string, string> = {
  history_too_short: 'Historique trop court pour une référence fiable',
  window_too_small: 'Trop peu d’inspections dans les dernières 24 h',
  not_production_source: 'Source non opérationnelle (qualification ou laboratoire)',
  screw_predictive_no_go: 'Produit Screw : prédictif non qualifié (NO-GO maintenu)',
  no_inspections: 'Aucune inspection disponible',
};
export const PREDICTIVE_NOTICE = 'Module expérimental, non qualifié : aucune promotion, aucune alerte industrielle automatique. '
  + 'Un signal n’indique jamais qu’une pièce ou un lot est conforme.';
export const SIMULATION_NOTICE = 'SIMULATION — résultats obtenus sur des données exclusivement synthétiques. '
  + 'Ils ne mesurent aucune performance réelle.';

export const reasonLabel = (code: string) => REASON_LABEL[code] ?? code.replaceAll('_', ' ');

export function curvePoints(recall: number[], precision: number[], width = 220, height = 120): string {
  const count = Math.min(recall.length, precision.length);
  return Array.from({ length: count }, (_, i) => {
    const x = Math.max(0, Math.min(1, recall[i])) * width;
    const y = height - Math.max(0, Math.min(1, precision[i])) * height;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
}

export function shapBars(values: Record<string, number>, limit = 10): { name: string; value: number; share: number }[] {
  const entries = Object.entries(values).sort((a, b) => b[1] - a[1]).slice(0, limit);
  const top = entries[0]?.[1] || 1;
  return entries.map(([name, value]) => ({ name, value, share: value / top }));
}

export function referenceHeadline(reference: Reference): { tone: 'amber' | 'neutral'; title: string; detail: string } {
  if (reference.status === 'abstained') {
    return { tone: 'neutral', title: 'Abstention : données non éligibles',
      detail: reference.abstention_reasons.map(reasonLabel).join(' · ') };
  }
  const high = reference.signal === 'above_rule_threshold';
  return { tone: 'amber', title: high ? 'Taux de drapeaux au-dessus du seuil de référence' : 'Taux de drapeaux sous le seuil de référence',
    detail: 'Référence non qualifiée, calibrée uniquement sur des données synthétiques. Elle ne prédit pas de défaut.' };
}

export const interval = (value?: Interval) => value ? `[${value[0].toFixed(2)} ; ${value[1].toFixed(2)}]` : '—';

// French wording for every text the API serves in English. The API keeps stable codes; the interface owns the language.
export const MEANING_FR = 'Signal de référence expérimental : part des inspections signalées par le modèle d’anomalies sur 24 heures. '
  + 'Ce n’est pas une prédiction de défaut, il n’implique jamais la conformité et ne déclenche aucune action automatique.';
export const MONITORING_FR = 'Décalage de distribution des entrées du module prédictif uniquement. Aucune alerte n’est levée '
  + 'et la qualité des prédictions n’est pas mesurée.';
export const NON_PROMOTION_FR: Record<string, string> = {
  no_gain_over_baseline: 'Le meilleur modèle ne dépasse pas la meilleure baseline de 0,05 PR-AUC (l’intervalle de l’écart contient 0).',
  brier_not_better: 'Le score de Brier n’est pas meilleur que celui de la meilleure baseline.',
  selection_overfit: 'La PR-AUC de validation (0,653) ne se retrouve pas sur le test (0,425) : surapprentissage de la sélection.',
  synthetic_only: 'Toutes les données sont synthétiques ; le corpus réel compte environ 222 inspections de laboratoire et 1 verdict humain.',
  unstable: 'Les résultats sont instables selon l’origine glissante et sur le scénario de stress à 12 positifs.',
  scientific_no_go: 'La qualification scientifique est NO-GO et le modèle est non promouvable par construction.',
};
export const nonPromotionText = (item: { code: string; text: string }) => NON_PROMOTION_FR[item.code] ?? item.text;
export const MONITORING_STATUS_FR: Record<string, string> = { ok: 'Analyse effectuée', insufficient_data: 'Données insuffisantes', error: 'Erreur d’analyse' };
export const RUN_STATUS_FR: Record<string, string> = { FINISHED: 'Terminé', FAILED: 'Échec', RUNNING: 'En cours', KILLED: 'Interrompu' };
export const CALIBRATED_ON_FR: Record<string, string> = { 'synthetic validation split only': 'validation synthétique uniquement' };
export const calibratedOn = (value: string) => CALIBRATED_ON_FR[value] ?? value;
export const yesNo = (value: string | boolean | undefined) => value === true || value === 'true' ? 'Oui' : value === false || value === 'false' ? 'Non' : '—';
export const FEATURE_FR: Record<string, string> = {
  n_6h: 'Inspections 6 h', n_24h: 'Inspections 24 h', n_72h: 'Inspections 72 h',
  flag_rate_6h: 'Taux de drapeaux 6 h', flag_rate_24h: 'Taux de drapeaux 24 h', flag_rate_72h: 'Taux de drapeaux 72 h',
  margin_mean_6h: 'Marge moyenne 6 h', margin_mean_24h: 'Marge moyenne 24 h', margin_mean_72h: 'Marge moyenne 72 h',
  margin_std_6h: 'Écart-type de la marge 6 h', margin_std_24h: 'Écart-type de la marge 24 h', margin_std_72h: 'Écart-type de la marge 72 h',
  margin_p90_24h: 'Marge, 90e centile 24 h', brightness_mean_24h: 'Luminosité moyenne 24 h', contrast_mean_24h: 'Contraste moyen 24 h',
  red_mean_24h: 'Rouge moyen 24 h', green_mean_24h: 'Vert moyen 24 h', blue_mean_24h: 'Bleu moyen 24 h',
  brightness_z_24h: 'Luminosité (écart réduit) 24 h', contrast_z_24h: 'Contraste (écart réduit) 24 h',
  ks_margin_24h_vs_14d: 'Décalage de la marge 24 h contre 14 j', inference_ms_p95_24h: 'Latence d’inférence p95 24 h',
  flag_rate_change_24h: 'Variation du taux de drapeaux 24 h', reviewed_n_72h: 'Inspections revues 72 h',
  reviewed_defect_rate_72h: 'Taux de défauts revus 72 h', review_backlog_n: 'Revues en attente', review_backlog_oldest_h: 'Plus ancienne revue en attente (h)',
  hour_sin: 'Heure (sinus)', hour_cos: 'Heure (cosinus)', dow_sin: 'Jour de la semaine (sinus)', dow_cos: 'Jour de la semaine (cosinus)',
};
export const featureLabel = (name: string) => FEATURE_FR[name] ?? name.replaceAll('_', ' ');
