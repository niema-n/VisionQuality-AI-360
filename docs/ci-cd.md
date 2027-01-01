# CI/CD GitHub Actions (L16.2)

Six workflows (les cinq d'origine et `postgres-candidate.yml`, ajouté en L17.A.2) et une configuration Dependabot, tous dans `.github/`.
**Mise à jour L17.A.2 (2027-01-01) :** ils ont été exécutés sur GitHub dans le dépôt privé de livraison ; les résultats réels, les défauts corrigés et les liens des exécutions sont dans `docs/refactoring/l17a2-github-ci-qualification.md`. La section « Ce qui est validé localement » ci-dessous décrit l'état avant cette exécution et reste valable pour la validation locale.

## Les workflows

| Fichier | Déclencheur | Rôle |
|---|---|---|
| `ci.yml` | pull request, push `main`, manuel | Ruff, typage (mypy, périmètre ci-dessous), cohérence des verrous locaux, outils de déploiement, politique des workflows ; tests de la bibliothèque et des services dans Docker (matrice) ; Pandera et pipeline L15ter ; portail (typecheck, tests, build) ; règles Prometheus/Alertmanager, contrat de métriques, tableaux de bord générés, rendu Compose |
| *(job `infrastructure` de `ci.yml`)* | idem | Terraform 1.17.3 (`fmt -check`, `init -lockfile=readonly`, `validate`) et Kustomize 5.8.1 (`build` des profils léger et complet) ; binaires téléchargés avec vérification SHA-256 |
| `security.yml` | pull request, push `main`, lundi, manuel | gitleaks sur l'arbre suivi (`git archive`), garde `check_staged.py --tracked`, Trivy (vulnérabilités HIGH/CRITICAL corrigeables, table), SBOM CycloneDX, en artefacts |
| `docker-smoke.yml` | pull request touchant Docker/déploiement/services légers, manuel | construit ms07, ms04, ms01 et le portail, démarre le profil demo **sans artefacts de modèles** (`--allow-missing-artifacts`), vérifie le portail en HTTPS avec la CA générée et la fermeture de `/metrics` sans jeton |
| `ci-heavy.yml` | manuel, dimanche | image de base PyTorch/Anomalib et tests de MS02 (long, gros téléchargement) |
| `release-manual.yml` | **manuel uniquement** | archive des sources suivies, empreintes SHA-256, SBOM et empreintes d'images, conservés comme **artefact de workflow** ; aucune publication, aucun tag, aucune release, aucun déploiement |
| `dependabot.yml` | hebdomadaire | mises à jour des actions épinglées uniquement |

## Choix de sécurité

- Jeton `GITHUB_TOKEN` en lecture seule : `permissions: {}` au niveau du workflow, `contents: read` par job ; aucun `write`, aucun secret, aucun `pull_request_target`/`workflow_run`.
- Toutes les actions sont **épinglées par SHA de commit** (version en commentaire) ; les images utilisées par `docker run` dans un workflow sont épinglées par digest, sauf les images construites dans le même job (`vq360-*`). `tools/ci/check_workflows.py` fait respecter ces règles (tests : `tools/ci/tests`).
- `actions/checkout` avec `persist-credentials: false` ; pas de contexte non fiable (`github.event.*`, `inputs.*`) dans une commande `run:` (passage par variable d'environnement).
- Les tests de services s'exécutent depuis les fichiers suivis uniquement, sans volume, sans modèle privé, sans pile locale.
- Les modèles PatchCore, les jeux de données et les poids YOLO ne sont ni utilisés ni publiés par ces workflows.
- Pas de remontée SARIF (elle exigerait `security-events: write`) ; les rapports sont des artefacts.

## Commandes exécutables en local (mêmes commandes que le CI)

```bash
python tools/ci/check_workflows.py                 # politique des workflows
python tools/ci/service_tests.py library           # bibliothèque JWT + observabilité
python tools/ci/service_tests.py ms01              # ms01, ms02 (image de base lourde), ms03, ms04, ms04-tracking, ms05, ms06, ms07
python tools/ci/deployment_checks.py               # promtool, amtool, contrat de métriques, tableaux de bord, Compose
python -m pytest -q deploy/tests tools/security/tests tools/ci/tests
```
`actionlint` n'est pas installé sur l'hôte : il est exécuté par son image Docker épinglée par digest
(`rhysd/actionlint@sha256:b1934ee5…5667`, montage du dépôt en lecture seule).

## Ce qui est validé localement, et ce qui ne l'est pas

Voir `docs/refactoring/l16-2-report.md` pour les résultats mesurés. **Non vérifié tant qu'une exécution GitHub réelle n'a pas eu lieu** :

- le comportement des actions épinglées (téléchargement, caches `setup-node`), les temps d'exécution sur les runners, l'espace disque (build MS02) ;
- le workflow `docker-smoke.yml` : la chaîne complète n'est pas rejouable localement sans démarrer une seconde pile ; seules ses commandes unitaires, sa syntaxe (actionlint) et sa conformité à la politique sont vérifiées ;
- Trivy : depuis L17.A.1bis le workflow est **bloquant pour les CRITICAL** (`tools/ci/trivy_policy.py`) : un CRITICAL corrigeable échoue toujours ; un CRITICAL sans correctif échoue sauf exception individuelle, motivée et datée (120 jours au plus) dans `tools/security/trivy_exceptions.json`, aujourd'hui `CVE-2025-7458` (`libsqlite3-0`), `CVE-2023-45853` (`zlib1g`), `CVE-2026-120506` (`orjson`, outil DVC et workbench) et `CVE-2026-6653` (`libxml2`, PostgreSQL), limitées par `applies_to`, échéance 2027-03-31. Les HIGH restent un rapport. Rien n'est filtré des rapports (artefacts `security-reports` et `trivy-images`). Le job `images` (hors pull request) construit et scanne les huit images de service légères ; MS02 (base PyTorch) et les images tierces en sont exclues. **Le bruit de fond réel n'est pas connu tant que GitHub n'a pas exécuté le job** : un CRITICAL sans exception, par exemple `gosu` (`CVE-2025-68121`, corrigeable, image `postgres:17-bookworm`), le fera échouer ;
- les tests MS07 qui exigent PostgreSQL (`MS07_TEST_POSTGRES=1`) : le job `ms07-postgres` de `ci.yml` démarre le PostgreSQL 17 du Compose de MS07 dans un projet jetable (`tools/ci/ms07_postgres.py`, exécutable en local), exige `MS07_REQUIRE_POSTGRES=1` (les fixtures échouent au lieu d'ignorer) et refuse tout test ignoré ou moins de 30 tests réussis. Exécuté en local (51 tests réussis, aucun ignoré, projet jetable supprimé ; `VQ360_CI_SUBNET=10.252.98.0/26` impose un sous-réseau si les plages d'adresses de Docker sont épuisées, inutile sur un runner) ; son exécution sur GitHub reste à faire ;
- le typage mypy ne porte que sur le code écrit pour l'observabilité et le CI (`tools/ci/mypy.ini`) ; le reste du dépôt n'est pas annoté de façon suffisante pour être bloquant. Les versions de mypy et de ses stubs sont épinglées mais ne font pas partie du jeu d'outils verrouillé par hachage.

## Étiquettes de sauvegarde

`docker/migration/backup_main.py` ne déplace plus l'étiquette `:pre-net5`. Il crée désormais une étiquette **immuable** `pre-<nom du dossier de sauvegarde>` pour chaque image sauvegardée, et ne remplace jamais une étiquette existante.

## Candidat PostgreSQL (L17.A.2)

Le workflow manuel `postgres-candidate.yml` télécharge une image `postgres:17-bookworm` par digest, la scanne avec la politique bloquante (aucune exception nouvelle) et rejoue la suite MS07 sur PostgreSQL réel. Un run vert est la preuve requise avant d'épingler le digest dans les fichiers Compose ; l'épinglage reste un changement séparé et relu.
