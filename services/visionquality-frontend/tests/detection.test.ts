import assert from 'node:assert/strict';
import test from 'node:test';
import { boxPercent, classCounts, confidenceLabel, containedRect, DETECTION_LIMITS, DETECTION_NOTICE, parseDetectionReply } from '../src/detection.ts';

const reply = {
  status: 'exploratory_not_promoted', promoted: false, weights_sha256: 'a'.repeat(64), width: 640, height: 480, inference_ms: 12,
  detections: [{ label: 'Bolt', confidence: 0.87, bbox_xyxy: [10, 20, 110, 220] }, { label: 'Nut', confidence: 0.5, bbox_xyxy: [0, 0, 5, 5] }],
};

test('a conforming reply is accepted and counted per class', () => {
  const parsed = parseDetectionReply(structuredClone(reply));
  assert.deepEqual(classCounts(parsed.detections), { Bolt: 1, Nut: 1 });
  assert.equal(confidenceLabel(0.874), '87 %');
});

test('a promoted, unknown-class, malformed or out-of-range reply is refused', () => {
  for (const mutate of [
    (r: any) => { r.promoted = true; }, (r: any) => { r.status = 'qualified'; }, (r: any) => { r.weights_sha256 = 'zz'; },
    (r: any) => { r.detections[0].label = 'Conforme'; }, (r: any) => { r.detections[0].confidence = 1.4; },
    (r: any) => { r.detections[0].bbox_xyxy = [1, 2, 3]; }, (r: any) => { r.width = 0; }, (r: any) => { r.detections = null; },
  ]) {
    const copy = structuredClone(reply); mutate(copy);
    assert.throws(() => parseDetectionReply(copy), /invalide/);
  }
  assert.throws(() => parseDetectionReply(null), /invalide/);
});

test('boxes are clamped to the picture and mapped inside the letterboxed video', () => {
  assert.deepEqual(boxPercent([-10, -10, 320, 240], 640, 480), { left: 0, top: 0, width: 50, height: 50 });
  assert.deepEqual(boxPercent([700, 500, 640, 480], 640, 480), { left: 100, top: 100, width: 0, height: 0 });
  const rect = containedRect(1600, 900, 640, 640);
  assert.deepEqual(rect, { left: 350, top: 0, width: 900, height: 900 });
});

test('the notice never suggests conformity', () => {
  assert.match(DETECTION_NOTICE, /EXPÉRIMENTAL/);
  assert.match(DETECTION_NOTICE, /n’est pas une pièce conforme/);
});

test('limites connues de la détection', () => {
  assert.match(DETECTION_LIMITS, /pièces isolées/);
  assert.match(DETECTION_LIMITS, /assistance par IA/);
});
