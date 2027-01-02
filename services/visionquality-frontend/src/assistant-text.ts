/** Wording of the MS06 assistant answers: limitation codes in French, paragraphs, and the evidence header. */

const LIMITATIONS: Record<string, string> = {
  source_unavailable: 'Une source métier était indisponible : aucun résultat n’a été inventé à sa place.',
  source_access_denied: 'Accès refusé à une source : vos droits ne couvrent pas cette consultation.',
  tool_permission_required: 'Un droit supplémentaire serait nécessaire pour consulter cette source.',
  tool_plan_rejected: 'La demande n’a pas pu être traduite en consultation vérifiable.',
  no_verified_source: 'Aucune source vérifiable n’a été consultée pour cette question.',
  no_specialist_evidence: 'Aucun modèle spécialisé n’a produit de résultat pour cette image.',
  specialist_model_not_run: 'Le modèle spécialisé n’a pas été lancé : aucun produit n’était indiqué.',
  visual_description_unavailable: 'La description visuelle locale n’était pas disponible.',
  document_excerpt_only: 'Seuls des extraits du document ont été examinés.',
  document_evidence_unavailable: 'Le document n’a pas permis d’extraire de passages exploitables.',
};

export function limitationLabel(code: string): string {
  return LIMITATIONS[code] ?? `Limite signalée par le service : ${code.replaceAll('_', ' ')}.`;
}

/** The answer is composed as blank-line separated paragraphs by the server; empty ones are dropped. */
export function paragraphs(answer: string): string[] {
  return answer.split(/\n{2,}/).map((line) => line.trim()).filter(Boolean);
}

export function statusLabel(status: string): { text: string; tone: 'amber' | 'green' | 'neutral' } {
  if (status === 'abstention') return { text: 'Abstention : preuves insuffisantes', tone: 'amber' };
  if (status === 'observation') return { text: 'Observation visuelle', tone: 'neutral' };
  return { text: 'Réponse sourcée', tone: 'green' };
}
