import { Bell, FlaskConical } from 'lucide-react';
import { useMemo, useState, type FormEvent } from 'react';
import { json, message } from './api';
import { productChoices } from './catalogue';
import { loadInspections } from './dashboard';
import { count, dateTime, percent, sourceLabel, type Alert, type Forecast, type Kpi, type Product } from './domain';
import { alertAdvice, ALERT_STATUS_FR, driftColumns, DRIFT_STATUS_FR, forecastNote, SCOPE_NOTE, splitAlerts } from './lot-b';
import { ageLabel, filterInspections, PERIODS, periodHours, productRows, severityLabel, severityTone, sortAlerts, summarise, timeSeries, alertTitle,
  type PeriodId, DEFAULT_PERIOD } from './overview';
import { ProductBars, ReviewProgress, TimeChart } from './overview-charts';
import { ProductOptions } from './product-options';
import { useResource, useWorkspace } from './state';
import { Badge, DataTree, Heading, Metric, Panel, ProvenanceReserve, Status } from './ui';
import { MetricBars } from './viz';

type DriftReport = { id?: string; product?: string; status?: string; created_at?: string; payload?: unknown };

const ABSTENTION_HELP = 'Abstention : quand les données ne suffisent pas (historique court, trop peu d’inspections, source non opérationnelle), '
  + 'MS05 ne produit ni prévision ni signal. Une absence de chiffre n’est jamais une bonne nouvelle, et un score sous le seuil n’est jamais une conformité confirmée.';

export function Quality() {
  const { client, source, can } = useWorkspace();
  const [product, select] = useState('');
  const [period, setPeriod] = useState<PeriodId>(DEFAULT_PERIOD);
  const [simulation, setSimulation] = useState(false);
  const [alert, setAlert] = useState<Alert>();
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [now] = useState(() => new Date());
  const products = useResource(can('models:read') ? 'quality-products' : null, (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const key = product || productChoices(products.value ?? []).business[0]?.code || products.value?.[0]?.code || '';
  const kpis = useResource(`qi-kpis:${source}:${period}`, (signal) => client.get<Kpi[]>('ms05', `/v1/kpis?source=${source}&window_hours=${periodHours(period)}`, { signal }));
  const inspections = useResource(can('inspections:read') ? 'qi-inspections' : null, (signal) => loadInspections(client, signal));
  const alerts = useResource('quality-alerts', (signal) => client.get<Alert[]>('ms05', '/v1/alerts?limit=100', { signal }));
  const drift = useResource(`drift:${source}:${key}`, (signal) => client.get<DriftReport[]>('ms05', `/v1/drift-reports?${new URLSearchParams({ source, ...(key ? { product: key } : {}) })}`, { signal }));
  const forecast = useResource(key ? `forecast:${source}:${key}:${simulation}` : null, (signal) => client.get<Forecast>('ms05', `/v1/forecasts?${new URLSearchParams({ source, product: key, simulate: String(simulation) })}`, { signal }));

  const entry = kpis.value?.find((item) => item.product === key);
  const summary = useMemo(() => entry ? summarise([entry]) : null, [entry]);
  const rows = useMemo(() => productRows(kpis.value ?? []), [kpis.value]);
  const series = useMemo(() => timeSeries(filterInspections(inspections.value?.rows ?? [], { source, period, product: key, status: 'all' }, now), period, now), [inspections.value, source, period, key, now]);
  const { open, closed } = useMemo(() => splitAlerts(alerts.value ?? [], source, key), [alerts.value, source, key]);
  const ordered = useMemo(() => sortAlerts(open), [open]);
  const flaggedBars = useMemo(() => (kpis.value ?? []).filter((item) => item.kpis.model_flagged_rate?.total).map((item) => {
    const rate = item.kpis.model_flagged_rate!; const ci = (rate as { ci95?: [number, number] }).ci95;
    return { id: item.product, label: item.product.replaceAll('_', ' '), value: rate.value, ...(ci ? { ci } : {}), note: `${count(rate.count)} sur ${count(rate.total)}` };
  }), [kpis.value]);

  async function acknowledge(event: FormEvent) {
    event.preventDefault(); if (!alert) return;
    setSaving(true); setError('');
    try {
      await client.get('ms05', `/v1/alerts/${encodeURIComponent(alert.id)}/acknowledgements`, json({ note }));
      alerts.reload(); setAlert(undefined); setNote('');
    } catch (failure) { setError(message(failure)); }
    finally { setSaving(false); }
  }
  const renderAlert = (item: Alert) => {
    const advice = alertAdvice(item);
    return <article key={item.id} className="alert-card" data-testid="qi-alert">
      <span className={`alert-icon ${item.severity}`}><Bell size={17} /></span>
      <div><strong>{alertTitle(item)}</strong>
        <div className="alert-tags"><Badge tone={severityTone(item.severity)}>{severityLabel(item.severity)}</Badge><Badge>{item.product === 'all' ? 'Tous les produits' : item.product.replaceAll('_', ' ')}</Badge>
          <Badge>{ALERT_STATUS_FR[item.status] ?? item.status}</Badge>{(item.source as string) === 'all' && <Badge tone="amber">Alerte système</Badge>}</div>
        <p><b>Cause.</b> {advice.cause}</p><p><b>Action recommandée.</b> {advice.action}</p>
        <small>Ouverte depuis {ageLabel(item.first_seen, now)} · vue il y a {ageLabel(item.last_seen, now)} · {count(item.occurrences)} occurrences{item.note ? ` · note : ${item.note}` : ''}</small>
        {item.status === 'open' && can('quality:manage') && <div><button className="text-button" onClick={() => setAlert(item)}>Acquitter</button></div>}</div>
    </article>;
  };

  return <>
    <Heading title="Quality Intelligence" subtitle="Indicateurs, dérive, alertes et prévisions produits par MS05." actions={<>
      <label className="inline-label">Produit
        {products.value ? <select value={key} onChange={(event) => select(event.target.value)}><ProductOptions products={products.value} /></select> :
          <input value={product} onChange={(event) => select(event.target.value)} placeholder="Code produit" />}</label>
      <label className="inline-label">Période<select value={period} onChange={(event) => setPeriod(event.target.value as PeriodId)}>
        {PERIODS.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label></>} />
    <ProvenanceReserve />
    <p className={`notice scope-note ${source === 'qualification' ? 'notice-amber' : ''}`} role="note" data-testid="qi-scope"><Badge tone={source === 'qualification' ? 'amber' : 'neutral'}>{sourceLabel[source]}</Badge> {SCOPE_NOTE[source]}</p>

    <section aria-label="Indicateurs" className="dashboard-grid" data-testid="qi-kpis">
      <Status loading={kpis.loading} error={kpis.error} empty={kpis.value && !entry ? `Aucune inspection de « ${key.replaceAll('_', ' ')} » dans cette source et cette période.` : undefined} />
      {summary && entry && <>
        <Metric label="Inspections" value={count(summary.inspections)} note={`${(entry.kpis as { throughput_per_hour?: number }).throughput_per_hour?.toFixed(2).replace('.', ',') ?? '—'} par heure`} />
        <Metric label="Au-dessus du seuil" value={summary.flagged?.total ? percent(summary.flagged.count / summary.flagged.total) : '—'} note="Signal du modèle, jamais un défaut confirmé." />
        <Metric label="Revue requise" value={summary.reviewRequired?.total ? percent(summary.reviewRequired.count / summary.reviewRequired.total) : '—'} note="Décisions confiées à un humain." />
        <Metric label="Couverture des révisions" value={summary.coverage === null ? '—' : percent(summary.coverage)} note={`${count(summary.reviewed)} révisées · ${count(summary.pending)} en attente`} />
        <Metric label="Défauts confirmés" value={count(summary.defects)} note="Confirmés par une révision humaine." />
        <Metric label="Plus ancienne en attente" value={summary.oldestPendingHours === null ? '—' : `${Math.round(summary.oldestPendingHours)} h`} note="Délai de revue humaine." />
      </>}
    </section>

    <div className="dashboard-grid">
      <Panel title="Évolution des inspections" aside={<Badge>{sourceLabel[source]}</Badge>}>
        {can('inspections:read') ? <>
          <Status loading={inspections.loading} error={inspections.error} empty={inspections.value && !series.some((bucket) => bucket.total) ? 'Aucune inspection sur la période pour ce produit.' : undefined} />
          {inspections.value && series.some((bucket) => bucket.total) && <TimeChart buckets={series} unit={period === '24h' ? 'heure' : period === '90d' ? 'semaine' : 'jour'} />}</> :
          <Status empty="La série temporelle demande la permission de lire les inspections." />}
      </Panel>
      <Panel title="Progression des révisions" aside={<Badge>{key.replaceAll('_', ' ') || '—'}</Badge>}>
        {summary ? <ReviewProgress reviewed={summary.reviewed} defects={summary.defects} unresolved={summary.unresolved} pending={summary.pending} total={summary.inspections} /> :
          <Status empty="Aucune donnée de révision pour ce périmètre." />}
      </Panel>
    </div>
    <div className="dashboard-grid">
      <Panel title="Produits : inspections" aside={<small className="muted">Cliquer pour changer de produit</small>}>
        {rows.length ? <ProductBars rows={rows} selected={key} onSelect={(code) => select(code === 'all' ? '' : code)} /> : <Status empty="Aucun produit inspecté sur la période." />}
      </Panel>
      <Panel title="Produits : part au-dessus du seuil" aside={<small className="muted">IC95 si fourni par MS05</small>}>
        {flaggedBars.length ? <MetricBars rows={flaggedBars} label="Part d’inspections au-dessus du seuil par produit" digits={2} /> : <Status empty="Aucune part calculable sur la période." />}
      </Panel>
    </div>

    <Panel title={`Alertes ouvertes${open.length ? ` (${open.length})` : ''}`}>
      <Status loading={alerts.loading} error={alerts.error || error} empty={alerts.value && !open.length ? 'Aucune alerte ouverte dans ce périmètre.' : undefined} />
      <div className="alert-list">{ordered.map(renderAlert)}</div>
      {alert && <form className="inline-form" onSubmit={acknowledge}><label>Note d’acquittement<input value={note} onChange={(event) => setNote(event.target.value)} required minLength={3} maxLength={300} /></label>
        <button className="button primary" disabled={saving}>Enregistrer</button><button className="button secondary" type="button" onClick={() => setAlert(undefined)}>Fermer</button></form>}
      {closed.length > 0 && <details className="explain"><summary>{closed.length} alerte{closed.length > 1 ? 's' : ''} résolue{closed.length > 1 ? 's' : ''} ou acquittée{closed.length > 1 ? 's' : ''}</summary>
        <div className="alert-list">{closed.map(renderAlert)}</div></details>}
    </Panel>

    <div className="dashboard-grid">
      <Panel title="Prévisions" aside={<Badge tone={simulation ? 'amber' : 'neutral'}>{simulation ? <><FlaskConical size={13} /> Simulation explicite</> : forecast.value?.experimental ? 'Expérimental' : 'Série observée'}</Badge>}>
        <label className="check-label"><input type="checkbox" checked={simulation} onChange={(event) => setSimulation(event.target.checked)} />Utiliser la série simulée MS05</label>
        {simulation && <p className="notice notice-amber" role="note">SIMULATION — série fournie par MS05 pour démonstration ; elle ne décrit aucune production.</p>}
        <Status loading={forecast.loading} error={forecast.error} empty={!key ? 'Sélectionnez un produit.' : undefined} />
        {forecast.value?.status === 'insufficient_data' && <p className="notice" data-testid="forecast-abstention">{forecastNote(forecast.value)}</p>}
        {forecast.value && forecast.value.status !== 'insufficient_data' && <>
          <div className="mini-metrics"><div><span>Taux de défauts prévu</span><strong>{forecast.value.prediction === undefined ? '—' : percent(forecast.value.prediction)}</strong></div>
            <div><span>Jours observés</span><strong>{forecast.value.observed_days}</strong></div>
            {forecast.value.mae !== undefined && <div><span>Erreur moyenne (validation)</span><strong>{percent(forecast.value.mae)}</strong></div>}
            {forecast.value.persistence_mae !== undefined && <div><span>Erreur de la persistance</span><strong>{percent(forecast.value.persistence_mae)}</strong></div>}</div>
          <p className="inline-note">{forecastNote(forecast.value)} La persistance (répéter la dernière valeur) sert de point de comparaison.</p>
          <details className="explain"><summary>Détail technique</summary><DataTree data={forecast.value} /></details></>}
      </Panel>
      <Panel title="Dérive des distributions" aside={<Badge>Evidently · MS05</Badge>}>
        <Status loading={drift.loading} error={drift.error} empty={drift.value?.length === 0 ? 'Aucun rapport de dérive pour ce produit et cette source. Aucun rapport n’est fabriqué : il apparaît quand MS05 dispose de données suffisantes.' : undefined} />
        {drift.value?.slice(0, 4).map((report, index) => {
          const columns = driftColumns(report.payload); const moved = columns.filter((column) => column.drifted).length;
          return <article key={String(report.id ?? index)} className="drift-card" data-testid="drift-report">
            <div className="toolbar"><Badge tone={moved ? 'amber' : 'neutral'}>{DRIFT_STATUS_FR[String(report.status)] ?? String(report.status ?? '—')}</Badge>
              <strong>{String(report.product ?? key).replaceAll('_', ' ')}</strong>{report.created_at && <small className="muted">{dateTime(report.created_at)}</small>}</div>
            {columns.length ? <><p className="inline-note">{moved} variable{moved > 1 ? 's' : ''} sur {columns.length} {moved > 1 ? 'ont' : 'a'} changé de distribution.</p>
              <MetricBars label="Valeur p par variable (plus petite = décalage plus net)" rows={columns.slice(0, 8).map((column) => ({ id: column.name, label: column.name.replaceAll('_', ' '), value: column.p, best: column.drifted,
                note: column.drifted ? 'décalage détecté' : 'stable' }))} digits={3} /></> : <p className="inline-note">Aucun détail par variable dans ce rapport.</p>}
            <details className="explain"><summary>Détail technique</summary><DataTree data={report.payload} /></details></article>;
        })}
      </Panel>
    </div>
    <p className="inline-note" data-testid="qi-abstention">{ABSTENTION_HELP}</p>
  </>;
}
