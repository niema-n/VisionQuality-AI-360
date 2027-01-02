# LOT A — Corrections CORR.2 à CORR.5 (portail candidat, non déployé)

Base : commit `83d9a480`, portail déployé `net19` (inchangé). Les corrections sont vérifiées
sur un build local du candidat, servi dans Chrome contre la pile réelle (TLS strict), sans
aucune écriture dans les données opérationnelles.

## Verdicts par module

| Module | Verdict | Cause racine / résultat |
|---|---|---|
| CORR.2 Catalogue produits | GO | Fixtures QA séparées (section repliée, groupe dédié dans les sélecteurs). Cartes avec origine, reconnaissance, modèles du registre, statut, restrictions. Noms français. |
| CORR.3 Inspection image | GO | Reconnaissance « unknown » : aucun produit n'a de prototype couleur dans le registre (pas un défaut du modèle). Message explicite + choix rapide du produit. Superposition de la heatmap uniquement si les dimensions concordent. Message métier pour `evaluation_image_excluded` (protection conservée). |
| CORR.4 Inspection en direct | GO | Images abandonnées : chaque message de contrôle (`reauth_ok`, `reauth_requested`) déclenchait une image de plus, donc deux images en vol et `stale_frame` côté MS02. Mesure à 8 FPS pendant 30 s : net19 = 57 abandonnées, candidat = 0. Compteurs renommés, part d'abandon affichée, historique vidéo lisible. |
| CORR.5 Historique et Active Learning | GO | Détail obsolète : la sélection n'était pas réinitialisée au changement de produit/source. Corrigé (réinitialisation + garde contre les réponses asynchrones tardives). Marge et nouveauté expliquées, révisions affichées en lecture seule. |

## Latence de 5 239 ms (CORR.3)
Inférence à chaud : 100 à 140 ms sur 360x640. Premier appel à froid : environ 1 s. Une photo de
4 Mpx prend environ 2,4 s, dominée par le décodage, l'envoi et les trois cartes base64 à pleine
résolution. Le chiffre observé correspond donc à un premier appel avec une grande photo. Aucune
réduction d'image n'a été introduite (elle changerait les empreintes et les scores).

## Vis et boulon (CORR.4) — limite scientifique non résoluble
Aucune confusion Bolt/Screw n'est mesurable sur données indépendantes (Mendeley = 100 % Bolt,
MVTec = Screw, la classe suit la source). Les erreurs Bolt relèvent de la localisation et de la
taille des boîtes. La limite est affichée dans l'interface ; elle ne se lève qu'avec de nouvelles
données annotées.

## Vérifications
- `tsc` : 0 erreur. Tests : 65 sur 65. Build : réussi.
- Chrome sur le candidat : aucune erreur de console ; le détail est vide après changement de produit.
- Fichiers gelés : 35 identiques. 24 conteneurs sains. Portail déployé : `net19`.
- Captures avant/après : `docs/refactoring/lot-a/`.

## Réserves
- **Non déployé** : le portail `net19` n'a pas été remplacé.
- **150 scores non rejoués** (consigne) ; aucun service d'inférence modifié.
- **Traçabilité des révisions** vérifiée en lecture seule : aucune révision créée sur les données
  principales. Le compte administrateur possède toutes les inspections QA et ne peut donc pas les
  réviser lui-même (règle d'indépendance conservée).
- Reconnaissance automatique toujours indisponible tant qu'aucun prototype n'est enregistré.
- Doublons et provenance historique des inspections QA : restent au backlog transversal.
