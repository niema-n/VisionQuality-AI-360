import assert from 'node:assert/strict';
import test from 'node:test';
import { ApiError, Client } from '../src/api.ts';
import { defaults, parseConfig } from '../src/config.ts';

const refreshToken = (letter: string) => letter.repeat(43);
const account = { id: 'u', username: 'qa', role: 'admin', kind: 'user', disabled_at: null };

function install(handler: (url: string, init: RequestInit) => { status: number; body?: unknown }) {
  const store = new Map<string, string>();
  const calls: string[] = [];
  Object.assign(globalThis, {
    sessionStorage: { getItem: (key: string) => store.get(key) ?? null, setItem: (key: string, value: string) => void store.set(key, value),
      removeItem: (key: string) => void store.delete(key) },
    fetch: async (url: string, init: RequestInit = {}) => {
      calls.push(`${init.method ?? 'GET'} ${url}`);
      const { status, body } = handler(url, init);
      return new Response(status === 204 ? null : JSON.stringify(body ?? {}), { status });
    },
  });
  return { store, calls };
}

const pair = (access: string, refresh: string) => ({ access_token: access, refresh_token: refresh, expires_in: 300, refresh_expires_in: 3600 });

test('a login keeps refresh tokens for the tab and never stores an access token', async () => {
  const { store } = install((url) => url.endsWith('/auth/login') ? { status: 200, body: pair('ACCESS-SECRET', refreshToken('a')) }
    : { status: 200, body: { account, permissions: ['quality:read'] } });
  await new Client().login('qa', 'pw');
  const raw = store.get('vq360.session.v1')!;
  assert.ok(raw.includes(refreshToken('a')));
  assert.ok(!raw.includes('ACCESS-SECRET'));
  assert.deepEqual(Object.keys(JSON.parse(raw)).sort(), ['ms05', 'ms07']);
});

test('a reloaded tab resumes the session, rotating every refresh token before use', async () => {
  let rotation = 0;
  const { store, calls } = install((url, init) => {
    if (url.endsWith('/auth/refresh')) return { status: 200, body: pair(`access-${++rotation}`, refreshToken(String.fromCharCode(97 + rotation))) };
    assert.match(String((init.headers as Headers | undefined)?.get?.('Authorization') ?? ''), /^Bearer access-1$/);
    return { status: 200, body: { account, permissions: [] } };
  });
  const until = Date.now() + 60_000;
  store.set('vq360.session.v1', JSON.stringify({ ms07: { refresh: refreshToken('a'), until }, ms05: { refresh: refreshToken('z'), until } }));
  const profile = await new Client().restore();
  assert.equal(profile?.account.username, 'qa');
  assert.equal(calls.filter((call) => call.endsWith('/auth/refresh')).length, 2);
  const kept = JSON.parse(store.get('vq360.session.v1')!);
  assert.notEqual(kept.ms07.refresh, refreshToken('a'));
  assert.notEqual(kept.ms05.refresh, refreshToken('z'));
});

test('a refused refresh ends the session and forgets it', async () => {
  const { store } = install(() => ({ status: 401, body: { error: { code: 'unauthenticated' } } }));
  store.set('vq360.session.v1', JSON.stringify({ ms07: { refresh: refreshToken('a'), until: Date.now() + 60_000 } }));
  assert.equal(await new Client().restore(), undefined);
  assert.equal(store.has('vq360.session.v1'), false);
});

test('expired or malformed stored sessions are ignored without calling the authority', async () => {
  const { store, calls } = install(() => ({ status: 200, body: {} }));
  store.set('vq360.session.v1', JSON.stringify({ ms07: { refresh: refreshToken('a'), until: Date.now() - 1 } }));
  assert.equal(await new Client().restore(), undefined);
  store.set('vq360.session.v1', JSON.stringify({ ms07: { refresh: 'short', until: Date.now() + 60_000 } }));
  assert.equal(await new Client().restore(), undefined);
  store.set('vq360.session.v1', '{not json');
  assert.equal(await new Client().restore(), undefined);
  assert.deepEqual(calls, []);
});

test('logging out forgets the stored session before any network call returns', async () => {
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => { release = resolve; });
  const { store } = install((url) => url.endsWith('/auth/login') ? { status: 200, body: pair('a', refreshToken('a')) }
    : { status: 200, body: { account, permissions: ['quality:read'] } });
  const client = new Client();
  await client.login('qa', 'pw');
  assert.ok(store.has('vq360.session.v1'));
  const previous = globalThis.fetch;
  globalThis.fetch = (async (...args: Parameters<typeof fetch>) => { await gate; return previous(...args); }) as typeof fetch;
  const closing = client.logout();
  assert.equal(store.has('vq360.session.v1'), false);
  release();
  await closing;
  assert.equal(store.has('vq360.session.v1'), false);
});

test('a wrong password at login is reported as rejected credentials, not as an expired session', async () => {
  install(() => ({ status: 401, body: { error: { code: 'unauthenticated' } } }));
  await assert.rejects(new Client().login('qa', 'bad'), /Identifiant ou mot de passe incorrect/);
  assert.ok(!(await new Client().login('qa', 'bad').catch((error: unknown) => error) instanceof ApiError));
});

test('runtime limits outside the safe range fall back to the defaults', () => {
  assert.deepEqual(parseConfig(undefined), defaults);
  assert.equal(parseConfig({ image: { maxBytes: 4 * 1024 ** 2 } }).image.maxBytes, 4 * 1024 ** 2);
  assert.equal(parseConfig({ image: { maxBytes: 10 ** 12, maxDimension: 'wide' } }).image.maxBytes, defaults.image.maxBytes);
  assert.equal(parseConfig({ live: { intervalMs: 5 } }).live.intervalMs, defaults.live.intervalMs);
});
