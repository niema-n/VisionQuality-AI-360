# Documentation technique de VisionQuality AI 360

Document de synthèse (L17.B.1). Il décrit **ce qui est réellement implémenté ou testé**, à l'état gelé du 2026-12-31 (commit de développement `14db16ea`, pile principale `net17`). Il renvoie aux rapports existants au lieu de les recopier : chaque chapitre cite ses sources, et le [catalogue des preuves](08-catalogue-des-preuves.md) les relie aux commits.

## Chapitres

| # | Chapitre | Contenu |
|---|---|---|
| 1 | [Architecture](01-architecture.md) | composants, 24 conteneurs, stockage, réseaux, versions déployées |
| 2 | [Microservices](02-microservices.md) | responsabilités, technologies, routes, persistance et sécurité de MS01 à MS07 |
| 3 | [Data Engineering](03-data-engineering.md) | audit, Bronze/Silver/Gold, Pandera, DVC, PostgreSQL, MinIO, publication, jeux de données |
| 4 | [Modèles d'IA](04-modeles-ia.md) | PatchCore/PaDiM, Screw, Washer, YOLO26n, routage : données, métriques, limites |
| 5 | [MLOps](05-mlops.md) | MLflow, registre gouverné, promotion et retour arrière, revue humaine, dérive, Prefect |
| 6 | [Assistant, vidéo, prédictif](06-assistant-video-predictif.md) | MS06 et Tool Calling, détecteur, ByteTrack, flux, qualité prédictive |
| 7 | [Sécurité et infrastructure](07-securite-infrastructure.md) | JWT/RBAC, Docker, Kubernetes, Terraform, GitHub Actions, observabilité |
| 8 | [Catalogue des preuves](08-catalogue-des-preuves.md) | invariants, rapports, tests, commits, statuts |
| 9 | [UML et modélisation](09-uml-et-modelisation.md) | cas d'utilisation, composants, architecture globale, Data Engineering/MLOps, déploiements Docker et Kubernetes, séquences, classes, états, activités, sécurité, modèles de données ; sources et exports dans [`docs/uml/`](../uml/README.md) (L17.B.2, L17.B.2bis) |

## Légende des statuts

| Statut | Signification |
|---|---|
| **Opérationnel (QA locale)** | qualifié sur le poste de l'auteur (Windows 11, Docker Desktop, CPU) ; ne vaut ni qualification industrielle ni validation par un tiers |
| **Expérimental** | fonctionne et a été testé, mais non qualifié scientifiquement ; jamais promu |
| **NO-GO** | évalué et insuffisant selon des critères préenregistrés, ou explicitement interdit (Screw : `predictive_no_go`) |
| **Non réalisé** | décrit comme prévu ou possible ; aucune implémentation qualifiée (validation physique, INT8, Feast, haute disponibilité…) |

## Règles de lecture

- Aucune pièce **détectée** n'est une pièce **conforme** ; aucun modèle ne déclare la conformité.
- Les résultats scientifiques sont exploratoires : pas de test indépendant, pas de pièce physique, revue Bolt/Screw par IA non indépendante.
- Les simulations (mode Simulation de la webcam, jeu synthétique, labels de qualification) ne sont jamais présentées comme des validations physiques ou humaines.
- Les fichiers d'`evidence/` sont dans l'archive de l'auteur, pas dans le dépôt de livraison.

## Écarts corrigés en L17.B.1bis

Les énoncés suivants, en retard sur les faits, ont été corrigés ; les documents de phase gardent leur texte d'origine et portent une note datée.

| Document | Correction |
|---|---|
| `README.md` | versions (`net11` à `net17`), entraînement exploratoire du détecteur, TLS strict et Ubuntu 24.04 WSL2 qualifiés, workflows exécutés sur GitHub |
| `docs/ci-cd.md` | six workflows, exécutés sur GitHub (renvoi au rapport L17.A.2) |
| `docs/kubernetes.md` | nouvelle section : configurations Kubernetes testées (`net11`/`net12`, clusters jetables) et pile Docker déployée (`net11` à `net17`) |
| `docs/l15c4b-video-consolidation.md`, `docs/l15c4c-video-deployment.md` | note : révocation WebSocket de 4,1 à 4,2 s depuis DEP.3A.2, non plus 90 s |

Réserves qui subsistent : `docs/refactoring/l17a1ter-security-qualification.md` décrit des exceptions « proposées » (appliquées dans `l17a2pre-residual-risks.md`) ; `docs/kubernetes.md` conserve, hors de la nouvelle section, le vocabulaire de ses phases d'origine.

## Dépôt

Code : `services/`, `packages/`, `deploy/`, `docker/`, `tools/`, `observability/`, `deploy/k8s/` (Kustomize), `deploy/terraform/` (module kind). Licence Apache-2.0 ; composants tiers dans `NOTICE` et `PROVENANCE.md`.
