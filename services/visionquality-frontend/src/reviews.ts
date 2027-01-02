// CORR.5: read-only helpers for stored human reviews.

type SavedRegion = { label: string; box: [number, number, number, number] };
/** Regions of a stored review payload, read defensively: anything that is not a label and four numbers in [0, 1] is ignored. */
export function savedRegions(payload: Record<string, unknown> | undefined): SavedRegion[] {
  const list = Array.isArray(payload?.regions) ? payload.regions as unknown[] : [];
  return list.flatMap((item) => {
    const entry = item as { label?: unknown; box?: unknown } | null;
    const box = Array.isArray(entry?.box) ? entry.box as unknown[] : [];
    return typeof entry?.label === 'string' && box.length === 4 && box.every((n) => typeof n === 'number' && n >= 0 && n <= 1) ? [{ label: entry.label, box: box as SavedRegion['box'] }] : [];
  });
}
