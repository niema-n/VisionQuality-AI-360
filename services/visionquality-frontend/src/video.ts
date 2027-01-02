// Persisted video sessions (MS01 /v1/video-sessions): what the portal shows in its history. Every record says it is experimental and that no
// conformity is claimed; anything else is refused. No image is ever part of a record.
export const VIDEO_PATH = '/v1/video-sessions';
export const ORIGIN_LABELS: Record<string, string> = { simulation: 'SIMULATION', physical_unverified: 'Physique non vérifiée' };
export const HISTORY_NOTICE = 'EXPÉRIMENTAL — historique de suivi vidéo. Les pistes ne sont pas des pièces conformes : les modèles non qualifiés s’abstiennent et '
  + 'aucune conformité n’est jamais déclarée. Les sessions de simulation ne valent pas validation physique ; une session « physique non vérifiée » n’est pas qualifiée.';
export const PROOFS_NOTE = 'Preuves disponibles : empreinte SHA-256 de l’enregistrement, tête de chaîne de hachage des images, détecteur et suivi versionnés, '
  + 'politique de routage. Aucune image n’est conservée.';

export type VideoSession = {
  session_id: string; owner: string; origin: 'simulation' | 'physical_unverified'; source_declared: string; declared_product: string | null; started_at: string; ended_at: string;
  end_reason: string; frames_processed: number; frames_dropped: number; unique_tracks: number; exits: number; record_sha256: string; chain_head: string; detector_sha256: string;
  tracker: string; policy_version: string; persisted_at: string; fetched_from: string; counts: { by_class_at_confirmation: Record<string, number> };
  abstentions: Record<string, number>; analyses: { enabled: boolean; done: number; failed: number; unfinished: number }; provenance: { images_kept: false };
  conformity_claimed: false; scope: string;
  tracks?: { id: number; label_final: string; first_frame: number; last_frame: number; max_confidence: number; route_reason: string; outcome: string; analysis: { status: string } }[];
  events?: { type: string; id?: number; label?: string; frame?: number; seq: number }[]; events_truncated?: number;
};

const hex = (value: unknown, length: number) => typeof value === 'string' && new RegExp(`^[0-9a-f]{${length}}$`).test(value);
const count = (value: unknown) => Number.isInteger(value) && (value as number) >= 0;
const bad = () => new Error('Enregistrement vidéo invalide.');

export function parseVideoSession(value: unknown): VideoSession {
  const r = value as Partial<VideoSession> | null;
  if (!r || r.conformity_claimed !== false || r.scope !== 'experimental_not_qualified' || !hex(r.session_id, 16) || !hex(r.record_sha256, 64) || !hex(r.chain_head, 64) || !hex(r.detector_sha256, 64)
    || !['simulation', 'physical_unverified'].includes(r.origin as string) || !count(r.frames_processed) || !count(r.frames_dropped) || !count(r.unique_tracks) || !count(r.exits)
    || typeof r.started_at !== 'string' || typeof r.ended_at !== 'string' || typeof r.end_reason !== 'string' || !r.counts || typeof r.counts.by_class_at_confirmation !== 'object'
    || !r.abstentions || typeof r.abstentions !== 'object' || !r.provenance || r.provenance.images_kept !== false || !r.analyses || !count(r.analyses.done)) throw bad();
  for (const n of Object.values(r.abstentions)) if (!count(n)) throw bad();
  if (r.tracks !== undefined && (!Array.isArray(r.tracks) || r.tracks.some((t) => !Number.isInteger(t.id) || typeof t.route_reason !== 'string' || typeof t.outcome !== 'string'))) throw bad();
  if (r.events !== undefined && (!Array.isArray(r.events) || r.events.some((e) => typeof e.type !== 'string' || !Number.isInteger(e.seq)))) throw bad();
  return r as VideoSession;
}

export const parseVideoSessions = (value: unknown): VideoSession[] => {
  if (!Array.isArray(value)) throw bad();
  return value.map(parseVideoSession);
};

export const originLabel = (origin: string) => ORIGIN_LABELS[origin] ?? origin;
export const shortHash = (hash: string) => `${hash.slice(0, 12)}…`;
export const durationSeconds = (item: Pick<VideoSession, 'started_at' | 'ended_at'>) => Math.max(0, Math.round((Date.parse(item.ended_at) - Date.parse(item.started_at)) / 1000));
export function abstentionLines(abstentions: Record<string, number>, reasons: Record<string, string>): string[] {
  return Object.entries(abstentions).sort((a, b) => b[1] - a[1]).map(([reason, n]) => `${reasons[reason] ?? reason} : ${n}`);
}

/** Body of the persistence request: the portal only NAMES the session, MS01 fetches the record itself (a client cannot forge one). */
export const persistBody = (sessionId: string) => JSON.stringify({ session_id: sessionId });

export type Recoverable = { session_id: string; ended_at: string; origin: 'simulation' | 'physical_unverified'; end_reason: string; frames_processed: number; unique_tracks: number; record_sha256: string };
export const RECOVER_NOTE = 'Sessions terminées mais non enregistrées (déconnexion ou incident). La récupération passe par MS01, qui relit chaque session auprès de MS02 : '
  + 'le navigateur ne peut rien déclarer ni modifier.';

/** Sessions MS01 offers to recover: only the caller's own, never one already stored. A malformed entry refuses the whole answer. */
export function parseRecoverable(value: unknown): Recoverable[] {
  if (!Array.isArray(value)) throw bad();
  for (const item of value as Recoverable[]) {
    if (!item || !hex(item.session_id, 16) || !hex(item.record_sha256, 64) || !['simulation', 'physical_unverified'].includes(item.origin) || !count(item.frames_processed) || !count(item.unique_tracks)
      || typeof item.ended_at !== 'string' || typeof item.end_reason !== 'string') throw bad();
  }
  return value as Recoverable[];
}

export type RecoverReport = { recovered: string[]; already_persisted: number; failed: { session_id: string; code: string }[] };
export function parseRecoverReport(value: unknown): RecoverReport {
  const r = value as Partial<RecoverReport> | null;
  if (!r || !Array.isArray(r.recovered) || !r.recovered.every((id) => hex(id, 16)) || !count(r.already_persisted) || !Array.isArray(r.failed) || r.failed.some((f) => !hex(f.session_id, 16) || typeof f.code !== 'string')) throw bad();
  return r as RecoverReport;
}
export const recoverText = (report: RecoverReport) => `${report.recovered.length} session(s) récupérée(s)${report.failed.length ? `, ${report.failed.length} refusée(s) (${report.failed.map((f) => f.code).join(', ')})` : ''}.`;

// L16.F.B: history paging, origin filter, copyable short ids and the wording of the live saturation errors.
export const HISTORY_PAGE_SIZE = 10;
export type OriginFilter = 'all' | 'simulation' | 'physical_unverified';
export const ORIGIN_FILTERS: { value: OriginFilter; label: string }[] = [
  { value: 'all', label: 'Toutes les origines' }, { value: 'simulation', label: 'Simulation (qualification)' }, { value: 'physical_unverified', label: 'Physique non vérifiée' },
];
/** Query of one history page: one extra row is requested so the portal knows whether a next page exists without a count endpoint. */
export function historyQuery(page: number, origin: OriginFilter, size = HISTORY_PAGE_SIZE): string {
  const query = new URLSearchParams({ limit: String(size + 1), offset: String(Math.max(0, page) * size) });
  if (origin !== 'all') query.set('origin', origin);
  return query.toString();
}
export function pageOf<T>(rows: T[], size = HISTORY_PAGE_SIZE): { rows: T[]; hasNext: boolean } { return { rows: rows.slice(0, size), hasNext: rows.length > size }; }
export const shortId = (id: string) => id.slice(0, 8);
export const LIVE_ERRORS: Record<string, string> = {
  analysis_capacity_reached: 'Capacité d’analyse atteinte : cette image est ignorée (les analyses simultanées sont limitées pour protéger le processeur). Le flux continue.',
  stream_capacity_reached: 'Nombre maximal de flux simultanés atteint : ce flux a été refusé.',
};
export const closedRefusedText = 'Flux refusé : origine non autorisée ou nombre maximal de flux simultanés atteint.';
export const liveErrorText = (code?: string) => (code && LIVE_ERRORS[code]) || `MS02 · ${code ?? 'flux interrompu'}`;

// CORR.4: readable history. End reasons are MS02 codes; an unknown code stays visible as it is.
const END_REASONS: Record<string, string> = { client_end: 'Arrêt demandé', disconnect: 'Connexion perdue', protocol_error: 'Erreur de protocole',
  reauth_identity_mismatch: 'Identité changée', reauth_overdue: 'Renouvellement en retard', token_rejected: 'Jeton refusé' };
export const endReasonLabel = (reason: string) => END_REASONS[reason] ?? reason;
/** Frames abandoned among all the frames the server received, as a percentage (null when nothing was received). */
export const droppedShare = (item: Pick<VideoSession, 'frames_processed' | 'frames_dropped'>) => {
  const total = item.frames_processed + item.frames_dropped;
  return total > 0 ? item.frames_dropped * 100 / total : null;
};
