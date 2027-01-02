# LOT B — Corrections CORR.6 à CORR.9 (portail candidat, non déployé)

Base : commit `71410684` (LOT A), portail déployé `net19` inchangé. Candidat construit dans Docker et vérifié
dans Chrome (TLS strict) contre la pile réelle, sans aucune écriture dans les données.

## Verdicts par module

| Module | Verdict | Contenu |
|---|---|---|
| CORR.6 Quality Intelligence | GO | Page recomposée dans `quality-intelligence.tsx` : 6 indicateurs (inspections, au-dessus du seuil, revue requise, couverture, défauts confirmés, plus ancienne attente), évolution temporelle, progression des révisions, comparaison par produit (part au-dessus du seuil avec IC95 si fourni), cartes d'alerte avec cause, gravité, produit, ancienneté et action recommandée, alertes résolues repliées, dérive Evidently par variable, prévision avec abstention expliquée, bandeau de périmètre (opérationnel / qualification / simulation). |
| CORR.7 Qualité prédictive | GO | Comparaison graphique des 7 modèles (PR-AUC avec IC95 et prévalence, rappel, précision, F1, MCC, Brier, calibration), courbe précision-rappel et calibration en SVG, SHAP en barres, robustesse en écarts avec IC95, liste « pourquoi NO-GO et conditions », éligibilité des données réelles en jauges. Tableau complet conservé dans un bloc replié. |
| CORR.8 Data Studio | GO | Jeux métier séparés des jeux de qualification synthétiques, cartes de profil, partitions entraînement/validation/test, catégories de défauts, contrôles de qualité en liste (15 contrôles), usage à l'entraînement, filiation DVC en chronologie, modèles du registre construits sur chaque jeu, formulaire d'import avec messages de correction par champ. Les couches Bronze et Silver sont indiquées comme non exposées par l'API MS03 (rien d'inventé). |
| CORR.9 ML Studio | GO | Comparatif par produit (AUROC, AP, rappel, précision, FPR, latence P95) avec IC95 et objectifs du registre, cohortes officielle / primaire / évaluation de qualification, matrices de confusion, objectifs satisfaits ou non, choix de l'algorithme fondé sur les faits du registre, restrictions traduites, cycle de vie, chronologie des déploiements et retours arrière, fixtures QA signalées. |

## Vérifications
- `tsc` : 0 erreur. Tests : 75 sur 75 (dont 10 nouveaux dans `tests/lot-b.test.ts`). Build : réussi.
- Chrome sur le candidat, rôle administrateur : aucune erreur de console, aucune réponse 5xx, les quatre pages affichent leurs données réelles.
- Fichiers gelés : 35 identiques. 24 conteneurs sains. Portail déployé toujours `net19`.
- Captures : `docs/refactoring/lot-b/after-*.png`.

## Réserves
- Non déployé. Les 150 scores ne sont pas rejoués (consigne).
- Pas de captures « avant » pour ces quatre pages : la comparaison se fait avec la pile déployée net19.
- Seul le rôle administrateur a été parcouru dans Chrome ; les autres rôles reposent sur les gardes de permission existantes (aucune n'a été modifiée).
- La dérive (drift-reports) est vide sur la pile actuelle : la mise en page par variable n'a été vérifiée que par les tests unitaires et sur la surveillance Evidently du module prédictif, pas sur un vrai rapport.
- Les prévisions avec valeur ne sont pas non plus observables aujourd'hui (historique insuffisant) : seul le cas d'abstention est vérifié visuellement.
- Les limites du registre sont traduites pour trois formulations connues ; un autre texte anglais reste affiché tel quel.
- Un premier `npm ci` a échoué plusieurs fois à cause d'une coupure passagère du réseau des conteneurs Docker (registre npm injoignable) ; `package-lock.json` et les dépendances n'ont pas été modifiés.
