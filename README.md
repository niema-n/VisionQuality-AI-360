# VisionQuality AI 360

Plateforme d'inspection visuelle industrielle à sept microservices, avec un portail web, une gouvernance des modèles et une revue humaine obligatoire pour les décisions à risque. Projet académique.

> **État honnête du projet.** Les fonctions marquées « opérationnel » ont été qualifiées sur le poste de l'auteur (Windows 11, Docker Desktop, CPU). La pile principale tourne sur des images `:net7` à `:net22` selon le service (portail `:net21`, assistant MS06 `:net22`, détail dans [`docs/technical/`](docs/technical/01-architecture.md)) construites depuis les fichiers suivis. Les profils `demo` et `full` ont été démarrés depuis un **clone vierge sous Windows** ; Ubuntu 24.04 sous WSL2 et la validation TLS stricte du navigateur sont qualifiés ; l'entraînement du détecteur de fixations est **exploratoire** et non qualifié scientifiquement ; Linux natif et macOS ne sont pas validés (voir [Limites](#limites-et-état-de-validation)).

## Vue d'ensemble

VisionQuality AI 360 est une plateforme **conçue et développée pour ce projet** : sept microservices indépendants, chacun avec son API, sa base ou son stockage, ses tests et son contrat d'authentification, reliés par une passerelle HTTPS et un portail web. Les modèles de détection d'anomalies ne sont qu'un composant parmi d'autres : l'apport de la plateforme est la **gouvernance** (qui peut décider quoi, avec quelle preuve) autour de l'inférence.

```mermaid
flowchart LR
    U[Opérateur / administrateur] --> P[Portail React]
    P --> G[Passerelle HTTPS]
    G --> MS01[MS01 Inspection]
    G --> MS03[MS03 Data Engineering]
    G --> MS04[MS04 ML Lifecycle]
    G --> MS05[MS05 Quality Intelligence]
    G --> MS06[MS06 Assistant]
    MS01 --> MS02[MS02 Computer Vision]
    MS02 --> MS04
    MS01 & MS02 & MS03 & MS04 & MS05 & MS06 -. jetons et sessions .-> MS07[MS07 Authentication]
```

## Architecture

| Service | Rôle | Statut |
|---|---|---|
| MS01 Inspection | inspections, historique, revue humaine, passerelle TLS (Nginx) | opérationnel (QA locale) |
| MS02 Computer Vision | inférence CPU de PatchCore à poids vérifiés par SHA-256, flux WebSocket | opérationnel (QA locale) ; Bottle et Metal Nut expérimentaux, Screw diagnostic seulement |
| MS03 Data Engineering | audit et qualification de jeux de données, versions publiées | opérationnel (QA locale) |
| MS04 ML Lifecycle | suivi des expériences (MLflow), registre, promotion et retour arrière gouvernés | opérationnel (QA locale) |
| MS05 Quality Intelligence | indicateurs qualité, dérive, alertes sans action automatique | opérationnel (QA locale) |
| MS06 Assistant | assistant multimodal local (Ollama), hypothèses étiquetées, validation humaine | expérimental |
| MS07 Authentication | JWT liés à une audience, rôles, PostgreSQL | opérationnel (QA locale) |
| Portail | interface React/TypeScript, menu selon les permissions MS07, mode Simulation de la webcam | opérationnel (QA locale) |

## Ce qui est expérimental ou prévu

- **Expérimental:** détecteur de fixations Bolt/Nut/Screw/Washer (YOLO26n, CPU) — un entraînement exploratoire de 10 époques a eu lieu (mAP50 0,947 sur la validation du projet, **NO-GO scientifique**, aucun test indépendant, modèle non promu), les validations humaines de qualification ne sont pas signées ; flux webcam réel (seul le mode Simulation a été testé).
- **Qualifié depuis DEP.3 :** TLS strict avec le CA local approuvé (`docs/refactoring/dep3a3-report.md`) ; Ubuntu 24.04 sous WSL2 (`docs/linux-wsl.md`). Linux natif et macOS : non validés.
- **Restriction scientifique inchangée:** pour Screw, la qualification prédictive reste NO-GO et la revue humaine est obligatoire.

## Contributions originales

Tout ce qui suit a été écrit pour ce projet (voir le code sous `services/`, `packages/`, `deploy/`, `docker/`, `tools/`) :

- **Sept microservices** et un portail React/TypeScript, avec contrats d'API, tests ciblés et passerelle HTTPS (TLS local, certificats nommés).
- **Authentification et autorisations (MS07 + `packages/vq360-jwt-contract`)** : JWT liés à une audience, rôles, identités de service, révocation de session, réutilisation contrôlée des jetons jugée sur leur expiration réelle.
- **Gouvernance des modèles (MS04)** : registre, empreintes SHA-256, promotion explicite, retour arrière autorisé, vérifié de bout en bout sur un produit de qualification.
- **Inférence vérifiable (MS01 → MS02 → MS04)** : chaque décision porte l'identité et la version du modèle du registre ; les produits non qualifiés restent en revue humaine (Screw).
- **Qualité des données (MS03) et intelligence qualité (MS05)** : audit, versions publiées, dérive (Evidently), exécutions Prefect, alertes sans action automatique.
- **Assistant local (MS06)** : appels d'outils réels avec citations, abstention, isolation des sessions.
- **Déploiement portable** : lanceur `start.ps1`/`start.sh` (profils `demo` et `full`), génération des secrets et du TLS, manifeste d'artefacts vérifiés par SHA-256, migration contrôlée de la pile avec sauvegarde vérifiée et retour arrière.
- **Qualification des données de fixations** : taxonomie versionnée, revue assistée par IA avec traçabilité de provenance, partitions groupées sans fuite, préflight d'entraînement local sur CPU avec garde-fous, superviseur et suivi MLflow.
- **Outils de sécurité Git** (`tools/security`) : détection de secrets dans les fichiers indexés et dans l'historique.

## Composants tiers

- **Anomalib** (Apache-2.0, © Intel Corporation et contributeurs) fournit le moteur d'anomalie (PatchCore, PaDiM) comme **bibliothèque externe figée** (`anomalib==2.9.0`, image `docker/ms02-base`). Son code source n'est pas dans ce dépôt : il est installé depuis PyPI dans l'image de base. Voir [NOTICE](NOTICE) et [PROVENANCE.md](PROVENANCE.md).
- PyTorch, OpenVINO, scikit-learn, FastAPI, MLflow, CVAT, Ultralytics (AGPL-3.0, usage exploratoire académique), Ollama, etc. Leurs licences restent les leurs.

## Prérequis

| | Profil `demo` | Profil `full` |
|---|---|---|
| Docker | Docker Desktop (Windows/macOS) ou Docker Engine + Compose v2 (Linux) | idem |
| Python | 3.11 ou plus (le lanceur n'utilise que la bibliothèque standard) | idem |
| Mémoire libre | 4 Go | 6 Go (+ 2 Go si l'assistant est utilisé) |
| Disque libre | 15 Go (images) | 25 Go |
| Processeur | CPU seul, aucun GPU | idem |
| Réseau | au premier démarrage : construction des images (PyPI, PyTorch CPU, Docker Hub) | idem |

## Démarrage rapide

**Objectif de publication, pas une fonction déjà validée depuis un clone vierge** (voir [Limites](#limites-et-état-de-validation)).

Windows (PowerShell) :

```powershell
git clone https://github.com/niema-n/VisionQuality-AI-360.git
cd VisionQuality-AI-360
.\start.ps1            # profil demo ; .\start.ps1 -Profile full ; .\start.ps1 -Doctor pour vérifier seulement
.\stop.ps1             # arrêt propre, sans supprimer les volumes
```

Si PowerShell refuse le script : `powershell -NoProfile -ExecutionPolicy RemoteSigned -File .\start.ps1`.

Linux / macOS :

```bash
git clone https://github.com/niema-n/VisionQuality-AI-360.git
cd VisionQuality-AI-360
bash start.sh            # profil demo ; bash start.sh --profile full ; bash start.sh doctor
bash stop.sh
```

Le lanceur (`deploy/vq360.py`) : vérifie Docker, la mémoire, le disque, les ports et les artefacts (`doctor`), construit les images à partir des fichiers suivis, génère localement secrets et certificats au premier démarrage, initialise bases et identités de manière idempotente, démarre les services dans l'ordre en attendant leurs contrôles de santé, puis affiche l'adresse du portail (`https://127.0.0.1:9743/` par défaut). Il est relançable sans perte de données ; `stop` conserve volumes, secrets et artefacts.

## Profils

| Profil | Services | Usage |
|---|---|---|
| `demo` | MS07 (authentification), MS04 (+ MLflow), MS02, MS01, portail, passerelle HTTPS | démonstration réelle, ≈ 1,7 Go de mémoire |
| `full` | `demo` + MS03 (PostgreSQL, MinIO), MS05 (Prefect), MS06, atelier de données/ML | toutes les fonctions, ≈ 2,8 Go + modèle de l'assistant |

L'assistant MS06 est facultatif (`--with-assistant` dans `demo`, `VQ360_ASSISTANT=off` pour l'exclure de `full`) : il exige Ollama sur l'hôte et `python deploy/vq360.py ollama` (modèle `qwen3-vl:2b-instruct`, licence Apache-2.0, vérifié par son digest épinglé). CVAT et les entraînements ne font jamais partie du démarrage.

### Publier un jeu de données dans le catalogue (service optionnel)

Le bouton « Publier » de Data Studio envoie la requête à un service HTTPS dédié (`ms03-publisher`), que la passerelle atteint avec vérification du certificat. Ce service est un profil optionnel de la pile principale, arrêté par défaut ; sans lui, la publication répond « Secure publication listener unavailable » (503, refus volontaire). Pour l'activer sur la pile de l'auteur :

```bash
L15C_PUBLISHER=on python services/visionquality-frontend/deploy/l15c_stack.py up
```

Il monte les racines Silver et Gold du jeu synthétique ; un autre jeu exige ses propres racines. La publication est idempotente : la rejouer ne renvoie aucun objet. Réservée aux rôles `data` et `admin`. Qualification : `docs/refactoring/l16fg-final-closure.md`.

## Modèles et jeux de données

Le dépôt **ne contient pas** les poids PatchCore ni les jeux MVTec : les droits de redistribution ne sont pas établis (`artifacts/manifest.json`, `docs/refactoring/models-and-redistribution.md`). L'inférence réelle exige les artefacts du manifeste (3 modèles, manifeste figé, graine du registre MS04), livrés séparément par le propriétaire :

```bash
python deploy/vq360.py artifacts import <dossier-reçu>   # refuse tout fichier dont le SHA-256 diffère
python deploy/vq360.py artifacts verify
```

Sans eux, `start` s'arrête avec la liste des fichiers manquants ; `--allow-missing-artifacts` démarre seulement la plateforme (authentification, portail, passerelle) et affiche que l'inférence, le registre et MLflow sont **indisponibles** (aucune simulation présentée comme une inférence). Un catalogue MS03 vide signifie qu'aucun jeu n'a été publié, pas qu'une démonstration est chargée. Restrictions scientifiques inchangées : Bottle et Metal Nut expérimentaux, Screw diagnostic uniquement avec revue humaine obligatoire.

## Initialisation sécurisée

Au premier démarrage, le lanceur génère sous `.vq360/state` (ignoré par Git, accès réservé à l'utilisateur) les mots de passe de base de données, la clé de signature JWT, l'autorité de certification locale et les certificats, les identités techniques de service et les comptes `vq-admin`, `vq-operator`, `vq-quality`, `vq-data`, `vq-ml`, `vq-viewer`. Aucun secret n'est affiché ni versionné ; les mots de passe sont dans `.vq360/state/secrets/vq-<rôle>-password` (à changer depuis la page Administration). TLS reste activé : importez `.vq360/state/tls/ca/ca.pem` dans le magasin de confiance du navigateur (la caméra l'exige). Les volumes de l'auteur ne sont jamais réutilisés (préfixe `vq360app-`).

## Configuration

Copiez `.env.example` en `.env` (ignoré par Git) pour changer profil, préfixe, ports (loopback seulement), dossiers d'état et d'artefacts. `python deploy/vq360.py doctor` signale les conflits de ports.

## Environnement Python local, VS Code, venv, Poetry et uv

Trois niveaux distincts :

1. **Environnements Docker** : chaque service construit son propre environnement à partir de son `pyproject.toml` et de son `uv.lock` (versions qualifiées, non modifiées). `uv` y est l'outil de verrouillage ; Poetry n'y est pas utilisé.
2. **Environnement local** (outils du dépôt : lint, tests ciblés des outils de déploiement, parcours navigateur facultatifs) : `.venv-vq360`, nommé `visionquality-ai-360`, déclaré une seule fois dans le `pyproject.toml` racine (`[dependency-groups]`).
3. **Un dossier `.venv` préexistant** n'est pas utilisé par le projet : n'utilisez que `.venv-vq360`.

Avec `venv` (Python 3.12 ou 3.13 ; sous Windows préférez un Python installé depuis python.org, dont l'exécutable est signé : voir Dépannage) :

```bash
python3.12 -m venv --prompt visionquality-ai-360 .venv-vq360          # Windows : py -3.12 -m venv ...
source .venv-vq360/bin/activate                                       # Windows : .venv-vq360\Scripts\Activate.ps1
pip install --require-hashes -r requirements-local.lock.txt           # outils : ruff, pytest, pyyaml
pip install --require-hashes -r requirements-browser.lock.txt         # facultatif : Playwright
```

Avec Poetry 2.2 ou plus (mêmes dépendances, mêmes versions ; testé avec Poetry 2.5.3) :

```bash
python3.12 -m venv .venv-poetry && .venv-poetry/bin/pip install "poetry>=2.2,<3"   # Poetry isolé (Windows : Scripts\python -m pip)
.venv-poetry/bin/python -m poetry install --with dev          # --with browser pour Playwright (groupe facultatif)
.venv-poetry/bin/python -m poetry check --lock                # poetry.lock est fourni
python tools/check_local_locks.py                             # échoue si poetry.lock et requirements-local.lock.txt divergent
```

Ne configurez pas `virtualenvs.in-project` : Poetry réutiliserait un éventuel dossier `.venv` existant. Poetry crée son environnement dans son cache ; `.venv-vq360` reste l'environnement `venv`.

VS Code : le dépôt fournit `.vscode/settings.json` (interpréteur `.venv-vq360`) ; choisissez une fois « Python: Select Interpreter » → `visionquality-ai-360` si un ancien choix est mémorisé par votre espace de travail. Les scripts de démarrage n'ont besoin d'aucun environnement virtuel.

## Tests ciblés

```bash
python -m unittest discover -s deploy/tests -p "test_vq360.py" -v     # lanceur, artefacts, vérifications
python -m unittest deploy.tests.test_generation -v                    # configuration rendue (Docker Compose requis)
python tools/ci/service_tests.py ms05                                 # tests d'un service dans Docker, comme le CI (library, ms01…ms07)
python tools/ci/check_workflows.py                                    # politique des workflows GitHub Actions
```

Intégration continue : `docs/ci-cd.md` (six workflows, exécutés sur GitHub dans le dépôt de livraison : `docs/refactoring/l17a2-github-ci-qualification.md`). Kubernetes, kind et Terraform : `docs/kubernetes.md`.

## Résolution des erreurs courantes

| Message | Cause et action |
|---|---|
| `The Docker daemon does not answer` | lancez Docker Desktop / `systemctl start docker` |
| `port N (VQ360_PORT_x) is already in use` | changez le port dans `.env` |
| `only X GB of memory available` | libérez de la mémoire ou utilisez `--force` à vos risques |
| `Real inference needs the artifacts…` | importez les artefacts ou utilisez `--allow-missing-artifacts` |
| `REFUSED: corrupted artifacts` | le fichier ne correspond pas au SHA-256 du manifeste : demandez-le à nouveau |
| navigateur : certificat non fiable | importez `.vq360/state/tls/ca/ca.pem` |
| `MS06 NOT READY` | installez Ollama puis `python deploy/vq360.py ollama` (facultatif) |
| Windows : « Une stratégie de contrôle d'application a bloqué ce fichier » pour un `python.exe` d'environnement virtuel ou `poetry.exe` | Smart App Control refuse les exécutables non signés sans réputation (journal Code Integrity, événement 3077) : créez l'environnement avec un Python **signé** (python.org / Python Install Manager) ; les Python « autonomes » de `uv` ne sont pas signés. Le lanceur n'a besoin d'aucun environnement |
| `ERROR network ... could not be created` au démarrage | Un autre réseau Docker utilise déjà les mêmes adresses : fixez `VQ360_SUBNET_BASE` (par exemple `10.252.52`) dans `.env` |
| MS07 « not ready » avec `OperationalError` après un changement de dossier ou une suppression de `.vq360/` | Les volumes `<préfixe>-*` d'un démarrage précédent gardent l'ancien mot de passe de base. Soit restaurez le dossier `.vq360/state` d'origine, soit choisissez un nouveau `VQ360_PREFIX` ; les volumes ne sont jamais supprimés par les scripts |
| Inspection `503 upstream_unavailable` par intermittence | MS01 abandonne après 10 s l'appel à MS02 ; sur un processeur très chargé (autres applications), une inférence CPU peut dépasser ce délai. Libérez de la mémoire et du CPU, puis recommencez |

## Mesures de qualification (profil demo, Windows, hôte chargé)

Pile principale du poste de l'auteur (24 conteneurs sains, 11 cibles Prometheus sur 11 et 35 fichiers gelés identiques ; 150 scores de référence identiques à chaque migration jusqu'à la version précédente, **non rejoués pour la version finale**) : portail `:net21`, assistant MS06 `:net22`, MS02 `:net16`, MS05 `:net13`, MS07 `:net12`, MS01, MS03 et registre MS04 `:net11`, suivi MS04 `:net7`, atelier Data Studio `:net18`. Retour arrière : `L15C_PORTAL_TAG=net20 L15C_ASSISTANT_TAG=net20 python services/visionquality-frontend/deploy/l15c_stack.py up ms06 portal` (`docs/refactoring/final-go-report.md`).

Conteneurs: 1,7 Gio de RAM; lanceur: 4 Go libres exigés (profil full: 6 Go), 15 Go de disque; inférence via la passerelle p50 0,8 à 1,2 s, p95 1,7 à 3,8 s sous charge; 5 campagnes consécutives sans erreur (`docs/refactoring/dep2b-report.md`). Les parcours navigateur de la pile principale sont joués dans Chrome en TLS strict, avec le CA local importé dans le magasin de l'utilisateur (procédure et retrait : `docs/refactoring/dep3a3-report.md`) ; sur une autre machine ce CA doit être importé de la même façon. Linux : profil `demo` démarré, arrêté, redémarré et vérifié sous Ubuntu 24.04 WSL2 (`docs/linux-wsl.md`). Profil full (clone vierge, hôte avec ~4 Go libres, `-Force`): 19 conteneurs sains, 2,6 à 2,8 Gio de RAM de conteneurs (+2 Go pour Ollama), démarrage 6 à 8 min (images en cache), 7 microservices et assistant qualifiés; catalogue MS03 sans donnée tant que rien n'est publié ; la pile principale contient une seule publication, un jeu **synthétique** CC0 (`synthetic-disc`, sans valeur scientifique), faite par le publisher (voir ci-dessous).

## Modules du portail validés (version finale)

Douze modules sont **fonctionnellement validés, chacun dans son périmètre** (`docs/refactoring/final-go-report.md`). Une validation fonctionnelle n'est ni une qualification scientifique ni une validation physique.

| # | Module | Verdict fonctionnel | Limite |
|---|---|---|---|
| 1 | Vue d'ensemble | GO | provenance des inspections historiques non séparable |
| 2 | Catalogue produits | GO | fixtures de qualification séparées des produits métier |
| 3 | Inspection image | GO | Screw : revue humaine obligatoire ; un score sous le seuil n'est jamais une conformité |
| 4 | Inspection en direct | **GO en simulation mono-flux** | capacité multi-clients partiellement qualifiée : à trois clients simultanés la poignée de main WebSocket échoue parfois, cause non démontrée ; aucune validation physique |
| 5 | Historique et révisions | GO | étiquettes de qualification distinctes des revues humaines |
| 6 | Active Learning (export d'annotations) | GO | |
| 7 | Quality Intelligence | GO | prévision évaluée seulement en simulation |
| 8 | Qualité prédictive | GO fonctionnel | **NO-GO scientifique conservé**, modèle expérimental non promu |
| 9 | Data Studio | GO | couches Bronze et Silver non exposées par l'API MS03 |
| 10 | ML Studio | GO | approbation d'une version non approuvée non rejouée |
| 11 | Assistant IA | GO | modèle Qwen3-VL 2B local, réponses rédigées depuis des outils en lecture seule |
| 12 | Administration | GO | cycle complet des clés d'API prouvé en pile isolée |

Réserves de la version finale : 150 scores de référence non rejoués (RAM insuffisante, script de rejeu non suivi), reprise des sessions vidéo après redémarrage non rejouée dans cette phase, script `l16fg_browser.py` corrigé mais non réexécuté, collecte webcam physique en attente.

## Limites et état de validation

- **Validé (Windows 11, Docker Desktop, CPU)** : profils `demo` et `full` démarrés depuis un clone vierge local avec artefacts importés ; 7 microservices, MLflow, Prefect, DVC, rollback positif sur un produit de qualification, assistant MS06 avec Qwen3-VL ; inspections Bottle/Metal Nut avec provenance du registre, Screw en revue humaine ; 150 scores de référence identiques à chaque migration. Détail : `docs/refactoring/dep2b-report.md`.
- **Non validé** : Linux natif et macOS (seul Ubuntu 24.04 sous WSL2 est qualifié), catalogue MS03 peuplé avec des données réelles, livraison à un tiers (les poids PatchCore dérivés de MVTec AD ne sont pas redistribuables tant que MVTec n'a pas répondu).
- Aucune reconnaissance mécanique qualifiée ; l'entraînement du détecteur de fixations est exploratoire et académique (arbitrage Bolt/Screw par IA, non indépendant) ; les workflows GitHub Actions ont été exécutés sur GitHub (dépôt de livraison) : `ci`, `security`, `docker-smoke`, `ci-heavy` et `release-manual` verts après correction de défauts de portabilité, `postgres-candidate` rouge à dessein (CVE `gosu` corrigeable, non exempté) (`docs/ci-cd.md`) ; Kubernetes, kind et Terraform ont été qualifiés avec réserves documentées (profil léger, puis profil complet par étapes : `docs/kubernetes.md`, `docs/refactoring/dep3b2c-report.md`) ; Feast n'est pas réalisé ; Prometheus, Alertmanager et Grafana sont déployés en option dans la pile principale (`docs/observability/README.md`, Grafana sur `http://127.0.0.1:3300`, démarrage portable avec `--with-observability`) ; matrice : `docs/pedagogical-compliance.md`.
- **Provenance** : ce dépôt est un instantané de livraison à historique propre ; aucun fichier d'Anomalib n'y est embarqué. Voir [PROVENANCE.md](PROVENANCE.md).

## Documentation

**Documentation technique consolidée : [`docs/technical/`](docs/technical/README.md)** (architecture, microservices, données, modèles, MLOps, sécurité, preuves).

Migration de la pile principale : `docs/refactoring/net6-migration-report.md` ; conformité pédagogique : `docs/pedagogical-compliance.md`.

Refactorisation (Anomalib devenu bibliothèque externe figée) : `docs/refactoring/decoupling-final-report.md`. Vérification isolée de MS02 en HTTP authentifié : `docker/isolated/`.

`docs/` (préparation des données L15C, protocoles de qualification, sécurité Git, refactorisation), et le README de chaque service dans `services/`.

## Licence

Apache-2.0, voir [LICENSE](LICENSE). Les composants tiers sont sous leurs propres licences.
