export type Service = 'ms01' | 'ms02' | 'ms03' | 'ms04' | 'ms05' | 'ms06' | 'ms07';
export type Profile = { account: Account; permissions: string[] };
export type Account = { id: string; username: string; role: string | null; kind: string; disabled_at: string | null;
  service_scopes?: string[] | null };
export type Session = { id: string; audience: string; expires_at: string; revoked_at: string | null };
type Pair = { access_token: string; refresh_token: string; expires_in: number; refresh_expires_in?: number };
type Credential = Pair & { deadline: number; until: number };

// Only the single-use refresh tokens survive a page reload, and only for the lifetime of the tab
// (sessionStorage). Access tokens stay in memory. Every rotation is written before the new token is used.
const STORAGE_KEY = 'vq360.session.v1';
const REFRESH_FORMAT = /^[A-Za-z0-9_-]{43}$/;
type Stored = Partial<Record<Service, { refresh: string; until: number }>>;

const scopes: Record<Exclude<Service, 'ms07'>, string> = {
  ms01: 'inspections:', ms02: 'inspections:', ms03: 'datasets:', ms04: 'models:',
  ms05: 'quality:', ms06: 'diagnostics:',
};

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string) { super(code); this.status = status; this.code = code; }
}

const codes: Record<string, string> = {
  archive_limits: 'L’archive dépasse le nombre d’images ou le volume autorisé.',
  unexpected_member: 'L’archive contient un fichier inattendu, trop volumineux ou mal placé.',
  duplicate_member: 'Deux fichiers portent le même nom une fois convertis en PNG.',
  image_decode: 'Une image est illisible.',
  image_dimensions: 'Une image dépasse les dimensions autorisées.',
  image_too_large: 'Une image dépasse la taille autorisée après conversion en PNG.',
  archive_too_large: 'L’archive dépasse la taille autorisée.',
  intake_busy: 'Un import est déjà en cours. Réessayez dans un instant.',
  // CORR.3: the protection is kept; the message says what it means for the user instead of an internal code.
  evaluation_image_excluded: 'Cette image appartient au jeu d’évaluation du modèle : elle peut être analysée, mais pas enregistrée dans l’historique. '
    + 'L’enregistrer la rendrait candidate à la révision puis à l’entraînement, et l’évaluation ne serait plus indépendante. Utilisez une autre image pour l’historique.',
};

const friendly: Record<number, string> = {
  401: 'Connexion expirée. Reconnectez-vous pour poursuivre.',
  403: 'Cette action est réservée à un rôle habilité.',
  404: 'Cette ressource est indisponible ou hors de votre périmètre.',
  409: 'L’opération est en conflit avec l’état actuel. Actualisez les données.',
  422: 'La demande contient des valeurs non conformes.',
  429: 'Le service est occupé. Réessayez dans quelques instants.',
  503: 'Le service est momentanément indisponible.',
};

export function message(error: unknown) {
  if (error instanceof ApiError && codes[error.code]) return codes[error.code];
  if (error instanceof ApiError) return `${friendly[error.status] ?? 'La demande a échoué.'} (${error.code})`;
  if (error instanceof DOMException && error.name === 'AbortError') return 'Attente interrompue.';
  return error instanceof Error ? error.message : 'La demande a échoué.';
}

export const json = (value: unknown): RequestInit => ({
  method: 'POST', body: JSON.stringify(value), headers: { 'Content-Type': 'application/json' },
});

async function checked(response: Response): Promise<Response> {
  if (response.ok) return response;
  const problem = await response.json().catch(() => null);
  const code = [problem?.code, problem?.error?.code, problem?.detail].find(
    (value): value is string => typeof value === 'string' && value.length < 120,
  );
  throw new ApiError(response.status, code ?? `HTTP ${response.status}`);
}

async function authPost(path: string, payload: object): Promise<Pair> {
  const reply = await fetch(`/ms07/v1/auth/${path}`, {
    ...json(payload), redirect: 'error', signal: AbortSignal.timeout(12_000),
  });
  // A 401 at login means rejected credentials, not an expired session.
  if (path === 'login' && reply.status === 401) throw new Error('Identifiant ou mot de passe incorrect.');
  const response = await checked(reply);
  return response.json() as Promise<Pair>;
}

export class Client {
  private tokens = new Map<Service, Credential>();
  private refreshing = new Map<Service, Promise<Credential>>();
  private generation = 0;
  private closing = false;

  private remember(service: Service, pair: Pair) {
    const credential = { ...pair, deadline: Date.now() + pair.expires_in * 1000,
      until: Date.now() + (pair.refresh_expires_in ?? 0) * 1000 };
    this.tokens.set(service, credential);
    this.persist();
    return credential;
  }

  private persist() {
    if (this.closing) return;
    try {
      const data: Stored = {};
      for (const [service, credential] of this.tokens) data[service] = { refresh: credential.refresh_token, until: credential.until };
      if (this.tokens.size) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(data));
      else sessionStorage.removeItem(STORAGE_KEY);
    } catch { /* Storage can be unavailable. The session then simply does not survive a reload. */ }
  }

  /** Resume the session of this tab after a reload. Any refusal ends the session instead of retrying. */
  async restore(): Promise<Profile | undefined> {
    let stored: Stored = {};
    try { stored = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? '{}') as Stored; } catch { stored = {}; }
    const services = (Object.keys(stored) as Service[]).filter((service) => {
      const entry = stored[service];
      return (service === 'ms07' || service in scopes) && typeof entry?.refresh === 'string'
        && REFRESH_FORMAT.test(entry.refresh) && typeof entry.until === 'number' && entry.until > Date.now();
    });
    if (!services.includes('ms07')) { this.clear(); return undefined; }
    this.clear(false);
    for (const service of services) {
      const entry = stored[service]!;
      this.tokens.set(service, { access_token: '', refresh_token: entry.refresh, expires_in: 0, deadline: 0, until: entry.until });
    }
    try {
      const profile = await this.get<Profile>('ms07', '/v1/auth/profile');
      for (const service of services.filter((name) => name !== 'ms07')) await this.token(service);
      return profile;
    } catch {
      this.clear();
      return undefined;
    }
  }

  async login(username: string, password: string): Promise<Profile> {
    this.clear();
    try {
      this.remember('ms07', await authPost('login', { username, password, audience: 'vq360-ms07' }));
      const profile = await this.get<Profile>('ms07', '/v1/auth/profile');
      for (const service of Object.keys(scopes) as (keyof typeof scopes)[]) {
        if (profile.permissions.some((permission) => permission.startsWith(scopes[service]))) {
          this.remember(service, await authPost('login', { username, password, audience: `vq360-${service}` }));
        }
      }
      return profile;
    } catch (error) {
      await this.logout();
      throw error;
    }
  }

  async token(service: Service): Promise<string> {
    const credential = this.tokens.get(service);
    if (!credential) throw new ApiError(403, 'audience_absente');
    if (credential.deadline - Date.now() > 12_000) return credential.access_token;
    const inFlight = this.refreshing.get(service);
    if (inFlight) return (await inFlight).access_token;
    const generation = this.generation;
    const renewal = authPost('refresh', { refresh_token: credential.refresh_token }).then((pair) => {
      if (generation !== this.generation || this.tokens.get(service) !== credential) {
        throw new ApiError(401, 'session_interrompue');
      }
      return this.remember(service, pair);
    });
    this.refreshing.set(service, renewal);
    try { return (await renewal).access_token; }
    finally { if (this.refreshing.get(service) === renewal) this.refreshing.delete(service); }
  }

  /** A token minted NOW by MS07 (never the cached one): MS07 refuses it when the session was revoked. Used to renew a long-lived stream. */
  async freshToken(service: Service): Promise<string> {
    const credential = this.tokens.get(service);
    if (!credential) throw new ApiError(403, 'audience_absente');
    const inFlight = this.refreshing.get(service);
    if (inFlight && credential.deadline - Date.now() <= 12_000) return (await inFlight).access_token;
    const generation = this.generation;
    const renewal = authPost('refresh', { refresh_token: credential.refresh_token }).then((pair) => {
      if (generation !== this.generation || this.tokens.get(service) !== credential) throw new ApiError(401, 'session_interrompue');
      return this.remember(service, pair);
    });
    this.refreshing.set(service, renewal);
    try { return (await renewal).access_token; }
    finally { if (this.refreshing.get(service) === renewal) this.refreshing.delete(service); }
  }

  clear(forget = true) {
    this.generation++;
    this.tokens.clear();
    this.refreshing.clear();
    this.closing = false;
    if (forget) this.persist();
  }

  async logout() {
    const generation = this.generation;
    const credentials = [...this.tokens];
    // Forget the stored refresh tokens first: a reload or an outage must never resume a closed session.
    this.closing = true;
    try { sessionStorage.removeItem(STORAGE_KEY); } catch { /* nothing stored */ }
    try {
      if (!this.tokens.has('ms07')) return;
      const headers = { Authorization: `Bearer ${await this.token('ms07')}` };
      const sessions = credentials.filter(([service]) => service !== 'ms07')
        .flatMap(([, pair]) => {
          try {
            const payload = pair.access_token.split('.')[1].replaceAll('-', '+').replaceAll('_', '/');
            const { sid } = JSON.parse(atob(payload)) as { sid?: string };
            return sid && /^[0-9a-f-]{36}$/.test(sid) ? [sid] : [];
          } catch { return []; }
        });
      const options = { headers, redirect: 'error' as const, signal: AbortSignal.timeout(5000) };
      await Promise.allSettled(sessions.map((id) => fetch(`/ms07/v1/sessions/${id}`, { ...options, method: 'DELETE' })));
      await fetch('/ms07/v1/auth/logout', { ...options, method: 'POST' });
    } catch { /* Local credentials are cleared even during an authority outage. */ }
    finally { if (generation === this.generation) this.clear(); }
  }

  async response(service: Service, path: string, init: RequestInit = {}) {
    if (!path.startsWith('/') || path.startsWith('//') || path.includes('\u005c')) throw new Error('Chemin API invalide.');
    const headers = new Headers(init.headers);
    headers.set('Authorization', `Bearer ${await this.token(service)}`);
    return checked(await fetch(`/${service}${path}`, { ...init, headers, redirect: 'error' }));
  }

  async get<T>(service: Service, path: string, init: RequestInit = {}): Promise<T> {
    const response = await this.response(service, path, init);
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }

  async studio<T>(service: 'ms03' | 'ms04', path: 'releases' | 'trainings' | 'limits', init: RequestInit = {}, query?: URLSearchParams): Promise<T> {
    const headers = new Headers(init.headers);
    headers.set('Authorization', `Bearer ${await this.token(service)}`);
    headers.set('X-MS07-Authorization', `Bearer ${await this.token('ms07')}`);
    const response = await checked(await fetch(`/studio/v1/${path}${query ? `?${query}` : ''}`, {
      ...init, headers, redirect: 'error',
    }));
    return response.json() as Promise<T>;
  }

  async delegated(serviceList: Service[]) {
    const pairs = await Promise.allSettled(serviceList.filter((s) => this.tokens.has(s))
      .map(async (service) => [`X-${service.toUpperCase()}-Authorization`, `Bearer ${await this.token(service)}`]));
    return Object.fromEntries(pairs.flatMap((pair) => pair.status === 'fulfilled' ? [pair.value] : [])) as Record<string, string>;
  }
}
