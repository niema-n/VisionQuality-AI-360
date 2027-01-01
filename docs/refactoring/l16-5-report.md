# L16.5 - Data Engineering et conformité pédagogique

Date: 2026-12-30. Aucun push, aucun entraînement, aucune promotion, aucune modification de la pile principale (`:net11`) ni de l'authentification.

## T1 - Terraform et Kustomize dans la CI (GO)

Commit `cd73b9ce`: job `infrastructure` de `ci.yml` (Terraform 1.17.3 et Kustomize 5.8.1, binaires vérifiés par SHA-256, `terraform fmt -check`, `init -lockfile=readonly`, `validate`, `kustomize build` des profils léger et complet). Vérifié localement; actionlint n'a pas été rejoué pour ce job. Aucune exécution sur GitHub.

## T2 - Pourquoi le catalogue publié est vide (GO, cause établie)

Mesures sur la pile principale, en lecture seule:

- Les 9 tables PostgreSQL de MS03 contiennent 0 ligne (`datasets`, `dataset_versions`, `publications`, `object_references`, `objects`, `operations`, `operation_events`...). `GET /api/v1/catalogue` lit la table `datasets`, que seule une publication réussie alimente.
- Le bucket MinIO `ms03-publications` contient 0 objet.
- Le conteneur API de la pile principale ne monte ni `/data/silver` ni `/data/gold` (seulement `/data/datasets` et `/data/reports`); `build_plan` exige un répertoire Gold et le checksum du Silver parent.
- Les rapports d'audit existent pour Bottle, Metal Nut et Screw, mais aucune version Bronze/Silver/Gold n'a été publiée dans cette pile.

Conclusion: ce n'est pas une panne. Le parcours audit, Bronze/Silver, Gold, publication n'a jamais été exécuté dans la pile principale. Le portail l'affiche honnêtement (`Aucune version publiée dans ce catalogue.`, `studios.tsx`). Un catalogue vide n'est pas présenté comme un catalogue métier peuplé.

Fonctionnalités MS03 existantes: audit (`ms03-audit`), pipeline Bronze/Pandera/Silver (`ms03-pipeline`), Gold et partitions scientifiques (`ms03-gold`), publication, restauration et migration PostgreSQL (`ms03-persistence`), registre DVC local (`dvc-tool`), API de lecture du catalogue sous JWT (`datasets:read`) et publication HTTPS sous session MS07.

## T3 - Parcours Bronze/Silver/Gold en pile isolée (GO)

Jeu `synthetic-disc` (`tools/synthetic_dataset.py`): 60 images PNG de 64 x 64 et 10 masques, graine fixe, licence CC0-1.0, sans contenu tiers et sans valeur scientifique. Chaîne exécutée avec les outils existants dans l'image `vq360-ms03:l16-test`, sans réseau pour l'audit, le pipeline et Gold:

| Étape | Résultat |
| --- | --- |
| `ms03-audit` | PASS, 60 images, 10 masques valides, 0 erreur |
| `ms03-pipeline` (Bronze, Pandera, Silver) | `published`, version `99a94932...0d9`, 71 fichiers source, 0 quarantaine |
| `ms03-gold` | `published`, version `5a0c219f...77b`, train 32, validation 8, test 20 |
| `ms03-persistence publish` | `ready`, 85 références, 83 objets uniques, 83 envoyés |
| Pile isolée | projet `vq360q165`, PostgreSQL 17, MinIO, réseaux et volumes dédiés, secrets générés dans un dossier temporaire |
| DVC (`vq360-ms03-dvc:net11`) | remote local de 175 objets; restauration dans un dossier vierge: source 71/71, Bronze/Silver 7/7, Gold 9/9 identiques octet pour octet |

Preuves: `docs/refactoring/l16-5/qualification.json`.

## T4 - Publication, lignage, empreintes, idempotence, restauration, RBAC (GO)

- **Publication et catalogue**: après publication, 1 jeu, 2 versions, 3 publications (bronze, silver, gold, toutes PASS), 85 références, 83 objets, 1 opération.
- **Lignage**: la version Gold `5a0c219f...` a pour parent la version Silver `99a94932...` (`parent_version` renvoyé par l'API).
- **Empreintes**: toutes les restaurations (85 fichiers) ont des octets identiques aux sources (SHA-256); DVC restitue les mêmes octets.
- **Idempotence**: la seconde publication renvoie la même opération (`3aad0801-...`), 0 objet envoyé, `reused_publication: true`; `ms03-pipeline` et `ms03-gold` rejoués renvoient `reused` avec les mêmes versions.
- **RBAC**, avec l'API MS03 réelle, PostgreSQL réel et vérification JWT réelle (`tools/qualify_catalogue_api.py`): sans jeton 401, mauvaise audience 401, jeton expiré 401, jeton `datasets:write` seul 403, jeton `datasets:read` 200 (catalogue, versions, publications avec 8 références Gold), jeu inconnu 404, version inconnue 404.
- **Limite**: les jetons sont signés par une clé éphémère dont le JWKS est servi en boucle locale dans le conteneur. L'intégration MS07 réelle (jetons, révocation, JWKS) est qualifiée dans NET.5/NET.6 et L16.1B, pas rejouée ici. La publication HTTPS sous session MS07 (écoute 8443) n'a pas été exercée dans cette pile; la publication a été faite par l'outil `ms03-persistence publish`.

## T5 - Portail et consommateurs (GO partiel)

Le Data Studio du portail lit `GET /api/v1/catalogue/{dataset}/versions` et affiche l'état vide; MS02 et MS04 consomment le Gold par `(dataset_id, gold_version)` selon `docs/gold-consumption.md`. Ce parcours a été vérifié au niveau API (T4) et par le code du portail. Non fait: rendu navigateur d'un catalogue peuplé, car la publication n'a pas été faite dans la pile principale (aucun déploiement principal sans votre validation).

## T6 - Audit du tableau du professeur (GO)

Contrôle ciblé du code (sans modification):

- **SQLite** (ligne 15): présent dans MS01 (`store.py`, `migrate.py`) pour les inspections et dans MS04 (`ms04_registry/store.py`, `products.py`) pour versions et déploiements.
- **Clé API** (ligne 16): écart de conception inchangé. MS07 émet des JWT RS256 à audience et RBAC; aucune clé API statique. L'authentification n'a pas été modifiée.
- **Promotion et rollback** (ligne 19): `approve`, `select` et `rollback` dans `ms04_registry/store.py` et `api.py`; rollback positif démontré en NET.5.
- **Évaluation avec labels humains** (ligne 20): `ms05_quality/performance.py` mesure l'accord entre décisions modèle et verdicts humains définitifs, avec abstention `human_review_required`. Reste partielle: peu de verdicts humains réels disponibles et aucune dérive injectée de façon contrôlée en production.
- Matrice inchangée sur les statuts; note L16.5 ajoutée.

## T7 - Non-régression (GO)

Pile principale non modifiée: 24 conteneurs (23 sains plus `obs-alert-sink`, sans healthcheck par conception); `l15c_stack.py check` OK; 11 cibles Prometheus sur 11 en `up`; 35 fichiers gelés identiques; 150 scores strictement identiques aux références (bottle 42, metal_nut 44, screw 64) via la passerelle.

## Écarts restants

- Catalogue de la pile principale vide: publier un jeu autorisé (par exemple `synthetic-disc`, ou une version Gold MVTec, usage non commercial) demande un GO pour modifier la pile principale.
- Publication HTTPS sous session MS07 et rendu navigateur d'un catalogue peuplé non qualifiés ici.
- Volumes `vq360q165_*` et réseaux `vq360q165_*` conservés (conteneurs arrêtés), à supprimer avec votre accord.
- DEP.3, première exécution GitHub Actions et profil Kubernetes complet restent hors périmètre.
