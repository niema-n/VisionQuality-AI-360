import assert from 'node:assert/strict';
import test from 'node:test';
import { calibratedOn, curvePoints, FEATURE_FR, featureLabel, interval, MEANING_FR, MONITORING_FR, MONITORING_STATUS_FR, NON_PROMOTION_FR, nonPromotionText, PREDICTIVE_NOTICE, reasonLabel, referenceHeadline,
  RUN_STATUS_FR, shapBars, SIMULATION_NOTICE, yesNo, type Reference } from '../src/predictive.ts';

const reference = (over: Partial<Reference> = {}): Reference => ({
  origin: 'operational', product: 'bottle', status: 'abstained', abstention_reasons: ['history_too_short', 'window_too_small'], signal: null,
  flag_rate_24h: null, qualified: false, promotable: false, experimental: true, automatic_action: 'none', meaning: 'x',
  rule: { id: 'B2', feature: 'flag_rate_24h', threshold: 0.36, calibrated_on: 'synthetic validation split only' },
  eligibility: { window_inspections: 4, required_window_inspections: 20, history_days: 3, required_history_days: 14, production_source: true, product_allowed: true },
  ...over,
});

test('an abstention names every reason and never reads as a result', () => {
  const headline = referenceHeadline(reference());
  assert.match(headline.title, /Abstention/);
  assert.match(headline.detail, /Historique trop court/);
  assert.match(headline.detail, /Trop peu d’inspections/);
});

test('a computed reference stays unqualified and never claims conformity', () => {
  for (const signal of ['above_rule_threshold', 'below_rule_threshold'] as const) {
    const headline = referenceHeadline(reference({ status: 'reference_computed', abstention_reasons: [], signal, flag_rate_24h: 0.4 }));
    assert.doesNotMatch(headline.title, /conforme|OK|bon/i);
    assert.match(headline.detail, /non qualifiée/);
    assert.match(headline.detail, /synthétiques/);
  }
  assert.match(referenceHeadline(reference({ status: 'reference_computed', abstention_reasons: [], signal: 'below_rule_threshold', flag_rate_24h: 0.1 })).title, /sous le seuil/);
});

test('every abstention reason has a readable label, unknown ones degrade gracefully', () => {
  for (const code of ['history_too_short', 'window_too_small', 'not_production_source', 'screw_predictive_no_go', 'no_inspections']) {
    assert.doesNotMatch(reasonLabel(code), /_/);
  }
  assert.equal(reasonLabel('some_new_reason'), 'some new reason');
});

test('simulation and experimental notices are explicit', () => {
  assert.match(SIMULATION_NOTICE, /SIMULATION/);
  assert.match(SIMULATION_NOTICE, /synthétiques/);
  assert.match(PREDICTIVE_NOTICE, /aucune promotion/);
  assert.match(PREDICTIVE_NOTICE, /jamais/);
});

test('curve points are clamped to the chart box and SHAP bars are scaled to the strongest feature', () => {
  assert.equal(curvePoints([0, 0.5, 1.4], [1, 0.5, -0.2], 100, 50), '0.0,0.0 50.0,25.0 100.0,50.0');
  assert.equal(curvePoints([0.1], [0.1, 0.2]), '22.0,108.0');
  const bars = shapBars({ a: 0.2, b: 0.4, c: 0.1 }, 2);
  assert.deepEqual(bars.map((bar) => bar.name), ['b', 'a']);
  assert.equal(bars[0].share, 1);
  assert.equal(bars[1].share, 0.5);
  assert.equal(interval([-0.1, 0.081]), '[-0.10 ; 0.08]');
  assert.equal(interval(undefined), '—');
});

test('the interface owns the language: every API text has a French counterpart and unknown ones degrade gracefully', () => {
  for (const code of ['no_gain_over_baseline', 'brier_not_better', 'selection_overfit', 'synthetic_only', 'unstable', 'scientific_no_go']) {
    assert.ok(NON_PROMOTION_FR[code], code);
    assert.equal(nonPromotionText({ code, text: 'English fallback' }), NON_PROMOTION_FR[code]);
  }
  assert.equal(nonPromotionText({ code: 'brand_new', text: 'English fallback' }), 'English fallback');
  assert.equal(Object.keys(FEATURE_FR).length, 31);
  assert.equal(featureLabel('margin_std_72h'), 'Écart-type de la marge 72 h');
  assert.equal(featureLabel('unknown_feature_x'), 'unknown feature x');
  assert.equal(calibratedOn('synthetic validation split only'), 'validation synthétique uniquement');
  assert.equal(MONITORING_STATUS_FR.insufficient_data, 'Données insuffisantes');
  assert.equal(RUN_STATUS_FR.FINISHED, 'Terminé');
  assert.deepEqual([yesNo('false'), yesNo('true'), yesNo(undefined)], ['Non', 'Oui', '—']);
  for (const text of [MEANING_FR, MONITORING_FR, ...Object.values(NON_PROMOTION_FR)]) {
    assert.doesNotMatch(text, /\b(the|is|not|and|of)\b/i, text);
  }
});
