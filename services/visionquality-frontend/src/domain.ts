export type Source = 'operational' | 'qualification';
export type Product = { code: string; name: string; mode: string; origin: string; recognition?: unknown };
export type Rate = { value: number | null; count: number; total: number };
export type Kpi = { product: string; source: Source; kpis: {
  inspections: number; pending_review: number; unresolved: number; first_pass_yield?: Rate | null;
  model_flagged_rate?: Rate; review_coverage?: Rate; human_defect_rate?: Rate;
  inference_ms?: { p50?: number | null; p95?: number | null }; human_review_required_rate?: Rate; oldest_pending_hours?: number | null; notes: string[];
} };
export type Alert = { id: string; kind: string; severity: string; title: string; product: string;
  source: Source; status: string; first_seen: string; last_seen: string; occurrences: number; note: string | null;
  detail?: Record<string, unknown> };
export type Analysis = { product: string; model: string; model_version: string; registry_version: number | null;
  raw_score: number; image_threshold: number; above_threshold: boolean; decision: string; qualification: string;
  inference_ms: number; localization: string; segmentation: string; business_severity: string;
  heatmap_png_base64?: string | null; mask_png_base64?: string | null; overlay_png_base64?: string | null;
  analysis_ms?: number; width?: number; height?: number };
export type Review = { revision: number; reviewer: string; created_at: string; payload: Record<string, unknown> };
export type Inspection = { id: string; owner: string; product: string; source: Source; created_at: string;
  revision: number; verdict: string | null; sha256: string; result: Analysis; reviews?: Review[] };
export type Recognition = { product: string | null; decision: 'recognized' | 'unknown'; distance: number | null };
export type Deploy = { generation: number; at: string; kind: string; model_id: string | null; previous_id: string | null;
  reason: string };
export type Model = { id: string; name: string; version: number; product: string; algorithm: string; status: string;
  fixture: boolean; sha256: string; evidence: Record<string, unknown> };
export type Forecast = { status: string; source: string; experimental: boolean; observed_days: number; prediction?: number;
  validation_count?: number; mae?: number; persistence_mae?: number; validation_from?: string; validation_through?: string };
export const sourceLabel: Record<Source, string> = { qualification: 'Qualification', operational: 'Opérationnel' };

export function daySeries(inspections: Inspection[], source: Source, days = 7, now = new Date()) {
  const end = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  return Array.from({ length: days }, (_, i) => {
    const date = new Date(end - (days - i - 1) * 86_400_000);
    const id = date.toISOString().slice(0, 10);
    const records = inspections.filter((row) => row.source === source && row.created_at.startsWith(id));
    return { id, date, total: records.length, flagged: records.filter((row) => row.result.above_threshold).length };
  });
}

export function combinedRate(rates: (Rate | null | undefined)[]) {
  const eligible = rates.filter((rate): rate is Rate => Boolean(rate && rate.total > 0));
  const observations = eligible.reduce((total, rate) => total + rate.total, 0);
  return observations ? eligible.reduce((total, rate) => total + rate.count, 0) / observations : null;
}

export function outcome(analysis: Analysis) {
  if (analysis.product === 'screw' || analysis.decision === 'human_review_required') return 'Révision humaine obligatoire';
  return analysis.above_threshold ? 'Anomalie signalée' : 'Sous le seuil du modèle';
}

export const count = (value: number | null | undefined) => value == null ? '—' : new Intl.NumberFormat('fr-FR').format(value);
export const percent = (value: number | null | undefined) => value == null ? '—' : new Intl.NumberFormat('fr-FR', {
  style: 'percent', maximumFractionDigits: 1,
}).format(value);
export const dateTime = (value: string) => new Intl.DateTimeFormat('fr-FR', {
  dateStyle: 'short', timeStyle: 'short', timeZone: 'Africa/Casablanca',
}).format(new Date(value));
export const cleanName = (name: string) => name.replaceAll('_', ' ');

export function pngUrl(data: string) {
  return /^iVBORw0KGgo[A-Za-z0-9+/]*={0,2}$/.test(data) ? `data:image/png;base64,${data}` : undefined;
}
