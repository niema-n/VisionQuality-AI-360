/** Permission matrix of the MS07 roles: one row per permission, grouped by domain, one column per role. */
export type MatrixRow = { permission: string; action: string; has: boolean[] };
export type MatrixGroup = { domain: string; rows: MatrixRow[] };
export type Matrix = { roles: string[]; groups: MatrixGroup[]; total: number };

const ORDER = ['admin', 'quality_manager', 'ml_engineer', 'data_engineer', 'operator', 'viewer'];

export function permissionMatrix(roles: Record<string, string[]>): Matrix {
  const names = Object.keys(roles).sort((a, b) => {
    const left = ORDER.indexOf(a), right = ORDER.indexOf(b);
    return (left < 0 ? ORDER.length : left) - (right < 0 ? ORDER.length : right) || a.localeCompare(b);
  });
  const all = [...new Set(Object.values(roles).flat())].sort();
  const groups = new Map<string, MatrixRow[]>();
  for (const permission of all) {
    const [domain, ...rest] = permission.split(':');
    const rows = groups.get(domain) ?? [];
    rows.push({ permission, action: rest.join(':') || domain, has: names.map((name) => roles[name].includes(permission)) });
    groups.set(domain, rows);
  }
  return { roles: names, groups: [...groups].map(([domain, rows]) => ({ domain, rows })), total: all.length };
}
