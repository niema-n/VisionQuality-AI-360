# 8. Catalogue des preuves techniques et scientifiques

Les dossiers `evidence/` (journaux, poids, résultats bruts) appartiennent à l'archive de l'auteur : ils ne sont **pas** dans le dépôt de livraison. Les rapports de `docs/` et `docs/refactoring/` le sont. Les hachages de commit sont ceux du dépôt de développement ; le dépôt de livraison n'a qu'un historique d'instantané.

## 8.1 Invariants vérifiés à chaque migration

| Invariant | Valeur | Outil |
|---|---|---|
| Fichiers gelés identiques | 35 | `services/visionquality-frontend/deploy/frozen_fingerprints.py --compare` |
| Scores de référence identiques | 150 (Bottle 42, Metal Nut 44, Screw 64) | `docker/migration/qualify_main.py` + `score150.py` |
| Conteneurs sains de la pile principale | 24 | `l15c_stack.py check` |
| Cibles Prometheus actives | 11 sur 11 | API Prometheus |

## 8.2 Modèles et résultats scientifiques

| Sujet | Verdict | Document | Commits |
|---|---|---|---|
| PatchCore / PaDiM / référence, L07–L08 | candidats expérimentaux ; Screw `predictive_no_go` | `services/ms04-ml-lifecycle/docs/l08-evaluation.md`, `model-registry.md`, `services/ms02-computer-vision/docs/screw-remediation.md` | `034f6f59` |
| YOLO26n, 10 époques | GO technique, **NO-GO scientifique** | `docs/l15c2b-training.md`, `docs/l15c2a-benchmark.md` | `08569789`, `59ce5a48`, `b5eeed11` |
| Analyse d'erreurs, OpenVINO | exploratoire | `docs/l15c2c.md` | `6348eefb` |
| Détecteur dans MS02 et le portail | expérimental, non promu | `docs/l15c2d-deployment.md` | — |
| Spécialisation des anomalies | routage avec abstention | `docs/l15c3-anomaly-specialisation.md`, `docs/l15c3c-integration.md` | `b8edfba4`, `3815e18d` |
| Remédiation Screw (E1–E5) | exploratoire GO, qualification NO-GO | `docs/l15c3b-screw-remediation.md` | `e10abe80`, `e5157bf2` |
| Washer (C1–C3) | NO-GO | `docs/l15c3d-washer-protocol.md`, `docs/l15c3d-washer-results.md` | `b60e8d1f`, `20f03716` |
| Qualité prédictive (synthétique) | NO-GO | `docs/l15ter-ml-preparation.md`, `l15ter-cd-training.md`, `l15ter-ef-predictive-module.md`, `l15ter-g-deployment.md` | `7819599c`, `adc4ec33`, `67d97aba`, `0f1e2bde` |
| Taxonomie Bolt/Screw v2, revue assistée par IA | acceptée à titre exploratoire, **non indépendante** | `docs/l15c-taxonomy-rules.md`, `docs/l15c-assisted-review-protocol.md`, `docs/l15c1-closure.md` | `d3d8f058`, `aa11d304` |

Expériences MLflow : `l15c2-exploratory-cpu` (run `99cdf78d3b3e46a39d0948737cebc81b`), `l15c2c-detector-analysis` (run `59ce8acf125445bfa75ba766987c6919`), `l15c3-screw-remediation`, `l15c3d-washer-anomaly`.

## 8.3 Plateforme, données, MLOps

| Sujet | Document | Commits |
|---|---|---|
| Découplage d'Anomalib (bibliothèque externe 2.9.0) | `docs/refactoring/decoupling-final-report.md` | `0f12a996` |
| Migrations de la pile principale (`net5` à `net17`) | `docs/refactoring/net6-migration-report.md`, `dep2b-report.md`, `dep3a2-report.md`, `l16fc-report.md`, `l16fe-final-acceptance.md`, `l16fg-final-closure.md` | `f9ea7ada`, `9f5abba2`, `fa5cdc34`, `3844e247`, `8678b6dd` |
| Data Engineering, Bronze/Silver/Gold, DVC | `docs/refactoring/l16-5-report.md`, `l16-5b-report.md` | `135b2be4`, `b39e8a4d` |
| Vidéo, suivi, persistance | `docs/l15c4-video-tracking.md`, `l15c4b-video-consolidation.md`, `l15c4c-video-deployment.md` | `ca1c3789`, `8cb706e4` |
| Monitoring après labels, dérive | `docs/refactoring/dep3c-report.md` | `662e1917`, `81a6bb66`, `9538873d` |
| Observabilité | `docs/refactoring/l16-1-report.md`, `l16-1b-report.md`, `docs/observability/README.md` | `bab293e4`, `207278b5` |
| CI/CD | `docs/ci-cd.md`, `docs/refactoring/l16-2-report.md`, `l17a2-github-ci-qualification.md` | `61df7615`, `beda0611`, `418ab96a` |
| Kubernetes, kind, Terraform | `docs/kubernetes.md`, `l16-3-report.md`, `dep3b1-report.md`, `dep3b2-report.md`, `dep3b2b-report.md`, `dep3b2c-report.md` | `4bf2a6e7`, `dea6b247`, `5a79a88c`, `b24512a6`, `d483f3b1` |
| Linux (Ubuntu 24.04 sous WSL2) | `docs/linux-wsl.md`, `docs/refactoring/linux-and-licences.md` | `82fc90ea`, `b320717c` |
| Sécurité, secrets, Trivy, SBOM | `docs/refactoring/dep3a-report.md`, `dep3d-report.md`, `dep3db-report.md`, `l17a1ter-security-qualification.md`, `l17a2pre-residual-risks.md` | `72d3a5fc`, `67e5e5e0`, `890a350f`, `21b56e85`, `26ec9699` |
| Préparation de la publication | `docs/refactoring/l17a1-release-readiness.md`, `github-publication-plan.md` | `f66e9cc9`, `0f3f34d8` |
| Conformité pédagogique (20 exigences) | `docs/pedagogical-compliance.md` | mise à jour à chaque phase |

## 8.4 Tests et exécutions

| Suite | Résultat connu | Où |
|---|---|---|
| MS07 sur PostgreSQL 17 réel | 51 réussis, 0 ignoré (job CI dédié, refuse tout ignoré) | `tools/ci/ms07_postgres.py` |
| Outils de CI, sécurité, déploiement | 195 réussis, 3 ignorés (local, 2026-12-31) | `tools/ci/tests`, `tools/security/tests`, `deploy/tests` |
| MS06 | 42 réussis | `tools/ci/service_tests.py ms06` |
| MS02 (base PyTorch) | 279 réussis, 55 ignorés avec raison explicite (preuves non livrées) | workflow `ci-heavy` |
| Portail | 49 tests Node, `tsc`, `vite build` | job `Portal` de `ci.yml` |
| Parcours navigateur (Chrome, TLS strict, 6 rôles, 11 pages) | recette finale | `docs/refactoring/l16fe-final-acceptance.md`, `l16ff-closure.md` |
| Exécutions GitHub Actions réelles | voir `l17a2-github-ci-qualification.md` | dépôt privé de livraison |

## 8.5 Statuts globaux

| Domaine | Statut |
|---|---|
| Plateforme sept microservices, portail, JWT/RBAC, registre, observabilité | opérationnelle (qualifiée sur le poste de l'auteur) |
| PatchCore Bottle et Metal Nut | expérimentaux |
| PatchCore Screw | diagnostic, revue humaine obligatoire |
| Détecteur YOLO26n, suivi vidéo | expérimentaux (simulation) |
| Washer (anomalies), qualité prédictive | NO-GO |
| Assistant MS06 | expérimental |
| Validation physique (webcam, pièces) | **non réalisée** |
| Redistribution des poids PatchCore | non établie (réponse de MVTec attendue) |
