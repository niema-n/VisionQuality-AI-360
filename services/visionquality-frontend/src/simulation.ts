// Simulation of the webcam feed from a pack of local, authorised dataset images (no physical capture).
// Pure logic only: the browser part (decoding, canvas, captureStream) lives in inspection.tsx.

export const SIMULATION_BANNER = 'SIMULATION · images de datasets locaux diffusées comme un flux vidéo, aucune capture physique. '
  + 'Ne pas utiliser pour la qualification webcam.';
export const MAX_SIMULATION_FRAMES = 200;
export const FPS_RANGE = { min: 1, max: 15 };

export type SimulationEntry = { file: string; caption: string };
export type SimulationPack = { entries: SimulationEntry[]; manifest: boolean };

type ManifestImage = { file?: unknown; expected_class?: unknown; source?: unknown };

function describe(item: ManifestImage | undefined, file: string) {
  const klass = typeof item?.expected_class === 'string' ? ` · classe attendue : ${item.expected_class}` : '';
  const source = typeof item?.source === 'string' ? ` · ${item.source}` : '';
  return `${file}${klass}${source}`;
}

/** Order the image files by name and attach a caption from the manifest when it declares `"simulation": true`. */
export function buildPack(imageNames: string[], manifestText?: string): SimulationPack {
  if (!imageNames.length) throw new Error('Aucune image PNG ou JPEG dans la sélection.');
  if (imageNames.length > MAX_SIMULATION_FRAMES) throw new Error(`Au plus ${MAX_SIMULATION_FRAMES} images par pack de simulation.`);
  let described = new Map<string, ManifestImage>();
  let manifest = false;
  if (manifestText !== undefined) {
    const parsed = JSON.parse(manifestText) as { simulation?: unknown; images?: unknown };
    if (parsed.simulation !== true) throw new Error('Ce manifeste ne déclare pas « simulation: true » : pack refusé.');
    if (!Array.isArray(parsed.images)) throw new Error('Manifeste de simulation sans liste « images ».');
    described = new Map((parsed.images as ManifestImage[]).filter((item) => typeof item.file === 'string')
      .map((item) => [item.file as string, item]));
    manifest = true;
  }
  const entries = [...imageNames].sort((left, right) => left.localeCompare(right, 'en'))
    .map((file) => ({ file, caption: describe(described.get(file), file) }));
  return { entries, manifest };
}

export function clampFps(value: number) {
  return Number.isFinite(value) ? Math.min(FPS_RANGE.max, Math.max(FPS_RANGE.min, Math.round(value))) : 5;
}

/** Latency and rate summary of the replies received during a simulated run. */
export function summarize(roundTripsMs: number[], startedAt: number, endedAt: number) {
  const sorted = [...roundTripsMs].sort((left, right) => left - right);
  const at = (q: number) => sorted.length ? sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * q) - 1)] : null;
  const seconds = Math.max((endedAt - startedAt) / 1000, 1e-9);
  return { frames: sorted.length, fps: sorted.length / seconds, p50_ms: at(0.5), p95_ms: at(0.95), max_ms: at(1) };
}
