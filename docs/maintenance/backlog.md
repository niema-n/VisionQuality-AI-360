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
