// Experimental fastener detector (YOLO26n, OpenVINO, MS02 POST /v1/detections). Nothing here says a part is good:
// a detection only says "an object of this class is probably here".
export type Box = [number, number, number, number];
export type Detected = { label: string; confidence: number; bbox_xyxy: Box };
export type DetectionReply = {
  status: 'exploratory_not_promoted'; promoted: false; weights_sha256: string;
  width: number; height: number; inference_ms: number; detections: Detected[];
};

export const DETECTION_NOTICE = 'EXPÉRIMENTAL — modèle non promu et non qualifié. Une pièce détectée n’est pas une pièce conforme : '
  + 'cette détection ne dit rien de la conformité, de la qualité ni des défauts.';
export const DETECTION_LIMITS = 'Limites connues : les comptages sont fiables surtout pour des pièces isolées ; des écarts ont été mesurés sur les scènes '
  + 'à plusieurs pièces proches. Les annotations de référence ont été revues avec une assistance par IA. Boulon et Vis se ressemblent : la règle v2 classe '
  + 'en Boulon toute pièce à tête hexagonale, même entièrement filetée, et aucune confusion entre ces deux classes n’a pu être mesurée sur des données indépendantes.';
export const CLASS_NAMES = ['Bolt', 'Nut', 'Screw', 'Washer'] as const;
export const CLASS_LABELS: Record<string, string> = { Bolt: 'Boulon', Nut: 'Écrou', Screw: 'Vis', Washer: 'Rondelle' };
export const CLASS_COLOURS: Record<string, string> = { Bolt: '#f59e0b', Nut: '#22d3ee', Screw: '#a78bfa', Washer: '#34d399' };

const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);

/** Strict shape check: anything that is not exactly the documented, non-promoted reply is refused. */
export function parseDetectionReply(value: unknown): DetectionReply {
  const reply = value as Partial<DetectionReply> | null;
  if (!reply || reply.status !== 'exploratory_not_promoted' || reply.promoted !== false
    || typeof reply.weights_sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(reply.weights_sha256)
    || !finite(reply.width) || !finite(reply.height) || reply.width < 1 || reply.height < 1
    || !finite(reply.inference_ms) || !Array.isArray(reply.detections)) throw new Error('Réponse de détection invalide.');
  for (const item of reply.detections) {
    if (!item || !(CLASS_NAMES as readonly string[]).includes(item.label) || !finite(item.confidence)
      || item.confidence < 0 || item.confidence > 1 || !Array.isArray(item.bbox_xyxy)
      || item.bbox_xyxy.length !== 4 || !item.bbox_xyxy.every(finite)) throw new Error('Réponse de détection invalide.');
  }
  return reply as DetectionReply;
}

export const confidenceLabel = (confidence: number) => `${Math.round(confidence * 100)} %`;

export function classCounts(detections: Detected[]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const item of detections) counts[item.label] = (counts[item.label] ?? 0) + 1;
  return counts;
}

/** Rectangle where a `width x height` picture is drawn inside a box with object-fit: contain. */
export function containedRect(boxWidth: number, boxHeight: number, width: number, height: number) {
  const scale = Math.min(boxWidth / width, boxHeight / height);
  const drawnWidth = width * scale, drawnHeight = height * scale;
  return { left: (boxWidth - drawnWidth) / 2, top: (boxHeight - drawnHeight) / 2, width: drawnWidth, height: drawnHeight };
}

/** CSS percentages of one detection inside the drawn picture (the box is clamped to the picture). */
export function boxPercent(box: Box, width: number, height: number) {
  const x1 = Math.min(Math.max(Math.min(box[0], box[2]), 0), width), x2 = Math.min(Math.max(Math.max(box[0], box[2]), 0), width);
  const y1 = Math.min(Math.max(Math.min(box[1], box[3]), 0), height), y2 = Math.min(Math.max(Math.max(box[1], box[3]), 0), height);
  return { left: 100 * x1 / width, top: 100 * y1 / height, width: 100 * (x2 - x1) / width, height: 100 * (y2 - y1) / height };
}
