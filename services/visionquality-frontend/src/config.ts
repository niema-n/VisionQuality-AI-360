// Limits and cadence served by the portal container (VQ_* variables). The defaults match the service defaults.
export type RuntimeConfig = {
  image: { maxBytes: number; maxDimension: number; maxPixels: number };
  live: { intervalMs: number; maxWidth: number };
};

export const defaults: RuntimeConfig = {
  image: { maxBytes: 8 * 1024 ** 2, maxDimension: 4096, maxPixels: 4_194_304 },
  live: { intervalMs: 200, maxWidth: 640 },
};

export const config: RuntimeConfig = structuredClone(defaults);

function bounded(value: unknown, fallback: number, low: number, high: number) {
  return typeof value === 'number' && Number.isInteger(value) && value >= low && value <= high ? value : fallback;
}

export function parseConfig(raw: unknown): RuntimeConfig {
  const source = (raw ?? {}) as { image?: Record<string, unknown>; live?: Record<string, unknown> };
  return {
    image: {
      maxBytes: bounded(source.image?.maxBytes, defaults.image.maxBytes, 64 * 1024, 16 * 1024 ** 2),
      maxDimension: bounded(source.image?.maxDimension, defaults.image.maxDimension, 32, 4096),
      maxPixels: bounded(source.image?.maxPixels, defaults.image.maxPixels, 1024, 16_777_216),
    },
    live: {
      intervalMs: bounded(source.live?.intervalMs, defaults.live.intervalMs, 200, 10_000),
      maxWidth: bounded(source.live?.maxWidth, defaults.live.maxWidth, 160, 1280),
    },
  };
}

export async function loadConfig() {
  try {
    const response = await fetch('/runtime-config.json', { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(4000) });
    if (response.ok) Object.assign(config, parseConfig(await response.json()));
  } catch { /* The defaults stay in force. */ }
}

export const mebibytes = (bytes: number) => `${Math.round(bytes / 1024 ** 2 * 10) / 10} Mio`;
