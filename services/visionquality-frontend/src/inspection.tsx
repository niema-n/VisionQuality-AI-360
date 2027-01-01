import { Boxes, Camera, FileImage, Film, Play, Radio, Route, ScanLine, Square, Upload } from 'lucide-react';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ApiError, message, type Client } from './api';
import { config, mebibytes } from './config';
import { cleanName, count, outcome, pngUrl, type Analysis, type Inspection, type Product, type Recognition } from './domain';
import { CLASS_COLOURS, CLASS_LABELS, DETECTION_LIMITS, DETECTION_NOTICE, boxPercent, classCounts, confidenceLabel, containedRect, parseDetectionReply, type DetectionReply } from './detection';
import { FPS_RANGE, SIMULATION_BANNER, buildPack, clampFps } from './simulation';
import { REAUTH_EVERY_MS, TARGET_FPS, TRACKING_NOTICE, TRACKING_PATH, TRACKING_SIMULATION_NOTICE, adaptFps, endMessage, handshake, nextDelay, parseTrackingReply, percentile, renewalMessage, rollingFps, routeText, statusText, trackLabel, type TrackingReply } from './tracking';
import { VIDEO_PATH, closedRefusedText, liveErrorText, persistBody } from './video';
import { VideoHistory } from './video-history';
import { useResource, useWorkspace } from './state';
import { Badge, DataTree, Heading, Panel, Status } from './ui';

function canvasBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => canvas.toBlob((blob) => blob ? resolve(blob) : reject(new Error('Image illisible.')), 'image/png'));
}

export async function normalizeImage(file: File): Promise<Blob> {
  const { maxBytes, maxDimension, maxPixels } = config.image;
  if (!['image/png', 'image/jpeg'].includes(file.type) || file.size > maxBytes) {
    throw new Error(`Sélectionnez une image PNG ou JPEG de ${mebibytes(maxBytes)} au maximum.`);
  }
  const decoded = await createImageBitmap(file);
  try {
    if (decoded.width > maxDimension || decoded.height > maxDimension || decoded.width * decoded.height > maxPixels) {
      throw new Error(`Dimensions hors limite : ${maxDimension} px par côté et ${count(Math.round(maxPixels / 1e6 * 10) / 10)} Mpx au maximum.`);
    }
    if (file.type === 'image/png') {
      const header = new Uint8Array(await file.slice(0, 26).arrayBuffer());
      if (header[24] === 8 && (header[25] === 0 || header[25] === 2)) return file;
    }
    const canvas = document.createElement('canvas');
    canvas.width = decoded.width; canvas.height = decoded.height;
    canvas.getContext('2d', { alpha: false })?.drawImage(decoded, 0, 0);
    const converted = await canvasBlob(canvas);
    if (converted.size > maxBytes) throw new Error(`Une fois convertie en PNG, l’image dépasse ${mebibytes(maxBytes)}. Réduisez sa résolution.`);
    return converted;
  } finally { decoded.close(); }
}

function objectUrl(blob?: Blob) {
  return blob ? URL.createObjectURL(blob) : undefined;
}

export function AnalysisView({ analysis }: { analysis: Analysis }) {
  const heatmap = analysis.heatmap_png_base64 ? pngUrl(analysis.heatmap_png_base64) : undefined;
  const mask = analysis.mask_png_base64 ? pngUrl(analysis.mask_png_base64) : undefined;
  const reviewed = analysis.product === 'screw' || analysis.decision === 'human_review_required';
  return <div className="stack compact">
    <div className="flex flex-wrap items-center gap-2"><Badge tone={reviewed || analysis.above_threshold ? 'amber' : 'green'}>{outcome(analysis)}</Badge>
      <Badge>{analysis.product}</Badge><Badge>{analysis.qualification === 'predictive_no_go' ? 'NO-GO scientifique' : 'Expérimental'}</Badge></div>
    <div className="mini-metrics"><div><span>Score expérimental</span><strong>{analysis.raw_score?.toFixed(4) ?? '—'}</strong></div>
      <div><span>Seuil</span><strong>{analysis.image_threshold?.toFixed(4) ?? '—'}</strong></div>
      <div><span>Inférence</span><strong>{count(analysis.inference_ms)} ms</strong></div></div>
    <p className="muted">{cleanName(analysis.model)} · version {analysis.registry_version ?? 'gelée'} · sévérité {analysis.business_severity === 'undetermined' ? 'indéterminée' : analysis.business_severity}</p>
    <p className="inline-note" data-testid="analysis-limits">Limites connues : le score est sensible au flou et à l’éclairage (des variantes floues, sombres ou claires de pièces saines ont été signalées). Un score sous le seuil n’est pas une conformité.</p>
    <div className="inspection-visuals">
      {heatmap && <figure><img src={heatmap} alt="Carte thermique calculée par MS02" /><figcaption>Heatmap MS02</figcaption></figure>}
      {mask && <figure><img src={mask} alt="Masque expérimental calculé par MS02" /><figcaption>Masque expérimental</figcaption></figure>}
      {!mask && <span className="inline-note">Masque non disponible pour ce résultat.</span>}
    </div>
  </div>;
}

async function recognize(client: Client, png: Blob) {
  return client.get<Recognition>('ms02', '/v1/recognitions', { method: 'POST', body: png, headers: { 'Content-Type': 'image/png' } });
}

export function ImageInspection() {
  const { client, can, source } = useWorkspace();
  const products = useResource(can('models:read') ? 'inspection-products' : null, (signal) => client.get<Product[]>('ms04', '/v1/products', { signal }));
  const [file, setFile] = useState<File>();
  const [url, setUrl] = useState<string>();
  const [selected, select] = useState('');
  const [analysis, setAnalysis] = useState<Analysis>();
  const [identification, setIdentification] = useState<Recognition>();
  const [persisted, setPersisted] = useState<Inspection>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const png = useRef<Blob | undefined>(undefined);
  useEffect(() => {
    const next = objectUrl(file); setUrl(next);
    return () => { if (next) URL.revokeObjectURL(next); };
  }, [file]);
  async function run(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    setBusy(true); setError(''); setAnalysis(undefined); setPersisted(undefined); setIdentification(undefined);
    try {
      png.current = await normalizeImage(file);
      const guess = selected ? undefined : await recognize(client, png.current);
      setIdentification(guess);
      const product = selected || guess?.product;
      if (!product) return;
      setAnalysis(await client.get<Analysis>('ms02', `/v1/products/${encodeURIComponent(product)}/analyses?visuals=true`,
        { method: 'POST', body: png.current, headers: { 'Content-Type': 'image/png' } }));
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  async function persist() {
    if (!png.current || !analysis) return;
    setBusy(true); setError('');
    try {
      const key = await crypto.subtle.digest('SHA-256', await new Blob([source, '/', analysis.product, '/', png.current]).arrayBuffer());
      const digest = Array.from(new Uint8Array(key), (byte) => byte.toString(16).padStart(2, '0')).join('');
      const query = new URLSearchParams({ product: analysis.product, source });
      setPersisted(await client.get<Inspection>('ms01', `/v1/inspections?${query}`, { method: 'POST', body: png.current,
        headers: { 'Content-Type': 'image/png', 'Idempotency-Key': digest } }));
    } catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }
  return <>
    <Heading title="Inspection image" subtitle="Reconnaissance du produit et analyse expérimentale de l’image fournie." />
    <div className="inspection-grid"><Panel title="Image à inspecter" aside={<FileImage size={18} />}>
      <form className="stack" onSubmit={run}>
        <label className="dropzone">{url ? <img src={url} alt="Image fournie" /> : <><span><Upload size={24} /></span><strong>Choisir une image</strong><small>PNG ou JPEG · jusqu’à {mebibytes(config.image.maxBytes)}</small></>}
          <input type="file" accept="image/png,image/jpeg" aria-label="Image à inspecter" disabled={busy}
            onChange={(event) => { setFile(event.target.files?.[0]); setAnalysis(undefined); setIdentification(undefined); setPersisted(undefined); }} /></label>
        <label>Produit{products.value ? <select value={selected} onChange={(event) => select(event.target.value)} disabled={busy}>
          <option value="">Reconnaissance automatique</option>{products.value.map((product) => <option key={product.code} value={product.code}>{product.name}</option>)}
        </select> : <input placeholder="Automatique si vide" value={selected} pattern="[a-z0-9][a-z0-9_\-]{0,39}" onChange={(event) => select(event.target.value)} disabled={busy} />}</label>
        <Status error={error} /><button className="button primary" disabled={!file || busy}><ScanLine size={17} />{busy ? 'Traitement en cours…' : 'Analyser l’image'}</button>
      </form>
    </Panel><Panel title="Résultat MS02">
      {identification?.decision === 'unknown' && <div className="notice" role="status"><Badge tone="amber">unknown</Badge> Produit inconnu. Indiquez le produit pour poursuivre.</div>}
      {identification?.product && <p className="inline-note">Produit reconnu · {identification.product}</p>}
      {analysis ? <><AnalysisView analysis={analysis} />{can('inspections:create') &&
        <div className="panel-footer"><button className="button secondary" disabled={busy || !!persisted} onClick={() => void persist()}>{persisted ? 'Inspection enregistrée' : 'Enregistrer dans l’historique'}</button></div>}
        {persisted && <p className="notice"><Badge tone="green">MS01</Badge> Référence <code>{persisted.id}</code></p>}</> :
        identification?.decision !== 'unknown' && <Status loading={busy} empty={!busy ? 'Lancez une analyse pour afficher le score et les cartes disponibles.' : undefined} />}
    </Panel></div>
  </>;
}

type SimulationFrames = { bitmaps: ImageBitmap[]; captions: string[]; manifest: boolean };

async function loadSimulation(files: File[]): Promise<SimulationFrames> {
  const images = files.filter((file) => ['image/png', 'image/jpeg'].includes(file.type));
  const manifestFile = files.find((file) => file.name.toLowerCase().endsWith('.json'));
  const pack = buildPack(images.map((file) => file.name), manifestFile ? await manifestFile.text() : undefined);
  const byName = new Map(images.map((file) => [file.name, file]));
  const bitmaps: ImageBitmap[] = [];
  try {
    for (const entry of pack.entries) {
      const file = byName.get(entry.file) as File;
      if (file.size > config.image.maxBytes) throw new Error(`${file.name} dépasse ${mebibytes(config.image.maxBytes)}.`);
      bitmaps.push(await createImageBitmap(file));
    }
  } catch (failure) { bitmaps.forEach((bitmap) => bitmap.close()); throw failure; }
  return { bitmaps, captions: pack.entries.map((entry) => entry.caption), manifest: pack.manifest };
}

type LiveReply = { status: 'ready' | 'unknown' | 'result' | 'error'; code?: string; analysis?: Analysis; recognition?: Recognition; roundTripMs?: number };

export function LiveInspection({ hidden = false }: { hidden?: boolean }) {
  const { client, can } = useWorkspace();
  const video = useRef<HTMLVideoElement>(null);
  const socket = useRef<WebSocket | undefined>(undefined);
  const stream = useRef<MediaStream | undefined>(undefined);
  const videoUrl = useRef<string | undefined>(undefined);
  const timer = useRef<number | undefined>(undefined);
  const simulationTimer = useRef<number | undefined>(undefined);
  const simulationFrames = useRef<SimulationFrames | undefined>(undefined);
  const active = useRef(false);
  const generation = useRef(0);
  const lastAlerts = useRef(new Map<string, number>());
  const [running, setRunning] = useState(false);
  const [mode, setMode] = useState('Aucune source');
  const [simulation, setSimulation] = useState(false);
  const [simulationCaption, setSimulationCaption] = useState('');
  const [simulationFps, setSimulationFps] = useState(5);
  const [frames, setFrames] = useState(0);
  const [fps, setFps] = useState(0);
  const [roundTripMs, setRoundTripMs] = useState(0);
  const [roundTripP95Ms, setRoundTripP95Ms] = useState(0);
  const [waiting, setWaiting] = useState(false);
  const [reply, setReply] = useState<LiveReply>();
  const [alerts, setAlerts] = useState<{ product: string; at: string }[]>([]);
  const [error, setError] = useState('');
  const startAt = useRef(0);
  const frameCount = useRef(0);
  const frameSentAt = useRef(0);
  const roundTripSamples = useRef<number[]>([]);
  const stage = useRef<HTMLDivElement>(null);
  const [detection, setDetection] = useState<{ reply: DetectionReply; roundTripMs: number; simulated: boolean }>();
  const [detecting, setDetecting] = useState(false);
  const [trackingEnabled, setTrackingEnabled] = useState(false);
  const trackingMode = useRef(false);
  const trackingSimulated = useRef(false);
  const trackArrivals = useRef<number[]>([]);
  const trackSession = useRef<string | undefined>(undefined);
  const trackFrames = useRef(0);
  const persistedSessions = useRef(new Set<string>());
  const renewTimer = useRef<number | undefined>(undefined);
  const effectiveFps = useRef(8);
  const summaryWaiter = useRef<(() => void) | undefined>(undefined);
  const [declaredProduct, setDeclaredProduct] = useState('');
  const [analyseTracks, setAnalyseTracks] = useState(false);
  const [historyRefresh, setHistoryRefresh] = useState(0);
  const [persistedNote, setPersistedNote] = useState('');
  const trackRoundTrips = useRef<number[]>([]);
  const [trackReply, setTrackReply] = useState<TrackingReply>();
  const [trackStats, setTrackStats] = useState({ clientFps: 0, p95: 0, lastMs: 0, dropped: 0, simulated: false });
  const [stageSize, setStageSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const node = stage.current; if (!node || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => setStageSize({ width: node.clientWidth, height: node.clientHeight }));
    observer.observe(node); setStageSize({ width: node.clientWidth, height: node.clientHeight });
    return () => observer.disconnect();
  }, []);

  function stop() {
    generation.current++;
    active.current = false;
    window.clearTimeout(timer.current); window.clearInterval(renewTimer.current); renewTimer.current = undefined;
    const handler = socket.current; socket.current = undefined;
    const finished = trackSession.current; trackSession.current = undefined;
    if (finished && trackFrames.current > 0 && !persistedSessions.current.has(finished)) { persistedSessions.current.add(finished); void persistSession(finished); }
    if (handler) handler.close();
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = undefined;
    window.clearInterval(simulationTimer.current); simulationTimer.current = undefined;
    simulationFrames.current?.bitmaps.forEach((bitmap) => bitmap.close()); simulationFrames.current = undefined;
    setSimulation(false); setSimulationCaption(''); setDetection(undefined); setTrackReply(undefined);
    if (video.current) { video.current.pause(); video.current.srcObject = null; video.current.removeAttribute('src'); }
    if (videoUrl.current) URL.revokeObjectURL(videoUrl.current);
    videoUrl.current = undefined;
    setRunning(false); setWaiting(false);
  }
  useEffect(() => stop, []);

  /** MS01 fetches the closed record from MS02 itself: the portal only names the session. Retried briefly (the record appears when the stream closes). */
  async function persistSession(sessionId: string) {
    if (!can('inspections:create')) return;
    for (let attempt = 0; attempt < 6; attempt++) {
      try {
        await client.response('ms01', VIDEO_PATH, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: persistBody(sessionId) });
        setPersistedNote(`Session ${sessionId} enregistrée dans MS01 (rejouable sans doublon).`); setHistoryRefresh((n) => n + 1); return;
      } catch (failure) {
        if (failure instanceof ApiError && failure.status !== 404 && failure.status < 500) { setPersistedNote(`Session ${sessionId} non enregistrée : ${message(failure)}`); return; }
        await new Promise((resolve) => window.setTimeout(resolve, 400 * (attempt + 1)));
      }
    }
    setPersistedNote(`Session ${sessionId} non enregistrée : MS01 ou MS02 indisponible.`);
  }

  /** Stop button: tell the server the session ends normally (its record then says `client_end`), then close. */
  async function endAndStop() {
    const handler = socket.current;
    if (trackingMode.current && handler && handler.readyState === WebSocket.OPEN && trackSession.current) {
      await new Promise<void>((resolve) => { summaryWaiter.current = resolve; handler.send(endMessage()); window.setTimeout(resolve, 1200); });
      summaryWaiter.current = undefined;
    }
    stop();
  }

  async function detect() {
    const source = video.current;
    if (!source?.videoWidth || detecting) return;
    setDetecting(true); setError('');
    try {
      const canvas = document.createElement('canvas');
      canvas.width = Math.min(source.videoWidth, config.live.maxWidth);
      canvas.height = Math.round(source.videoHeight * canvas.width / source.videoWidth);
      canvas.getContext('2d', { alpha: false })?.drawImage(source, 0, 0, canvas.width, canvas.height);
      const body = await canvasBlob(canvas);
      const started = performance.now();
      const response = await client.response('ms02', '/v1/detections', { method: 'POST', headers: { 'Content-Type': 'image/png' }, body });
      const reply = parseDetectionReply(await response.json());
      setDetection({ reply, roundTripMs: performance.now() - started, simulated: simulation });
    } catch (failure) { setError(message(failure)); }
    finally { setDetecting(false); }
  }

  async function start(file?: File, frames?: SimulationFrames) {
    stop(); setError(''); setReply(undefined); setAlerts([]); setFrames(0); setFps(0); setRoundTripMs(0);
    setRoundTripP95Ms(0); roundTripSamples.current = []; lastAlerts.current.clear();
    trackingMode.current = trackingEnabled; trackingSimulated.current = !!frames; trackArrivals.current = []; trackRoundTrips.current = []; trackSession.current = undefined; trackFrames.current = 0;
    effectiveFps.current = TARGET_FPS; setPersistedNote('');
    setTrackStats({ clientFps: 0, p95: 0, lastMs: 0, dropped: 0, simulated: !!frames });
    const elapsed = generation.current;
    frameCount.current = 0;
    try {
      const target = video.current;
      if (!target) return;
      if (frames) {
        // SIMULATION: authorised local images are drawn on a canvas and read back as a video stream, so the frames
        // follow exactly the path of a webcam (sampling, WebSocket, MS02). Nothing here is a physical capture.
        simulationFrames.current = frames;
        const canvas = document.createElement('canvas'); canvas.width = 640; canvas.height = 480;
        const context = canvas.getContext('2d', { alpha: false }) as CanvasRenderingContext2D;
        let index = 0;
        const draw = () => {
          const bitmap = frames.bitmaps[index % frames.bitmaps.length];
          const scale = Math.min(canvas.width / bitmap.width, canvas.height / bitmap.height);
          context.fillStyle = '#000'; context.fillRect(0, 0, canvas.width, canvas.height);
          context.drawImage(bitmap, (canvas.width - bitmap.width * scale) / 2, (canvas.height - bitmap.height * scale) / 2,
            bitmap.width * scale, bitmap.height * scale);
          setSimulationCaption(frames.captions[index % frames.captions.length]); index += 1;
        };
        draw(); simulationTimer.current = window.setInterval(draw, 1000 / simulationFps);
        const simulated = canvas.captureStream(simulationFps);
        stream.current = simulated; target.srcObject = simulated; setSimulation(true);
        setMode(`SIMULATION · ${frames.bitmaps.length} images locales · ${simulationFps} images/s`);
      } else if (file) {
        videoUrl.current = URL.createObjectURL(file); target.src = videoUrl.current;
        setMode(`Vidéo locale · ${file.name}`);
      } else {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error('Caméra indisponible. Utilisez la gateway HTTPS approuvée.');
        const cameraWidth = Math.min(640, config.live.maxWidth);
        const cameraHeight = Math.round(cameraWidth * 9 / 16);
        const camera = await navigator.mediaDevices.getUserMedia({ audio: false, video: {
          width: { ideal: cameraWidth, max: cameraWidth }, height: { ideal: cameraHeight, max: cameraHeight },
          frameRate: { ideal: 15, max: 30 },
        } });
        if (elapsed !== generation.current) { camera.getTracks().forEach((track) => track.stop()); return; }
        stream.current = camera; target.srcObject = camera; setMode('Webcam');
      }
      await target.play();
      const token = await client.token('ms02');
      if (elapsed !== generation.current) return;
      const connection = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}${trackingMode.current ? TRACKING_PATH : '/ms02/v1/live'}`);
      socket.current = connection;
      active.current = true; startAt.current = performance.now(); setRunning(true);
      const frame = async () => {
        if (!active.current || socket.current !== connection || connection.readyState !== WebSocket.OPEN) return;
        if (target.ended) { stop(); return; }
        if (!target.videoWidth || connection.bufferedAmount > 0) { timer.current = window.setTimeout(frame, config.live.intervalMs); return; }
        const canvas = document.createElement('canvas');
        canvas.width = Math.min(target.videoWidth, config.live.maxWidth); canvas.height = Math.round(target.videoHeight * canvas.width / target.videoWidth);
        canvas.getContext('2d', { alpha: false })?.drawImage(target, 0, 0, canvas.width, canvas.height);
        try {
          const next = await canvasBlob(canvas);
          if (active.current && socket.current === connection && connection.readyState === WebSocket.OPEN) {
            frameSentAt.current = performance.now(); setWaiting(true); connection.send(next);
          }
        } catch (failure) { setError(message(failure)); stop(); }
      };
      connection.onopen = () => connection.send(trackingMode.current ? handshake(token, frames ? 'simulation' : file ? 'video_file' : 'webcam', undefined, declaredProduct || undefined, analyseTracks && !!declaredProduct) : JSON.stringify({ token }));
      connection.onmessage = (event) => {
        if (socket.current !== connection) return;
        const result = JSON.parse(event.data as string) as LiveReply;
        if (trackingMode.current && result.status !== 'error') {
          const raw = result as unknown as { status: string; dropped_frames?: number; session_id?: string };
          if (raw.status === 'ready') {
            trackSession.current = raw.session_id;
            window.clearInterval(renewTimer.current);
            renewTimer.current = window.setInterval(() => { // a token minted by MS07 now: a revoked session cannot get one and the server ends the stream
              if (socket.current !== connection || connection.readyState !== WebSocket.OPEN) return;
              client.freshToken('ms02').then((fresh) => { if (socket.current === connection && connection.readyState === WebSocket.OPEN) connection.send(renewalMessage(fresh)); })
                .catch((failure) => { if (socket.current === connection) { setError(`Session de flux non renouvelée : ${message(failure)}`); stop(); } });
            }, REAUTH_EVERY_MS);
          } else if (raw.status === 'reauth_requested') {
            client.freshToken('ms02').then((fresh) => { if (socket.current === connection && connection.readyState === WebSocket.OPEN) connection.send(renewalMessage(fresh)); }).catch(() => undefined);
          } else if (raw.status === 'summary') { summaryWaiter.current?.(); return; }
          else if (raw.status === 'reauth_ok') { /* renewal acknowledged */ }
          else if (raw.status === 'dropped') { effectiveFps.current = adaptFps(effectiveFps.current, TARGET_FPS, { dropped: true }); setTrackStats((previous) => ({ ...previous, dropped: raw.dropped_frames ?? previous.dropped + 1 })); }
          else {
            try {
              const tracked = parseTrackingReply(result);
              const now = performance.now(), roundTrip = now - frameSentAt.current;
              trackArrivals.current = [...trackArrivals.current, now].slice(-120); trackRoundTrips.current = [...trackRoundTrips.current, roundTrip].slice(-60);
              effectiveFps.current = adaptFps(effectiveFps.current, TARGET_FPS, { roundTripMs: roundTrip }); trackFrames.current = tracked.frame_index;
              setTrackReply(tracked); setFrames(tracked.frame_index); setError('');
              setTrackStats({ clientFps: rollingFps(trackArrivals.current, now), p95: percentile(trackRoundTrips.current, 0.95), lastMs: roundTrip, dropped: tracked.dropped_frames, simulated: trackingSimulated.current });
              setFps(tracked.server_fps); setRoundTripMs(roundTrip); setRoundTripP95Ms(percentile(trackRoundTrips.current, 0.95));
            } catch (failure) { setError(message(failure)); stop(); return; }
          }
          setWaiting(false); timer.current = window.setTimeout(frame, nextDelay(effectiveFps.current, performance.now() - frameSentAt.current)); return;
        }
        if (result.status === 'error') {
          setError(liveErrorText(result.code));
          if (result.code !== 'analysis_capacity_reached') { stop(); return; }
        } else if (result.status !== 'ready') {
          const roundTrip = performance.now() - frameSentAt.current;
          setRoundTripMs(roundTrip);
          const samples = [...roundTripSamples.current, roundTrip].slice(-60);
          roundTripSamples.current = samples;
          setRoundTripP95Ms([...samples].sort((left, right) => left - right)[Math.ceil(samples.length * 0.95) - 1]);
          const n = ++frameCount.current;
          setFrames(n); setFps(n * 1000 / Math.max(performance.now() - startAt.current, 1));
          setReply({ ...result, roundTripMs: roundTrip }); setError('');
          const analysis = result.analysis;
          if (analysis && (analysis.above_threshold || analysis.decision === 'human_review_required')) {
            const now = Date.now();
            if (now - (lastAlerts.current.get(analysis.product) ?? 0) > 10_000) {
              lastAlerts.current.set(analysis.product, now);
              setAlerts((previous) => [{ product: analysis.product, at: new Date(now).toISOString() }, ...previous].slice(0, 8));
            }
          }
        }
        setWaiting(false); timer.current = window.setTimeout(frame, config.live.intervalMs);
      };
      connection.onerror = () => { if (socket.current === connection) { setError('Connexion WebSocket indisponible.'); stop(); } };
      connection.onclose = (event) => {
        if (socket.current !== connection) return;
        setError(event.code === 4401 ? 'Session de flux expirée. Relancez la capture.' : event.code === 4403 ? closedRefusedText : 'Flux WebSocket interrompu.');
        stop();
      };
    } catch (failure) {
      if (elapsed === generation.current) {
        const detail = failure instanceof DOMException ? ` (${failure.name})` : '';
        setError(failure instanceof ApiError ? message(failure) : `Impossible de lire cette source vidéo${detail}.`);
        stop();
      }
    }
  }

  return <div hidden={hidden}>
    <Heading title="Inspection en direct" subtitle="Échantillonnage par WebSocket avec une seule image en cours d’analyse." />
    <div className="inspection-grid"><Panel title="Source vidéo" aside={<span className="flex gap-2">{simulation && <Badge tone="amber">SIMULATION</Badge>}<Badge tone={running ? 'green' : 'neutral'}><Radio size={13} />{running ? 'Connecté' : 'À l’arrêt'}</Badge></span>}>
      {simulation && <div className="notice" role="status" data-testid="simulation-banner"><Badge tone="amber">SIMULATION</Badge> {SIMULATION_BANNER}</div>}
      <div className="live-stage" ref={stage}>
        <video ref={video} muted playsInline aria-label="Aperçu vidéo" className="live-preview" />
        {detection && stageSize.width > 0 && (() => {
          const rect = containedRect(stageSize.width, stageSize.height, detection.reply.width, detection.reply.height);
          return <div className="detection-overlay" data-testid="detection-overlay" style={{ left: rect.left, top: rect.top, width: rect.width, height: rect.height }}>
            {detection.reply.detections.map((item, index) => {
              const place = boxPercent(item.bbox_xyxy, detection.reply.width, detection.reply.height);
              return <div key={index} className="detection-box" data-testid="detection-box" data-label={item.label}
                style={{ left: `${place.left}%`, top: `${place.top}%`, width: `${place.width}%`, height: `${place.height}%`, borderColor: CLASS_COLOURS[item.label] }}>
                <span style={{ background: CLASS_COLOURS[item.label] }}>{CLASS_LABELS[item.label]} {confidenceLabel(item.confidence)}</span>
              </div>;
            })}
          </div>;
        })()}
        {trackReply && stageSize.width > 0 && (() => {
          const rect = containedRect(stageSize.width, stageSize.height, trackReply.width, trackReply.height);
          return <div className="detection-overlay" data-testid="tracking-overlay" style={{ left: rect.left, top: rect.top, width: rect.width, height: rect.height }}>
            {trackReply.tracks.map((item) => {
              const place = boxPercent(item.bbox_xyxy, trackReply.width, trackReply.height);
              return <div key={item.id} className={`detection-box track-box${item.state === 'visible' ? '' : ' track-occluded'}`} data-testid="track-box" data-track-id={item.id} data-label={item.label} data-state={item.state}
                style={{ left: `${place.left}%`, top: `${place.top}%`, width: `${place.width}%`, height: `${place.height}%`, borderColor: CLASS_COLOURS[item.label] }}>
                <span style={{ background: CLASS_COLOURS[item.label] }}>{trackLabel(item)}{item.state === 'visible' ? '' : ' · masquée'}</span>
              </div>;
            })}
          </div>;
        })()}
      </div>
      <p className="muted">{mode}</p>
      {simulation && <p className="inline-note" data-testid="simulation-caption">{simulationCaption}</p>}
      <div className="toolbar"><button className="button primary" disabled={running} onClick={() => void start()}><Camera size={17} />Webcam</button>
        <label className="button secondary file-button"><Play size={16} />Vidéo locale<input type="file" accept="video/*" disabled={running} aria-label="Vidéo locale" onChange={(event) => {
          const file = event.target.files?.[0]; if (file) void start(file); event.target.value = '';
        }} /></label>
        <label className="button secondary file-button"><Film size={16} />Simulation (images locales)<input type="file" multiple accept="image/png,image/jpeg,application/json" disabled={running}
          aria-label="Pack de simulation" onChange={(event) => {
            const files = Array.from(event.target.files ?? []); event.target.value = '';
            if (files.length) loadSimulation(files).then((frames) => start(undefined, frames)).catch((failure) => setError(message(failure)));
          }} /></label>
        <label className="inline-note" title="Suivi multi-objets expérimental (ByteTrack) : identifiants persistants, comptage et routage avec abstention."><input type="checkbox" checked={trackingEnabled} disabled={running}
          aria-label="Suivi multi-objets" onChange={(event) => setTrackingEnabled(event.target.checked)} /> Suivi multi-objets (expérimental)</label>
        {trackingEnabled && <><label className="inline-note">Produit déclaré <select aria-label="Produit déclaré" value={declaredProduct} disabled={running} onChange={(event) => { setDeclaredProduct(event.target.value); if (!event.target.value) setAnalyseTracks(false); }}>
            <option value="">Aucun</option><option value="metal_nut">Écrou métallique (metal_nut)</option><option value="bottle">Bouteille (bottle)</option><option value="screw">Vis (screw)</option></select></label>
          <label className="inline-note"><input type="checkbox" checked={analyseTracks} disabled={running || !declaredProduct} aria-label="Analyse expérimentale par piste" onChange={(event) => setAnalyseTracks(event.target.checked)} /> Analyse expérimentale par piste (une seule, asynchrone)</label></>}
        <label className="inline-note">Images/s simulées <input type="number" min={FPS_RANGE.min} max={FPS_RANGE.max} value={simulationFps} disabled={running}
          aria-label="Images par seconde simulées" onChange={(event) => setSimulationFps(clampFps(Number(event.target.value)))} /></label>
        <button className="button secondary" disabled={!running} onClick={() => void endAndStop()}><Square size={15} />Arrêter</button>
        <button className="button secondary" disabled={!running || detecting} onClick={() => void detect()}><Boxes size={16} />Détecter les pièces (expérimental)</button></div>
      <Status error={error} />
    </Panel><div className="stack"><Panel title="Analyse du flux" aside={waiting && <Badge>Image en traitement</Badge>}>
      <div className="mini-metrics"><div><span>Images traitées</span><strong>{frames}</strong></div><div><span>FPS analysés</span><strong>{fps.toFixed(2)}</strong></div>
        <div><span>Latence aller-retour</span><strong>{roundTripMs ? `${Math.round(roundTripMs)} ms` : '—'}</strong></div>
        <div><span>Latence aller-retour p95</span><strong>{roundTripP95Ms ? `${Math.round(roundTripP95Ms)} ms` : '—'}</strong></div></div>
      {reply?.status === 'unknown' && <div className="notice"><Badge tone="amber">unknown</Badge> Produit inconnu</div>}
      {reply?.analysis && <AnalysisView analysis={reply.analysis} />}
    </Panel><Panel title="Détection des pièces" aside={<span className="flex gap-2"><Badge tone="amber">EXPÉRIMENTAL</Badge>{detection?.simulated && <Badge tone="amber">SIMULATION</Badge>}</span>}>
      <div className="notice" role="status" data-testid="detection-notice">{DETECTION_NOTICE}</div>
      <p className="inline-note" data-testid="detection-limits">{DETECTION_LIMITS}</p>
      {detection ? <div data-testid="detection-result">
        <div className="mini-metrics"><div><span>Pièces détectées</span><strong>{detection.reply.detections.length}</strong></div>
          <div><span>Inférence MS02</span><strong>{Math.round(detection.reply.inference_ms)} ms</strong></div>
          <div><span>Aller-retour</span><strong>{Math.round(detection.roundTripMs)} ms</strong></div></div>
        <p className="inline-note" data-testid="detection-counts">{Object.entries(classCounts(detection.reply.detections)).map(([label, n]) => `${CLASS_LABELS[label]} : ${n}`).join(' · ') || 'Aucune pièce détectée à ce seuil.'}</p>
        <p className="inline-note">Poids SHA-256 {detection.reply.weights_sha256.slice(0, 12)}… · statut {detection.reply.status} · non promu.</p>
      </div> : <Status empty="Démarrez une source puis lancez la détection sur l’image courante." />}
    </Panel>{(trackingEnabled || trackReply) && <Panel title="Suivi multi-objets" aside={<span className="flex gap-2"><Badge tone="amber">EXPÉRIMENTAL</Badge>{trackStats.simulated && <Badge tone="amber">SIMULATION</Badge>}<Route size={15} /></span>}>
      <div className="notice" role="status" data-testid="tracking-notice">{TRACKING_NOTICE}</div>
      {trackStats.simulated && <div className="notice" role="status" data-testid="tracking-simulation-notice"><Badge tone="amber">SIMULATION</Badge> {TRACKING_SIMULATION_NOTICE}</div>}
      {trackReply ? <div data-testid="tracking-result">
        <div className="mini-metrics"><div><span>Pistes visibles</span><strong data-testid="tracks-visible">{trackReply.counts.visible}</strong></div>
          <div><span>Pistes masquées</span><strong>{trackReply.counts.occluded}</strong></div>
          <div><span>Pistes uniques</span><strong data-testid="tracks-unique">{trackReply.counts.unique_tracks_confirmed}</strong></div>
          <div><span>Sorties</span><strong>{trackReply.counts.exits}</strong></div>
          <div><span>FPS serveur</span><strong>{trackReply.server_fps.toFixed(1)}</strong></div>
          <div><span>FPS reçus</span><strong data-testid="tracking-fps">{trackStats.clientFps.toFixed(1)}</strong></div>
          <div><span>Latence image</span><strong>{Math.round(trackReply.timing_ms.total)} ms</strong></div>
          <div><span>Détection · suivi</span><strong>{Math.round(trackReply.timing_ms.detect)} · {trackReply.timing_ms.track.toFixed(1)} ms</strong></div>
          <div><span>Aller-retour p95</span><strong>{trackStats.p95 ? `${Math.round(trackStats.p95)} ms` : '—'}</strong></div>
          <div><span>Images abandonnées</span><strong data-testid="tracking-dropped">{trackStats.dropped}</strong></div></div>
        <p className="inline-note" data-testid="tracking-counts">{Object.entries(trackReply.counts.by_class_at_confirmation).map(([label, n]) => `${CLASS_LABELS[label]} : ${n}`).join(' · ') || 'Aucune piste confirmée.'}
          {trackReply.counts.line_crossings ? ` · franchissements ${trackReply.counts.line_crossings.positive}/${trackReply.counts.line_crossings.negative}` : ''}</p>
        <table className="data-table" data-testid="tracking-table"><thead><tr><th>Id</th><th>Classe</th><th>Confiance</th><th>Statut</th><th>Routage</th></tr></thead><tbody>
          {trackReply.tracks.map((item) => <tr key={item.id} data-testid="tracking-row"><td>#{item.id}</td><td>{CLASS_LABELS[item.label]}</td><td>{confidenceLabel(item.confidence)}</td><td>{statusText(item)}</td><td>{routeText(item)}</td></tr>)}
        </tbody></table>
        <p className="inline-note">Session <code>{trackReply.session_id}</code> · trace {trackReply.trace.chain.slice(0, 12)}… · image {trackReply.frame_index} · conformité jamais déclarée.</p>
      </div> : <Status empty="Cochez le suivi, démarrez une source : les pistes apparaissent ici." />}
    </Panel>}<VideoHistory refresh={historyRefresh} persistedNote={persistedNote} /><Panel title="Signaux du flux" aside={<Badge>Déduplication · 10 s</Badge>}>
      {alerts.length ? <DataTree data={alerts} /> : <Status empty="Aucun signal reçu sur ce flux." />}
    </Panel></div></div>
  </div>;
}
