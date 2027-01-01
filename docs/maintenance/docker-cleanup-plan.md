# Plan de nettoyage Docker (CLEAN.1)

Date : 2027-01-01 · Mode : **lecture seule**. Aucune suppression, aucun changement d'étiquette, aucun déplacement de fichier, aucun arrêt de conteneur, aucun `docker prune` n'a été exécuté. Les mesures viennent de `docker images`, `docker inspect`, `docker history`, `docker ps -a` et `git grep` sur les fichiers suivis.

## 1. Corrections de l'inventaire précédent (T1)

| Chiffre | Explication |
|---|---|
| **267 étiquettes VisionQuality uniques** (147 images distinctes) | Valeur juste : paires `dépôt:étiquette` dédupliquées sur les 329 lignes de `docker images`. |
| **983** | Valeur erronée, due à ma méthode. `docker images -q` renvoie une ligne par étiquette, donc un identifiant portant plusieurs étiquettes était inspecté plusieurs fois et ses étiquettes recomptées (329 lignes pour 205 identifiants : 124 doublons). La somme des classes donnait ainsi 983 au lieu de 267. |
| **205 et 209** | 205 images portent au moins une étiquette. Les 209 de `docker system df` ajoutent **4 images sans étiquette (dangling)**, que `docker images` n'affiche pas avec le moteur actuel (containerd). |

Tous les chiffres de ce document sont calculés par **identifiant SHA-256 unique**.

## 2. Images nécessaires (T2)

Sur 267 étiquettes VisionQuality, **194 sont protégées** (88 images) et **73 ne le sont pas** (72 images). Raisons de protection, une étiquette pouvant en cumuler plusieurs :

| Raison | Étiquettes | Images |
|---|---:|---:|
| Conteneur actif (pile principale `vq360-l15c-*`, `vq360-l15b-verify-*`) | 52 | 11 |
| Retour arrière nommé `pre-*` | 91 | 23 |
| Chaîne de retour arrière de `l15c_stack.py` (`net7` à `net17` des services de la pile) | 64 | 49 |
| Manifestes Kubernetes (`net11`, `net12`) | 12 | — |
| Référencées par du code ou un script suivi (Compose, Dockerfiles, tests, lanceurs) | 23 | — |
| Utilisées seulement par un conteneur arrêté (voir niveau 3) | 15 | 15 |

Règles appliquées : aucune image d'un conteneur existant (actif ou arrêté) n'est proposée à la suppression ; tout `pre-*` et tout `netN` (N ≥ 7) d'un service de la pile est protégé, car `l15c_stack.py` les sélectionne par variables d'environnement de retour arrière ; les tags cités par `deploy/k8s` sont protégés.

## 3. Suppressions proposées (T3)

Classement des 73 étiquettes non protégées. La taille logique additionne les images telles que Docker les affiche. Beaucoup de couches sont partagées, donc **l'espace réellement récupérable est bien plus petit** : je l'ai calculé en retirant les couches (`RootFS.Layers`) encore utilisées par toute autre image, y compris celles des autres projets et les 4 images sans étiquette. La correspondance couche↔taille est exacte pour 100 % des images analysées.

| Niveau | Images | Étiquettes | Taille logique | **Espace réellement récupérable** |
|---|---:|---:|---:|---:|
| **1. Qualification sans référence** | 28 | 28 | 31,00 Go | **≈ 6,65 Go** |
| **2. Reconstructibles** (niveau 1 inclus) | 59 | 60 | 67,91 Go | **≈ 12,42 Go** |
| **3. Bloquées par un conteneur arrêté** | 15 | 15 | — | à chiffrer après retrait des conteneurs |
| Étiquettes en double sur une image protégée | — | 13 | 0 | **0 Go** (retirer un alias ne libère rien) |

### 3.1 Niveau 1 : qualification sans référence (28 images)

Aucun conteneur, aucun script de lancement, aucun rollback ne les utilise. Recommandé pour CLEAN.2.

| Identifiant | Étiquettes | Taille logique (Go) | Justification |
|---|---|---:|---|
| `3ed8047e4a19` | `visionquality360-data-engineering:l05-test` | 0,87 | build de qualification d'une phase passée, aucune référence de lancement |
| `f13ddf4855b8` | `visionquality360-data-engineering:l051` | 0,82 | build de qualification d'une phase passée, aucune référence de lancement |
| `f1638195d2f8` | `vq360-frontend:fd-candidate` | 0,10 | candidat de qualification L16.F.E (archivé) |
| `56e5612ec094` | `vq360-frontend:l15ter-build` | 0,44 | build de qualification d'une phase passée, aucune référence de lancement |
| `de54c5c3a24f` | `vq360-ms01:l16` | 0,31 | build de qualification d'une phase passée, aucune référence de lancement |
| `a1d47e21ff95` | `vq360-ms02:l12bis` | 4,38 | build de qualification d'une phase passée, aucune référence de lancement |
| `25b0af2e0339` | `vq360-ms02:l16` | 2,78 | build de qualification d'une phase passée, aucune référence de lancement |
| `43c151167f28` | `vq360-ms02-l11:test` | 4,48 | build de qualification d'une phase passée, aucune référence de lancement |
| `8ff89eba5db0` | `vq360-ms03:l16-test` | 0,87 | build de qualification d'une phase passée, aucune référence de lancement |
| `106102650194` | `vq360-ms04:l12bis` | 0,28 | build de qualification d'une phase passée, aucune référence de lancement |
| `3de451bc3041` | `vq360-ms04-l11:test` | 0,31 | build de qualification d'une phase passée, aucune référence de lancement |
| `b4bdf48f002b` | `vq360-ms05:l12` | 2,40 | build de qualification d'une phase passée, aucune référence de lancement |
| `68e2c3ec6e6d` | `vq360-ms05:l12bis-test` | 2,48 | build de qualification d'une phase passée, aucune référence de lancement |
| `5458f1cab391` | `vq360-ms05:l15ter-test` | 2,48 | build de qualification d'une phase passée, aucune référence de lancement |
| `ec85745286d9` | `vq360-ms05:l16-test` | 2,48 | build de qualification d'une phase passée, aucune référence de lancement |
| `c50138626022` | `vq360-ms05-probe:latest` | 1,40 | image d'outil jetable |
| `b978f3eba7c6` | `vq360-ms06:dep3d` | 0,31 | build de vérification d'une phase (citée dans un rapport, non exécutée) |
| `6300e822af66` | `vq360-ms06:fb` | 0,37 | build de vérification d'une phase (citée dans un rapport, non exécutée) |
| `cd6582eb313a` | `vq360-ms06:l15b-test` | 0,31 | build de qualification d'une phase passée, aucune référence de lancement |
| `d7f014a21631` | `vq360-ms07:l12bis` | 0,29 | build de qualification d'une phase passée, aucune référence de lancement |
| `ff65de4c1dcc` | `vq360-ms07:l12bis-test` | 0,35 | build de qualification d'une phase passée, aucune référence de lancement |
| `d5186291fb41` | `vq360-ms07:l16-test` | 0,35 | build de qualification d'une phase passée, aucune référence de lancement |
| `b2508410bd50` | `vq360-ms07-l09-qualification:test` | 0,35 | build de qualification d'une phase passée, aucune référence de lancement |
| `1e5a95cd07d3` | `vq360-ms07-l10-qualification:test` | 0,35 | build de qualification d'une phase passée, aucune référence de lancement |
| `b1432ae01357` | `vq360-ms07-l11:runtime` | 0,29 | build de qualification d'une phase passée, aucune référence de lancement |
| `2563a0b59dee` | `vq360-ms07-l11:test` | 0,35 | build de qualification d'une phase passée, aucune référence de lancement |
| `c85a72241148` | `vq360-ms07-l12:test` | 0,35 | build de qualification d'une phase passée, aucune référence de lancement |
| `c7b04d42d815` | `vq360-portal-typecheck:dep3a` | 0,44 | build de vérification d'une phase (citée dans un rapport, non exécutée) |

### 3.2 Niveau 2 : reconstructibles, tags par défaut ou retour arrière ancien (31 images)

Reconstruits à partir des fichiers suivis (`docker/migration/main_stack.py build`, `docker/net4/net4.py build`, lanceur `deploy/vq360.py`). Les supprimer n'est pas risqué pour les données, mais le prochain démarrage portable, la CI locale ou un retour arrière vers `net6` devra reconstruire. **À ne décider que si vous renoncez à ces retours arrière.**

| Identifiant | Étiquettes | Taille logique (Go) | Justification |
|---|---|---:|---|
| `ca8d4a4381e6` | `visionquality360-data-engineering:net6` | 0,82 | tag de la migration NET.6, retour arrière de la couche de base (`L15C_IMAGE_TAG=net6`), cité dans `net6-migration-report.md` |
| `4de67b3f9dd6` | `vq360-ci-library:latest` | 2,40 | cache local des tests `tools/ci/service_tests.py` ; reconstruit à chaque exécution |
| `e5907ec48612` | `vq360-ci-ms01:latest` | 0,31 | cache local des tests `tools/ci/service_tests.py` ; reconstruit à chaque exécution |
| `c223f9b91a1c` | `vq360-ci-ms02:latest` | 2,82 | cache local des tests `tools/ci/service_tests.py` ; reconstruit à chaque exécution |
| `aee999b5df8e` | `vq360-ci-ms03:latest` | 0,87 | cache local des tests `tools/ci/service_tests.py` ; reconstruit à chaque exécution |
| `5f0033d0dfb8` | `vq360-ci-ms04:latest` | 0,28 | cache local des tests `tools/ci/service_tests.py` ; reconstruit à chaque exécution |
| `d7e9103473a6` | `vq360-ci-ms04-tracking:latest` | 1,10 | cache local des tests `tools/ci/service_tests.py` ; reconstruit à chaque exécution |
| `4d1bfabff9c5` | `vq360-ci-ms05:latest` | 2,48 | cache local des tests `tools/ci/service_tests.py` ; reconstruit à chaque exécution |
| `c2282681da48` | `vq360-ci-ms06:latest` | 0,37 | cache local des tests `tools/ci/service_tests.py` ; reconstruit à chaque exécution |
| `197df2cdb04d` | `vq360-ci-ms07:latest` | 0,35 | cache local des tests `tools/ci/service_tests.py` ; reconstruit à chaque exécution |
| `1597f1b11178` | `vq360-frontend:local` | 0,10 | tag par défaut de `deploy/vq360.py` et des Dockerfiles du workbench (profil portable) ; reconstruit par le lanceur |
| `584ac1a75c8f` | `vq360-frontend:net4` | 0,10 | tag par défaut de `docker/net4/net4.py` (piles isolées, docker-smoke) ; reconstructible |
| `d068ffe124c6` | `vq360-ms01:local` | 0,31 | tag par défaut de `deploy/vq360.py` et des Dockerfiles du workbench (profil portable) ; reconstruit par le lanceur |
| `c5e099c167f4` | `vq360-ms01:net4` | 0,31 | tag par défaut de `docker/net4/net4.py` (piles isolées, docker-smoke) ; reconstructible |
| `e2b2d5f325b3` | `vq360-ms01:net6` | 0,31 | tag de la migration NET.6, retour arrière de la couche de base (`L15C_IMAGE_TAG=net6`), cité dans `net6-migration-report.md` |
| `56eadc686315` | `vq360-ms02:net4` | 2,78 | tag par défaut de `docker/net4/net4.py` (piles isolées, docker-smoke) ; reconstructible |
| `d5f50a82d2e6` | `vq360-ms02:net6` | 2,78 | tag de la migration NET.6, retour arrière de la couche de base (`L15C_IMAGE_TAG=net6`), cité dans `net6-migration-report.md` |
| `75ca3e3bc830` | `vq360-ms02-base:net14` | 2,77 | base MS02 construite en DEP.3D.B (pyarrow 26.0.1), non référencée par un lanceur ; reconstructible |
| `c12af861eab8` | `vq360-ms03-minio:local` | 0,37 | tag par défaut de `deploy/vq360.py` et des Dockerfiles du workbench (profil portable) ; reconstruit par le lanceur |
| `ae7494bbfa1d` | `vq360-ms03-test:net6`, `vq360-ms03-test:net7` | 0,87 | image de tests MS03 des migrations NET.6 et NET.7 ; reconstructible |
| `0fb01ab9c772` | `vq360-ms04-registry:local` | 0,28 | tag par défaut de `deploy/vq360.py` et des Dockerfiles du workbench (profil portable) ; reconstruit par le lanceur |
| `df68e9dcab52` | `vq360-ms04-registry:net6` | 0,28 | tag de la migration NET.6, retour arrière de la couche de base (`L15C_IMAGE_TAG=net6`), cité dans `net6-migration-report.md` |
| `c66e515d5223` | `vq360-ms04-tracking:local` | 1,10 | tag par défaut de `deploy/vq360.py` et des Dockerfiles du workbench (profil portable) ; reconstruit par le lanceur |
| `f80654012b1d` | `vq360-ms04-tracking:net6` | 1,10 | tag de la migration NET.6, retour arrière de la couche de base (`L15C_IMAGE_TAG=net6`), cité dans `net6-migration-report.md` |
| `7daa225a802f` | `vq360-ms05:local` | 2,40 | tag par défaut de `deploy/vq360.py` et des Dockerfiles du workbench (profil portable) ; reconstruit par le lanceur |
| `e5dd0d89e38f` | `vq360-ms05:net4` | 2,40 | tag par défaut de `docker/net4/net4.py` (piles isolées, docker-smoke) ; reconstructible |
| `ca5a621a2375` | `vq360-ms05:net6` | 2,40 | tag de la migration NET.6, retour arrière de la couche de base (`L15C_IMAGE_TAG=net6`), cité dans `net6-migration-report.md` |
| `e7c40f4cf643` | `vq360-ms06:local` | 0,31 | tag par défaut de `deploy/vq360.py` et des Dockerfiles du workbench (profil portable) ; reconstruit par le lanceur |
| `940df9ef444d` | `vq360-ms06:net6` | 0,31 | tag de la migration NET.6, retour arrière de la couche de base (`L15C_IMAGE_TAG=net6`), cité dans `net6-migration-report.md` |
| `500e34c13203` | `vq360-studio-workbench:local` | 3,55 | tag par défaut de `deploy/vq360.py` et des Dockerfiles du workbench (profil portable) ; reconstruit par le lanceur |
| `5063e89db55b` | `vq360-uv-lock:local` | 0,24 | tag par défaut de `deploy/vq360.py` et des Dockerfiles du workbench (profil portable) ; reconstruit par le lanceur |

### 3.3 Niveau 3 : bloquées par un conteneur arrêté (15 étiquettes)

`visionquality360-authentication:dev`, `visionquality360-authentication:l051`, `visionquality360-data-engineering:l05`, `visionquality360-data-engineering:l06`, `vq360-frontend:l15`, `vq360-ms01:l12bis`, `vq360-ms02-computer-vision:l09`, `vq360-ms04-registry:l10`, `vq360-ms04-tracking:l07`, `vq360-ms05:l12bis`, `vq360-ms06:l15b`, `vq360-ms07:l15b`, `vq360-ms07-l09-qualification:runtime`, `vq360-ms07-l10-qualification:runtime`, `vq360-studio-workbench:l15`

Ces images ne deviennent libres qu'après retrait des conteneurs de qualification arrêtés (51 conteneurs VisionQuality arrêtés, projets `vq360-*-qa`, `vq360-ms07-l*`, etc.). Je ne propose pas de retirer ces conteneurs dans ce plan : ils contiennent des traces de qualification et leurs volumes ne doivent pas être touchés.

### 3.4 Alias sans effet (13 étiquettes)

Ces étiquettes partagent l'image d'une étiquette protégée. Les retirer libère 0 Go et n'apporte que de la lisibilité : `vq360-frontend:fb`, `vq360-studio-workbench:net6`, `vq360-ms04-registry:net4`, `vq360-studio-workbench:net4`, `vq360-frontend:net6`, `vq360-ms04-tracking:net4`, `visionquality360-data-engineering:net4`, `vq360-ms06:net4`, `vq360-ms07:net4`, `vq360-ms03-minio:net4`, `vq360-ms03-minio:net6`, `vq360-ms03-dvc:net6`, `vq360-ms03-dvc:net4`.

## 4. Images sans étiquette (T4)

Vérifiées une par une (`docker ps -a --filter ancestor=…` : aucun conteneur ne les utilise). **Aucune n'est présumée supprimable.**

| Identifiant | Taille logique | Récupérable | Propriétaire établi par les étiquettes internes | Décision |
|---|---:|---:|---|---|
| `709ebe897443` | 0,10 Go | ≈ 0,00 Go | Image nginx (créée le 2026-12-31), sans label de projet | **Propriétaire non établi : conserver** |
| `1c798bb4e6c1` | 2,82 Go | ≈ 0,01 Go | Compose `veriflowx-demo`, service `api` | **VeriFlow X : exclue** |
| `641f28ff3dfe` | 2,82 Go | ≈ 0,01 Go | Compose `veriflowx-demo`, service `api` | **VeriFlow X : exclue** |
| `afaa499eb644` | 0,35 Go | ≈ 0,13 Go | Compose `vq360-ms07`, service `tests` (2026-12-14) | Ancienne image de test MS07 désétiquetée : **candidat probable**, à valider en CLEAN.2 |

## 5. Ressources des autres projets, exclues strictement (T5)

Tout ce qui n'est pas `vq360*` ou `visionquality360*` est exclu du nettoyage, y compris les images de base partagées.

| Propriétaire | Images (étiquettes) | Autres ressources |
|---|---:|---|
| VarPath AI | 20 | conteneurs `varpath-*` (5 actifs), 5 volumes |
| VeriFlow X | 8 | 27 conteneurs arrêtés, 30 volumes (dont `veriflowx-vitrine_pgdata`) |
| CVAT | 2 (`cvat/server`, `cvat/ui`) | 14 conteneurs actifs, 7 volumes |
| Outils et images de base partagés | 32 | `postgres:15/16/17`, `python`, `node`, `nginx`, `grafana`, `prom/*`, `cadvisor`, `trivy`, `gitleaks`, `uv`, `keycloak`, `traefik`, `qdrant`, `redis`, `opa`, `kindest/node`, etc. |
| **Volumes non attribuables** | — | **82 volumes anonymes** (nom = empreinte hexadécimale) : propriétaire non déterminable, **exclus** |

Les 83 volumes nommés `vq360*` et `vq-trivy-cache` appartiennent à ce projet, mais **aucune suppression de volume n'est proposée** : les volumes de qualification contiennent des preuves et des sauvegardes. Les 12,4 Go « récupérables » de `docker system df` mélangent tous les projets et les volumes anonymes.

**Cache de build** : 90,9 Go dont 18,6 Go récupérables d'après `docker system df`. Il est partagé par tous les projets et n'est pas attribuable à un seul. **Non inclus** dans ce plan (la consigne interdit `docker prune`) ; à traiter seulement par une décision séparée.

## 6. Fichiers et dossiers locaux (T6)

| Élément | Taille | Suivi Git | Références (code/config · docs) | Proposition |
|---|---:|---|---|---|
| `yolo26n.pt` | 5,3 Mo | non (`*.pt` ignoré) | 7 · 7 (`local_train.py`, notebooks Colab d'`evidence/`) | Poids préentraîné téléchargé automatiquement par Ultralytics dans le dossier courant. **Seul déplacement sans risque** : il est re-téléchargeable. Le ranger dans `artifacts/` demanderait de passer son chemin à `local_train.py`. Rien à faire sans votre accord. |
| `datasets/` | 4,1 Go | non (ignoré) | 22 · 21 | **Ne pas déplacer** : chemins codés dans de nombreux scripts et manifestes. |
| `runs/` | 1,2 Go | non (ignoré) | 15 · 8 | **Ne pas déplacer** : sortie de `local_train.py --out RUNS` et références des rapports L15C. |
| `mlruns/` | 5,9 Mo | non (ignoré) | 2 · 0 | Suivi MLflow local, à conserver. |
| `experiments/`, `ml/` | 28 Ko, 256 Ko | oui | 12 · 5 | Suivis et référencés : **ne pas déplacer**. |
| `dev/` | — | non (ignoré) | fausses références (`/dev/null`, `/dev/stderr`) | Contient uniquement un fichier `.env` local, **dont je n'ai pas lu le contenu**. À ne pas déplacer ni publier ; à confirmer par vous s'il sert encore. |
| `.venv-vq360` | 174 Mo | non | 4 · 6 | Environnement standard du projet : conserver. |
| `.venv-train` | 1,6 Go | non | 11 · 7 | Utilisé par `local_train.py` : conserver. |
| `.venv-e2e` | 149 Mo | non | 0 · 0 | Conservé sur votre décision précédente. |
| `.venv-poetry` | — | non | 1 · 2 | Conservé pour la validation Poetry. |
| `deploy/terraform/terraform.tfstate*`, `vq360.tfplan`, `vq360-config` | < 20 Ko | non (`deploy/terraform/.gitignore`) | — | Résidus du cluster de qualification détruit. Aucune action proposée ici. |

**Conclusion T6 : aucun déplacement de dossier n'est proposé.** Les chemins sont codés en dur dans les scripts L15C ; les déplacer exigerait une phase dédiée avec mise à jour des références.

## 7. Commandes prévues (non exécutées)

Préalables de CLEAN.2, dans cet ordre :

1. Relire `git status` et rejouer l'inventaire (un identifiant peut avoir changé).
2. Pour chaque ligne ci-dessous, vérifier que l'étiquette pointe encore sur l'identifiant attendu et qu'aucun conteneur ne l'utilise.
3. Retirer **par étiquette précise**, jamais par filtre ni par `prune`.

```bash
# format : étiquette puis identifiant attendu (niveau 1 : 28 images, 28 étiquettes)
while read -r tag id; do
  [ "$(docker image inspect --format '{{.Id}}' "$tag")" = "sha256:$id" ] || { echo "IDENTIFIANT DIFFÉRENT : $tag" >&2; continue; }
  [ -z "$(docker ps -a --filter "ancestor=$id" -q)" ] || { echo "CONTENEUR : $tag" >&2; continue; }
  docker image rm "$tag"
done <<'LISTE'
visionquality360-data-engineering:l05-test 3ed8047e4a196bffc20e8cf65dcdb431ffc3304360039f8a71b9b7b60216d572
visionquality360-data-engineering:l051 f13ddf4855b8026d86bde2797554b438fb9ba2406acbe0a0703621e223a4cbdd
vq360-frontend:fd-candidate f1638195d2f84c05cc40fd98173b2efad709c374efed7b52d752c2c17fe0b3d0
vq360-frontend:l15ter-build 56e5612ec094c8fb133cf8d56482cedcd14f39e6bcb40d10c25fc6a21864266d
vq360-ms01:l16 de54c5c3a24ff1c61da114e733943ff5bccf6fda6a81f591c1199099bb4c4db5
vq360-ms02:l12bis a1d47e21ff9531a1db8c7f03cbab451352975ad5030cad1ef68821443d464bb0
vq360-ms02:l16 25b0af2e0339bc39b81f3cdd3f354286d95f8ed212bd70109835c73eca13a13b
vq360-ms02-l11:test 43c151167f28347d564a652ef87b27c9c3148bda1b7b41bc1117a91cbb70a110
vq360-ms03:l16-test 8ff89eba5db00a174e92fb608ed2d77c989720db049c890006970cc0a15589b7
vq360-ms04:l12bis 1061026501944ce0d5ccbc115fd95b9ce00118a3019abdb040ebc640c08b3d7e
vq360-ms04-l11:test 3de451bc30411e039e5500460a5286e0a6021e5cd1b441630c5cc58eb2201412
vq360-ms05:l12 b4bdf48f002b56014842ee1dcb5fbff3c4bdb8908a008467172376cbf77ac1c0
vq360-ms05:l12bis-test 68e2c3ec6e6d6343191fbcf41f42eba550532ff8b0485bb4ea5c323aeec89431
vq360-ms05:l15ter-test 5458f1cab3915a6827aae1e27b6cb255ceee39d2120ba11d7a9b80c56c6653f6
vq360-ms05:l16-test ec85745286d96eb77755cc54cb397ab368bf3ebeebbb6906f64e45d90c6d923e
vq360-ms05-probe:latest c5013862602256698c568408a965d4fc58f89d5596cd7be527ba046b3ad9ddd8
vq360-ms06:dep3d b978f3eba7c63403faa15103225cb0e3dd6e4a083a5689b886d115fb1b7b767a
vq360-ms06:fb 6300e822af66db65c25372862322952daed4beacc56681c87b62ae0805e4beb1
vq360-ms06:l15b-test cd6582eb313aacaa993b39e6c923b6d99c2794b07cd753818219c0fb2d788f8b
vq360-ms07:l12bis d7f014a216310285487adf813628d934a5cfe50ad682c4372db75bcef6f2729b
vq360-ms07:l12bis-test ff65de4c1dccde6f70ea88dec2317c36e92ad53adc7650c1bfeab54086f64cc0
vq360-ms07:l16-test d5186291fb41590669dcb64356fea672f67b493f577f214a4c1b41b311da8865
vq360-ms07-l09-qualification:test b2508410bd5089e14acf1d69265c732330044cce5d845dcf4366642017196fd7
vq360-ms07-l10-qualification:test 1e5a95cd07d3b7d9ed99aba143555d0c016ab9b37fd21e13d7f4f4a9932f29cf
vq360-ms07-l11:runtime b1432ae013576a851eaa9c9d19d5aff0423fed700eeda0c520e9b9e3180cbf9c
vq360-ms07-l11:test 2563a0b59dee829e90b76ffb36abf5ef4b01de4c6c287500e04180737ec03a8f
vq360-ms07-l12:test c85a7224114877c313ac10a408ec4f58d1aa2bd16c9ee1764697a33bf285e924
vq360-portal-typecheck:dep3a c7b04d42d8150692418aac347d94f4904ceee2fc13fd0d625f3c202df6135b61
LISTE
```

Contrôles après suppression : `python services/visionquality-frontend/deploy/l15c_stack.py check`, 24 conteneurs sains, 11 cibles Prometheus, 35 fichiers gelés identiques (`frozen_fingerprints.py --compare`), 150 scores identiques.

## 8. Ressources protégées (récapitulatif)

- Toutes les images des conteneurs existants, actifs ou arrêtés.
- Tous les `pre-*` et les `netN` (N ≥ 7) de la chaîne de retour arrière de `l15c_stack.py`, dont `vq360-studio-workbench:net7`.
- Les tags des manifestes Kubernetes (`net11`, `net12`).
- Les images, conteneurs et volumes de VarPath AI, VeriFlow X, CVAT et les outils partagés.
- Tous les volumes, modèles, jeux de données, preuves (`evidence/`) et sauvegardes.
- Les 35 fichiers gelés et le dépôt de livraison.

## 9. Décisions attendues avant CLEAN.2

1. Niveau 1 (28 images, ≈ 6,65 Go) : approuver, modifier ou refuser.
2. Niveau 2 (31 images, ≈ 5,77 Go en plus) : renoncez-vous aux retours arrière `net4`, `net6` et au profil portable `local` sans reconstruction ?
3. Image sans étiquette `afaa499eb644` (≈ 0,13 Go) : approuver ou refuser.
4. Niveau 3 : faut-il un plan séparé pour retirer les conteneurs de qualification arrêtés ?
5. Cache de build (18,6 Go récupérables, partagé) : hors plan, à décider séparément.
