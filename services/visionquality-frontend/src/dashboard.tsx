import { Activity, Bell, CircleCheck, ClipboardCheck, Eye, FlaskConical, ScanLine, Search, ShieldAlert, Timer, TriangleAlert, Zap } from 'lucide-react';
import { useMemo, useState } from 'react';
import type { Client } from './api';
import { count, dateTime, percent, sourceLabel, type Alert, type Inspection, type Kpi } from './domain';
import { DecisionBar, ProductBars, ReviewProgress, TimeChart } from './overview-charts';
import {
  DEFAULT_PERIOD, MAX_LOADED, PAGE_SIZE, PERIODS, STATUSES, ageLabel, alertCause, alertTitle, decisionBreakdown, decisionLabel, decisionOf,
  filterInspections, milliseconds, periodHours, periodLabel, productRows, provenance, reconciles, reviewLabel, score, severityLabel,
  severityTone, sortAlerts, summarise, timeSeries, type DecisionId, type PeriodId, type StatusId,
} from './overview';
import { useResource, useWorkspace } from './state';
import { Badge, Heading, Metric, More, Panel, ProvenanceReserve, Status, Table } from './ui';

type VideoOrigin = { events: number; sessions: number; last_success_at: string | null; last_error: string | null };
type VideoSummary = { simulation: VideoOrigin; physical_unverified: VideoOrigin };

/** MS01 pages are capped at 100 rows: every page is read, up to MAX_LOADED rows, and the page says when the list is partial. */
export async function loadInspections(client: Client, signal: AbortSignal) {
  const rows: Inspection[] = [];
  for (let offset = 0; offset < MAX_LOADED; offset += PAGE_SIZE) {
    const page = await client.get<Inspection[]>('ms01', `/v1/inspections?limit=${PAGE_SIZE}&offset=${offset}`, { signal });
    rows.push(...page);
    if (page.length < PAGE_SIZE) return { rows, complete: true };
  }
  return { rows, complete: false };
}

const DECISION_STATUS: Partial<Record<DecisionId, StatusId>> = { review_required: 'review_required', flagged: 'flagged' };
const DECISION_TONE = { review_required: 'amber', flagged: 'red', below: 'neutral', other: 'neutral' } as const;
const VERDICT_TONE = { normal: 'green', defect: 'red', unresolved: 'amber' } as const;

export function Dashboard() {
  const { client, can, source, open } = useWorkspace();
  const quality = can('quality:read');
  const inspectionRead = can('inspections:read');
  const [period, setPeriod] = useState<PeriodId>(DEFAULT_PERIOD);
  const [product, setProduct] = useState('all');
  const [status, setStatus] = useState<StatusId>('all');
  const [now] = useState(() => new Date());

  const rollup = useResource(quality ? `kpis:${source}:${period}` : null, (signal) =>
    client.get<Kpi[]>('ms05', `/v1/kpis?source=${source}&window_hours=${periodHours(period)}`, { signal }));
  const alerts = useResource(quality ? 'dashboard-alerts' : null, (signal) =>
    client.get<Alert[]>('ms05', '/v1/alerts?status=open&limit=100', { signal }));
  const video = useResource(quality ? 'dashboard-video' : null, (signal) => client.get<VideoSummary>('ms05', '/v1/video-events/summary', { signal }));
  const inspections = useResource(inspectionRead ? 'dashboard-inspections' : null, (signal) => loadInspections(client, signal));

  const allEntries = useMemo(() => rollup.value ?? [], [rollup.value]);
  const entries = useMemo(() => allEntries.filter((entry) => product === 'all' || entry.product === product), [allEntries, product]);
  const summary = useMemo(() => summarise(entries), [entries]);
  const products = useMemo(() => [...new Set([...allEntries.map((entry) => entry.product), ...(product === 'all' ? [] : [product])])].sort(), [allEntries, product]);
  const scoped = useMemo(() => filterInspections(inspections.value?.rows ?? [], { source, period, product, status }, now, true), [inspections.value, source, period, product, status, now]);
  const visible = useMemo(() => filterInspections(inspections.value?.rows ?? [], { source, period, product, status }, now), [inspections.value, source, period, product, status, now]);
  const series = useMemo(() => timeSeries(visible, period, now), [visible, period, now]);
  const decisions = useMemo(() => decisionBreakdown(visible), [visible]);
  const openAlerts = useMemo(() => sortAlerts((alerts.value ?? []).filter((item) => item.source === source && (product === 'all' || item.product === product))), [alerts.value, source, product]);
  const origin = provenance(scoped, quality && summary ? summary.inspections : null, inspections.value?.complete ?? true);
  const dirty = period !== DEFAULT_PERIOD || product !== 'all' || status !== 'all';
  const unavailable = quality && !rollup.loading && !!rollup.error;
  const kpi = (value: string, note: string) => unavailable ? ['—', 'Donnée indisponible'] as const : [value, note] as const;

  function reload() { rollup.reload(); alerts.reload(); inspections.reload(); video.reload(); }

  const [totalValue, totalNote] = kpi(count(summary?.inspections), `${periodLabel(period)} · MS05`);
  const [pendingValue, pendingNote] = kpi(count(summary?.pending),
    summary?.oldestPendingHours != null ? `La plus ancienne : ${ageLabel(new Date(now.getTime() - summary.oldestPendingHours * 3_600_000).toISOString(), now)}` : 'Inspections sans verdict');
  const [coverageValue, coverageNote] = kpi(percent(summary?.coverage), summary ? `${count(summary.reviewed)} révisées sur ${count(summary.inspections)}` : 'Verdicts humains normal / défaut');
  const [flaggedValue, flaggedNote] = kpi(count(summary?.flagged?.count), 'Au-dessus du seuil du modèle · à confirmer');
  const [defectValue, defectNote] = kpi(count(summary ? summary.defects : null), summary ? `Verdicts humains « défaut » sur ${count(summary.reviewed)} révisées` : 'Verdicts humains');
  const [requiredValue, requiredNote] = kpi(count(summary?.reviewRequired?.count), 'Modèle non qualifié : décision humaine obligatoire');
  const slowest = entries.reduce<Kpi | null>((best, entry) => (entry.kpis.inference_ms?.p95 ?? -1) > (best?.kpis.inference_ms?.p95 ?? -1) ? entry : best, null)?.product.replaceAll('_', ' ') ?? '';
  const [latencyValue, latencyNote] = kpi(milliseconds(summary?.p95), summary && summary.p95 !== null
    ? (summary.p95Exact ? `Inférence MS02 · ${entries[0].product.replaceAll('_', ' ')}` : `P95 de ${slowest} seul : ce n’est pas un percentile global`) : 'Aucune mesure sur la période');

  return <>
    <Heading title="Vue d’ensemble" subtitle="Activité d’inspection et signaux qualité de vos produits." actions={<>
      <button className="button secondary" onClick={reload}><Activity size={17} />Actualiser</button>
      {can('inspections:create') && <button className="button primary" onClick={() => open('inspection')}><ScanLine size={17} />Nouvelle inspection</button>}
    </>} />
    <ProvenanceReserve />
    <div className="scope-banner"><span><span className="status-dot" />{sourceLabel[source]}</span>
      <span>{source === 'operational' ? 'Données opérationnelles' : 'Données de qualification, jamais mélangées aux données opérationnelles'} · période <strong>{periodLabel(period)}</strong></span></div>
    <form className="filter-bar" aria-label="Filtres de la vue d’ensemble" onSubmit={(event) => event.preventDefault()}>
      <label>Période<select value={period} onChange={(event) => setPeriod(event.target.value as PeriodId)}>
        {PERIODS.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
      <label>Produit<select value={product} onChange={(event) => setProduct(event.target.value)}>
        <option value="all">Tous les produits</option>{products.map((item) => <option key={item} value={item}>{item.replaceAll('_', ' ')}</option>)}</select></label>
      <label>Statut <small>(activité et tableau)</small><select value={status} onChange={(event) => setStatus(event.target.value as StatusId)} disabled={!inspectionRead}>
        {STATUSES.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
      <div className="filter-note"><span>Source</span><strong>{sourceLabel[source]}</strong><small>à changer en haut de page</small></div>
      {dirty && <button type="button" className="text-button" onClick={() => { setPeriod(DEFAULT_PERIOD); setProduct('all'); setStatus('all'); }}>Réinitialiser</button>}
    </form>
    {quality ? <>
      <Status loading={rollup.loading} error={rollup.error} />
      <div className="metrics-grid" aria-label="Indicateurs clés">
        <Metric label="Inspections" value={totalValue} note={totalNote} icon={<ScanLine size={19} />} />
        <Metric label="À réviser" value={pendingValue} note={pendingNote} color="amber" icon={<Timer size={19} />} />
        <Metric label="Couverture des révisions" value={coverageValue} note={coverageNote} color="mint" icon={<ClipboardCheck size={19} />} />
        <Metric label="Anomalies signalées" value={flaggedValue} note={flaggedNote} color="amber" icon={<ShieldAlert size={19} />} />
        <Metric label="Défauts confirmés" value={defectValue} note={defectNote} color="rose" icon={<CircleCheck size={19} />} />
        <Metric label="Revue humaine obligatoire" value={requiredValue} note={requiredNote} color="amber" icon={<Eye size={19} />} />
        <Metric label="Alertes ouvertes" value={alerts.error ? '—' : count(alerts.loading ? null : openAlerts.length)} note={alerts.error ? 'Donnée indisponible' : 'Source et produit sélectionnés'} color="rose" icon={<TriangleAlert size={19} />} />
        <Metric label={summary && !summary.p95Exact && summary.p95 !== null ? 'Latence P95 · produit le plus lent' : 'Latence P95'} value={latencyValue} note={latencyNote} icon={<Zap size={19} />} />
      </div>
      {summary && !reconciles(summary) && <div className="notice notice-error" role="alert">Les totaux MS05 ne se recoupent pas (en attente + indécidables + révisées ≠ inspections). Ne pas se fier à ces chiffres avant vérification.</div>}
      {!rollup.loading && !rollup.error && allEntries.length === 0 && <Status empty={source === 'operational'
        ? 'Aucun KPI opérationnel sur cette période : aucune inspection opérationnelle n’a été enregistrée. Les données de qualification restent consultables en changeant de source ; elles ne sont jamais mélangées.'
        : 'Aucun KPI de qualification dans le périmètre sélectionné.'} />}
      {!rollup.loading && !rollup.error && allEntries.length > 0 && entries.length === 0 && <Status empty="Aucune inspection pour ce produit sur cette période." />}
    </> : <Status empty="La consultation des KPI exige le droit quality:read." />}

    <div className="dashboard-grid">
      <Panel title="Activité des inspections" aside={<Badge>{periodLabel(period)}</Badge>}>
        <p className="panel-description">{sourceLabel[source]}{product === 'all' ? '' : ` · ${product.replaceAll('_', ' ')}`}{status === 'all' ? '' : ` · ${STATUSES.find((item) => item.id === status)?.label.toLowerCase()}`}
          {' '}· {count(visible.length)} inspections chargées depuis MS01.</p>
        {!inspectionRead && <Status empty="L’accès aux inspections dépend de votre rôle." />}
        <Status loading={inspections.loading} error={inspections.error} />
        {inspectionRead && inspections.value && <TimeChart buckets={series} unit={period === '24h' ? 'heure' : period === '90d' ? 'semaine' : 'jour'} />}
      </Panel>
      <Panel title="Décisions du modèle" aside={<Badge>{count(visible.length)}</Badge>}>
        <p className="panel-description">Un score sous le seuil n’est jamais une conformité confirmée.</p>
        {!inspectionRead && <Status empty="L’accès aux inspections dépend de votre rôle." />}
        <Status loading={inspections.loading} error={inspections.error} empty={inspections.value && !decisions.length ? 'Aucune décision dans ce périmètre.' : undefined} />
        {decisions.length > 0 && <DecisionBar items={decisions} selected={status}
          onPick={(id) => { const next = DECISION_STATUS[id]; if (next) setStatus(status === next ? 'all' : next); }} />}
      </Panel>
    </div>

    <div className="triple-grid">
      <Panel title="Répartition par produit" aside={<Badge>{sourceLabel[source]}</Badge>}>
        <p className="panel-description">Sélectionner un produit filtre toute la page.</p>
        <Status loading={quality && rollup.loading} error={rollup.error} empty={!quality ? 'Accès qualité requis.' : !rollup.loading && !allEntries.length ? 'Aucun produit avec des inspections sur cette période.' : undefined} />
        {allEntries.length > 0 && <ProductBars rows={productRows(allEntries)} selected={product} onSelect={setProduct} />}
      </Panel>
      <Panel title="Progression des révisions" aside={summary && <Badge tone={summary.pending ? 'amber' : 'green'}>{percent(summary.coverage)} couvert</Badge>}>
        <p className="panel-description">Verdicts humains enregistrés (MS05).</p>
        <Status loading={quality && rollup.loading} error={rollup.error} empty={!quality ? 'Accès qualité requis.' : !rollup.loading && !summary ? 'Aucune inspection à réviser sur cette période.' : undefined} />
        {summary && <ReviewProgress reviewed={summary.reviewed} defects={summary.defects} unresolved={summary.unresolved} pending={summary.pending} total={summary.inspections} />}
      </Panel>
      <Panel title="Alertes qualité" aside={quality && !alerts.error && <Badge tone={openAlerts.length ? 'amber' : 'green'}>{openAlerts.length} ouvertes</Badge>}>
        <Status loading={quality && alerts.loading} error={alerts.error} empty={!quality ? 'Accès qualité requis.' : !alerts.loading && !alerts.error && openAlerts.length === 0 ? 'Aucune alerte ouverte pour cette source et ce produit.' : undefined} />
        <div className="alert-list">{openAlerts.slice(0, 4).map((item) => {
          const cause = alertCause(item) ?? item.note;
          return <article key={item.id} className="alert-card">
            <span className={`alert-icon ${item.severity}`}><Bell size={17} /></span>
            <div><strong>{alertTitle(item)}</strong>
              <div className="alert-tags"><Badge tone={severityTone(item.severity)}>{severityLabel(item.severity)}</Badge><Badge>{item.product.replaceAll('_', ' ')}</Badge></div>
              {cause && <p>{cause}</p>}
              <small>Ouverte depuis {ageLabel(item.first_seen, now)} · vue il y a {ageLabel(item.last_seen, now)} · {count(item.occurrences)} occurrences</small></div>
          </article>;
        })}</div>
        {openAlerts.length > 4 && <p className="panel-description">+ {openAlerts.length - 4} autres alertes.</p>}
        {quality && <div className="panel-footer"><More onClick={() => open('quality')}>Consulter les alertes</More></div>}
      </Panel>
    </div>

    {inspectionRead && <Panel title="Inspections récentes" aside={<More onClick={() => open('history')}>Voir l’historique</More>}>
      <Status loading={inspections.loading} error={inspections.error} empty={inspections.value && !visible.length ? 'Aucune inspection dans ce périmètre.' : undefined} />
      {visible.length > 0 && <Table columns={['Produit', 'Date', 'Modèle', 'Score', 'Seuil', 'Décision du modèle', 'Révision']} rows={visible.slice(0, 8).map((row) => ({
        id: row.id, cells: [<strong>{row.product.replaceAll('_', ' ')}</strong>, dateTime(row.created_at),
          <>{row.result.model ?? '—'}{row.result.registry_version != null && <small className="cell-note"> v{row.result.registry_version}</small>}</>,
          score(row.result.raw_score), score(row.result.image_threshold),
          <Badge tone={DECISION_TONE[decisionOf(row)]}>{decisionLabel(row)}</Badge>,
          <Badge tone={row.verdict ? VERDICT_TONE[row.verdict as keyof typeof VERDICT_TONE] ?? 'neutral' : 'neutral'}>{reviewLabel(row.verdict)}</Badge>],
      }))} />}
      {visible.length > 8 && <p className="panel-description table-note">8 inspections affichées sur {count(visible.length)} dans ce périmètre.</p>}
    </Panel>}

    <Panel title="Origine et cohérence des données" aside={<Badge>{sourceLabel[source]}</Badge>}>
      <div className="origin-grid">
        <div><h3><Search size={15} />Inspections</h3>
          <p>Les inspections sont séparées par <strong>source</strong> : opérationnel et qualification ne sont jamais additionnés. Aucun marqueur de simulation n’existe sur une inspection ; la simulation n’apparaît que dans le flux vidéo.</p>
          {inspectionRead && inspections.value && <ul className="fact-list">
            <li><span>Liste MS01 chargée</span><strong>{count(origin.loaded)}</strong></li>
            {origin.reference !== null && <li><span>Total MS05 (même périmètre)</span><strong>{count(origin.reference)}</strong></li>}
            <li><span>Images distinctes (SHA-256)</span><strong>{count(origin.distinctImages)}</strong></li>
            <li><span>Analyses répétées d’une même image</span><strong>{count(origin.repeated)}</strong></li></ul>}
          {origin.repeated > 0 && <p className="panel-description">{count(origin.repeated)} inspections portent sur une image déjà analysée : ce sont des ré-analyses (campagnes de qualification et de recette enregistrées en source opérationnelle), pas des pièces distinctes. Rien n’est supprimé.</p>}
          {origin.mismatch && inspections.value && <div className="notice">{!origin.complete
            ? `La liste est tronquée à ${count(MAX_LOADED)} inspections : les graphiques d’activité sont partiels.`
            : `MS05 compte ${count(origin.reference)} inspections pour ce périmètre, la liste chargée en contient ${count(origin.loaded)}${can('inspections:review') ? '.' : ' : votre rôle ne voit que ses propres inspections.'}`}</div>}
        </div>
        <div><h3><FlaskConical size={15} />Flux vidéo par origine</h3>
          <p>Simulation et inspections physiques non vérifiées restent séparées et n’alimentent aucun KPI ci-dessus.</p>
          <Status loading={quality && video.loading} error={video.error} empty={!quality ? 'Accès qualité requis.' : undefined} />
          {video.value && <ul className="fact-list">
            <li><span>Simulation</span><strong>{count(video.value.simulation.events)} événements · {count(video.value.simulation.sessions)} sessions</strong></li>
            <li><span>Physique non vérifiée</span><strong>{count(video.value.physical_unverified.events)} événements · {count(video.value.physical_unverified.sessions)} sessions</strong></li></ul>}
        </div>
      </div>
    </Panel>
  </>;
}
