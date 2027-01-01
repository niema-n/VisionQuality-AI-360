import { Activity, ArrowDownRight, ArrowUpRight, Bell, ClipboardCheck, ScanLine, Timer, TriangleAlert } from 'lucide-react';
import { combinedRate, count, daySeries, dateTime, percent, sourceLabel, type Alert, type Inspection, type Kpi } from './domain';
import { useResource, useWorkspace } from './state';
import { Badge, Heading, Metric, More, Panel, Status, Table } from './ui';

export function Dashboard() {
  const { client, can, source, open } = useWorkspace();
  const quality = can('quality:read');
  const inspectionRead = can('inspections:read');
  const rollup = useResource(quality ? `kpis:${source}` : null, (signal) =>
    client.get<Kpi[]>('ms05', `/v1/kpis?source=${source}&window_hours=168`, { signal }));
  const alerts = useResource(quality ? 'dashboard-alerts' : null, (signal) =>
    client.get<Alert[]>('ms05', '/v1/alerts?status=open&limit=30', { signal }));
  const inspections = useResource(inspectionRead ? 'latest-inspections' : null, (signal) =>
    client.get<Inspection[]>('ms01', '/v1/inspections?limit=100', { signal }));
  const entries = rollup.value ?? [];
  const sum = (key: 'inspections' | 'pending_review' | 'unresolved') => entries.length ? entries.reduce((n, row) => n + row.kpis[key], 0) : null;
  const total = sum('inspections');
  const matching = (inspections.value ?? []).filter((row) => row.source === source);
  const openAlerts = alerts.value?.filter((item) => item.source === source);
  const series = daySeries(matching, source);
  const ceiling = Math.max(4, Math.ceil(Math.max(...series.map((item) => item.total)) / 4) * 4);

  return <>
    <Heading title="Vue d’ensemble" subtitle="Activité d’inspection et signaux qualité de vos produits." actions={<>
      <button className="button secondary" onClick={() => { rollup.reload(); alerts.reload(); inspections.reload(); }}><Activity size={17} />Actualiser</button>
      {can('inspections:create') && <button className="button primary" onClick={() => open('inspection')}><ScanLine size={17} />Nouvelle inspection</button>}
    </>} />
    <div className="scope-banner"><span><span className="status-dot" />{sourceLabel[source]}</span><span>Période de référence <strong>7 derniers jours</strong></span></div>
    {quality ? <>
      <Status loading={rollup.loading} error={rollup.error} />
      <div className="metrics-grid">
        <Metric label="Inspections" value={count(total)} note="Volumes enregistrés · MS05" icon={<ScanLine size={19} />} />
        <Metric label="Couverture des révisions" value={percent(combinedRate(entries.map((row) => row.kpis.review_coverage)))} note="Verdicts humains normal / défaut" color="mint" icon={<ClipboardCheck size={19} />} />
        <Metric label="À réviser" value={count(sum('pending_review'))} note="Inspections sans verdict" color="amber" icon={<Timer size={19} />} />
        <Metric label="Alertes ouvertes" value={count(openAlerts?.length)} note="Alertes actives dans la liste chargée" color="rose" icon={<TriangleAlert size={19} />} />
      </div>
      {rollup.value?.length === 0 && <Status empty={source === 'operational'
        ? 'Aucun KPI opérationnel : aucune inspection opérationnelle n’a encore été enregistrée. Les données de qualification restent consultables en changeant de source ; elles ne sont jamais mélangées.'
        : 'Aucun KPI de qualification dans le périmètre sélectionné.'} />}
    </> : <Status empty="La consultation des KPI exige le droit quality:read." />}
    <div className="dashboard-grid">
      <Panel title="Activité des inspections" aside={<Badge>7 jours</Badge>}>
        <p className="panel-description">Périmètre {sourceLabel[source].toLowerCase()} · 100 dernières inspections chargées.</p>
        {!inspectionRead && <Status empty="L’accès aux inspections dépend de votre rôle." />}
        <Status loading={inspections.loading} error={inspections.error} />
        {inspectionRead && inspections.value && <>
          <div className="chart" aria-label="Inspections par jour">
            <div className="chart-scale">{[4, 3, 2, 1, 0].map((tick) => <span key={tick}>{count(ceiling * tick / 4)}</span>)}</div>
            <div className="chart-body"><div className="chart-grid" />{series.map((item) => <div key={item.id} className="chart-slot"
              title={`${item.id} · ${item.total} inspections, ${item.flagged} signaux`}><div className="chart-column" style={{ height: `${item.total / ceiling * 100}%` }}>
                <div className="chart-flagged" style={{ height: `${item.total ? item.flagged / item.total * 100 : 0}%` }} />
              </div><span>{new Intl.DateTimeFormat('fr-FR', { weekday: 'short', timeZone: 'UTC' }).format(item.date)}</span></div>)}</div>
          </div>
          <div className="chart-legend"><span><i />Inspections</span><span><i />Au-dessus du seuil</span></div>
        </>}
      </Panel>
      <Panel title="Alertes qualité" aside={openAlerts && <Badge tone={openAlerts.length ? 'amber' : 'green'}>{openAlerts.length} ouvertes</Badge>}>
        <Status loading={alerts.loading} error={alerts.error} empty={!quality ? 'Accès qualité requis.' : openAlerts?.length === 0 ? 'Aucune alerte ouverte pour cette source.' : undefined} />
        <div className="alert-list">{openAlerts?.slice(0, 4).map((item) => <article key={item.id} className="alert-line">
          <span className={`alert-icon ${item.severity}`}><Bell size={17} /></span><div><strong>{item.title}</strong>
            <small>{item.product} · {dateTime(item.last_seen)}</small></div><ArrowUpRight size={15} />
        </article>)}</div>
        {quality && <div className="panel-footer"><More onClick={() => open('quality')}>Consulter les alertes</More></div>}
      </Panel>
    </div>
    {inspectionRead && <Panel title="Inspections récentes" aside={<More onClick={() => open('history')}>Voir l’historique</More>}>
      <Status loading={inspections.loading} error={inspections.error} empty={inspections.value && !matching.length ? 'Aucune inspection dans ce périmètre.' : undefined} />
      {matching.length > 0 && <Table columns={['Produit', 'Date', 'Modèle', 'Signal', 'Révision']} rows={matching.slice(0, 5).map((row) => ({
        id: row.id, cells: [<strong>{row.product}</strong>, dateTime(row.created_at), row.result.model ?? '—',
          row.result.above_threshold ? <Badge tone="amber"><ArrowUpRight size={13} /> Au-dessus du seuil</Badge> : <Badge><ArrowDownRight size={13} /> Sous le seuil</Badge>,
          <Badge tone={row.verdict ? 'green' : 'neutral'}>{row.verdict ?? 'En attente'}</Badge>],
      }))} />}
    </Panel>}
  </>;
}
