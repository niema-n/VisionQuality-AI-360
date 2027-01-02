# Backlog de maintenance Docker

Décision du 2027-01-01 : CLEAN.3bis et CLEAN.4 sont **reportés après la soutenance**. La maintenance est clôturée temporairement, sans nouvelle intervention. Ni WSL, ni Docker Desktop, ni OneDrive ne sont modifiés.

| Élément reporté | Détail | Référence |
|---|---|---|
| Rejeu des **150 scores** de référence | Nécessite au moins 8 Gio de RAM disponibles (mesuré : 4,7 à 5,0 Gio) | `docker-cleanup-report.md` §2 |
| **46 conteneurs arrêtés** (classes C et D) | Suppression par identifiant exact, sans `-v` ni `--force`, volumes conservés | `docker-organization-plan.md` §2.2 |
| **13 images** qui deviendraient inutilisées | Seulement après le retrait des conteneurs, si aucune dépendance, référence ni rôle de retour arrière | `docker-organization-plan.md` §2.3 |
| Niveau 2 (31 images), alias, cache de build, volumes | Aucune décision prise | `docker-organization-plan.md` §3 |
| Convention de nommage des futures images | Proposée, non adoptée | `docker-organization-plan.md` §4 |

Reprise : revérifier l'état avec un nouvel inventaire par identifiant SHA-256 avant toute suppression, car les listes peuvent avoir changé.

## Backlog transversal (hors maintenance Docker)

| Élément | Détail | Référence |
|---|---|---|
| **Provenance des inspections historiques** | MS01 contient 228 inspections, toutes en source `operational`, dont environ 190 sont des ré-analyses d'environ 38 images distinctes, issues des campagnes de QA et de recette du 26/12 (aucun marqueur `qualification` ni `simulation`). Elles comptent dans les KPI opérationnels de MS05. **Aucune donnée n'a été supprimée ni reclassée.** Solution à étudier : un marqueur de campagne à l'enregistrement et un filtre d'affichage, sans réécrire l'historique. À décider avec l'encadrant avant la soutenance. | `docs/refactoring/corr1-report.md` (Cohérence des données) |
