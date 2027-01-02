// Experimental multi-object video tracking (MS02 WebSocket /v1/live/tracking: YOLO26n detector + ByteTrack + routing with abstention).
// A tracked part is NOT a conforming part: every reply is checked to say so, and anything else is refused.
import { CLASS_LABELS, CLASS_NAMES, type Box } from './detection.ts';

export const TRACKING_PATH = '/ms02/v1/live/tracking';
export const TRACKING_NOTICE = 'EXPÉRIMENTAL — suivi de pièces non qualifié. Un identifiant suivi n’est pas une pièce conforme : le suivi ne dit rien de la '
  + 'conformité, et les modèles d’anomalie non qualifiés s’abstiennent. Le comptage est celui des pistes uniques, pas des pièces physiques '
  + '(une pièce qui ressort puis revient reçoit un nouvel identifiant).';
export const TRACKING_SIMULATION_NOTICE = 'SIMULATION — images locales rejouées comme un flux vidéo. Ce n’est pas une validation physique : aucune caméra, '
  + 'aucun convoyeur ni aucune pièce réelle.';

export type TrackStatus = 'visible' | 'occluded_predicted';
export const OUTCOMES = ['abstained', 'eligible_not_run_in_stream', 'analysis_pending', 'anomaly_suspected', 'no_anomaly_signal_experimental', 'human_review_required'] as const;
export type TrackOutcome = typeof OUTCOMES[number];
export type TrackAnalysis = { status: 'not_requested' | 'waiting' | 'pending' | 'done' | 'failed'; reason?: string; outcome?: string; conformity_claimed?: boolean };
export type TrackRoute = { action: 'analyze' | 'abstain'; product: string | null; reason: string };
export type Track = {
  id: number; label: string; confidence: number; bbox_xyxy: Box; state: TrackStatus; age: number; hits: number; frames_since_seen: number;
  label_switches: number; route: TrackRoute; outcome: TrackOutcome; analysis?: TrackAnalysis;
};
export type TrackingCounts = { unique_tracks_confirmed: number; by_class_at_confirmation: Record<string, number>; visible: number; occluded: number; exits: number; line_crossings: { positive: number; negative: number } | null };
export type TrackingReply = {
  status: 'tracking'; session_id: string; frame_index: number; width: number; height: number; tracks: Track[]; events: { type: string; id: number }[];
  counts: TrackingCounts; timing_ms: { decode: number; detect: number; track: number; total: number }; server_fps: number; dropped_frames: number;
  trace: { frame_sha256: string; chain: string }; conformity_claimed: false; scope: 'experimental_not_qualified';
};

const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const bad = () => new Error('Réponse de suivi invalide.');

/** Strict shape check: a reply that claims conformity, a wrong scope, an unknown class or a malformed box is refused. */
export function parseTrackingReply(value: unknown): TrackingReply {
  const r = value as Partial<TrackingReply> | null;
  if (!r || r.status !== 'tracking' || r.conformity_claimed !== false || r.scope !== 'experimental_not_qualified'
    || typeof r.session_id !== 'string' || !/^[0-9a-f]{16}$/.test(r.session_id) || !Number.isInteger(r.frame_index) || (r.frame_index as number) < 1
    || !finite(r.width) || !finite(r.height) || r.width < 1 || r.height < 1 || !Array.isArray(r.tracks) || !Array.isArray(r.events)
    || !r.counts || !Number.isInteger(r.counts.unique_tracks_confirmed) || !finite(r.server_fps) || !r.timing_ms || !finite(r.timing_ms.total)
    || !Number.isInteger(r.dropped_frames) || !r.trace || !/^[0-9a-f]{64}$/.test(r.trace.chain ?? '')) throw bad();
  const ids = new Set<number>();
  for (const t of r.tracks) {
    if (!t || !Number.isInteger(t.id) || t.id < 1 || ids.has(t.id) || !(CLASS_NAMES as readonly string[]).includes(t.label) || !finite(t.confidence) || t.confidence < 0 || t.confidence > 1
      || !Array.isArray(t.bbox_xyxy) || t.bbox_xyxy.length !== 4 || !t.bbox_xyxy.every(finite) || !['visible', 'occluded_predicted'].includes(t.state)
      || !t.route || !['analyze', 'abstain'].includes(t.route.action) || !(OUTCOMES as readonly string[]).includes(t.outcome)
      || (t.analysis !== undefined && (!['not_requested', 'waiting', 'pending', 'done', 'failed'].includes(t.analysis.status) || t.analysis.conformity_claimed === true))) throw bad();
    ids.add(t.id);
  }
  return r as TrackingReply;
}

export const ROUTE_REASONS: Record<string, string> = {
  no_anomaly_model: 'aucun modèle d’anomalie pour cette classe', model_not_qualified: 'modèle non qualifié', part_identity_unconfirmed: 'identité de la pièce non confirmée',
  declared_product_mismatch: 'produit déclaré différent', low_detection_confidence: 'confiance de détection trop faible', crop_too_small: 'pièce trop petite',
  model_unavailable: 'modèle indisponible', unknown_detector_class: 'classe inconnue', eligible: 'éligible (analyse non exécutée dans le flux)',
};
export const OUTCOME_TEXT: Record<string, string> = {
  eligible_not_run_in_stream: ROUTE_REASONS.eligible, analysis_pending: 'analyse expérimentale en cours (une seule par piste)',
  anomaly_suspected: 'signal d’anomalie expérimental — revue humaine requise', no_anomaly_signal_experimental: 'aucun signal d’anomalie (expérimental) — ce n’est pas une conformité',
  human_review_required: 'revue humaine requise',
};
export const routeText = (track: Track) => OUTCOME_TEXT[track.outcome] ?? `abstention — ${ROUTE_REASONS[track.route.reason] ?? track.route.reason}`;
export const trackLabel = (track: Track) => `#${track.id} ${CLASS_LABELS[track.label]} ${Math.round(track.confidence * 100)} %`;
export const statusText = (track: Track) => track.state === 'visible' ? 'visible' : 'masquée (position prédite)';

/** Percentile on a rolling window of round-trip times (ms). */
export function percentile(samples: number[], q: number): number {
  if (!samples.length) return 0;
  const sorted = [...samples].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.max(0, Math.ceil(sorted.length * q) - 1))];
}

/** Frames per second over the last `windowMs` of arrival timestamps. */
export function rollingFps(arrivals: number[], now: number, windowMs = 5000): number {
  const recent = arrivals.filter((t) => now - t <= windowMs);
  if (recent.length < 2) return 0;
  return (recent.length - 1) * 1000 / Math.max(recent[recent.length - 1] - recent[0], 1);
}

export function handshake(token: string, source: 'webcam' | 'video_file' | 'simulation', line?: { axis: 'x' | 'y'; fraction: number }, declaredProduct?: string, analyse?: boolean) {
  return JSON.stringify({ token, source, ...(line ? { line } : {}), ...(declaredProduct ? { declared_product: declaredProduct } : {}), ...(analyse ? { analyze: true } : {}) });
}

// ---- adaptive sampling (T2): one frame in flight, target rate 5/8/10 images/s, AIMD on the effective rate
export const SAMPLER_FPS = [5, 8, 10] as const;
/** The portal samples at 8 images/s (measured: 6.2 received; 5 is too slow for the tracker, 10 adds nothing). Fixed, not user-selectable. */
export const TARGET_FPS = 8;
export const MIN_EFFECTIVE_FPS = 2;

/** Delay before the next frame so that the send rate follows `effectiveFps` once the reply came back after `elapsedMs`. */
export function nextDelay(effectiveFps: number, elapsedMs: number): number {
  return Math.max(0, Math.round(1000 / Math.max(effectiveFps, MIN_EFFECTIVE_FPS) - elapsedMs));
}

/** Back off on shed frames or slow replies, creep back up (+0.5 fps) towards the target while everything is answered in time. */
export function adaptFps(effective: number, target: number, event: { dropped?: boolean; roundTripMs?: number }): number {
  if (event.dropped) return Math.max(MIN_EFFECTIVE_FPS, effective * 0.7);
  if (event.roundTripMs !== undefined && event.roundTripMs > 1500 / effective) return Math.max(MIN_EFFECTIVE_FPS, Math.min(effective, 1000 / event.roundTripMs));
  return Math.min(target, effective + 0.5);
}

// ---- long-lived stream re-authentication (T3): the server cuts a stream whose token is not renewed within `max_s`
export const REAUTH_EVERY_MS = 2_000; // well under the server's 6 s deadline: a revoked session cannot get a token and the stream ends within 10 s
export const renewalMessage = (token: string) => JSON.stringify({ action: 'refresh', token });
export const endMessage = () => JSON.stringify({ action: 'end' });

/** Share of frames the server shed among all frames it received (processed + abandoned). */
export function dropRateLabel(dropped: number, processed: number) {
  const total = dropped + processed;
  if (!Number.isFinite(total) || total <= 0) return '—';
  return `${(dropped * 100 / total).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} %`;
}
export const COUNTERS_NOTE = 'Compteurs cumulés depuis le démarrage du flux, sauf « image courante ». Une image est abandonnée quand le serveur est occupé ou que la cadence '
  + 'dépasse sa capacité : le portail ralentit alors automatiquement. Une image abandonnée n’est pas une pièce perdue, mais une observation de moins.';
