import assert from 'node:assert/strict';
import test from 'node:test';
import { parseRecoverReport, parseRecoverable, recoverText, abstentionLines, durationSeconds, HISTORY_NOTICE, originLabel, parseVideoSession, parseVideoSessions, persistBody, PROOFS_NOTE, shortHash } from '../src/video.ts';

const record = () => ({ session_id: 'a'.repeat(16), owner: 'o', origin: 'simulation', source_declared: 'simulation', declared_product: null, started_at: '2026-12-27T20:00:00+00:00', ended_at: '2026-12-27T20:01:05+00:00',
  end_reason: 'client_end', frames_processed: 40, frames_dropped: 1, unique_tracks: 2, exits: 1, record_sha256: 'b'.repeat(64), chain_head: 'c'.repeat(64), detector_sha256: 'd'.repeat(64), tracker: 'bytetrack-numpy/1',
  policy_version: 'l15c3-1', persisted_at: 'x', fetched_from: 'ms02-vision', counts: { by_class_at_confirmation: { Bolt: 2 } }, abstentions: { no_anomaly_model: 2 }, analyses: { enabled: false, done: 0, failed: 0, unfinished: 0 },
  provenance: { images_kept: false }, conformity_claimed: false, scope: 'experimental_not_qualified',
  tracks: [{ id: 1, label_final: 'Bolt', first_frame: 3, last_frame: 40, max_confidence: 0.9, route_reason: 'no_anomaly_model', outcome: 'abstained', analysis: { status: 'not_requested' } }], events: [{ type: 'enter', id: 1, label: 'Bolt', frame: 3, seq: 1 }] });

test('a conforming record is accepted and summarised', () => {
  const parsed = parseVideoSession(record());
  assert.equal(durationSeconds(parsed), 65); assert.equal(originLabel('simulation'), 'SIMULATION'); assert.equal(originLabel('physical_unverified'), 'Physique non vérifiée');
  assert.equal(shortHash('c'.repeat(64)), `${'c'.repeat(12)}…`);
  assert.deepEqual(abstentionLines(parsed.abstentions, { no_anomaly_model: 'aucun modèle d’anomalie' }), ['aucun modèle d’anomalie : 2']);
  assert.equal(parseVideoSessions([record(), record()]).length, 2);
});

test('a record claiming conformity, keeping images or with a malformed hash is refused', () => {
  for (const mutate of [(r: any) => { r.conformity_claimed = true; }, (r: any) => { r.scope = 'qualified'; }, (r: any) => { r.provenance.images_kept = true; }, (r: any) => { r.record_sha256 = 'zz'; },
    (r: any) => { r.session_id = 'x'; }, (r: any) => { r.origin = 'physical_verified'; }, (r: any) => { r.frames_processed = -1; }, (r: any) => { r.abstentions = { a: 'b' }; }, (r: any) => { r.tracks = {}; },
    (r: any) => { r.events[0].seq = 'x'; }, (r: any) => { delete r.counts; }]) {
    const copy: any = record(); mutate(copy);
    assert.throws(() => parseVideoSession(copy), /invalide/);
  }
  assert.throws(() => parseVideoSession(null), /invalide/); assert.throws(() => parseVideoSessions({}), /invalide/);
});

test('the portal only names the session and the notices never suggest conformity or physical validation', () => {
  assert.deepEqual(JSON.parse(persistBody('a'.repeat(16))), { session_id: 'a'.repeat(16) });
  assert.match(HISTORY_NOTICE, /EXPÉRIMENTAL/); assert.match(HISTORY_NOTICE, /ne sont pas des pièces conformes/); assert.match(HISTORY_NOTICE, /ne valent pas validation physique/);
  assert.match(PROOFS_NOTE, /Aucune image n’est conservée/);
});

const recoverable = () => ({ session_id: 'a'.repeat(16), ended_at: 'x', origin: 'simulation', end_reason: 'disconnect', frames_processed: 12, unique_tracks: 1, record_sha256: 'b'.repeat(64) });

test('recoverable sessions and the recovery report are parsed strictly', () => {
  assert.equal(parseRecoverable([recoverable()]).length, 1); assert.deepEqual(parseRecoverable([]), []);
  for (const mutate of [(r: any) => { r.session_id = 'x'; }, (r: any) => { r.origin = 'physical_verified'; }, (r: any) => { r.record_sha256 = 'zz'; }, (r: any) => { r.frames_processed = -2; }]) {
    const copy: any = recoverable(); mutate(copy);
    assert.throws(() => parseRecoverable([copy]), /invalide/);
  }
  assert.throws(() => parseRecoverable({}), /invalide/);
  const report = parseRecoverReport({ recovered: ['a'.repeat(16)], already_persisted: 2, failed: [{ session_id: 'b'.repeat(16), code: 'invalid_video_session_provenance' }] });
  assert.equal(recoverText(report), '1 session(s) récupérée(s), 1 refusée(s) (invalid_video_session_provenance).');
  assert.throws(() => parseRecoverReport({ recovered: ['x'], already_persisted: 0, failed: [] }), /invalide/);
});
