# CORR.1 — Refonte de la page « Vue d'ensemble »

Portée : page Vue d'ensemble du portail React uniquement. Aucune API, aucun modèle, aucun seuil, aucune permission modifiés. **Non déployé** : le candidat a été vérifié dans Chrome (TLS strict) contre la pile principale, en servant le build local par interception des requêtes du portail (net17 reste en service).

## Fichiers
- `services/visionquality-frontend/src/overview.ts` (nouveau) : logique pure (filtres, séries temporelles, décisions, agrégats MS05, provenance, libellés d'alertes).
- `services/visionquality-frontend/src/overview-charts.tsx` (nouveau) : graphiques interactifs (activité, produits, décisions, progression des révisions).
- `services/visionquality-frontend/src/dashboard.tsx` (réécrit), `domain.ts` (deux champs optionnels), `style.css` (blocs responsives).
- `services/visionquality-frontend/tests/overview.test.ts` (nouveau, 9 tests).
- Captures : `docs/refactoring/corr1/{before,after}-{desktop,tablet,mobile}.png`.

## Ce qui change
1. **8 KPI** (MS05) : inspections, à réviser, couverture des révisions, anomalies signalées, défauts confirmés, revue humaine obligatoire, alertes ouvertes, latence P95. Une valeur absente s'affiche « — » avec « Donnée indisponible ». Avec plusieurs produits, la carte s'intitule « Latence P95 · produit le plus lent » et nomme le produit : ce n'est pas un percentile global (corrigé en CORR.1bis).
2. **Filtres** période (24 h / 7 j / 30 j / 90 j), produit, statut, plus la source du bandeau. Période et produit s'appliquent à tout ; le statut s'applique à l'activité, aux décisions et au tableau (indiqué dans l'interface).
3. **Graphiques** : activité par heure/jour/semaine, répartition par produit, décisions du modèle, progression des révisions humaines. Cliquer une barre de produit ou une décision filtre la page.
4. **Alertes** : produit, sévérité, cause (issue du détail MS05), ancienneté, titres en français.
5. **Tableau** : produit, date, modèle et version, score, seuil, décision, statut de révision.
6. **Wording** : « Sous le seuil du modèle — ce n'est pas une conformité confirmée ». Screw est toujours « Revue humaine obligatoire ».
7. **Panneau « Origine et cohérence »** : MS01 chargé vs MS05, images distinctes, analyses répétées, flux vidéo simulation vs physique non vérifiée.

## Cohérence des données (lecture seule, rien supprimé)
- MS01 : 228 inspections, toutes `operational`. MS05 : 228 (75 + 76 + 77). Les deux concordent.
- Les **223** affichés = 228 moins 5 inspections plus anciennes que la fenêtre de 7 jours. L'ancien graphique ne chargeait que 100 lignes : écart corrigé (1 000 lignes max, le portail signale une liste partielle).
- Seulement **~38 images distinctes** ; le reste sont des ré-analyses des campagnes de QA/recette du 26/12, enregistrées en source `operational` sans marqueur. Elles ne sont ni supprimées ni reclassées ; le panneau l'affiche. Aucune inspection n'a de marqueur « simulation » : la simulation n'existe que dans les flux vidéo.

## Résultats
| Contrôle | Résultat |
|---|---|
| `tsc --noEmit` | 0 erreur |
| `npm test` | 58/58 (dont 9 nouveaux) |
| `vite build` | OK |
| Chrome, 6 rôles | admin : 8 KPI ; responsable qualité, ML : 8 KPI ; opérateur, lecteur, données : page sans KPI, message de droit ; 0 erreur console, 0 réponse ≥ 400 |
| Filtres (admin) | 24 h : aucune donnée (état vide explicite) ; 30 j : 228 ; produit bottle : 73 ; bottle + au-dessus du seuil : 12 ; clic graphique → filtre ; réinitialisation OK |
| Source Qualification | bandeau « jamais mélangées », KPI vides, alertes 0 |
| Responsive | 1440 / 820 / 390 px, aucun défilement horizontal de la page |
| 35 fichiers gelés | identiques |

## Réserves
- Non déployé dans la pile principale : en attente de votre GO.
- Les 150 scores ne sont pas rejoués (aucun code de modèle touché ; RAM sous 8 Gio).
- La latence P95 affichée (4 122 ms) est celle d'un seul produit (bottle, le plus lent sur 7 jours), pas un percentile global.
- Les ré-analyses de QA restent comptées dans les KPI opérationnels ; les séparer demanderait un marqueur côté MS01/MS05 (hors périmètre CORR.1).
- Vérification visuelle faite sur les captures desktop et mobile ; la tablette n'a été contrôlée que par ses dimensions.

## Verdict : GO (développement et qualification locale), déploiement en attente.
