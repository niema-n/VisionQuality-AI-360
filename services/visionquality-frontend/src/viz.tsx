// LOT B: small charts drawn with plain elements and SVG (no chart library). Every mark is a real value passed by the caller.
import { Check, CircleDashed, X } from 'lucide-react';
import type { CSSProperties, ReactNode } from 'react';
import type { BarRow, Ci, Condition, DeltaRow } from './lot-b';

const fr = (value: number, digits = 3) => value.toFixed(digits).replace('.', ',');

/** Horizontal bars on a 0..max axis with an optional IC95 whisker and a dashed reference line (for example the prevalence). */
export function MetricBars({ rows, max = 1, reference, referenceLabel, digits = 3, label }: {
  rows: BarRow[]; max?: number; reference?: number; referenceLabel?: string; digits?: number; label: string;
}) {
  const at = (value: number) => `${Math.min(100, Math.max(0, value / max * 100))}%`;
  return <div className="mbars" role="group" aria-label={label}>
    {rows.map((row) => <div key={row.id} className={`mbar-row${row.best ? ' best' : ''}`}>
      <span className="mbar-name">{row.label}{row.star && <em title="Candidat du protocole"> ★</em>}</span>
      <span className="mbar-track">
        {row.value !== null && <span className="mbar-fill" style={{ width: at(row.value) }} />}
        {row.ci && <span className="mbar-ci" title={`IC95 ${fr(row.ci[0], digits)} à ${fr(row.ci[1], digits)}`} style={{ left: at(row.ci[0]), width: `calc(${at(row.ci[1])} - ${at(row.ci[0])})` }} />}
        {reference !== undefined && <span className="mbar-ref" style={{ left: at(reference) }} title={referenceLabel} />}
      </span>
      <strong className="mbar-value">{row.value === null ? '—' : fr(row.value, digits)}</strong>
      {row.note && <small className="mbar-note">{row.note}</small>}
    </div>)}
    {reference !== undefined && referenceLabel && <p className="mbar-legend"><i className="ref" />{referenceLabel} : {fr(reference, digits)}</p>}
  </div>;
}

/** Zero-centred difference bars with their IC95 (candidate minus best baseline). */
export function DeltaBars({ rows }: { rows: DeltaRow[] }) {
  const extent = Math.max(0.05, ...rows.flatMap((row) => [Math.abs(row.ci[0]), Math.abs(row.ci[1]), Math.abs(row.delta)]));
  const x = (value: number) => `${50 + value / extent * 50}%`;
  return <div className="dbars" role="group" aria-label="Écart de PR-AUC entre le candidat et la meilleure baseline">
    {rows.map((row) => <div key={row.id} className="dbar-row">
      <span className="mbar-name">{row.label}<small>{row.rows} lignes · {row.positives} positifs</small></span>
      <span className="dbar-track"><span className="dbar-zero" />
        <span className={`dbar-fill ${row.delta >= 0 ? 'pos' : 'neg'}`} style={{ left: row.delta >= 0 ? '50%' : x(row.delta), width: `${Math.abs(row.delta) / extent * 50}%` }} />
        <span className="mbar-ci" style={{ left: x(row.ci[0]), width: `calc(${x(row.ci[1])} - ${x(row.ci[0])})` }} title={`IC95 ${fr(row.ci[0])} à ${fr(row.ci[1])}`} /></span>
      <strong className="mbar-value">{row.delta >= 0 ? '+' : '−'}{fr(Math.abs(row.delta))}</strong>
      <small className="mbar-note">{row.significant ? 'IC95 d’un seul côté de zéro' : 'IC95 contient zéro : écart non établi'}</small>
    </div>)}
    <p className="mbar-legend">Échelle symétrique de −{fr(extent, 2)} à +{fr(extent, 2)}. À droite : le candidat fait mieux que la meilleure baseline.</p>
  </div>;
}

/** Predicted probability against observed frequency per bin; the diagonal is perfect calibration. */
export function CalibrationChart({ bins }: { bins: { bin: number; n: number; mean_predicted: number; observed: number }[] }) {
  const size = 200; const pad = 26;
  const px = (value: number) => pad + value * (size - pad - 6); const py = (value: number) => size - pad - value * (size - pad - 6);
  return <figure className="chart-fig"><svg viewBox={`0 0 ${size} ${size}`} role="img" aria-label="Calibration : probabilité prédite et fréquence observée par tranche" className="cal-chart">
    <rect x={pad} y={6} width={size - pad - 6} height={size - pad - 6} fill="none" stroke="currentColor" opacity=".25" />
    <line x1={px(0)} y1={py(0)} x2={px(1)} y2={py(1)} stroke="currentColor" strokeDasharray="4 3" opacity=".5" />
    <polyline fill="none" stroke="var(--teal)" strokeWidth="1.5" points={bins.map((item) => `${px(item.mean_predicted)},${py(item.observed)}`).join(' ')} />
    {bins.map((item) => <circle key={item.bin} cx={px(item.mean_predicted)} cy={py(item.observed)} r={2.4 + Math.min(4, item.n / 40)} fill="var(--teal)">
      <title>{`Tranche ${item.bin} : ${item.n} lignes, prédit ${fr(item.mean_predicted, 2)}, observé ${fr(item.observed, 2)}`}</title></circle>)}
    {[0, 0.5, 1].map((tick) => <g key={tick} fontSize="8" fill="currentColor" opacity=".7"><text x={px(tick)} y={size - 12} textAnchor="middle">{fr(tick, 1)}</text>
      <text x={pad - 4} y={py(tick) + 3} textAnchor="end">{fr(tick, 1)}</text></g>)}
    <text x={(size + pad) / 2} y={size - 2} textAnchor="middle" fontSize="8" fill="currentColor">Probabilité prédite</text>
    <text x={8} y={size / 2} fontSize="8" fill="currentColor" transform={`rotate(-90 8 ${size / 2})`} textAnchor="middle">Fréquence observée</text>
  </svg><figcaption>La diagonale pointillée est la calibration parfaite. La taille des points suit le nombre de lignes de la tranche.</figcaption></figure>;
}

/** Precision-recall curve with axes and the prevalence line (the precision of a model that flags at random). */
export function PrChart({ recall, precision, prevalence }: { recall: number[]; precision: number[]; prevalence?: number }) {
  const size = 200; const pad = 26;
  const px = (value: number) => pad + value * (size - pad - 6); const py = (value: number) => size - pad - value * (size - pad - 6);
  const points = recall.map((r, i) => [r, precision[i]] as const).filter(([r, p]) => Number.isFinite(r) && Number.isFinite(p));
  return <figure className="chart-fig"><svg viewBox={`0 0 ${size} ${size}`} role="img" aria-label="Courbe précision-rappel du candidat, données synthétiques" className="cal-chart">
    <rect x={pad} y={6} width={size - pad - 6} height={size - pad - 6} fill="none" stroke="currentColor" opacity=".25" />
    {prevalence !== undefined && <line x1={px(0)} y1={py(prevalence)} x2={px(1)} y2={py(prevalence)} stroke="currentColor" strokeDasharray="4 3" opacity=".5"><title>Prévalence</title></line>}
    <polyline fill="none" stroke="var(--teal)" strokeWidth="1.6" points={points.map(([r, p]) => `${px(r)},${py(p)}`).join(' ')} />
    {[0, 0.5, 1].map((tick) => <g key={tick} fontSize="8" fill="currentColor" opacity=".7"><text x={px(tick)} y={size - 12} textAnchor="middle">{fr(tick, 1)}</text>
      <text x={pad - 4} y={py(tick) + 3} textAnchor="end">{fr(tick, 1)}</text></g>)}
    <text x={(size + pad) / 2} y={size - 2} textAnchor="middle" fontSize="8" fill="currentColor">Rappel</text>
    <text x={8} y={size / 2} fontSize="8" fill="currentColor" transform={`rotate(-90 8 ${size / 2})`} textAnchor="middle">Précision</text>
  </svg><figcaption>Rappel en abscisse, précision en ordonnée.{prevalence !== undefined && ` Ligne pointillée : prévalence (${fr(prevalence, 3)}).`}</figcaption></figure>;
}

/** Counts of a binary decision against the truth. Labels say what the rows and columns are. */
export function Confusion({ tp, fp, tn, fn, positive = 'Anomalie', negative = 'Normal' }: { tp: number; fp: number; tn: number; fn: number; positive?: string; negative?: string }) {
  const max = Math.max(1, tp, fp, tn, fn);
  const cell = (value: number, good: boolean, title: string) => <td className={good ? 'ok' : 'ko'} style={{ '--level': String(0.15 + 0.6 * value / max) } as CSSProperties} title={title}>{value}</td>;
  return <table className="confusion" aria-label="Matrice de confusion"><thead><tr><th /><th scope="col">Prédit {positive.toLowerCase()}</th><th scope="col">Prédit {negative.toLowerCase()}</th></tr></thead><tbody>
    <tr><th scope="row">Réel {positive.toLowerCase()}</th>{cell(tp, true, 'Vrais positifs')}{cell(fn, false, 'Faux négatifs : anomalies manquées')}</tr>
    <tr><th scope="row">Réel {negative.toLowerCase()}</th>{cell(fp, false, 'Faux positifs : fausses alertes')}{cell(tn, true, 'Vrais négatifs')}</tr></tbody></table>;
}

/** Progress toward a required minimum (eligibility, volumes). */
export function Meter({ label, value, required, note, digits = 0 }: { label: string; value: number; required: number; note?: string; digits?: number }) {
  const done = value >= required;
  return <div className="meter"><div className="meter-head"><span>{label}</span><strong>{value.toFixed(digits).replace('.', ',')} / {required}</strong></div>
    <span className="meter-track" role="progressbar" aria-valuemin={0} aria-valuemax={required} aria-valuenow={Math.min(value, required)} aria-label={label}>
      <span className={done ? 'done' : ''} style={{ width: `${Math.min(100, value / required * 100)}%` }} /></span>{note && <small>{note}</small>}</div>;
}

export function Checklist({ items }: { items: Condition[] }) {
  return <ul className="conditions">{items.map((item, index) => <li key={index} className={item.met === true ? 'met' : item.met === false ? 'unmet' : 'unknown'}>
    <span className="cond-icon" aria-hidden>{item.met === true ? <Check size={14} /> : item.met === false ? <X size={14} /> : <CircleDashed size={14} />}</span>
    <span>{item.text}{item.detail && <small> · {item.detail}</small>}</span><em>{item.met === true ? 'Satisfait' : item.met === false ? 'Non satisfait' : 'Non mesuré'}</em></li>)}</ul>;
}

/** A labelled list of counts drawn as bars of the same scale (splits, defect categories). */
export function CountBars({ rows, label }: { rows: { id: string; label: string; count: number; tone?: string }[]; label: string }) {
  const max = Math.max(1, ...rows.map((row) => row.count));
  return <ul className="cbars" aria-label={label}>{rows.map((row) => <li key={row.id}><span className="mbar-name">{row.label}</span>
    <span className="mbar-track"><span className={`mbar-fill ${row.tone ?? ''}`} style={{ width: `${row.count / max * 100}%` }} /></span><strong className="mbar-value">{row.count}</strong></li>)}</ul>;
}

/** One stacked bar with a legend, for shares that add up (train / validation / test). */
export function Stacked({ parts, label }: { parts: { id: string; label: string; count: number; tone: string }[]; label: string }) {
  const total = parts.reduce((n, part) => n + part.count, 0);
  return <div className="viz"><div className="stackbar" role="img" aria-label={label}>{parts.map((part) => <span key={part.id} className={part.tone}
    style={{ width: `${total ? part.count / total * 100 : 0}%` }} title={`${part.label} : ${part.count}`} />)}</div>
    <ul className="legend-list">{parts.map((part) => <li key={part.id}><div className="static-row"><i className={part.tone} /><span><strong>{part.label}</strong></span>
      <em>{part.count} <small>{total ? `${Math.round(part.count / total * 100)} %` : '—'}</small></em></div></li>)}</ul></div>;
}

/** Ordered stages with the reached ones filled (model lifecycle). */
export function Stepper({ steps, current, note }: { steps: readonly { id: string; label: string }[]; current: number; note?: ReactNode }) {
  return <div><ol className="stepper" aria-label="Cycle de vie du modèle">{steps.map((step, index) => <li key={step.id} className={index < current ? 'reached' : index === current ? 'current' : ''}
    aria-current={index === current ? 'step' : undefined}><span>{index + 1}</span>{step.label}</li>)}</ol>{note && <p className="inline-note">{note}</p>}</div>;
}

export type TimelineItem = { id: string; title: ReactNode; meta: string; text?: string; tone?: 'green' | 'amber' | 'neutral' };
export function Timeline({ items }: { items: TimelineItem[] }) {
  return <ol className="timeline">{items.map((item) => <li key={item.id} className={item.tone ?? ''}><strong>{item.title}</strong><small>{item.meta}</small>{item.text && <p>{item.text}</p>}</li>)}</ol>;
}

export const fmtCi = (ci: Ci | undefined, digits = 3) => ci ? `${fr(ci[0], digits)} à ${fr(ci[1], digits)}` : '—';
export { fr as frNumber };
