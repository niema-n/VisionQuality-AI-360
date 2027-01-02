import { ChevronLeft, ChevronRight, Copy, History } from 'lucide-react';
import { useState } from 'react';
import { CLASS_LABELS } from './detection';
import { ROUTE_REASONS } from './tracking';
import { dateTime } from './domain';
import { useResource, useWorkspace } from './state';
import { HISTORY_NOTICE, HISTORY_PAGE_SIZE, ORIGIN_FILTERS, PROOFS_NOTE, RECOVER_NOTE, VIDEO_PATH, abstentionLines, droppedShare, durationSeconds, endReasonLabel, historyQuery, originLabel, pageOf, parseRecoverReport, parseRecoverable, parseVideoSession, parseVideoSessions, recoverText, shortHash, shortId, type OriginFilter } from './video';
import { Badge, Panel, Status } from './ui';

/** History of the persisted video sessions (MS01): counters, abstention reasons, tracks, events and the proofs that exist. `refresh` reloads the list. */
export function VideoHistory({ refresh, persistedNote }: { refresh: number; persistedNote?: string }) {
  const { client } = useWorkspace();
  const [selected, setSelected] = useState<string>();
  const [recovered, setRecovered] = useState('');
  const [recovering, setRecovering] = useState(false);
  const [bump, setBump] = useState(0);
  const [page, setPage] = useState(0);
  const [origin, setOrigin] = useState<OriginFilter>('all');
  const [copied, setCopied] = useState('');
  const list = useResource(`video-sessions:${refresh}:${bump}:${page}:${origin}`, async () => parseVideoSessions(await client.get('ms01', `${VIDEO_PATH}?${historyQuery(page, origin)}`)));
  const shown = pageOf(list.value ?? []);
  function copy(id: string) { void navigator.clipboard?.writeText(id).then(() => { setCopied(id); window.setTimeout(() => setCopied(''), 1500); }); }
  const recoverable = useResource(`video-recoverable:${refresh}:${bump}`, async () => parseRecoverable(await client.get('ms01', `${VIDEO_PATH}/recoverable`)));
  const detail = useResource(selected ? `video-session:${selected}` : null, async () => parseVideoSession(await client.get('ms01', `${VIDEO_PATH}/${selected}`)));
  return <Panel title="Historique vidéo" aside={<span className="flex gap-2"><Badge tone="amber">EXPÉRIMENTAL</Badge><History size={15} /></span>}>
    <div className="notice" role="status" data-testid="history-notice">{HISTORY_NOTICE}</div>
    {persistedNote && <p className="inline-note" data-testid="history-persisted">{persistedNote}</p>}
    {recoverable.value && recoverable.value.length > 0 && <div className="notice" role="status" data-testid="history-recoverable"><Badge tone="amber">{recoverable.value.length}</Badge> {RECOVER_NOTE}
      <button className="button secondary" disabled={recovering} data-testid="history-recover" onClick={() => { setRecovering(true); client.response('ms01', `${VIDEO_PATH}/recover`, { method: 'POST' }).then(async (response) => {
        setRecovered(recoverText(parseRecoverReport(await response.json()))); setBump((n) => n + 1);
      }).catch((failure) => setRecovered(`Récupération impossible : ${String(failure instanceof Error ? failure.message : failure)}`)).finally(() => setRecovering(false)); }}>Récupérer</button></div>}
    {recovered && <p className="inline-note" data-testid="history-recovered">{recovered}</p>}
    <div className="toolbar inline-note" data-testid="history-filters"><label className="inline-label">Origine<select aria-label="Filtrer l’historique par origine" value={origin} onChange={(event) => { setOrigin(event.target.value as OriginFilter); setPage(0); setSelected(undefined); }}>
      {ORIGIN_FILTERS.map((entry) => <option key={entry.value} value={entry.value}>{entry.label}</option>)}</select></label>
      <span className="muted">Aucune session n’est « opérationnelle » : la simulation relève de la qualification et le physique reste non vérifié.</span></div>
    {list.error ? <Status error={list.error} /> : list.loading ? <Status loading /> : shown.rows.length ? <div className="table-scroll"><table className="data-table" data-testid="history-table"><thead><tr>
      <th>Session</th><th>Début</th><th>Origine</th><th>Images traitées</th><th>Abandonnées</th><th>Pistes confirmées</th><th>Sorties</th><th>Durée</th><th>Fin</th></tr></thead><tbody>
      {shown.rows.map((item) => <tr key={item.session_id} data-testid="history-row" className={selected === item.session_id ? 'selected' : ''}>
        <td className="id-cell"><button className="button secondary" title={item.session_id} onClick={() => setSelected(item.session_id)}><code>{shortId(item.session_id)}</code></button>
          <button className="icon-button" aria-label={`Copier l’identifiant complet ${item.session_id}`} title="Copier l’identifiant complet" onClick={() => copy(item.session_id)}><Copy size={14} />{copied === item.session_id && <small>copié</small>}</button></td>
        <td>{dateTime(item.started_at)}</td>
        <td>{item.origin === 'simulation' ? <Badge tone="amber">SIMULATION</Badge> : <Badge>{originLabel(item.origin)}</Badge>}</td>
        <td>{item.frames_processed}</td><td title="Images que le serveur a abandonnées faute de capacité ; le portail ralentit alors sa cadence.">{item.frames_dropped}{droppedShare(item) !== null && item.frames_dropped > 0 ? ` (${droppedShare(item)!.toFixed(0)} %)` : ''}</td>
        <td>{item.unique_tracks}</td><td>{item.exits}</td><td>{durationSeconds(item)} s</td><td>{endReasonLabel(item.end_reason)}</td></tr>)}
    </tbody></table></div> : <Status empty={origin === 'all' ? 'Aucune session de suivi enregistrée.' : 'Aucune session pour cette origine.'} />}
    {(page > 0 || shown.hasNext) && <div className="toolbar inline-note" data-testid="history-pager"><button className="button secondary" disabled={page === 0} onClick={() => { setPage(page - 1); setSelected(undefined); }}><ChevronLeft size={15} />Précédent</button>
      <span className="muted">Page {page + 1} · {HISTORY_PAGE_SIZE} sessions par page</span><button className="button secondary" disabled={!shown.hasNext} onClick={() => { setPage(page + 1); setSelected(undefined); }}>Suivant<ChevronRight size={15} /></button></div>}
    {selected && (detail.error ? <Status error={detail.error} /> : detail.loading || !detail.value ? <Status loading /> : <div data-testid="history-detail">
      <div className="mini-metrics"><div><span>Pistes confirmées</span><strong>{detail.value.unique_tracks}</strong></div><div><span>Images traitées</span><strong>{detail.value.frames_processed}</strong></div>
        <div><span>Analyses terminées</span><strong>{detail.value.analyses.done}</strong></div><div><span>Origine</span><strong>{originLabel(detail.value.origin)}</strong></div></div>
      <p className="inline-note" data-testid="history-classes">{Object.entries(detail.value.counts.by_class_at_confirmation).map(([label, n]) => `${CLASS_LABELS[label] ?? label} : ${n}`).join(' · ') || 'Aucune piste confirmée.'}</p>
      <h4>Motifs d’abstention</h4>
      <ul data-testid="history-abstentions">{abstentionLines(detail.value.abstentions, ROUTE_REASONS).map((line) => <li key={line}>{line}</li>) }</ul>
      <h4>Pistes</h4>
      <table className="data-table"><thead><tr><th>Id</th><th>Classe</th><th>Images</th><th>Confiance max.</th><th>Routage</th><th>Analyse</th></tr></thead><tbody>
        {(detail.value.tracks ?? []).map((t) => <tr key={t.id} data-testid="history-track"><td>#{t.id}</td><td>{CLASS_LABELS[t.label_final] ?? t.label_final}</td><td>{t.first_frame}–{t.last_frame}</td>
          <td>{Math.round(t.max_confidence * 100)} %</td><td>{ROUTE_REASONS[t.route_reason] ?? t.route_reason} · {t.outcome}</td><td>{t.analysis.status}</td></tr>)}
      </tbody></table>
      <h4>Événements</h4>
      <p className="inline-note" data-testid="history-events">{(detail.value.events ?? []).slice(0, 12).map((e) => `${e.type}${e.id ? ` #${e.id}` : ''}${e.frame ? ` (image ${e.frame})` : ''}`).join(' · ') || 'Aucun événement.'}</p>
      <h4>Preuves</h4>
      <p className="inline-note" data-testid="history-proofs">{PROOFS_NOTE}</p>
      <p className="inline-note">Enregistrement <code>{shortHash(detail.value.record_sha256)}</code> · chaîne <code>{shortHash(detail.value.chain_head)}</code> · détecteur <code>{shortHash(detail.value.detector_sha256)}</code> · {detail.value.tracker} · politique {detail.value.policy_version} · lu auprès de {detail.value.fetched_from}.</p>
    </div>)}
  </Panel>;
}
