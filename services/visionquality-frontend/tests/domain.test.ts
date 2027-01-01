import assert from 'node:assert/strict';
import test from 'node:test';
import { combinedRate, daySeries, outcome, pngUrl, percent, type Analysis, type Inspection } from '../src/domain.ts';

const analysis: Analysis = {
  product: 'screw', model: 'patchcore', model_version: 'sha', registry_version: null,
  raw_score: .12, image_threshold: .5, above_threshold: false, decision: 'human_review_required',
  qualification: 'predictive_no_go', inference_ms: 17, localization: 'available',
  segmentation: 'not_qualified', business_severity: 'undetermined',
};

test('the diagnostic category stays subject to human review below threshold', () => {
  assert.equal(outcome(analysis), 'Révision humaine obligatoire');
  assert.equal(outcome({ ...analysis, product: 'bottle', decision: 'experimental_anomaly', above_threshold: true }), 'Anomalie signalée');
});

test('the chart keeps qualifications separate from operational results', () => {
  const fixture: Inspection = { id: 'a', owner: 'u', product: 'screw', source: 'qualification',
    created_at: '2026-12-17T08:00:00Z', revision: 0, verdict: null, sha256: 'digest', result: analysis };
  const now = new Date('2026-12-17T11:00:00Z');
  assert.equal(daySeries([fixture], 'qualification', 7, now).at(-1)?.total, 1);
  assert.equal(daySeries([fixture], 'operational', 7, now).at(-1)?.total, 0);
  assert.equal(percent(null), '—');
});

test('inspection visualizations only accept a PNG data URL', () => {
  assert.equal(pngUrl('javascript:alert(1)'), undefined);
  assert.equal(pngUrl('iVBORw0KGgoAAAA='), 'data:image/png;base64,iVBORw0KGgoAAAA=');
});

test('MS05 rates use count and total with weighted aggregation', () => {
  assert.equal(combinedRate([{ count: 2, total: 4, value: 0.5 }, { count: 7, total: 8, value: .875 }]), .75);
  assert.equal(combinedRate([null]), null);
});
