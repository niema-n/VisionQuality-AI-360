import { Boxes, ClipboardPenLine, Download, FileCheck2, RefreshCw } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent, type PointerEvent } from 'react';
import { json, message } from './api';
import { productChoices, productLabel } from './catalogue';
import { ProductOptions } from './product-options';
import { savedRegions } from './reviews';
import { decisionLabel, decisionOf, matchesStatus, reviewLabel, score, STATUSES, type StatusId } from './overview';
import { dateTime, outcome, sourceLabel, type Inspection, type Product } from './domain';
import { useResource, useWorkspace } from './state';
import { Badge, Heading, Panel, ProvenanceReserve, Status } from './ui';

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

const VERDICT_TONE: Record<string, 'green' | 'red' | 'amber' | 'neutral'> = { normal: 'green', defect: 'red', unresolved: 'amber' };
const HISTORY_STATUSES = STATUSES.filter((entry) => ['all', 'pending', 'normal', 'defect', 'unresolved', 'review_required', 'flagged'].includes(entry.id));
const percentOf = (value: number | null | undefined) => typeof value === 'number' ? `${(value * 100).toFixed(1).replace('.', ',')} %` : '—';

function ReviewCard({ review }: { review: NonNullable<Inspection['reviews']>[number] }) {
  const verdict = String(review.payload.verdict ?? '');
  const zones = savedRegions(review.payload);
  return <article className="review-card" data-testid="review-card">
    <div className="flex flex-wrap items-center gap-2"><Badge tone={VERDICT_TONE[verdict] ?? 'neutral'}>{reviewLabel(verdict)}</Badge><Badge>Révision {review.revision}</Badge>
      {typeof review.payload.defect_type === 'string' && <Badge tone="amber">{String(review.payload.defect_type).replaceAll('_', ' ')}</Badge>}</div>
    <p className="muted">{dateTime(review.created_at)} · réviseur <code title={review.reviewer}>{review.reviewer.slice(0, 8)}</code></p>
    {typeof review.payload.reason === 'string' && <p>{review.payload.reason}</p>}
    {!!zones.length && <p className="inline-note">{zones.length} zone{zones.length > 1 ? 's' : ''} annotée{zones.length > 1 ? 's' : ''} : {zones.map((zone) => zone.label).join(', ')}</p>}
  </article>;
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
  const [productFilter, setProductFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState<StatusId>('all');
  const selection = useRef('');
  const products = useResource(can('models:read') && can('inspections:review') ? 'review-products' : null,
    (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const history = useResource('inspections-history', (signal) => client.get<Inspection[]>('ms01', '/v1/inspections?limit=100', { signal }));
  const detail = useResource(id ? `inspection:${id}` : null, (signal) => client.get<Inspection>('ms01', `/v1/inspections/${encodeURIComponent(id)}`, { signal }));
  const firstBusiness = products.value ? productChoices(products.value).business[0]?.code : undefined;
  const targetProduct = learningProduct || firstBusiness || products.value?.[0]?.code || '';
  const learning = useResource(tab === 'learning' && targetProduct ? `learning:${source}:${targetProduct}` : null, (signal) =>
    client.get<Candidate[]>('ms01', `/v1/active-learning/candidates?${new URLSearchParams({ source, product: targetProduct, limit: '20' })}`, { signal }));
  const inSource = history.value?.filter((entry) => entry.source === source) ?? [];
  const rows = inSource.filter((entry) => (productFilter === 'all' || entry.product === productFilter) && matchesStatus(entry, statusFilter));
  const historyProducts = [...new Set(inSource.map((entry) => entry.product))].sort();
  const record = detail.value?.id === id ? detail.value : undefined;
  const reviewing = !!record && can('inspections:review') && record.owner !== profile.account.id;
  selection.current = id;

  // CORR.5: the selection belongs to the list it was picked from. Changing the tab, the product of the candidate list or the source empties it, so the
  // detail panel can never keep showing an inspection (and its image) that the list on the left no longer contains.
  useEffect(() => { select(''); setAsset('image'); setRegions([]); setError(''); setNotice(''); setVerdict('normal'); }, [tab, targetProduct, source]);
  function open(next: string) { select(next); setAsset('image'); setRegions([]); setError(''); setNotice(''); setVerdict('normal'); }
  async function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!record) return;
    const target = record.id;
    const values = new FormData(event.currentTarget);
    setSaving(true); setError(''); setNotice('');
    try {
      await client.get('ms01', `/v1/inspections/${encodeURIComponent(target)}/reviews`, json({
        expected_revision: record.revision, verdict, reason: values.get('reason'),
        regions: verdict === 'defect' ? regions : [], defect_type: verdict === 'defect' ? values.get('defect_type') || null : null,
      }));
      history.reload();
      if (selection.current === target) { setNotice('Révision humaine enregistrée par MS01.'); setRegions([]); detail.reload(); } // an answer for another inspection is never shown here
    } catch (failure) { if (selection.current === target) setError(message(failure)); }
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
  const candidateProduct = (entry: Candidate) => ({ code: entry.product ?? '', name: entry.product ?? entry.inspection_id.slice(0, 8) });
  return <>
    <Heading title="Historique & révisions" subtitle="Inspections persistées, décision humaine et annotations traçables." actions={<>
      <button className="button secondary" onClick={() => { history.reload(); detail.reload(); learning.reload(); }}><RefreshCw size={16} />Actualiser</button>
      {can('inspections:export') && <button className="button secondary" onClick={() => void download()}><Download size={16} />Exporter les annotations</button>}
    </>} />
    <ProvenanceReserve />
    <div className="segmented standalone"><button className={tab === 'history' ? 'selected' : ''} onClick={() => setTab('history')}><ClipboardPenLine size={15} />Historique</button>
      {can('inspections:review') && <button className={tab === 'learning' ? 'selected' : ''} onClick={() => setTab('learning')}><Boxes size={15} />Active Learning · apprentissage actif</button>}</div>
    <div className="detail-grid"><Panel title={tab === 'history' ? 'Inspections visibles' : 'Cas à examiner'} aside={tab === 'history' && history.value && <Badge>{rows.length} sur {inSource.length}</Badge>}>
      {tab === 'learning' && <>
        <label className="inline-label">Produit{products.value ? <select value={targetProduct} onChange={(event) => setLearningProduct(event.target.value)}>
          <ProductOptions products={products.value} />
        </select> : <input placeholder="Code produit" value={learningProduct} onChange={(event) => setLearningProduct(event.target.value)} />}</label>
        <details className="explain" data-testid="learning-explain"><summary>Comment lire la marge et la nouveauté ?</summary>
          <p><strong>Marge</strong> : écart relatif entre le score de l’image et le seuil du modèle, en pourcentage du seuil. Plus elle est faible, plus l’image est proche de la frontière de décision : le modèle « hésite », et la revue humaine apporte le plus d’information.</p>
          <p><strong>Nouveauté</strong> : différence moyenne (0 à 1) entre cette image et l’image déjà révisée ou déjà retenue la plus proche. Plus elle est élevée, plus l’image est inhabituelle ; les quasi-doublons (moins de 0,025) sont écartés.</p>
          <p>L’ordre combine les deux : 65 % de proximité au seuil, 35 % de nouveauté. Ce classement propose des images à réviser ; il ne dit rien de leur conformité.</p></details></>}
      {tab === 'history' && <div className="filter-bar compact" data-testid="history-filters-bar">
        <label>Produit<select value={productFilter} onChange={(event) => setProductFilter(event.target.value)}><option value="all">Tous les produits</option>
          {historyProducts.map((code) => <option key={code} value={code}>{productLabel({ code, name: code })}</option>)}</select></label>
        <label>Statut<select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as StatusId)}>{HISTORY_STATUSES.map((entry) => <option key={entry.id} value={entry.id}>{entry.label}</option>)}</select></label></div>}
      <Status loading={tab === 'history' ? history.loading : learning.loading} error={tab === 'history' ? history.error : learning.error} />
      <div className="entity-list">{tab === 'history' ? rows.map((entry) => <button className={`inspection-card ${entry.id === id ? 'selected' : ''}`} key={entry.id} onClick={() => open(entry.id)} data-testid="inspection-card">
        <span className="card-top"><strong>{productLabel({ code: entry.product, name: entry.product })}</strong><Badge tone={decisionOf(entry) === 'review_required' ? 'amber' : decisionOf(entry) === 'flagged' ? 'red' : 'neutral'}>{decisionLabel(entry)}</Badge></span>
        <small>{dateTime(entry.created_at)} · score {score(entry.result.raw_score)} / seuil {score(entry.result.image_threshold)}</small>
        <span className="card-badges"><Badge tone={VERDICT_TONE[entry.verdict ?? ''] ?? 'neutral'}>{reviewLabel(entry.verdict)}</Badge>{entry.revision > 0 && <small>révision {entry.revision}</small>}</span></button>) :
        learning.value?.map((entry) => <button className={`inspection-card ${entry.inspection_id === id ? 'selected' : ''}`} key={entry.inspection_id} onClick={() => open(entry.inspection_id)} data-testid="candidate-card">
          <span className="card-top"><strong>{productLabel(candidateProduct(entry))}</strong></span>
          <small>Marge {percentOf(entry.margin)} du seuil · Nouveauté {entry.novelty?.toFixed(3).replace('.', ',')}</small></button>)}</div>
      {tab === 'history' && history.value && !inSource.length && <Status empty={`Aucune inspection visible pour la source « ${sourceLabel[source]} ». Changez de source (en haut à droite) pour consulter l’autre périmètre.`} />}
      {tab === 'history' && !!inSource.length && !rows.length && <Status empty="Aucune inspection ne correspond à ces filtres." />}
      {tab === 'learning' && learning.value?.length === 0 && <Status empty="Aucun candidat dans ce périmètre." />}
    </Panel><div className="stack"><Panel title="Détail de l’inspection" aside={record && <Badge>Révision {record.revision}</Badge>}>
      <Status loading={detail.loading} error={detail.error || error} empty={!id ? 'Sélectionnez une inspection à consulter.' : undefined} />
      {record && <>
        <div className="toolbar inline-note"><strong>{productLabel({ code: record.product, name: record.product })}</strong><Badge tone={record.product === 'screw' ? 'amber' : 'neutral'}>{outcome(record.result)}</Badge></div>
        <div className="segmented standalone"><button className={asset === 'image' ? 'selected' : ''} onClick={() => setAsset('image')}>Image</button>
          <button className={asset === 'heatmap' ? 'selected' : ''} onClick={() => setAsset('heatmap')}>Heatmap</button></div>
        <InspectionImage id={record.id} asset={asset} regions={asset === 'image' ? [...savedRegions(record.reviews?.[record.reviews.length - 1]?.payload).map((zone) => ({ ...zone, label: `${zone.label} (révision enregistrée)` })), ...regions] : undefined}
          draw={asset === 'image' && reviewing && verdict === 'defect' ? (box) => setRegions((list) => [...list, { box, label }].slice(0, 50)) : undefined} />
        <p className="break-anywhere muted">Modèle · {record.result.model_version}</p>
        {!reviewing && can('inspections:review') && <p className="inline-note" data-testid="self-review-note">Vous avez créé cette inspection : la révision est réservée à un autre compte (séparation des rôles).</p>}
        {reviewing && <form className="form-grid" onSubmit={review}>
          <label>Verdict<select value={verdict} onChange={(event) => setVerdict(event.target.value)}><option value="normal">Normal</option><option value="defect">Défaut</option><option value="unresolved">Indécidable</option></select></label>
          {verdict === 'defect' && <><label>Type de défaut<input name="defect_type" maxLength={64} pattern="[a-z][a-z0-9_\-]{0,63}" /></label>
            <label>Étiquette de zone<input value={label} onChange={(event) => setLabel(event.target.value)} maxLength={64} pattern="[a-z][a-z0-9_\-]{0,63}" /></label>
            <div className="inline-note">Tracez un rectangle sur l’image. {regions.length} zone(s).
              <button type="button" className="text-button" onClick={() => setRegions([])}>Effacer les zones</button></div>
            {!!regions.length && <ul className="region-list" data-testid="region-list">{regions.map((zone, index) => <li key={index}><span>{zone.label} · x {Math.round(zone.box[0] * 100)}–{Math.round(zone.box[2] * 100)} % · y {Math.round(zone.box[1] * 100)}–{Math.round(zone.box[3] * 100)} %</span>
              <button type="button" className="text-button" onClick={() => setRegions((list) => list.filter((_, position) => position !== index))}>Retirer</button></li>)}</ul>}</>}
          <label>Motif<textarea name="reason" required minLength={3} maxLength={500} /></label>
          <button className="button primary" disabled={saving}><FileCheck2 size={16} />{saving ? 'Transmission…' : 'Enregistrer la révision'}</button>
        </form>}
        {notice && <p className="notice" role="status">{notice}</p>}
      </>}
    </Panel>{!!record?.reviews?.length && <Panel title="Révisions humaines" aside={<Badge>{record.reviews.length}</Badge>}>
      <p className="inline-note">Historique horodaté et immuable : chaque révision garde son réviseur, son motif et ses zones, et la précédente n’est jamais écrasée.</p>
      {record.reviews.map((entry) => <ReviewCard key={entry.revision} review={entry} />)}</Panel>}</div></div>
  </>;
}
