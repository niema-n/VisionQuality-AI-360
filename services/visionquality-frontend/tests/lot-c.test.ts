import assert from 'node:assert/strict';
import { test } from 'node:test';
import { limitationLabel, paragraphs, statusLabel } from '../src/assistant-text.ts';

test('known limitation codes are written in French and unknown ones stay readable', () => {
  assert.match(limitationLabel('source_unavailable'), /indisponible/);
  assert.equal(limitationLabel('new_code_x'), 'Limite signalée par le service : new code x.');
});

test('paragraphs split on blank lines and drop empty ones', () => {
  assert.deepEqual(paragraphs('Un.\n\n\nDeux.\n\n  \nTrois.'), ['Un.', 'Deux.', 'Trois.']);
  assert.deepEqual(paragraphs(''), []);
});

test('an abstention is never shown as a sourced answer', () => {
  assert.equal(statusLabel('abstention').tone, 'amber');
  assert.equal(statusLabel('evidence').text, 'Réponse sourcée');
  assert.equal(statusLabel('observation').tone, 'neutral');
});

import { permissionMatrix } from '../src/rbac.ts';

test('the permission matrix groups by domain and orders the roles from most to least privileged', () => {
  const matrix = permissionMatrix({ viewer: ['quality:read'], admin: ['users:manage', 'quality:read', 'quality:write'], custom: [] });
  assert.deepEqual(matrix.roles, ['admin', 'viewer', 'custom']);
  assert.equal(matrix.total, 3);
  const quality = matrix.groups.find((group) => group.domain === 'quality');
  assert.deepEqual(quality?.rows.map((row) => [row.action, ...row.has]), [['read', true, true, false], ['write', true, false, false]]);
});

import { PROVENANCE_RESERVE } from '../src/notes.ts';

test('the provenance reserve states the limits without claiming conformity or deleting data', () => {
  const text = PROVENANCE_RESERVE.points.join(' ');
  assert.match(text, /sans marqueur de source/);
  assert.match(text, /Aucune donnée n’a été supprimée/);
  assert.match(text, /jamais une conformité confirmée/);
});

import { daysLeft, keyState, offeredScopes, validLifetime } from '../src/api-keys.ts';

test('an API key is active until revoked or expired, and the offered scopes are exactly the identity ones', () => {
  const now = Date.parse('2027-01-02T00:00:00Z');
  assert.equal(keyState({ id: 'a', revoked_at: null, expires_at: '2027-01-10T00:00:00Z' }, now), 'active');
  assert.equal(keyState({ id: 'a', revoked_at: null, expires_at: '2027-01-01T00:00:00Z' }, now), 'expired');
  assert.equal(keyState({ id: 'a', revoked_at: '2027-01-01T00:00:00Z', expires_at: '2027-01-10T00:00:00Z' }, now), 'revoked');
  assert.equal(daysLeft('2027-01-10T00:00:00Z', now), 8);
  assert.deepEqual(offeredScopes({ service_scopes: ['b:x', 'a:y'], disabled_at: null }), ['a:y', 'b:x']);
  assert.deepEqual(offeredScopes({ service_scopes: ['a:y'], disabled_at: '2027-01-01' }), []);
  assert.equal(validLifetime(0), false); assert.equal(validLifetime(91), false); assert.equal(validLifetime(30), true);
});
