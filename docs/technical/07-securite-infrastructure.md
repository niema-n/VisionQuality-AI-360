# 7. Sécurité, Docker, Kubernetes, Terraform, CI/CD et observabilité

## 7.1 Sécurité applicative

| Mécanisme | Implémentation | Preuve |
|---|---|---|
| Authentification | MS07 : JWT RS256, jeton d'accès de 300 s au plus, rafraîchissement 7 jours par défaut, JWKS sur `/.well-known/jwks.json`, limitation de débit des connexions (fenêtre configurable) | `services/ms07-authentication/README.md` |
| Audience | un jeton n'est valable que pour le service visé ; validation commune (`packages/vq360-jwt-contract`) | tests `ms07`, qualifications `net4` à `net6` |
| Rôles | `admin`, `operator`, `data_engineer`, `ml_engineer`, `quality_manager`, `viewer` ; permissions par route (`inspections:*`, `models:read|publish|deploy`, …) ; menu du portail selon les permissions | `l16fe-final-acceptance.md` (6 rôles, 11 pages) |
| Révocation de session | jeton d'accès sans état (validité résiduelle mesurée 293 s) ; flux WebSocket coupés en 4,1 à 4,2 s | `dep3a2-report.md` |
| Identités techniques | 8 identités de moindre privilège pour les appels de service ; introspection interne | `docs/isolated-bootstrap-bundle.md` |
| Clés API (identités techniques) | secret montré une seule fois ; ni secret ni empreinte dans les listes ; portées bornées au droit du compte ; expiration, rotation, révocation, audit, limitation de débit de l'échange `POST /v1/auth/api-key-tokens` | `dep3a2-report.md` (T4) |
| Secrets | générés localement au premier démarrage sous `.vq360/state` (ignoré par Git, accès utilisateur) ; jamais dans Git | `tools/security`, gitleaks |
| TLS | passerelle TLS 1.2/1.3 ; CA locale limitée à `localhost` ; Chrome qualifié en TLS strict sans contournement ; les services vérifient les certificats entre eux (publisher) | `dep3a3-report.md` |
| Poids de modèles | SHA-256 vérifié avant chargement ; MS02 refuse de servir des poids altérés | `artifacts/manifest.json` |

**Limite assumée :** la protection des prédictions par clé API complète JWT/RBAC, elle ne le remplace pas. Les identités humaines n'utilisent que JWT.

## 7.2 Docker

- Images construites **uniquement à partir de fichiers suivis par Git** ; chaque service a son `pyproject.toml` et son `uv.lock` (uv dans les images) ; Anomalib est une dépendance externe figée (`docker/ms02-base`).
- Durcissement, **vérifié statiquement dans les Dockerfiles et fichiers Compose** (L17.B.1bis) :
  - *Utilisateur non root* (`USER` numérique) dans les Dockerfiles de MS01 à MS07, du portail, de l'atelier, de MinIO et de l'environnement L15ter. Exceptions : `docker/ms02-base` (image de base, l'image MS02 qui en dérive fixe `USER 10002`) et `services/ms03-data-engineering/dvc-tool` (outil DVC lancé à la demande, sans `USER`).
  - *`cap_drop: [ALL]` et `no-new-privileges`* dans les fichiers Compose de base des services et de l'observabilité ; exception : cAdvisor (`cap_drop: []`, il a besoin de privilèges d'observation de l'hôte). Les fichiers `compose.*-l15c*.yaml` de la pile principale sont des surcharges qui n'ajoutent que des montages, étiquettes et métriques : ils héritent des fichiers de base.
  - *Système de fichiers en lecture seule* (`read_only: true`) dans la plupart des fichiers de base, pas tous ; *limite de mémoire* dans les fichiers de base ; *limite de processus* (`pids_limit`) dans la plupart des fichiers de base, mais **pas dans `compose.yaml` de MS03 ni dans `observability/compose.yaml`**.
  - Bases PostgreSQL sans port publié ; images runtime de MS02 et MS06 **sans pip** (suppression dans le Dockerfile).
  - Non vérifié ici : le comportement d'exécution de chaque conteneur (relevé dans les rapports `dep3d-report.md` et `dep3db-report.md`).
- Piles : principale (`l15c_stack.py`), isolée (`docker/net4/net4.py`, préfixe configurable), portable (`deploy/vq360.py`, profils `demo` ≈ 1,7 Gio et `full` ≈ 2,8 Gio).
- Migrations : sauvegarde vérifiée (SHA-256, restauration testée), étiquettes d'image immuables (`netN`), retour arrière exercé à chaque étape (`docs/refactoring/net6-migration-report.md`, `main-stack-migration-plan.md`).

## 7.3 Kubernetes et Terraform (`docs/kubernetes.md`)

- **kind** (un nœud, Kubernetes 1.37) créé et détruit par **Terraform 1.17.3** (fournisseurs verrouillés, plan/apply/destroy vérifiés sur un périmètre jetable) ; **Kustomize 5.8.1** pour les profils (`deploy/k8s/base`, `overlays/light|full|full-assistant|full-gateway|full-orchestration` ; `deploy/terraform/`).
- **Qualifié :** profil léger (MS07 + PostgreSQL + portail, NetworkPolicies, quotas) ; qualifications de clôture DEP.3B.2/2B/2C (passerelle TLS nginx, publisher HTTPS, Prefect, MS06 avec accès Ollama restreint).
- **Écart avec la pile Docker déployée :** les manifestes référencent `net11` et `net12` alors que la pile déployée est en `net11` à `net17` (observabilité, vidéo, qualité prédictive, module de labels de MS05 `net13`, correctifs de L16.F) ; les qualifications Kubernetes ont eu lieu dans des clusters kind jetables et **ne couvrent pas** les images `net13` à `net17` (`docs/kubernetes.md`, section « Configurations testées et pile Docker déployée »).
- **Écrit, non qualifié comme ensemble :** profil complet (7 microservices, MinIO, DVC, Prefect, Ollama) ; état éphémère documenté ; pas d'Ingress, pas de haute disponibilité, pas de Prometheus/Grafana dans Kubernetes.

## 7.4 GitHub Actions (`docs/ci-cd.md`, `docs/refactoring/l17a2-github-ci-qualification.md`)

Six workflows, permissions minimales, actions épinglées par SHA, images épinglées par digest :

| Workflow | Déclencheur | Contenu |
|---|---|---|
| `ci` | pull request, push, manuel | Ruff, typage, verrous locaux, tests par service dans Docker, **MS07 sur PostgreSQL 17 réel sans test ignoré**, Pandera et pipeline L15ter, portail, Terraform/Kustomize, observabilité (promtool, amtool, contrat de métriques, tableaux de bord régénérés) |
| `security` | pull request, push, lundi, manuel | gitleaks (arbre et historique complet), Trivy fs + SBOM CycloneDX, Trivy des huit images de service avec **politique bloquante** (`tools/ci/trivy_policy.py`) |
| `docker-smoke` | chemins de PR, manuel | démarrage du profil `demo` sans artefacts de modèles, portail en HTTPS, `/metrics` fermé sans jeton |
| `ci-heavy` | manuel, dimanche | tests MS02 sur la base PyTorch/Anomalib |
| `release-manual` | manuel | produit un paquet de livraison (artefact), sans publication |
| `postgres-candidate` | manuel | scanne et teste une image PostgreSQL candidate par digest |

**Politique Trivy :** un CRITICAL corrigeable bloque toujours ; un CRITICAL sans correctif bloque sans exception individuelle, datée (120 jours au plus) et limitée à un composant (`applies_to`). Exceptions actives (échéance 2027-03-31) : `libsqlite3-0` CVE-2025-7458, `zlib1g` CVE-2023-45853, `orjson` CVE-2026-120506 (outil DVC et workbench), `libxml2` CVE-2026-6653 (PostgreSQL). **Non exempté :** `gosu` CVE-2025-68121 (corrigeable) dans `postgres:17-bookworm`, ce qui laisse `postgres-candidate` rouge. Risques résiduels des images tierces MinIO et cAdvisor (hors du job `images`) : `docs/refactoring/l17a2pre-residual-risks.md`.

**État des exécutions réelles (2027-01-01) :** `ci`, `security`, `docker-smoke`, `ci-heavy`, `release-manual` verts après correction de six défauts de portabilité ; `postgres-candidate` rouge voulu.

## 7.5 Observabilité (Prometheus, Grafana, Alertmanager)

- Profil Docker Compose optionnel (`observability/`), actif dans la pile principale : Prometheus v3.17.0, Alertmanager v0.35.1, Grafana (provisionnement automatique), cAdvisor, `obs-alert-sink` (récepteur d'alertes local avec contrôle de santé). Versions et digests verrouillés.
- **Contrat de métriques commun** (`observability/check_contract.py`, 63 métriques déclarées) exposé par `/metrics` des sept services derrière un **jeton de scrape** ; 11 cibles, toutes actives. Interdits : secrets, identités d'utilisateurs, étiquettes à cardinalité non bornée (`VQMetricsSeriesOverflow`) ; la simulation est séparée de la production par l'étiquette `data_origin`.
- **5 tableaux de bord** (générés par `build_dashboards.py`, vérifiés en CI) : Infrastructure, Microservices, Computer Vision / IA, Data Engineering / MLOps, Sécurité.
- **24 règles d'alerte** (`observability/prometheus/rules/vq360.rules.yml`), dont `VQTargetDown`, `VQHighErrorRatio`, `VQHighLatencyP95`, `VQVisionCapacityReached`, `VQVideoFramesDropped`, `VQModelsNotReady`, `VQQualityCycleStale`, `VQDriftDetectedProduction`, `VQLabelCoverageLow`, `VQLoginFailureBurst`, `VQRefreshReuseDetected`, `VQContainerMemoryHigh`. Tests de déclenchement et de résolution par `promtool` ; Alertmanager avec inhibitions ; alertes **techniques** uniquement, aucune action automatique.
- Surcoût d'instrumentation mesuré par `observability/overhead_bench.py` ; rapports `l16-1-report.md`, `l16-1b-report.md`, `dep3c-report.md`.
