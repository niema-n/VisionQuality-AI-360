import { FlaskConical } from 'lucide-react';
import { useState } from 'react';
import { cleanName, dateTime, percent, type Product } from './domain';
import { DATASET_LABEL, featureLabel, interval, MEANING_FR, MODEL_LABEL, MODEL_ORDER, MONITORING_FR, MONITORING_STATUS_FR, PREDICTIVE_NOTICE, calibratedOn,
  nonPromotionText, reasonLabel, referenceHeadline, RUN_STATUS_FR, shapBars, SIMULATION_NOTICE, yesNo, type Experiment, type PredictiveReport, type Reference } from './predictive';
import { driftColumns, METRICS, modelRows, promotionConditions, robustnessRows, type MetricId } from './lot-b';
import { frDecimal } from './labels';
import { productChoices } from './catalogue';
import { ProductOptions } from './product-options';
import { useResource, useWorkspace } from './state';
import { Badge, DataTree, Heading, Metric, Panel, Status, Table } from './ui';
import { CalibrationChart, Checklist, DeltaBars, Meter, MetricBars, PrChart } from './viz';

const fixed = (value: number, digits = 3) => frDecimal(value.toFixed(digits));
const range = (value: Parameters<typeof interval>[0]) => frDecimal(interval(value));
const mlflowOrigin = (data: Experiment) => data.mlflow.central ? 'centralisé dans MLflow MS04 (suivi uniquement, aucun modèle enregistré)' : 'magasin local de l’hôte, hors registre MS04';

function RealReference({ product, reference, reports }: { product: string; reference: { value?: Reference; loading: boolean; error?: string };
  reports: { value?: PredictiveReport[]; loading: boolean; error?: string } }) {
  const { source } = useWorkspace();
  const value = reference.value;
  const headline = value && referenceHeadline(value);
  const monitoring = reports.value?.[0]?.payload.monitoring;
  const columns = driftColumns(monitoring);
  return <Panel title="Données réelles · référence B2" aside={<Badge tone={source === 'operational' ? 'neutral' : 'amber'}>
    {source === 'operational' ? 'Source opérationnelle' : 'Source qualification — hors production'}</Badge>}>
    <Status loading={reference.loading} error={reference.error} empty={!product ? 'Sélectionnez un produit.' : undefined} />
    {value && headline && <>
      <div className="toolbar inline-note"><Badge tone={headline.tone}>{value.status === 'abstained' ? 'Abstention' : 'Référence non qualifiée'}</Badge>
        <strong>{headline.title}</strong></div>
      <p className="muted" data-testid="reference-detail">{headline.detail}</p>
      <h3>Éligibilité des données réelles</h3>
      <div className="meters" data-testid="eligibility">
        <Meter label="Inspections sur 24 h" value={value.eligibility.window_inspections} required={value.eligibility.required_window_inspections} />
        <Meter label="Historique (jours)" value={value.eligibility.history_days} required={value.eligibility.required_history_days} digits={1} />
      </div>
      <div className="mini-metrics"><div><span>Taux de drapeaux 24 h</span><strong>{value.flag_rate_24h == null ? '—' : percent(value.flag_rate_24h)}</strong></div>
        <div><span>Seuil de la règle</span><strong>{percent(value.rule.threshold)}</strong></div>
        <div><span>Source de production</span><strong>{value.eligibility.production_source ? 'Oui' : 'Non'}</strong></div></div>
      <p className="inline-note">{MEANING_FR}</p>
      <p className="inline-note">Seuil calibré sur : {calibratedOn(value.rule.calibrated_on)}. Action automatique : aucune.</p>
    </>}
    <h3>Surveillance des distributions (Evidently)</h3>
    <Status loading={reports.loading} error={reports.error} empty={reports.value?.length === 0 ? 'Aucun cycle Prefect enregistré pour ce périmètre : la surveillance Evidently s’affiche après le premier cycle planifié ou lancé.' : undefined} />
    {reports.value?.[0] && <p className="muted">Dernier cycle : {dateTime(reports.value[0].created_at)}</p>}
    {monitoring && <>
      <div className="toolbar inline-note"><Badge tone={monitoring.dataset_drift ? 'amber' : 'neutral'}>{monitoring.status === 'ok' ?
        (monitoring.dataset_drift ? 'Décalage de distribution' : 'Distributions stables') : (MONITORING_STATUS_FR[monitoring.status] ?? cleanName(monitoring.status))}</Badge></div>
      {monitoring.status !== 'ok' && <Meter label="Heures observées" value={monitoring.hours} required={monitoring.minimum_hours} note="Evidently s’abstient tant que chaque moitié de la fenêtre n’a pas ce minimum d’heures." />}
      {columns.length > 0 && <MetricBars label="Valeur p par variable" digits={3} rows={columns.slice(0, 8).map((column) => ({ id: column.name, label: column.name.replaceAll('_', ' '), value: column.p,
        best: column.drifted, note: column.drifted ? 'décalage' : 'stable' }))} />}
      <p className="muted">{MONITORING_FR}</p>
    </>}
  </Panel>;
}

function Simulation({ reference }: { reference?: Reference }) {
  const { client } = useWorkspace();
  const [metric, setMetric] = useState<MetricId>('pr_auc');
  const experiment = useResource('predictive-experiment', (signal) => client.get<Experiment>('ms05', '/v1/predictive/experiment', { signal }));
  const data = experiment.value;
  const main = data?.datasets['synthetic-campaign-A'];
  const runs = data ? Object.values(data.mlflow.central?.runs ?? ('unavailable' in data.mlflow.runs ? {} : data.mlflow.runs)) : [];
  const delta = main?.candidate_minus_best_baseline;
  const chosen = METRICS.find((entry) => entry.id === metric)!;
  return <Panel title="Expérience synthétique" aside={<Badge tone="amber">Simulation</Badge>}>
    <p className="notice" role="note" data-testid="simulation-notice">{SIMULATION_NOTICE}</p>
    <Status loading={experiment.loading} error={experiment.error} />
    {data && main && delta && <>
      <div className="dashboard-grid">
        <Metric label="Décision exploratoire" value={data.decision.exploratory_go ? 'GO' : 'NO-GO'} note={`Qualification scientifique : ${data.scientific_verdict}`} />
        <Metric label="Candidat" value={data.candidate} note={`Meilleure baseline : ${data.best_baseline}`} />
        <Metric label="Écart PR-AUC" value={fixed(delta.pr_auc)} note={`IC95 ${range(delta.ci95)}`} />
        <Metric label="Promotion" value={data.promotable ? 'Autorisée' : 'Interdite'} note={`${data.mlflow.registered_models} modèle enregistré`} />
      </div>

      <h3>Pourquoi NO-GO, et ce qu’il faudrait pour une promotion</h3>
      <p className="inline-note">Les conditions non satisfaites viennent du protocole scellé ; l’éligibilité des données réelles vient de MS05 pour le produit choisi.
        Satisfaire ces conditions ne suffirait pas : une promotion demande aussi une qualification scientifique indépendante.</p>
      <Checklist items={promotionConditions(data, reference, { reason: nonPromotionText, abstention: reasonLabel })} />

      <h3>Comparaison des modèles sur le test (campagne A, {main.rows} lignes, prévalence {percent(main.prevalence)})</h3>
      <div className="segmented" role="tablist" aria-label="Métrique comparée">{METRICS.map((entry) => <button key={entry.id} role="tab" aria-selected={metric === entry.id}
        className={metric === entry.id ? 'selected' : ''} onClick={() => setMetric(entry.id)}>{entry.label}</button>)}</div>
      <p className="inline-note">{chosen.help} {chosen.better === 'low' ? 'Plus la barre est courte, meilleur est le modèle.' : 'Plus la barre est longue, meilleur est le modèle.'} Le meilleur est surligné ; ★ = candidat du protocole.</p>
      <MetricBars label={`${chosen.label} par modèle`} rows={modelRows(main, metric, MODEL_ORDER, MODEL_LABEL, data.candidate)}
        {...(metric === 'pr_auc' ? { reference: main.prevalence, referenceLabel: 'Prévalence (modèle aléatoire)' } : {})} />
      <details className="explain"><summary>Tableau complet des métriques</summary>
        <Table columns={['Modèle', 'PR-AUC [IC95]', 'Rappel', 'Précision', 'F1', 'MCC', 'Brier']}
          rows={MODEL_ORDER.map((name) => {
            const m = main.models[name];
            return { id: name, cells: [MODEL_LABEL[name] + (name === data.candidate ? ' ★' : ''), `${fixed(m.pr_auc)} ${range(m.pr_auc_ci95)}`,
              fixed(m.recall, 2), fixed(m.precision, 2), fixed(m.f1, 2), fixed(m.mcc, 2), fixed(m.brier)] };
          })} /></details>

      <div className="dashboard-grid">
        <div><h3>Courbe précision-rappel (candidat)</h3><PrChart recall={data.pr_curve_candidate.recall} precision={data.pr_curve_candidate.precision} prevalence={main.prevalence} /></div>
        <div><h3>Calibration du candidat</h3><CalibrationChart bins={data.calibration_candidate} /></div>
      </div>
      <h3>Variables les plus influentes (SHAP, moyenne absolue)</h3>
      <MetricBars label="Influence moyenne des variables (SHAP)" digits={2} max={Math.max(...Object.values(data.shap_mean_abs), 0.0001)}
        rows={shapBars(data.shap_mean_abs, 8).map((bar) => ({ id: bar.name, label: featureLabel(bar.name), value: bar.value }))} />
      <p className="inline-note">SHAP explique ce que le modèle synthétique a appris ; il ne prouve aucun lien de cause à effet dans une production réelle.</p>

      <h3>Robustesse : écart candidat − meilleure baseline</h3>
      <DeltaBars rows={robustnessRows(data.datasets, DATASET_LABEL)} />

      <h3>Suivi MLflow</h3>
      <p className="muted">Expérience {data.mlflow.experiment} · {mlflowOrigin(data)}</p>
      <Table columns={['Run', 'Identifiant', 'Statut', 'Métriques', 'Promouvable']}
        rows={runs.map((run) => ({ id: run.run_id, cells: [run.run_name, <code key="id" className="break-anywhere">{run.run_id}</code>, RUN_STATUS_FR[run.status] ?? run.status, run.metrics, yesNo(run.tags.promotable)] }))} />
      {data.mlflow.central && <p className="break-anywhere muted">Retrouver ces runs dans MLflow MS04 : étiquette {data.mlflow.central.key_tag} = {Object.values(data.mlflow.central.keys).join(' | ').replaceAll(/([a-f0-9]{12})[a-f0-9]{20,}/g, '$1…')}</p>}
      <details className="explain"><summary>Artefacts et intégrité</summary>
        <p className="break-anywhere muted">Protocole {data.protocol_sha256}</p>
        <p className="break-anywhere muted">Paquet scellé {data.integrity.content_sha256} · {data.integrity.verified ? 'vérifié' : 'NON vérifié'}</p>
        <DataTree data={Object.fromEntries(Object.entries(data.artifacts).map(([name, item]) => [name, `${item.sha256.slice(0, 16)}… · ${item.bytes} o`]))} /></details>
    </>}
  </Panel>;
}

export function PredictiveQuality() {
  const { client, can, source } = useWorkspace();
  const [product, select] = useState('');
  const products = useResource(can('models:read') ? 'quality-products' : null, (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const key = product || (products.value ? productChoices(products.value).business[0]?.code : '') || products.value?.[0]?.code || '';
  const query = new URLSearchParams({ product: key, source });
  const reference = useResource(key ? `predictive-reference:${source}:${key}` : null, (signal) => client.get<Reference>('ms05', `/v1/predictive/reference?${query}`, { signal }));
  const reports = useResource(key ? `predictive-reports:${source}:${key}` : null, (signal) => client.get<PredictiveReport[]>('ms05', `/v1/predictive-reports?${query}&limit=1`, { signal }));
  return <>
    <Heading title="Qualité prédictive" subtitle={PREDICTIVE_NOTICE} actions={<label className="inline-label">Produit
      {products.value ? <select value={key} onChange={(event) => select(event.target.value)}><ProductOptions products={products.value} /></select> :
        <input value={product} onChange={(event) => select(event.target.value)} placeholder="Code produit" />}</label>} />
    <div className="toolbar inline-note"><Badge tone="amber"><FlaskConical size={14} /> Expérimental · non qualifié</Badge><Badge>Aucune alerte automatique</Badge></div>
    <RealReference product={key} reference={reference} reports={reports} />
    <Simulation reference={reference.value} />
  </>;
}
