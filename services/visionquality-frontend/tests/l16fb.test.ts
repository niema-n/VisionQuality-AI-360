import assert from 'node:assert/strict';
import test from 'node:test';
import { groupProducts, isQualificationProduct, modeLabel } from '../src/catalogue.ts';
import { datasetTitle, frDecimal, keyLabel, roleLabel, valueLabel } from '../src/labels.ts';
import { HISTORY_PAGE_SIZE, closedRefusedText, historyQuery, liveErrorText, pageOf, shortId } from '../src/video.ts';

test('history query asks for one extra row and the right offset', () => {
  assert.equal(historyQuery(0, 'all'), `limit=${HISTORY_PAGE_SIZE + 1}&offset=0`);
  assert.equal(historyQuery(2, 'simulation'), `limit=${HISTORY_PAGE_SIZE + 1}&offset=${2 * HISTORY_PAGE_SIZE}&origin=simulation`);
  assert.equal(historyQuery(-3, 'physical_unverified', 5), 'limit=6&offset=0&origin=physical_unverified');
});

test('pageOf keeps one page and reports a next page only when a row was left over', () => {
  const eleven = Array.from({ length: 11 }, (_, index) => index);
  assert.deepEqual(pageOf(eleven), { rows: eleven.slice(0, 10), hasNext: true });
  assert.deepEqual(pageOf(eleven.slice(0, 10)), { rows: eleven.slice(0, 10), hasNext: false });
  assert.deepEqual(pageOf([]), { rows: [], hasNext: false });
});

test('short ids stay unambiguous enough to read and the full id is kept for copying', () => {
  assert.equal(shortId('4a457b312e591a31'), '4a457b31');
});

test('saturation errors are explained, other codes keep their code', () => {
  assert.match(liveErrorText('analysis_capacity_reached'), /Capacité d’analyse atteinte/);
  assert.match(liveErrorText('stream_capacity_reached'), /flux simultanés/);
  assert.equal(liveErrorText('boom'), 'MS02 · boom');
  assert.equal(liveErrorText(undefined), 'MS02 · flux interrompu');
  assert.match(closedRefusedText, /nombre maximal de flux/);
});

test('catalogue groups follow origin and the qualification prefix, never invent a status', () => {
  const product = (code: string, origin: string, mode = 'experimental') => ({ code, name: code, mode, origin });
  const groups = groupProducts([product('bottle', 'mvtec_ad'), product('screw', 'mvtec_ad', 'diagnostic'), product('ceramic_cap', 'custom'), product('qa_l15_1', 'custom'), product('qa_l15_2', 'mvtec_ad')]);
  assert.deepEqual(groups.industrial.map((item) => item.code), ['bottle', 'screw']);
  assert.deepEqual(groups.custom.map((item) => item.code), ['ceramic_cap']);
  assert.deepEqual(groups.qualification.map((item) => item.code), ['qa_l15_1', 'qa_l15_2']);
  assert.equal(isQualificationProduct({ code: 'qa_x' }), true);
  assert.equal(modeLabel('diagnostic'), 'Diagnostic · NO-GO');
  assert.equal(modeLabel('experimental'), 'Expérimental');
});

test('labels translate known keys, humanise the others and never turn a value into a conformity claim', () => {
  assert.equal(keyLabel('observed_days'), 'Jours observés');
  assert.equal(keyLabel('something_new'), 'Something new');
  assert.equal(valueLabel('insufficient_data'), 'Données insuffisantes');
  assert.equal(valueLabel('ok'), 'ok');
  assert.equal(roleLabel('quality_manager'), 'Responsable qualité');
  assert.equal(roleLabel('custom_role'), 'Custom role');
  assert.equal(frDecimal('0.164 [0.10 ; 0.26]'), '0,164 [0,10 ; 0,26]');
});

test('data studio titles distinguish the three MVTec categories', () => {
  assert.equal(datasetTitle({ dataset_name: 'mvtec_ad', product_category: 'bottle' }), 'mvtec_ad · bottle');
  assert.equal(datasetTitle({ dataset_name: 'vq360_synthetic', product_category: 'vq360_synthetic' }), 'vq360_synthetic');
  assert.equal(datasetTitle({ dataset_name: 'x', product_category: '' }), 'x');
});

test('statuts ML Studio traduits', () => {
  assert.equal(valueLabel('evaluated'), 'Évalué');
  assert.equal(valueLabel('deployed'), 'Déployé');
  assert.equal(valueLabel('rollback'), 'Retour arrière');
});

test('libellés clés de prévision', () => {
  assert.equal(keyLabel('training_through'), 'Entraînement jusqu’au');
  assert.equal(valueLabel('rolling_origin'), 'Origine glissante');
});
