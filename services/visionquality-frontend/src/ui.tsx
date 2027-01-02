import { Activity, AlertCircle, ChevronRight, CircleDashed, LoaderCircle } from 'lucide-react';
import type { PropsWithChildren, ReactNode } from 'react';
import { frDecimal, keyLabel, valueLabel } from './labels';
import { PROVENANCE_RESERVE } from './notes';

export function Brand() {
  return <span className="brand"><img src="/assets/vq-mark.svg" width="40" height="40" alt="" />
    <span>VisionQuality<small>AI 360</small></span></span>;
}

export function Badge({ children, tone = 'neutral' }: PropsWithChildren<{ tone?: 'green' | 'amber' | 'red' | 'neutral' }>) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function Heading({ title, subtitle, actions }: { title: string; subtitle: string; actions?: ReactNode }) {
  return <header className="page-heading"><div><h1>{title}</h1><p>{subtitle}</p></div>{actions && <div className="toolbar">{actions}</div>}</header>;
}

export function Panel({ title, aside, children, className = '' }: PropsWithChildren<{ title: string; aside?: ReactNode; className?: string }>) {
  return <section className={`panel ${className}`}><div className="panel-title"><h2>{title}</h2>{aside}</div>{children}</section>;
}

/** Collapsed by default: one line says the reserve exists, the details explain it. */
export function ProvenanceReserve() {
  return <details className="reserve"><summary><AlertCircle size={15} />{PROVENANCE_RESERVE.title}</summary>
    <ul>{PROVENANCE_RESERVE.points.map((point) => <li key={point}>{point}</li>)}</ul></details>;
}

export function Status({ loading, error, empty }: { loading?: boolean; error?: string; empty?: string }) {
  if (error) return <div className="notice notice-error" role="alert"><AlertCircle size={17} />{error}</div>;
  if (loading) return <div className="notice"><LoaderCircle size={17} className="animate-spin" />Chargement…</div>;
  if (empty) return <div className="empty"><CircleDashed size={24} /><p>{empty}</p></div>;
  return null;
}

export function DataTree({ data, depth = 0 }: { data: unknown; depth?: number }) {
  if (data == null) return <span className="muted">—</span>;
  if (typeof data === 'boolean') return <span>{data ? 'Oui' : 'Non'}</span>;
  if (typeof data === 'string' || typeof data === 'number') return <span className="break-anywhere">{typeof data === 'string' ? valueLabel(data) : Number.isInteger(data) ? data : frDecimal(String(Number(data.toFixed(4))))}</span>;
  if (depth > 5 || typeof data !== 'object') return <span>…</span>;
  if (Array.isArray(data)) return data.length ? <ul className="data-list">{data.map((item, index) =>
    <li key={index}><DataTree data={item} depth={depth + 1} /></li>)}</ul> : <span className="muted">Aucun élément</span>;
  return <dl className="data-tree">{Object.entries(data).map(([name, value]) => <div key={name}>
    <dt>{keyLabel(name)}</dt><dd><DataTree data={value} depth={depth + 1} /></dd></div>)}</dl>;
}

export function Table({ columns, rows }: { columns: string[]; rows: { id: string; cells: ReactNode[] }[] }) {
  return <div className="table-scroll"><table><thead><tr>{columns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
    <tbody>{rows.map((row) => <tr key={row.id}>{row.cells.map((cell, index) => <td key={index}>{cell}</td>)}</tr>)}</tbody>
  </table></div>;
}

export function More({ children, onClick }: PropsWithChildren<{ onClick: () => void }>) {
  return <button type="button" className="text-button" onClick={onClick}>{children}<ChevronRight size={16} /></button>;
}

export function Metric({ label, value, note, color, icon }: {
  label: string; value: string; note: string; color?: string; icon?: ReactNode;
}) {
  return <article className="metric"><div className="metric-head"><span>{label}</span>
    <span className={`metric-icon ${color ?? ''}`}>{icon ?? <Activity size={17} />}</span></div>
    <strong>{value}</strong><small>{note}</small></article>;
}
