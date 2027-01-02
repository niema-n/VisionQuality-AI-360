/** Standing reserves shown next to operational figures. They state what the data is, never what it proves. */
export const PROVENANCE_RESERVE = {
  title: 'Réserve de provenance des inspections historiques',
  points: [
    'Le journal contient des ré-analyses de qualification menées pendant le développement, enregistrées comme « opérationnelles » sans marqueur de source : les comptages les incluent.',
    'Aucune donnée n’a été supprimée, modifiée ni reclassée ; la séparation fiable demande un marqueur d’origine côté MS01 ou MS05.',
    'Les flux vidéo simulés et les inspections physiques non vérifiées sont comptés à part ; aucune pièce n’a été qualifiée sur des captures physiques.',
    'Un score sous le seuil n’est jamais une conformité confirmée. Screw reste en revue humaine obligatoire et la qualité prédictive en NO-GO.',
  ],
};
