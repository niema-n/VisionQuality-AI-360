# CORR.1bis — Déploiement du Dashboard

## Actions
- **Libellé P95** : avec plusieurs produits, la carte s'intitule « Latence P95 · produit le plus lent » et précise « P95 de <produit> seul : ce n'est pas un percentile global ». Avec un seul produit, le libellé reste « Latence P95 ».
- **Backlog** : la provenance des inspections historiques est enregistrée dans `docs/maintenance/backlog.md` (section « Backlog transversal »). Aucune donnée supprimée ni reclassée.
- **Sauvegarde et rollback** : `vq360-frontend:net17` est conservé et doublé par l'étiquette `pre-corr1bis-20270101` (même image, `f21b0a60add9`). Rollback exact : `L15C_PORTAL_TAG=net17 python services/visionquality-frontend/deploy/l15c_stack.py up portal`.
- **Déploiement** : image `vq360-frontend:net19` construite depuis le `Dockerfile` suivi dans Git, puis `l15c_stack.py up portal` (défaut `PORTAL_TAG` passé à `net19`). Seul le conteneur du portail a été recréé : la comparaison avant/après des 49 conteneurs en cours d'exécution ne montre que cette ligne.

## Vérifications (pile réellement déployée, Chrome, TLS strict, aucune interception)
| Contrôle | Résultat |
|---|---|
| Conteneurs `vq360-l15*` | 24 sains sur 24 ; `l15c_stack.py check` : `ok` |
| Cibles Prometheus VisionQuality | 11 sur 11 actives |
| Six rôles | admin, qualité, ML : 8 KPI ; opérateur, lecteur, données : page sans KPI avec message de droit ; 0 erreur console, 0 réponse ≥ 400 |
| Filtres et graphiques | période, produit, statut, clics sur graphiques, réinitialisation, source Qualification : identiques aux résultats de CORR.1 |
| Captures à 100 % (1440 px) | `docs/refactoring/corr1/deployed-{desktop,tablet,mobile}.png`, 0 erreur, aucun débordement horizontal |
| `tsc`, tests | 0 erreur, 58 sur 58 |
| 35 fichiers gelés | identiques |

## Réserves
- **150 scores non rejoués** : RAM disponible 6,98 Gio, sous le seuil de 8 Gio. Aucun code de modèle ni de service d'inférence n'a changé ; seul le portail a été remplacé.
- **Autre projet** : une requête en lecture sur l'API d'un Prometheus d'un autre projet (VarPath) a été lancée par erreur avant de cibler le bon ; aucune modification.
- **Étiquette de version** : `net19` suit le compteur global des images (le workbench est en `net18`).
- **Provenance des données** : réserve de CORR.1 inchangée.

## Verdict : GO.
