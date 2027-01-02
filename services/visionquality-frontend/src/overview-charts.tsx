// CORR.1: interactive charts of the overview page, drawn with plain elements (no chart library). Every bar comes from a real count.
import { useState } from 'react';
import { count, percent } from './domain';
import type { Bucket, DecisionId } from './overview';

// Four equal scale steps, so every tick is a whole number.
export const niceCeiling = (value: number) => Math.max(4, Math.ceil(value / 4) * 4);

export function TimeChart({ buckets, unit }: { buckets: Bucket[]; unit: 'heure' | 'jour' | 'semaine' }) {
  const [active, setActive] = useState<string>();
  const ceiling = niceCeiling(Math.max(0, ...buckets.map((bucket) => bucket.total)));
  const chosen = buckets.find((bucket) => bucket.id === active) ?? [...buckets].reverse().find((bucket) => bucket.total > 0);
  const step = Math.max(1, Math.ceil(buckets.length / 8));
  const total = buckets.reduce((n, bucket) => n + bucket.total, 0);
  return <div className="viz">
    <div className="chart" role="group" aria-label={`Inspections par ${unit}`}>
      <div className="chart-scale">{[4, 3, 2, 1, 0].map((tick) => <span key={tick}>{count(Math.round(ceiling * tick / 4))}</span>)}</div>
      <div className="chart-body"><div className="chart-grid" />{buckets.map((bucket, index) => <button type="button" key={bucket.id}
        className={`chart-slot${chosen?.id === bucket.id ? ' selected' : ''}`} onMouseEnter={() => setActive(bucket.id)} onFocus={() => setActive(bucket.id)}
        onClick={() => setActive(bucket.id)} aria-label={`${bucket.label} : ${bucket.total} inspections, ${bucket.flagged} au-dessus du seuil`}>
        <span className="chart-column" style={{ height: `${bucket.total / ceiling * 100}%` }}>
          <span className="chart-flagged" style={{ height: `${bucket.total ? bucket.flagged / bucket.total * 100 : 0}%` }} />
        </span>
        <span className="chart-label">{index % step === 0 || index === buckets.length - 1 ? bucket.label : ''}</span></button>)}</div>
    </div>
    <div className="chart-legend"><span><i />Inspections</span><span><i />Au-dessus du seuil</span></div>
    <p className="chart-detail" aria-live="polite">{total === 0 ? 'Aucune inspection sur la période.' : chosen
      ? <><strong>{chosen.label}</strong> : {count(chosen.total)} inspections, {count(chosen.flagged)} au-dessus du seuil, {count(chosen.reviewed)} révisées, {count(chosen.pending)} en attente.</>
      : 'Survolez une barre pour lire son détail.'}</p>
  </div>;
}

export function ProductBars({ rows, selected, onSelect }: {
  rows: { product: string; inspections: number; flagged: number; reviewed: number }[]; selected: string; onSelect: (product: string) => void;
}) {
  const max = Math.max(1, ...rows.map((row) => row.inspections));
  return <ul className="hbars" aria-label="Inspections par produit">{rows.map((row) => <li key={row.product}>
    <button type="button" className={selected === row.product ? 'selected' : ''} aria-pressed={selected === row.product}
      onClick={() => onSelect(selected === row.product ? 'all' : row.product)}>
      <span className="hbar-name">{row.product.replaceAll('_', ' ')}</span>
      <span className="hbar-track"><span className="hbar-fill" style={{ width: `${row.inspections / max * 100}%` }}>
        <span className="hbar-flag" style={{ width: `${row.inspections ? row.flagged / row.inspections * 100 : 0}%` }} /></span></span>
      <span className="hbar-value">{count(row.inspections)}</span>
      <small>{count(row.flagged)} au-dessus du seuil · {count(row.reviewed)} révisées</small></button></li>)}</ul>;
}

const TONES: Record<string, string> = { amber: 'seg-amber', rose: 'seg-rose', mint: 'seg-mint', grey: 'seg-grey' };
export function DecisionBar({ items, selected, onPick }: {
  items: { id: DecisionId; label: string; note: string; tone: string; count: number }[]; selected: string; onPick: (id: DecisionId) => void;
}) {
  const total = items.reduce((n, item) => n + item.count, 0);
  const pickable = (id: DecisionId) => id === 'review_required' || id === 'flagged';
  return <div className="viz">
    <div className="stackbar" role="img" aria-label="Répartition des décisions du modèle">{items.map((item) => <span key={item.id}
      className={TONES[item.tone]} style={{ width: `${item.count / total * 100}%` }} title={`${item.label} : ${item.count}`} />)}</div>
    <ul className="legend-list">{items.map((item) => <li key={item.id}>
      <button type="button" disabled={!pickable(item.id)} className={selected === item.id ? 'selected' : ''} aria-pressed={selected === item.id}
        onClick={() => onPick(item.id)}><i className={TONES[item.tone]} /><span><strong>{item.label}</strong><small>{item.note}</small></span>
        <em>{count(item.count)} <small>{percent(item.count / total)}</small></em></button></li>)}</ul>
  </div>;
}

export function ReviewProgress({ reviewed, defects, unresolved, pending, total }: {
  reviewed: number; defects: number; unresolved: number; pending: number; total: number;
}) {
  const normal = Math.max(0, reviewed - defects);
  const segments = [
    { label: 'Normal', value: normal, tone: 'seg-mint' }, { label: 'Défaut confirmé', value: defects, tone: 'seg-rose' },
    { label: 'Indécidable', value: unresolved, tone: 'seg-grey' }, { label: 'En attente', value: pending, tone: 'seg-amber' },
  ];
  return <div className="viz">
    <div className="stackbar" role="img" aria-label={`Progression des révisions : ${reviewed} révisées sur ${total}`}>{segments.map((segment) =>
      <span key={segment.label} className={segment.tone} style={{ width: `${total ? segment.value / total * 100 : 0}%` }} title={`${segment.label} : ${segment.value}`} />)}</div>
    <ul className="legend-list">{segments.map((segment) => <li key={segment.label}><div className="static-row"><i className={segment.tone} />
      <span><strong>{segment.label}</strong></span><em>{count(segment.value)} <small>{total ? percent(segment.value / total) : '—'}</small></em></div></li>)}</ul>
  </div>;
}
