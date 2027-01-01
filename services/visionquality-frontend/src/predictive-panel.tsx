import { FlaskConical } from 'lucide-react';
import { useState } from 'react';
import { cleanName, dateTime, percent, type Product } from './domain';
import { calibratedOn, curvePoints, DATASET_LABEL, featureLabel, interval, MEANING_FR, MODEL_LABEL, MODEL_ORDER, MONITORING_FR, MONITORING_STATUS_FR,
  nonPromotionText, PREDICTIVE_NOTICE, referenceHeadline, RUN_STATUS_FR, shapBars, SIMULATION_NOTICE, yesNo,
  type Experiment, type PredictiveReport, type Reference } from './predictive';
import { frDecimal } from './labels';
import { useResource, useWorkspace } from './state';
import { Badge, DataTree, Heading, Metric, Panel, Status, Table } from './ui';

const fixed = (value: number, digits = 3) => frDecimal(value.toFixed(digits));
const range = (value: Parameters<typeof interval>[0]) => frDecimal(interval(value));
const mlflowOrigin = (data: Experiment) => data.mlflow.central ? 'centralisé dans MLflow MS04 (suivi uniquement, aucun modèle enregistré)' : 'magasin local de l’hôte, hors registre MS04';

function RealReference({ product }: { product: string }) {
  const { client, source } = useWorkspace();
  const query = new URLSearchParams({ product, source });
  const reference = useResource(product ? `predictive-reference:${source}:${product}` : null,
    (signal) => client.get<Reference>('ms05', `/v1/predictive/reference?${query}`, { signal }));
  const reports = useResource(product ? `predictive-reports:${source}:${product}` : null,
    (signal) => client.get<PredictiveReport[]>('ms05', `/v1/predictive-reports?${query}&limit=1`, { signal }));
  const value = reference.value;
  const headline = value && referenceHeadline(value);
  const monitoring = reports.value?.[0]?.payload.monitoring;
  return <Panel title="Données réelles · référence B2" aside={<Badge tone={source === 'operational' ? 'neutral' : 'amber'}>
    {source === 'operational' ? 'Source opérationnelle' : 'Source qualification — hors production'}</Badge>}>
    <Status loading={reference.loading} error={reference.error} empty={!product ? 'Sélectionnez un produit.' : undefined} />
    {value && headline && <>
      <div className="toolbar inline-note"><Badge tone={headline.tone}>{value.status === 'abstained' ? 'Abstention' : 'Référence non qualifiée'}</Badge>
        <strong>{headline.title}</strong></div>
      <p className="muted" data-testid="reference-detail">{headline.detail}</p>
      <div className="mini-metrics"><div><span>Taux de drapeaux 24 h</span><strong>{value.flag_rate_24h == null ? '—' : percent(value.flag_rate_24h)}</strong></div>
        <div><span>Seuil de la règle</span><strong>{percent(value.rule.threshold)}</strong></div>
        <div><span>Inspections 24 h</span><strong>{value.eligibility.window_inspections} / {value.eligibility.required_window_inspections}</strong></div>
        <div><span>Historique (jours)</span><strong>{frDecimal(value.eligibility.history_days.toFixed(1))} / {value.eligibility.required_history_days}</strong></div></div>
      <p className="inline-note">{MEANING_FR}</p>
      <p className="inline-note">Seuil calibré sur : {calibratedOn(value.rule.calibrated_on)}. Action automatique : aucune.</p>
    </>}
    <h3>Surveillance des distributions (Evidently)</h3>
    <Status loading={reports.loading} error={reports.error} empty={reports.value?.length === 0 ? 'Aucun cycle Prefect enregistré pour ce périmètre : la surveillance Evidently s’affiche après le premier cycle planifié ou lancé manuellement.' : undefined} />
    {reports.value?.[0] && <p className="muted">Dernier cycle : {dateTime(reports.value[0].created_at)}</p>}
    {monitoring && <>
      <div className="toolbar inline-note"><Badge tone={monitoring.dataset_drift ? 'amber' : 'neutral'}>{monitoring.status === 'ok' ?
        (monitoring.dataset_drift ? 'Décalage de distribution' : 'Distributions stables') : (MONITORING_STATUS_FR[monitoring.status] ?? cleanName(monitoring.status))}</Badge>
        <span>{monitoring.hours} heures observées (minimum {monitoring.minimum_hours} par moitié)</span></div>
      <p className="muted">{MONITORING_FR}</p>
    </>}
  </Panel>;
}

function Simulation() {
  const { client } = useWorkspace();
  const experiment = useResource('predictive-experiment', (signal) => client.get<Experiment>('ms05', '/v1/predictive/experiment', { signal }));
  const data = experiment.value;
  const main = data?.datasets['synthetic-campaign-A'];
  const runs = data ? Object.values(data.mlflow.central?.runs ?? ('unavailable' in data.mlflow.runs ? {} : data.mlflow.runs)) : [];
  const delta = main?.candidate_minus_best_baseline;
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
      <h3>Comparaison sur le test (campagne A, {main.rows} lignes, prévalence {percent(main.prevalence)})</h3>
      <Table columns={['Modèle', 'PR-AUC [IC95]', 'Rappel', 'Précision', 'F1', 'MCC', 'Brier']}
        rows={MODEL_ORDER.map((name) => {
          const m = main.models[name];
          return { id: name, cells: [MODEL_LABEL[name] + (name === data.candidate ? ' ★' : ''), `${fixed(m.pr_auc)} ${range(m.pr_auc_ci95)}`,
            fixed(m.recall, 2), fixed(m.precision, 2), fixed(m.f1, 2), fixed(m.mcc, 2), fixed(m.brier)] };
        })} />
      <h3>Motifs de non-promotion</h3>
      <ul className="data-list" data-testid="non-promotion">{data.non_promotion_reasons.map((reason) => <li key={reason.code}>{nonPromotionText(reason)}</li>)}</ul>
      <div className="dashboard-grid">
        <div><h3>Courbe précision-rappel (candidat)</h3>
          <svg viewBox="-4 -4 228 128" role="img" aria-label="Courbe précision-rappel du candidat, données synthétiques" className="pr-curve">
            <rect x="0" y="0" width="220" height="120" fill="none" stroke="currentColor" opacity=".25" />
            <polyline fill="none" stroke="currentColor" strokeWidth="1.6" points={curvePoints(data.pr_curve_candidate.recall, data.pr_curve_candidate.precision)} />
          </svg><small className="muted">Rappel en abscisse, précision en ordonnée.</small></div>
        <div><h3>Variables les plus influentes (SHAP)</h3>
          <div className="bars">{shapBars(data.shap_mean_abs, 8).map((bar) => <div key={bar.name} className="bar-row">
            <span>{featureLabel(bar.name)}</span><i style={{ width: `${Math.round(bar.share * 100)}%` }} /><small>{frDecimal(bar.value.toFixed(2))}</small></div>)}</div></div>
      </div>
      <h3>Calibration du candidat</h3>
      <p className="inline-note">Chaque tranche regroupe des lignes de test selon leur probabilité prédite (0 = les probabilités les plus faibles) ; la calibration est bonne quand la fréquence observée suit la probabilité prédite.</p>
      <Table columns={['Tranche', 'Lignes', 'Probabilité prédite', 'Fréquence observée']}
        rows={data.calibration_candidate.map((bin) => ({ id: String(bin.bin), cells: [bin.bin, bin.n, percent(bin.mean_predicted), percent(bin.observed)] }))} />
      <h3>Robustesse</h3>
      <Table columns={['Scénario', 'Lignes de test', 'Positifs', 'Écart PR-AUC candidat − baseline [IC95]']}
        rows={Object.entries(data.datasets).map(([name, item]) => ({ id: name, cells: [DATASET_LABEL[name] ?? name, item.rows, item.positives,
          `${fixed(item.candidate_minus_best_baseline.pr_auc)} ${range(item.candidate_minus_best_baseline.ci95)}`] }))} />
      <h3>Suivi MLflow</h3>
      <p className="muted">Expérience {data.mlflow.experiment} · {mlflowOrigin(data)}</p>
      <Table columns={['Run', 'Identifiant', 'Statut', 'Métriques', 'Promouvable']}
        rows={runs.map((run) => ({ id: run.run_id, cells: [run.run_name, <code key="id" className="break-anywhere">{run.run_id}</code>, RUN_STATUS_FR[run.status] ?? run.status, run.metrics, yesNo(run.tags.promotable)] }))} />
      {data.mlflow.central && <p className="break-anywhere muted">Retrouver ces runs dans MLflow MS04 : étiquette {data.mlflow.central.key_tag} = {Object.values(data.mlflow.central.keys).join(' | ').replaceAll(/([a-f0-9]{12})[a-f0-9]+/g, '$1…')}</p>}
      <details><summary>Artefacts et intégrité</summary>
        <p className="break-anywhere muted">Protocole {data.protocol_sha256}</p>
        <p className="break-anywhere muted">Paquet scellé {data.integrity.content_sha256} · {data.integrity.verified ? 'vérifié' : 'NON vérifié'}</p>
        <DataTree data={Object.fromEntries(Object.entries(data.artifacts).map(([name, item]) => [name, `${item.sha256.slice(0, 16)}… · ${item.bytes} o`]))} /></details>
    </>}
  </Panel>;
}

export function PredictiveQuality() {
  const { client, can } = useWorkspace();
  const [product, select] = useState('');
  const products = useResource(can('models:read') ? 'quality-products' : null, (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const key = product || products.value?.[0]?.code || '';
  return <>
    <Heading title="Qualité prédictive" subtitle={PREDICTIVE_NOTICE} actions={<label className="inline-label">Produit
      {products.value ? <select value={key} onChange={(event) => select(event.target.value)}>{products.value.map((item) => <option value={item.code} key={item.code}>{item.name}</option>)}</select> :
        <input value={product} onChange={(event) => select(event.target.value)} placeholder="Code produit" />}</label>} />
    <div className="toolbar inline-note"><Badge tone="amber"><FlaskConical size={14} /> Expérimental · non qualifié</Badge><Badge>Aucune alerte automatique</Badge></div>
    <RealReference product={key} />
    <Simulation />
  </>;
}
