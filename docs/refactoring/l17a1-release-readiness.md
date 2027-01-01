# L17.A.1 et L17.A.1bis — Préparation finale du dépôt GitHub

Base fonctionnelle gelée : `8678b6dd` (pile principale net17). Aucun push, aucune création ou suppression de dépôt, aucun changement d'historique, aucune action sur la pile principale.

## Verdict

| Publication | Verdict |
|---|---|
| Instantané de livraison (nouvel historique, dépôt privé `VisionQuality-AI-360`) | **GO** |
| Historique complet du dépôt de travail | **Non retenu** (décision : instantané seul ; l'historique local est conservé intégralement) |
| Première exécution des workflows sur GitHub | **À prévoir rouge, et c'est voulu** : après L17.A.2-pre (`l17a2pre-residual-risks.md`), `orjson` et `libxml2` sont exemptés (échéance 2027-03-31) ; `gosu` CVE-2025-68121 (corrigeable, image `postgres:17-bookworm`) reste bloquant tant que l'image corrigée n'est pas obtenue |

Aucun secret, aucune clé privée, aucun poids ni jeu de données dans l'arbre ni dans l'historique accessible.

## T1 — État Git et provenance

- Branche de travail `feature/l15-visionquality-frontend`, arbre propre au début de la phase. 19 branches locales, 2 branches de suivi distantes.
- `origin` : `niema-n/VisionQuality-AI-360`. **Une lecture seule (`git ls-remote`) répond « Repository not found »** : le dépôt n'existe plus ou n'est pas accessible avec les identifiants de ce poste. Rien n'a été modifié. Le plan antérieur le décrivait comme contenant `main` et `develop` (base amont) ; il ne faut donc pas supposer son existence.
- `upstream` : `open-edge-platform/anomalib`, push désactivé (`DISABLED-no-push-to-anomalib`).
- 1 466 commits atteignables, 143,6 Mo de pack. Auteurs : Ashwin Vaidya 341, Samet Akcay 281 (historique Anomalib, Apache-2.0), Niema Nassime 182. L'attribution reste dans l'historique, `LICENSE`, `NOTICE`, `third-party-programs.txt` et `third_party/anomalib/`.

## T2 — Secrets

| Contrôle | Résultat |
|---|---|
| `tools/security/scan_history.py --all` (commit par commit) | 1 466 commits, **0 trouvaille** |
| gitleaks (image épinglée par digest, commande du workflow) sur l'arbre suivi | **aucune fuite** |
| gitleaks sur tout l'historique (`--all`, config du dépôt) | 1 441 commits, 116 Mo, **aucune fuite** |
| gitleaks sur le dossier de livraison | **aucune fuite** |
| `.secretscan-allow` | 4 exemptions vivantes (fixtures de test) et 13 exemptions d'historique hérité dont les fichiers n'existent plus |
| Fichiers de plus de 1,5 Mo suivis | aucun ; aucun fichier `.pt`, `.onnx`, archive ou parquet suivi |

Correction : `test_the_real_allowlist_is_exact_and_minimal` échouait depuis `890a350f` (13 exemptions ajoutées sans mettre le test à jour). Il impose désormais que toute exemption supplémentaire vise un fichier **absent** de l'arbre et dont la raison dit « inherited history ».

Chemins personnels : plus aucun dans l'arbre suivi hors rapports ; deux chemins de sauvegarde de rapports remplacés par un marqueur. Les rapports citent encore le nom du dépôt public `niema-n/VisionQuality-AI-360` (identifiant GitHub, pas une donnée privée).

## T3 — Licences et droits de redistribution

| Élément | Statut | Dans le dépôt de livraison |
|---|---|---|
| Code du projet | Apache-2.0 (`LICENSE`) | oui |
| Anomalib 2.9.0 | Apache-2.0, dépendance PyPI figée ; fichiers dérivés isolés dans `third_party/anomalib/` avec leurs en-têtes ; attribution dans `NOTICE` | oui (attributions) |
| MVTec AD (jeu) | CC BY-NC-SA 4.0 (non commercial, attribution, partage identique) | **non** |
| Poids PatchCore (`bottle.pt`, `metal_nut.pt`, `screw.pt`) | dérivés de MVTec AD ; qualification juridique non tranchée ; demande préparée à MVTec, non envoyée | **non** |
| ResNet-18 ImageNet | pas de licence officielle trouvée pour les poids | **non** |
| Détecteur YOLO26n et poids OpenVINO | AGPL-3.0 (Ultralytics) ; entraîné sur des sources dont les droits d'images sous-jacentes restent incertains | **non** (poids ignorés par Git) |
| Qwen3-VL 2B Instruct (Ollama) | Apache-2.0 | non embarqué, téléchargé par l'utilisateur |
| Jeu synthétique `synthetic-disc` | CC0, généré par notre code | oui, sans valeur scientifique |
| Deux images de superposition issues de MVTec Screw (`docs/refactoring/l15c3c/overlays/…`) | dérivées de MVTec AD | **exclues** de la livraison par l'outil |

Détail et empreintes : `docs/refactoring/models-and-redistribution.md`, `artifacts/manifest.json`, `docs/l15c-yolo-license.md`, `docs/l15c-source-qualification.md`. Votre accord n'a pas valeur d'autorisation des titulaires de droits ; le statut « redistribution non confirmée » est maintenu.

## T4 — Dossier de livraison `VQ360-delivery`

Régénéré avec `tools/prepare_delivery.py --refresh` depuis le commit de ce rapport (son empreinte est dans `PROVENANCE.md` du dossier). Le dossier précédent était un instantané de l'outil, sans aucun commit et sans modification hors caches Python : rien d'utilisateur n'a été écrasé.

- 1 112 fichiers : 1 111 identiques octet pour octet aux fichiers suivis par Git (0 différent) plus `PROVENANCE.md`.
- 38 exclus, tous voulus : les 36 fichiers `evidence/` (preuves locales) et les 2 images dérivées de MVTec.
- gitleaks : aucune fuite. Garde-fou des secrets de l'outil : sortie 0. Rien n'est commité dans ce dossier.
- Tests dans la livraison : 55 réussis, 1 ignoré, 1 échec trouvé et corrigé (le test de couverture des images MVTec supposait qu'elles existent encore, ce qui est faux dans la livraison et aurait fait échouer la CI publiée).
- Dépendances : `poetry.lock`, `requirements-local.lock.txt`, `requirements-browser.lock.txt` et verrous de service présents ; cohérence contrôlée par `tools/check_local_locks.py` dans la CI.

## T5 — README

`README.md` mis à jour avec l'état gelé : images `net17`, TLS strict dans Chrome, Linux validé sous Ubuntu 24.04 WSL2 (pas Linux natif ni macOS), catalogue ne contenant qu'une publication synthétique, section d'activation du publisher (`L15C_PUBLISHER=on`), limites scientifiques inchangées (aucune reconnaissance mécanique qualifiée, Screw en revue humaine, arbitrage IA non indépendant pour Bolt/Screw).

## T6 — Workflows GitHub Actions

| Workflow | Déclencheurs | Permissions | Actions |
|---|---|---|---|
| `ci.yml` | pull_request, push, manuel | `permissions: {}` global, `contents: read` par job | 10 références épinglées par SHA |
| `docker-smoke.yml` | pull_request (chemins), manuel | idem | 2 épinglées |
| `ci-heavy.yml` | manuel, planifié | idem | 2 épinglées |
| `security.yml` | pull_request, push, planifié, manuel | idem | 6 épinglées ; gitleaks par digest |
| `release-manual.yml` | manuel uniquement | idem | 4 épinglées ; ne publie, ne pousse et ne déploie rien |

Contrôles : `tools/ci/check_workflows.py` (5 workflows, Dependabot pour les actions) ; `actionlint` (image épinglée) sans remarque. Aucun `pull_request_target`, aucun `secrets.*`. Ces workflows n'ont **jamais tourné sur GitHub** : validation locale seulement.

Limites à ne pas masquer :

- **Trivy est un rapport, pas une barrière** : `exit-code: "0"`, `ignore-unfixed: true`, gravité HIGH et CRITICAL. Les résultats sont conservés comme artefacts.
- CVE résiduelles mesurées avant la livraison : portail 0 HIGH (1 MEDIUM) ; MS02 et MS06 : 20 HIGH et 2 CRITICAL, dont les CRITICAL sans correctif Debian (`docs/refactoring/l16fe-final-acceptance.md`, `docs/refactoring/dep3db-report.md`).
- **Aucun test PostgreSQL réel dans la CI** : les tests de MS03 s'exécutent dans l'image du service ; la qualification contre un vrai PostgreSQL (publication, restauration, idempotence) a été faite localement (L16.5, L16.5B, L16.F.G). À ajouter si une CI persistante est exigée.

## T7 — Portabilité

- Autonome (clone, Git et Docker Desktop, sans artefact local) : plateforme (MS07, portail, passerelle HTTPS), MS03, MS05, MS06 sans modèle, atelier de données, observabilité, jeu synthétique, avec `--allow-missing-artifacts`. Le lanceur construit les images depuis les fichiers suivis, génère les secrets et le CA localement.
- Nécessite des artefacts locaux : inférence PatchCore Bottle/Metal Nut/Screw (poids non redistribuables : `python deploy/vq360.py artifacts import <dossier>`, vérification SHA-256), détecteur YOLO (poids ignorés), assistant (Ollama et modèle à installer).
- Avant le TLS strict dans Chrome sur une autre machine : importer le CA local (`docs/refactoring/dep3a3-report.md`).
- Validé : Windows 11, Docker Desktop, CPU ; Ubuntu 24.04 sous WSL2 (`docs/linux-wsl.md`). Non validé : Linux natif, macOS, livraison à un tiers.

## T8 — Stratégie de publication proposée (rien n'est exécuté)

Recommandation : **instantané de livraison dans un dépôt privé neuf**, historique séparé, avec `PROVENANCE.md`, `NOTICE` et `LICENSE` ; le dépôt de travail reste l'archive. Cela évite d'envoyer 143 Mo d'historique Anomalib et vos 182 commits à adresse personnelle.

```bash
# 1. Vérifier avant tout : dossier de livraison propre, rien d'indexé non voulu
git -C ../VQ360-delivery status --short | head
# 2. Créer le dépôt PRIVÉ vide sur GitHub (interface web), puis seulement avec votre accord :
git -C ../VQ360-delivery config user.name "Niema Nassime"
git -C ../VQ360-delivery config user.email "<identifiant>+<login>@users.noreply.github.com"
git -C ../VQ360-delivery commit -m "VisionQuality AI 360: delivery snapshot (see PROVENANCE.md)"
git -C ../VQ360-delivery remote add origin <url-du-nouveau-depot-prive>
git -C ../VQ360-delivery push -u origin main      # jamais --force, jamais --mirror
```

Variante « historique complet » : ajouter un remote supplémentaire `delivery` au dépôt de travail, pousser des branches choisies sans `--mirror` ni force ; les 182 commits garderaient l'adresse personnelle (un `.mailmap` ne masque que l'affichage local).

## L17.A.1bis — Dernières corrections

### T1 — PostgreSQL réel dans la CI

- Nouveau job `ms07-postgres` de `ci.yml` : `tools/ci/ms07_postgres.py` démarre le PostgreSQL 17 du Compose de MS07 (même image, mêmes scripts d'initialisation, SCRAM) dans un projet jetable, crée `ms07_test`, construit l'image de test depuis les fichiers suivis et lance toute la suite.
- Aucun test ignoré toléré : les fixtures échouent (`MS07_REQUIRE_POSTGRES=1`) au lieu d'ignorer, et le script refuse tout résumé contenant « skipped », un échec, une erreur ou moins de 30 tests réussis (6 tests unitaires du verdict).
- **Exécuté en local : 51 tests réussis en 58 s, 0 ignoré**, projet jetable (conteneurs, volume, réseau) supprimé sans résidu. Docker local n'avait plus de plage d'adresses libre : l'option `VQ360_CI_SUBNET` (facultative, inutile sur un runner) impose un sous-réseau. Exécution sur GitHub : non faite.
- MS03, MS04 et MS05 n'ont pas de test exigeant PostgreSQL (seuls des tests de liens symboliques sont ignorés selon la plate-forme).

### T2 — Trivy bloquant

- `tools/ci/trivy_policy.py` lit les rapports JSON de Trivy : un CRITICAL **corrigeable** échoue toujours ; un CRITICAL **sans correctif** échoue sauf exception individuelle dans `tools/security/trivy_exceptions.json` (identifiant et paquet, périmètre, justification, mesures, date d'ajout, échéance, procédure de revue). Une exception vit 120 jours au plus ; expirée, elle fait de nouveau échouer ; un rapport illisible ou absent ne passe jamais. Les HIGH sont comptés, pas bloquants. Les rapports ne sont filtrés nulle part.
- Les deux exceptions : `CVE-2025-7458` (`libsqlite3-0`) et `CVE-2023-45853` (`zlib1g`), base Debian 12 des images de service, aucun correctif disponible, échéance **2027-03-31**. Leurs justifications reprennent uniquement la revue de `dep3d-report.md` et `l16fd-report.md` ; elles sont à revérifier à l'échéance.
- `security.yml` : le job `vulnerabilities` produit un rapport JSON complet (corrigés et non corrigés) puis applique la politique ; nouveau job `images` (hors pull request) construit huit images légères depuis les fichiers suivis, les exporte (`docker save`, sans monter le socket Docker), les scanne avec Trivy 0.67.2 épinglé par digest et applique la politique. MS02 (base PyTorch) et les images tierces (MinIO, Grafana, cAdvisor…) sont hors barrière.
- Validation : 9 tests unitaires ; la politique rejouée sur les rapports Trivy réels de DEP.3D donne 0 blocage pour MS01, MS03, MS04, MS05, MS06 (net14), MS07 et le portail, et signale correctement l'ancien MS06 net11 (10 CRITICAL Pillow, corrigés depuis). **Le scan de l'arbre n'a pas pu être rejoué ici** : la base de vulnérabilités ne se télécharge pas depuis ce poste et la base en cache plante Trivy en mode `fs`.
- **Constats que la barrière fera apparaître, non masqués et non exemptés** : (1) `orjson 3.13.0` (`CVE-2026-120506`, verrou `services/ms03-data-engineering/dvc-tool/uv.lock`, présent aussi dans le workbench) est un CRITICAL sans correctif non approuvé : la première exécution échouera tant que vous ne l'approuvez pas (exception individuelle) ou ne le remplacez pas ; (2) `pyarrow 23.0.1` (CRITICAL corrigeable `CVE-2026-111497`, corrigé en 26.0.1) : **correction après vérification en L17.A.1ter** : MS02 `net16` contient déjà `26.0.1` ; seul le workbench `net7` reste vulnérable, candidat `net18` prêt mais non déployé ; (3) les images tierces gardent leurs CRITICAL (MinIO 9, cAdvisor 4, PostgreSQL 15 et 16 : 1 chacune), voir `dep3d-report.md`.

### T3 — Workflows

Cinq workflows contrôlés par `check_workflows.py` (permissions minimales, actions épinglées par SHA) et `actionlint` : aucune remarque ; aucun secret ni `pull_request_target` ; SBOM CycloneDX produit par `security.yml` et `release-manual.yml`. Ruff propre sur `tools` et `deploy` ; 72 tests ciblés réussis (`tools/ci/tests`, `deploy/tests`).

### T4 — Matrice pédagogique et preuves

Contrôle automatique des 20 lignes : tous les fichiers cités existent, sauf trois pseudo-références (URL du dépôt, point d'accès `/metrics`, sous-dossier relatif) et `tests/`, périmé. Trois affirmations dépassées ont été corrigées sans changer de statut ni inventer de preuve : état de `origin` (ligne 3), `tests/` (ligne 4), tests MS07 ignorés et Trivy (ligne 9). Aucune campagne rejouée. Statuts inchangés : ligne 9 reste **Partiel** (aucune exécution sur GitHub), ligne 13 **Partiel**, ligne 14 **Complémentaire / non réalisé**, ligne 16 **Écart documenté** (clés API pour identités techniques réalisées, JWT/RBAC reste l'autorisation).

### T5 et T6

Dossier `VQ360-delivery` régénéré après ces corrections avec `tools/prepare_delivery.py --refresh` (instantané sans commit, aucune modification utilisateur écrasée) : 1 117 fichiers identiques octet pour octet aux fichiers suivis (0 différent), 38 exclus voulus (36 fichiers `evidence/`, 2 images dérivées de MVTec), seul ajout `PROVENANCE.md`, gitleaks sans fuite, `check_workflows.py` ok, 193 tests réussis et 4 ignorés (`deploy/tests`, `tools/ci/tests`, `tools/security/tests`). Pile principale inchangée : `check` ok, 24 conteneurs sains, 35 fichiers gelés identiques ; aucun résidu Docker du test PostgreSQL.

## L17.A.1ter — Qualification finale de sécurité

Détail, sources officielles et décisions : `docs/refactoring/l17a1ter-security-qualification.md`. En résumé : `orjson` n'a aucune version corrigée (exception proposée, **non appliquée**) ; `pyarrow 26.0.1` est déjà dans MS02 `net16` et dans le candidat workbench `net18` (qualifié en isolation, scanné, **non déployé** car la politique le bloque tant que `orjson` n'est pas décidé) ; `postgres:17-bookworm` (MS03, MS07) porte un CRITICAL `libxml2` sans correctif non approuvé et un `gosu` corrigeable, jamais scannés avant ; pile principale inchangée (24 conteneurs, 11 cibles, 35 fichiers gelés, 150 scores identiques). **Publication privée de l'instantané : GO ; chaîne de sécurité verte : NO-GO tant que ces décisions ne sont pas prises.**

## Décisions qui vous reviennent

Déjà tranchées : instantané seul, historique local conservé, dépôt privé `VisionQuality-AI-360`, ancien `origin` conservé jusqu'à validation du nouveau, aucune redistribution de poids ni de jeu de données aux droits incertains.

1. Adresse noreply GitHub : je ne l'ai pas récupérée (elle exige une requête authentifiée vers GitHub, à faire avec votre accord au moment de la publication).
2. `orjson` : exception appliquée (L17.A.2-pre). Workbench `net18` déployé (pyarrow 26.0.1), rollback vers `net7` exercé.
3. Image PostgreSQL corrigée : téléchargement bloqué, à reprendre avec un meilleur réseau.
4. Réponse de MVTec avant toute redistribution des poids PatchCore.
5. Exécuter les workflows sur GitHub dans le dépôt privé et traiter les premiers échecs réels.

## Commandes exécutées (preuves)

`scan_history.py --all` ; `tools/ci/ms07_postgres.py` (51 réussis) ; `tools/ci/trivy_policy.py` sur les rapports DEP.3D ; gitleaks (arbre, historique, livraison) ; `check_workflows.py` ; `actionlint` ; `prepare_delivery.py --ref HEAD --refresh` ; comparaison fichier par fichier avec Git ; `pytest deploy/tests tools/ci/tests tools/security/tests` ; `git ls-remote --heads origin` (lecture seule).
