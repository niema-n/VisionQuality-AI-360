import assert from 'node:assert/strict';
import test from 'node:test';
import { handshake, parseTrackingReply, percentile, rollingFps, routeText, statusText, trackLabel, TRACKING_NOTICE, TRACKING_SIMULATION_NOTICE } from '../src/tracking.ts';

const track = (over: object = {}) => ({ id: 1, label: 'Bolt', confidence: 0.87, bbox_xyxy: [10, 20, 110, 220], state: 'visible', age: 5, hits: 5, frames_since_seen: 0, label_switches: 0,
  route: { action: 'abstain', product: null, reason: 'no_anomaly_model' }, outcome: 'abstained', ...over });
const reply = () => ({ status: 'tracking', session_id: 'a'.repeat(16), frame_index: 3, width: 640, height: 480, tracks: [track(), track({ id: 2, label: 'Nut', state: 'occluded_predicted' })], events: [],
  counts: { unique_tracks_confirmed: 2, by_class_at_confirmation: { Bolt: 1, Nut: 1 }, visible: 1, occluded: 1, exits: 0, line_crossings: null }, timing_ms: { decode: 3, detect: 70, track: 1, total: 75 },
  server_fps: 11.5, dropped_frames: 0, trace: { frame_sha256: 'b'.repeat(64), chain: 'c'.repeat(64) }, conformity_claimed: false, scope: 'experimental_not_qualified' });

test('a conforming tracking reply is accepted', () => {
  const parsed = parseTrackingReply(reply());
  assert.equal(parsed.tracks.length, 2);
  assert.equal(trackLabel(parsed.tracks[0]), '#1 Boulon 87 %');
  assert.equal(statusText(parsed.tracks[1]), 'masquée (position prédite)');
});

test('a reply claiming conformity, with a wrong scope, duplicate ids or malformed tracks is refused', () => {
  for (const mutate of [
    (r: any) => { r.conformity_claimed = true; }, (r: any) => { r.scope = 'qualified'; }, (r: any) => { r.tracks[1].id = 1; }, (r: any) => { r.tracks[0].label = 'Conforme'; },
    (r: any) => { r.tracks[0].bbox_xyxy = [1, 2, 3]; }, (r: any) => { r.tracks[0].state = 'lost'; }, (r: any) => { r.tracks[0].outcome = 'conforme'; }, (r: any) => { r.session_id = 'x'; },
    (r: any) => { r.trace.chain = 'zz'; }, (r: any) => { r.frame_index = 0; }, (r: any) => { r.counts = null; }, (r: any) => { r.tracks = {}; },
  ]) {
    const copy: any = reply(); mutate(copy);
    assert.throws(() => parseTrackingReply(copy), /invalide/);
  }
  assert.throws(() => parseTrackingReply(null), /invalide/);
});

test('abstention is always spelled out and eligible tracks say the analysis was not run', () => {
  assert.match(routeText(parseTrackingReply(reply()).tracks[0]), /abstention — aucun modèle d’anomalie/);
  const eligible: any = track({ route: { action: 'analyze', product: 'metal_nut', reason: 'eligible' }, outcome: 'eligible_not_run_in_stream' });
  assert.match(routeText(eligible), /analyse non exécutée dans le flux/);
  assert.match(routeText(track({ route: { action: 'abstain', product: null, reason: 'zzz' } }) as any), /abstention — zzz/);
});

test('notices never suggest conformity and the simulation is never presented as physical validation', () => {
  assert.match(TRACKING_NOTICE, /EXPÉRIMENTAL/); assert.match(TRACKING_NOTICE, /n’est pas une pièce conforme/); assert.match(TRACKING_NOTICE, /pistes uniques/);
  assert.match(TRACKING_SIMULATION_NOTICE, /SIMULATION/); assert.match(TRACKING_SIMULATION_NOTICE, /Ce n’est pas une validation physique/);
});

test('percentiles and rolling fps', () => {
  assert.equal(percentile([], 0.95), 0); assert.equal(percentile([10, 20, 30, 40], 0.95), 40); assert.equal(percentile([5], 0.5), 5);
  assert.equal(rollingFps([0, 100, 200, 300], 300), 10); assert.equal(rollingFps([0], 0), 0); assert.equal(rollingFps([0, 100, 9000, 9100], 9100, 5000), 10);
});

test('the handshake carries the declared source and only valid optional fields', () => {
  assert.deepEqual(JSON.parse(handshake('t', 'simulation')), { token: 't', source: 'simulation' });
  assert.deepEqual(JSON.parse(handshake('t', 'webcam', { axis: 'x', fraction: 0.5 }, 'metal_nut')), { token: 't', source: 'webcam', line: { axis: 'x', fraction: 0.5 }, declared_product: 'metal_nut' });
});

import { TARGET_FPS, adaptFps, MIN_EFFECTIVE_FPS, nextDelay, OUTCOME_TEXT, renewalMessage, REAUTH_EVERY_MS, SAMPLER_FPS } from '../src/tracking.ts';

test('adaptive sampling follows the target, backs off on shed frames or slow replies and creeps back', () => {
  assert.deepEqual([...SAMPLER_FPS], [5, 8, 10]);
  assert.equal(nextDelay(10, 30), 70); assert.equal(nextDelay(5, 250), 0); assert.equal(nextDelay(8, 0), 125);
  let rate = 8;
  rate = adaptFps(rate, 8, { dropped: true }); assert.equal(Math.round(rate * 10) / 10, 5.6);
  rate = adaptFps(rate, 8, { roundTripMs: 120 }); assert.equal(Math.round(rate * 10) / 10, 6.1);
  assert.equal(adaptFps(8, 8, { roundTripMs: 400 }), 2.5); // replies slower than the interval: follow the service rate (1000 / 400 ms)
  assert.equal(adaptFps(2, 8, { dropped: true }), MIN_EFFECTIVE_FPS);
  assert.equal(adaptFps(7.8, 8, {}), 8); // never above the target
});

test('the renewal message is exact and the stream is renewed well before the server deadline', () => {
  assert.deepEqual(JSON.parse(renewalMessage('tok')), { action: 'refresh', token: 'tok' });
  assert.ok(REAUTH_EVERY_MS < 90_000 / 1.5);
});

test('analysis outcomes never read as conformity and a claim of conformity inside an analysis is refused', () => {
  for (const text of Object.values(OUTCOME_TEXT)) assert.doesNotMatch(text, /\bconforme\b(?!.*pas)/i);
  const ok: any = reply(); ok.tracks[0].outcome = 'no_anomaly_signal_experimental'; ok.tracks[0].analysis = { status: 'done', outcome: 'no_anomaly_signal_experimental', conformity_claimed: false };
  assert.equal(parseTrackingReply(ok).tracks[0].outcome, 'no_anomaly_signal_experimental');
  assert.match(routeText(parseTrackingReply(ok).tracks[0]), /ce n’est pas une conformité/);
  const claimed: any = reply(); claimed.tracks[0].analysis = { status: 'done', conformity_claimed: true };
  assert.throws(() => parseTrackingReply(claimed), /invalide/);
  const unknown: any = reply(); unknown.tracks[0].outcome = 'conforme';
  assert.throws(() => parseTrackingReply(unknown), /invalide/);
});

test('the portal samples at a fixed 8 images/s', () => { assert.equal(TARGET_FPS, 8); });
