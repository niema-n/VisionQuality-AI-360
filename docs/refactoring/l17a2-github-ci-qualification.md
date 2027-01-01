# L17.A.2 — Publication GitHub et qualification CI/CD distante

Dépôt privé : https://github.com/niema-n/VisionQuality-AI-360 (visibilité privée vérifiée par l'API à la création). Historique : un commit d'instantané (`a025aa3`) puis des commits de correction, sans force push. Le dépôt de développement, son historique et ses remotes n'ont pas été modifiés. Auteur des commits de livraison : adresse noreply GitHub du propriétaire, configurée uniquement dans le dépôt de livraison.

## Verdicts

| Tâche | Verdict |
|---|---|
| T1 Identité GitHub, adresse noreply | **GO** (compte `niema-n`, jeton existant du gestionnaire d'identifiants, droits `repo` et `workflow`) |
| T2 Dépôt privé et instantané | **GO** (nom libre, LICENSE, NOTICE, PROVENANCE.md présents) |
| T3 Exclusions, secrets, droits | **GO** (1 120 fichiers, 38 exclusions voulues, gitleaks sans fuite, aucun poids ni jeu de données) |
| T4 Exécution des workflows | **GO après corrections** : premiers runs rouges réels, six défauts corrigés, tous verts en fin de phase |
| T5 Image PostgreSQL corrigée | **NO-GO** : le digest du 2026-12-19 (PostgreSQL 17.12) contient toujours `gosu` CVE-2025-68121 (corrigeable) ; aucun épinglage proposé |
| T6 Corrections portabilité/CI | **GO** (synchronisées dans les deux dépôts) |
| T7 Résultats par workflow | voir le tableau |
| T8 Documentation | **GO** |

## Exécutions GitHub Actions (état final)

| Workflow | Déclencheur | Résultat final | Lien |
|---|---|---|---|
| ci | push | **vert** (15 jobs, dont MS07 sur PostgreSQL 17 réel sans test ignoré) | https://github.com/niema-n/VisionQuality-AI-360/actions/runs/53066364100 |
| security | push | **vert** (gitleaks arbre + historique, Trivy fs + SBOM, Trivy des huit images avec politique bloquante) | https://github.com/niema-n/VisionQuality-AI-360/actions/runs/53066364136 |
| docker-smoke | manuel (`workflow_dispatch`) | **vert** | https://github.com/niema-n/VisionQuality-AI-360/actions/runs/53066366486 |
| ci-heavy | manuel | **vert** (MS02 : 279 réussis, 55 ignorés avec raison explicite) | https://github.com/niema-n/VisionQuality-AI-360/actions/runs/53063312766 |
| release-manual | manuel | **vert** (artefact seulement, aucune publication) | https://github.com/niema-n/VisionQuality-AI-360/actions/runs/53061662406 |
| postgres-candidate | manuel | **rouge voulu** : la politique bloque `gosu` | https://github.com/niema-n/VisionQuality-AI-360/actions/runs/53061298529 |

Non exécutés sur GitHub : `docker-smoke` et `ci-heavy` ne se déclenchent pas sur un simple push (chemins de pull request, planification hebdomadaire) ; ils ont été lancés à la main. Le `schedule` de `security` et de `ci-heavy` n'a pas encore tourné.

## Premiers runs rouges et corrections (aucune barrière affaiblie)

1. **CI / Ruff** : ligne de 123 caractères dans `l15c_stack.py`. Corrigé.
2. **CI / observabilité** : le tableau de bord MLOps suivi contenait quatre panneaux ajoutés à la main (DEP.3C.C) absents du générateur. Le générateur les contient maintenant ; le fichier régénéré est sémantiquement identique.
3. **CI / MS06** : l'image runtime n'a plus pip (L16.F.E) et l'outil de test l'appelait. Les paquets de test sont installés avec un pip jetable.
4. **CI Heavy / MS02** : cinq tests dépendaient de gabarits `evidence/` non livrés. Ils sont ignorés avec une raison explicite quand ces fichiers manquent (55 ignorés).
5. **Docker Smoke** : disque insuffisant sur le runner (le contrôle de 15 Go est conservé ; le workflow libère de l'espace) ; étiquette d'image `net4` ; image data engineering manquante ; le manifeste d'identités techniques se lisait dans `evidence/` (copie suivie à côté de `net4.py`) ; sonde `/metrics` limitée aux services Python écoutant sur 8000.
6. **Security** : vert dès le premier run.

## T5 — candidat PostgreSQL

`postgres@sha256:b05ed042…da3b8` (PostgreSQL 17.12, créé le 2026-12-19, id `41bd62b1…`) : Trivy trouve quatre CRITICAL. Trois sont exemptés individuellement (libsqlite3-0, zlib1g, libxml2). **`gosu` CVE-2025-68121 reste bloquant** (Go 1.24.6, corrigé dans 1.24.13). Les tests MS07 n'ont pas été exécutés sur ce candidat, la politique ayant échoué avant. Aucun épinglage ni redéploiement local. Voies : attendre une image officielle reconstruite, ou construire une image dérivée avec un `gosu` corrigé (nouveau composant, à décider).

## Décisions restantes

1. Accepter que la CI de `postgres-candidate` reste rouge tant qu'aucune image corrigée n'existe, ou décider d'une image dérivée.
2. Première exécution planifiée (lundi 04:17 UTC pour `security`, dimanche 03:43 UTC pour `ci-heavy`) à observer.
3. Supprimer l'ancien `origin` du dépôt de développement : non fait, à votre demande ultérieure. Le dépôt de livraison a son `origin` sur le nouveau dépôt.
