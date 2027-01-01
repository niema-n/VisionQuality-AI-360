import { Boxes, ClipboardPenLine, Download, FileCheck2, RefreshCw } from 'lucide-react';
import { useEffect, useState, type FormEvent, type PointerEvent } from 'react';
import { json, message } from './api';
import { cleanName, dateTime, outcome, percent, sourceLabel, type Alert, type Forecast, type Inspection, type Product } from './domain';
import { useResource, useWorkspace } from './state';
import { Badge, DataTree, Heading, Panel, Status, Table } from './ui';

type Candidate = { inspection_id: string; product: string; margin: number; novelty: number; score: number };
type Region = { label: string; box: [number, number, number, number] };

function InspectionImage({ id, asset, regions, draw }: { id: string; asset: 'image' | 'heatmap'; regions?: Region[];
  draw?: (coordinates: Region['box']) => void }) {
  const { client } = useWorkspace();
  const [assetData, setAssetData] = useState<{ id: string; url?: string; error?: string }>();
  const [start, setStart] = useState<[number, number]>();
  useEffect(() => {
    const controller = new AbortController();
    let url: string | undefined;
    client.response('ms01', `/v1/inspections/${encodeURIComponent(id)}/${asset}`, { signal: controller.signal })
      .then((response) => response.blob()).then((blob) => {
        if (!controller.signal.aborted) { url = URL.createObjectURL(blob); setAssetData({ id: `${id}:${asset}`, url }); }
      }).catch((error: unknown) => { if (!controller.signal.aborted) setAssetData({ id: `${id}:${asset}`, error: message(error) }); });
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url); };
  }, [asset, client, id]);
  function point(event: PointerEvent<HTMLDivElement>): [number, number] {
    const bounds = event.currentTarget.getBoundingClientRect();
    return [Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)),
      Math.max(0, Math.min(1, (event.clientY - bounds.top) / bounds.height))];
  }
  if (assetData?.id !== `${id}:${asset}`) return <Status loading />;
  if (!assetData.url) return <Status error={assetData.error} />;
  return <div className={`annotation-image ${draw ? 'drawable' : ''}`} onPointerDown={draw ? (event) => {
    event.currentTarget.setPointerCapture(event.pointerId); setStart(point(event));
  } : undefined} onPointerUp={draw ? (event) => {
    if (!start) return;
    const end = point(event); setStart(undefined);
    if (Math.abs(start[0] - end[0]) < .004 || Math.abs(start[1] - end[1]) < .004) return;
    draw([Math.min(start[0], end[0]), Math.min(start[1], end[1]), Math.max(start[0], end[0]), Math.max(start[1], end[1])]);
  } : undefined}>
    <img src={assetData.url} alt={asset === 'image' ? 'Image archivée MS01' : 'Heatmap archivée MS01'} draggable={false} />
    {regions?.map(({ box, label }, index) => <span className="annotation-box" key={index} style={{ left: `${box[0] * 100}%`, top: `${box[1] * 100}%`,
      width: `${(box[2] - box[0]) * 100}%`, height: `${(box[3] - box[1]) * 100}%` }} title={label} />)}
  </div>;
}

export function History() {
  const { client, profile, can, source } = useWorkspace();
  const [id, select] = useState('');
  const [asset, setAsset] = useState<'image' | 'heatmap'>('image');
  const [tab, setTab] = useState<'history' | 'learning'>('history');
  const [label, setLabel] = useState('defaut');
  const [regions, setRegions] = useState<Region[]>([]);
  const [verdict, setVerdict] = useState('normal');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [saving, setSaving] = useState(false);
  const [learningProduct, setLearningProduct] = useState('');
  const products = useResource(can('models:read') && can('inspections:review') ? 'review-products' : null,
    (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const history = useResource('inspections-history', (signal) => client.get<Inspection[]>('ms01', '/v1/inspections?limit=100', { signal }));
  const detail = useResource(id ? `inspection:${id}` : null, (signal) => client.get<Inspection>('ms01', `/v1/inspections/${encodeURIComponent(id)}`, { signal }));
  const targetProduct = learningProduct || products.value?.[0]?.code || '';
  const learning = useResource(tab === 'learning' && targetProduct ? `learning:${source}:${targetProduct}` : null, (signal) =>
    client.get<Candidate[]>('ms01', `/v1/active-learning/candidates?${new URLSearchParams({ source, product: targetProduct, limit: '20' })}`, { signal }));
  const rows = history.value?.filter((entry) => entry.source === source) ?? [];
  const record = detail.value;
  const reviewing = !!record && can('inspections:review') && record.owner !== profile.account.id;

  function open(id: string) { select(id); setAsset('image'); setRegions([]); setError(''); setNotice(''); setVerdict('normal'); }
  async function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!record) return;
    const values = new FormData(event.currentTarget);
    setSaving(true); setError(''); setNotice('');
    try {
      await client.get('ms01', `/v1/inspections/${encodeURIComponent(record.id)}/reviews`, json({
        expected_revision: record.revision, verdict, reason: values.get('reason'),
        regions: verdict === 'defect' ? regions : [], defect_type: verdict === 'defect' ? values.get('defect_type') || null : null,
      }));
      setNotice('Révision humaine enregistrée par MS01.'); setRegions([]); detail.reload(); history.reload();
    } catch (failure) { setError(message(failure)); }
    finally { setSaving(false); }
  }
  async function download() {
    setError('');
    try {
      const product = record?.product || targetProduct;
      if (!product) throw new Error('Sélectionnez une inspection ou un produit pour l’export.');
      const payload = await client.get('ms01', `/v1/annotation-exports?${new URLSearchParams({ source, product })}`);
      const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }));
      const anchor = document.createElement('a'); anchor.href = url; anchor.download = 'annotations-vq360.json';
      anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (failure) { setError(message(failure)); }
  }
  return <>
    <Heading title="Historique & révisions" subtitle="Inspections persistées, décision humaine et annotations traçables." actions={<>
      <button className="button secondary" onClick={() => { history.reload(); detail.reload(); learning.reload(); }}><RefreshCw size={16} />Actualiser</button>
      {can('inspections:export') && <button className="button secondary" onClick={() => void download()}><Download size={16} />Exporter les annotations</button>}
    </>} />
    <div className="segmented standalone"><button className={tab === 'history' ? 'selected' : ''} onClick={() => setTab('history')}><ClipboardPenLine size={15} />Historique</button>
      {can('inspections:review') && <button className={tab === 'learning' ? 'selected' : ''} onClick={() => setTab('learning')}><Boxes size={15} />Active Learning · apprentissage actif</button>}</div>
    <div className="detail-grid"><Panel title={tab === 'history' ? 'Inspections visibles' : 'Cas à examiner'}>
      {tab === 'learning' && <label className="inline-label">Produit{products.value ? <select value={targetProduct} onChange={(event) => setLearningProduct(event.target.value)}>
        {products.value.map((entry) => <option value={entry.code} key={entry.code}>{entry.name}</option>)}
      </select> : <input placeholder="Code produit" value={learningProduct} onChange={(event) => setLearningProduct(event.target.value)} />}</label>}
      <Status loading={tab === 'history' ? history.loading : learning.loading} error={tab === 'history' ? history.error : learning.error} />
      <div className="entity-list">{tab === 'history' ? rows.map((entry) => <button className={entry.id === id ? 'selected' : ''} key={entry.id} onClick={() => open(entry.id)}>
        <span>{entry.product}<small>{dateTime(entry.created_at)} · {entry.verdict ?? 'à réviser'}</small></span></button>) :
        learning.value?.map((entry) => <button className={entry.inspection_id === id ? 'selected' : ''} key={entry.inspection_id} onClick={() => open(entry.inspection_id)}>
          <span>{entry.product ?? entry.inspection_id.slice(0, 8)}<small>Marge {entry.margin?.toFixed(3)} · Nouveauté {entry.novelty?.toFixed(3)}</small></span></button>)}</div>
      {tab === 'history' && history.value && !rows.length && <Status empty={`Aucune inspection visible pour la source « ${sourceLabel[source]} ». Changez de source (en haut à droite) pour consulter l’autre périmètre.`} />}
      {tab === 'learning' && learning.value?.length === 0 && <Status empty="Aucun candidat dans ce périmètre." />}
    </Panel><div className="stack"><Panel title="Détail de l’inspection" aside={record && <Badge>Révision {record.revision}</Badge>}>
      <Status loading={detail.loading} error={detail.error || error} empty={!id ? 'Sélectionnez une inspection à consulter.' : undefined} />
      {record && <>
        <div className="toolbar inline-note"><strong>{record.product}</strong><Badge tone={record.product === 'screw' ? 'amber' : 'neutral'}>{outcome(record.result)}</Badge></div>
        <div className="segmented standalone"><button className={asset === 'image' ? 'selected' : ''} onClick={() => setAsset('image')}>Image</button>
          <button className={asset === 'heatmap' ? 'selected' : ''} onClick={() => setAsset('heatmap')}>Heatmap</button></div>
        <InspectionImage id={record.id} asset={asset} regions={asset === 'image' ? regions : undefined}
          draw={asset === 'image' && reviewing && verdict === 'defect' ? (box) => setRegions((list) => [...list, { box, label }].slice(0, 50)) : undefined} />
        <p className="break-anywhere muted">Modèle · {record.result.model_version}</p>
        {reviewing && <form className="form-grid" onSubmit={review}>
          <label>Verdict<select value={verdict} onChange={(event) => setVerdict(event.target.value)}><option value="normal">Normal</option><option value="defect">Défaut</option><option value="unresolved">Non résolu</option></select></label>
          {verdict === 'defect' && <><label>Type de défaut<input name="defect_type" maxLength={64} pattern="[a-z][a-z0-9_\-]{0,63}" /></label>
            <label>Étiquette de zone<input value={label} onChange={(event) => setLabel(event.target.value)} maxLength={64} pattern="[a-z][a-z0-9_\-]{0,63}" /></label>
            <div className="inline-note">Tracez un rectangle sur l’image. {regions.length} zone(s).
              <button type="button" className="text-button" onClick={() => setRegions([])}>Effacer les zones</button></div></>}
          <label>Motif<textarea name="reason" required minLength={3} maxLength={500} /></label>
          <button className="button primary" disabled={saving}><FileCheck2 size={16} />{saving ? 'Transmission…' : 'Enregistrer la révision'}</button>
        </form>}
        {notice && <p className="notice" role="status">{notice}</p>}
      </>}
    </Panel>{!!record?.reviews?.length && <Panel title="Révisions humaines"><DataTree data={record.reviews} /></Panel>}</div></div>
  </>;
}

export function Quality() {
  const { client, source, can } = useWorkspace();
  const [product, select] = useState('');
  const [simulation, setSimulation] = useState(false);
  const [alert, setAlert] = useState<Alert>();
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const products = useResource(can('models:read') ? 'quality-products' : null, (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const key = product || products.value?.[0]?.code || '';
  const alerts = useResource('quality-alerts', (signal) => client.get<Alert[]>('ms05', '/v1/alerts?limit=100', { signal }));
  const drift = useResource(`drift:${source}:${key}`, (signal) => client.get<Record<string, unknown>[]>('ms05', `/v1/drift-reports?${new URLSearchParams({ source, ...(key ? { product: key } : {}) })}`, { signal }));
  const forecast = useResource(key ? `forecast:${source}:${key}:${simulation}` : null, (signal) => client.get<Forecast>('ms05', `/v1/forecasts?${new URLSearchParams({ source, product: key, simulate: String(simulation) })}`, { signal }));
  const visible = alerts.value?.filter((item) => item.source === source && (!key || item.product === key)) ?? [];
  async function acknowledge(event: FormEvent) {
    event.preventDefault(); if (!alert) return;
    setSaving(true); setError('');
    try {
      await client.get('ms05', `/v1/alerts/${encodeURIComponent(alert.id)}/acknowledgements`, json({ note }));
      alerts.reload(); setAlert(undefined); setNote('');
    } catch (failure) { setError(message(failure)); }
    finally { setSaving(false); }
  }
  return <>
    <Heading title="Quality Intelligence" subtitle="Dérive, alertes et prévisions produites par MS05." actions={<label className="inline-label">Produit
      {products.value ? <select value={key} onChange={(event) => select(event.target.value)}>{products.value.map((item) => <option value={item.code} key={item.code}>{item.name}</option>)}</select> :
        <input value={product} onChange={(event) => select(event.target.value)} placeholder="Code produit" />}</label>} />
    <div className="dashboard-grid"><Panel title="Prévisions" aside={<Badge tone={simulation ? 'amber' : 'neutral'}>{simulation ? 'Simulation explicite' : forecast.value?.experimental ? 'Expérimental' : 'Série observée'}</Badge>}>
      <label className="check-label"><input type="checkbox" checked={simulation} onChange={(event) => setSimulation(event.target.checked)} />Utiliser la série simulée MS05</label>
      <Status loading={forecast.loading} error={forecast.error} empty={!key ? 'Sélectionnez un produit.' : forecast.value?.status === 'insufficient_data' ? 'Historique insuffisant pour calculer une prévision.' : undefined} />
      {forecast.value && <><div className="mini-metrics"><div><span>Prévision</span><strong>{percent(forecast.value.prediction)}</strong></div>
        <div><span>Jours observés</span><strong>{forecast.value.observed_days}</strong></div></div><DataTree data={forecast.value} /></>}
    </Panel><Panel title="Dérive" aside={<Badge>MS05</Badge>}><Status loading={drift.loading} error={drift.error}
      empty={drift.value?.length === 0 ? 'Aucun rapport dans ce périmètre.' : undefined} />
      {drift.value?.slice(0, 4).map((report, index) => <details key={String(report.id ?? index)}><summary>{String(report.product)} · {String(report.status)}</summary><DataTree data={report.payload} /></details>)}
    </Panel></div>
    <Panel title="Alertes"><Status loading={alerts.loading} error={alerts.error || error} empty={alerts.value && !visible.length ? 'Aucune alerte dans ce périmètre.' : undefined} />
      {visible.length > 0 && <Table columns={['Signal', 'Sévérité', 'État', 'Dernière occurrence', 'Action']} rows={visible.map((item) => ({
        id: item.id, cells: [item.title, <Badge tone={item.severity === 'critical' ? 'red' : 'amber'}>{cleanName(item.severity)}</Badge>, item.status,
          dateTime(item.last_seen), item.status === 'open' && can('quality:manage') ? <button className="text-button" onClick={() => setAlert(item)}>Acquitter</button> : item.note ?? '—'],
      }))} />}
      {alert && <form className="inline-form" onSubmit={acknowledge}><label>Note d’acquittement<input value={note} onChange={(event) => setNote(event.target.value)} required minLength={3} maxLength={300} /></label>
        <button className="button primary" disabled={saving}>Enregistrer</button><button className="button secondary" type="button" onClick={() => setAlert(undefined)}>Fermer</button></form>}
    </Panel>
  </>;
}
