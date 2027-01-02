import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiError, message } from '../src/api.ts';
import { capabilities, originLabel, productChoices, productLabel } from '../src/catalogue.ts';
import type { Model, Product } from '../src/domain.ts';
import { savedRegions } from '../src/reviews.ts';
import { dropRateLabel } from '../src/tracking.ts';

const product = (code: string, over: Partial<Product> = {}): Product => ({ code, name: code, mode: 'experimental', origin: 'mvtec_ad', recognition: null, ...over });
const model = (over: Partial<Model>): Model => ({ id: 'm', name: 'n', version: 1, product: 'bottle', algorithm: 'patchcore', status: 'registered', fixture: false, sha256: 'a', evidence: {}, ...over });

test('QA fixtures are kept apart from business products in every selector', () => {
  const list = [product('qa_l15_0001', { origin: 'custom' }), product('bottle'), product('ceramic_cap', { origin: 'custom' }), product('screw', { mode: 'diagnostic' })];
  const choices = productChoices(list);
  assert.deepEqual(choices.business.map((item) => item.code), ['bottle', 'screw', 'ceramic_cap']);
  assert.deepEqual(choices.qualification.map((item) => item.code), ['qa_l15_0001']);
});

test('names and badges are French and a fixture is never presented as a product', () => {
  assert.equal(productLabel(product('metal_nut', { name: 'Metal Nut' })), 'Écrou métallique');
  assert.equal(productLabel(product('qa_l15_090cad34', { name: 'Produit QA L15' })), 'Fixture QA · l15_090cad34');
  assert.equal(productLabel(product('gasket', { name: 'Joint' })), 'Joint');
  assert.equal(originLabel(product('qa_l15_1', { origin: 'custom' })), 'Qualification (fixture QA)');
  assert.equal(originLabel(product('bottle')), 'MVTec AD');
  assert.equal(originLabel(product('ceramic_cap', { origin: 'custom' })), 'Personnalisée');
});

test('capabilities come from the registry and state the restrictions', () => {
  const deployed = capabilities(product('bottle'), [model({ status: 'deployed', version: 2 }), model({ status: 'registered', version: 1 })]);
  assert.match(deployed.anomaly, /Modèle déployé : patchcore v2/);
  assert.equal(deployed.recognition, false);
  assert.ok(deployed.restrictions.some((line) => /pas une conformité confirmée/.test(line)));
  assert.ok(deployed.restrictions.some((line) => /Reconnaissance automatique indisponible/.test(line)));
  const registered = capabilities(product('metal_nut'), [model({ product: 'metal_nut', status: 'approved' })]);
  assert.match(registered.anomaly, /1 version enregistrée, aucune déployée \(approved\)/);
  const screw = capabilities(product('screw', { mode: 'diagnostic' }), []);
  assert.match(screw.anomaly, /hors registre/);
  assert.ok(screw.restrictions[0].startsWith('NO-GO scientifique'));
  assert.match(capabilities(product('ceramic_cap', { origin: 'custom' }), []).anomaly, /Aucun modèle enregistré/);
  assert.match(capabilities(product('bottle'), undefined).anomaly, /non consultables/);
  const recognised = capabilities(product('bottle', { recognition: { centroid: [1] } }), []);
  assert.equal(recognised.recognition, true);
  assert.ok(!recognised.restrictions.some((line) => /Reconnaissance automatique indisponible/.test(line)));
  assert.ok(capabilities(product('qa_l15_1', { origin: 'custom' }), [model({ product: 'qa_l15_1', fixture: true })]).restrictions.some((line) => /hors exploitation/.test(line)));
});

test('the protection of evaluation images is explained without an internal code and without a bypass', () => {
  const text = message(new ApiError(422, 'evaluation_image_excluded'));
  assert.match(text, /jeu d’évaluation/);
  assert.match(text, /analysée, mais pas enregistrée/);
  assert.doesNotMatch(text, /evaluation_image_excluded/);
});

test('abandoned frames are given as a share of all frames received', () => {
  assert.equal(dropRateLabel(0, 0), '—');
  assert.equal(dropRateLabel(0, 40), '0 %');
  assert.equal(dropRateLabel(1, 3), '25 %');
  assert.match(dropRateLabel(292, 224), /^56,6\s?%$/);
});

test('stored review zones are read defensively', () => {
  assert.deepEqual(savedRegions(undefined), []);
  assert.deepEqual(savedRegions({ regions: 'x' }), []);
  const zones = savedRegions({ regions: [{ label: 'rayure', box: [0.1, 0.2, 0.3, 0.4] }, { label: 1, box: [0, 0, 1, 1] }, { label: 'hors', box: [0, 0, 2, 1] }, { label: 'court', box: [0, 1] }, null] });
  assert.deepEqual(zones, [{ label: 'rayure', box: [0.1, 0.2, 0.3, 0.4] }]);
});

test('video history: end reasons are in French and the abandoned share is computed on all frames received', async () => {
  const { droppedShare, endReasonLabel } = await import('../src/video.ts');
  assert.equal(endReasonLabel('client_end'), 'Arrêt demandé');
  assert.equal(endReasonLabel('inconnu'), 'inconnu');
  assert.equal(droppedShare({ frames_processed: 0, frames_dropped: 0 }), null);
  assert.equal(droppedShare({ frames_processed: 224, frames_dropped: 292 }), 292 * 100 / 516);
  assert.equal(droppedShare({ frames_processed: 40, frames_dropped: 0 }), 0);
});
