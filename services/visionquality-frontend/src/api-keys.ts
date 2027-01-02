/** API keys of the MS07 technical identities: lifecycle state and the one-time secret handed to the operator. */
export type KeyRow = { id: string; revoked_at: string | null; expires_at: string };
export type IssuedKey = { secret: string; prefix: string; expires_at: string; kind: 'created' | 'rotated' };
export type KeyState = 'active' | 'revoked' | 'expired';

export function keyState(key: KeyRow, now = Date.now()): KeyState {
  if (key.revoked_at) return 'revoked';
  return Date.parse(key.expires_at) <= now ? 'expired' : 'active';
}

export const KEY_STATE_LABEL: Record<KeyState, string> = { active: 'Active', revoked: 'Révoquée', expired: 'Expirée' };

export function daysLeft(expires: string, now = Date.now()): number {
  return Math.max(0, Math.ceil((Date.parse(expires) - now) / 86_400_000));
}

/** Scopes offered for a technical identity: exactly the ones it holds (the server refuses any other). */
export function offeredScopes(account: { service_scopes?: string[] | null; disabled_at: string | null }): string[] {
  return account.disabled_at ? [] : [...(account.service_scopes ?? [])].sort();
}

export function validLifetime(days: number): boolean {
  return Number.isInteger(days) && days >= 1 && days <= 90;
}
