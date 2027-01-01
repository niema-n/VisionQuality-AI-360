import assert from 'node:assert/strict';
import test from 'node:test';
import { buildPack, clampFps, MAX_SIMULATION_FRAMES, SIMULATION_BANNER, summarize } from '../src/simulation.ts';

const manifest = JSON.stringify({ simulation: true, images: [
  { file: 'SIM-002.jpg', expected_class: 'Nut', source: 'mvtec_screws' }, { file: 'SIM-001.png', expected_class: 'Bolt', source: 'mendeley_bolts' }] });

test('the banner says plainly that nothing is a physical capture', () => {
  assert.match(SIMULATION_BANNER, /^SIMULATION/);
  assert.match(SIMULATION_BANNER, /aucune capture physique/);
});

test('frames are ordered by name and captioned from a simulation manifest', () => {
  const pack = buildPack(['SIM-002.jpg', 'SIM-001.png', 'SIM-010.png'], manifest);
  assert.deepEqual(pack.entries.map((entry) => entry.file), ['SIM-001.png', 'SIM-002.jpg', 'SIM-010.png']);
  assert.equal(pack.entries[0].caption, 'SIM-001.png · classe attendue : Bolt · mendeley_bolts');
  assert.equal(pack.entries[2].caption, 'SIM-010.png');
  assert.equal(pack.manifest, true);
});

test('a manifest that is not a simulation, or no image, or too many images is refused', () => {
  assert.throws(() => buildPack(['a.png'], JSON.stringify({ simulation: false, images: [] })), /simulation: true/);
  assert.throws(() => buildPack(['a.png'], JSON.stringify({ simulation: true })), /liste/);
  assert.throws(() => buildPack([]), /Aucune image/);
  assert.throws(() => buildPack(Array.from({ length: MAX_SIMULATION_FRAMES + 1 }, (_, i) => `${i}.png`)), /Au plus/);
  assert.equal(buildPack(['a.png']).manifest, false);
});

test('the frame rate is kept in range and the summary reports percentiles', () => {
  assert.equal(clampFps(0), 1); assert.equal(clampFps(99), 15); assert.equal(clampFps(Number.NaN), 5); assert.equal(clampFps(7.4), 7);
  const summary = summarize([10, 20, 30, 40, 100], 0, 2000);
  assert.equal(summary.frames, 5); assert.equal(summary.fps, 2.5);
  assert.equal(summary.p50_ms, 30); assert.equal(summary.p95_ms, 100); assert.equal(summary.max_ms, 100);
  assert.equal(summarize([], 0, 1000).p95_ms, null);
});
