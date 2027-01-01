# Plan d'organisation Docker (CLEAN.3)

Date : 2027-01-01 · Mode : **lecture seule**. Aucune suppression, aucun retag, aucun `prune`, aucun arrêt ou déplacement de données, aucun push.

## 1. Clôture de CLEAN.2 : 150 scores (T1)

RAM disponible mesurée : **4,08 Gio**, sous le plancher de 8 Gio. Comme demandé, aucune exception : **le rejeu des 150 scores est reporté**. CLEAN.2 reste clôturé avec cette réserve explicite. Rappel : aucune image utilisée par un conteneur n'a été touchée, et l'image d'inférence `vq360-ms02:net16` est inchangée.

## 2. Les 51 conteneurs arrêtés (T2 à T5)

Règles de classement, appliquées dans cet ordre :

- **A. Nécessaire** : conteneur déclaré par la pile principale.
- **B. Historique à conserver** : il détient un volume cité par un document d'archive. Retirer un conteneur ne supprime jamais son image ni ses étiquettes de retour arrière : ce n'est donc pas un motif de conservation.
- **C. Qualification terminée** : possède des volumes nommés. Le conteneur peut partir, **ses volumes restent**.
- **D. Réellement obsolète** : aucun volume nommé, aucune image de retour arrière.

| Classe | Conteneurs |
|---|---:|
| A. Nécessaires | 4 |
| B. Historiques à conserver | 1 |
| C. Qualification terminée (volumes à conserver) | 18 |
| D. Réellement obsolètes | 28 |

**Conteneurs de restauration : aucun trouvé** parmi les 51 (aucun nom ne contient `restore`, `backup` ni `rollback`). Les rollbacks qualifiés plus tôt ont utilisé des piles isolées déjà détruites.

**Couches inscriptibles (T4) :** les 51 conteneurs pèsent **1,0 Mo** en tout (maximum 32 Ko chacun). Les entrées `docker diff` sont des points de montage vides (`/data`, `/models`, `/run/secrets`…). **Aucune donnée propre n'y est stockée.** Aucun volume anonyme. Aucun volume nommé n'est partagé avec un conteneur actif. Les 26 conteneurs à politique `unless-stopped` restent arrêtés, car un arrêt manuel est respecté au redémarrage de Docker.

### 2.1 Liste complète et classement

| Conteneur | Id | Service | Image | Sortie | Volumes nommés | Classe | Motif |
|---|---|---|---|---:|---|:---:|---|
| `vq360-l15b-verify-ms07-migrate-1` | `f22787bd2238` | migrate | `vq360-ms07:net12` | 0 | — | A | déclaré par la pile principale (`l15c_stack.py`) |
| `vq360-l15c-ms03-migrate-1` | `6ae42026d373` | migrate | `visionquality360-data-engineering:net11` | 0 | — | A | déclaré par la pile principale (`l15c_stack.py`) |
| `vq360-l15c-ms03-object-init-1` | `843bcbafac5c` | object-init | `vq360-ms03-minio:l05` | 0 | — | A | déclaré par la pile principale (`l15c_stack.py`) |
| `vq360-l15c-ms03-publisher-1` | `d71258ab826a` | publisher | `visionquality360-data-engineering:net11` | 0 | — | A | déclaré par la pile principale (`l15c_stack.py`) |
| `vq360-frontend-studio-1` | `3de03812f98d` | studio | `vq360-studio-workbench:l15` | 0 | `vq360-ms04-l11-qa_governance`, `vq360-frontend_studio` | B | Studio archivé : volume `vq360-frontend_studio` cité par `studio-final-inventory.md` |
| `vq360-ms01-l11-qa-inspections-1` | `54dbfe4a656e` | inspections | `vq360-ms01:l12bis` | 0 | `vq360-ms01-l11-qa_inspections` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms03-data-db-1` | `9503135421f2` | db | `postgres:17-bookworm` | 0 | `vq360-ms03-data_catalogue` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms03-data-object-storage-1` | `90c6fc896aae` | object-storage | `vq360-ms03-minio:l05` | 0 | `vq360-ms03-data_objects` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms03-l051-qa-db-1` | `9ef9c7e79000` | db | `postgres:17-bookworm` | 0 | `vq360-ms03-l051-qa_catalogue` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms03-l051-qa-object-storage-1` | `fb2c52c5e96c` | object-storage | `vq360-ms03-minio:l05` | 0 | `vq360-ms03-l051-qa_objects` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms03-l051-qa-publisher-1` | `2c1e59c17125` | publisher | `visionquality360-data-engineering:l06` | 0 | `vq360-ms03-l06-source-qa` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms04-l10-qa-api-1` | `21db8cceaa7b` | api | `vq360-ms04-registry:l10` | 255 | `vq360-ms04-l10-qa_governance` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms04-l11-qa-api-1` | `9a6eac22b774` | api | `vq360-ms04:l15` | 0 | `vq360-ms04-l11-qa_governance` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms04-tracking-mlflow-1` | `268c4eb2f19d` | mlflow | `vq360-ms04-tracking:l07` | 255 | `vq360-ms04-tracking_artifacts`, `vq360-ms04-tracking_tracking` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms05-l12-qa-api-1` | `f6635a29a51a` | api | `vq360-ms05:l12bis` | 0 | `vq360-ms05-l12-qa_quality` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms05-l12-qa-prefect-1` | `579ed932052e` | prefect | `vq360-ms05:l12bis` | 0 | `vq360-ms05-l12-qa_prefect` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms05-l12-qa-worker-1` | `cd7a4b6cc2a7` | worker | `vq360-ms05:l12bis` | 137 | `vq360-ms05-l12-qa_quality` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms06-l14-qa-assistant-1` | `1c5182960c79` | assistant | `vq360-ms06:l15b` | 0 | `vq360-ms06-l14-qa_history` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms07-db-1` | `ccaed5194f6e` | db | `postgres:17-bookworm` | 0 | `vq360-ms07_database_data` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms07-l051-qa-db-1` | `574ce0cc93d6` | db | `postgres:17-bookworm` | 0 | `vq360-ms07-l051-qa_database_data` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms07-l09-qa-db-1` | `9576024942de` | db | `postgres:17-bookworm` | 0 | `vq360-ms07-l09-qa_database_data` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms07-l10-qa-db-1` | `ccdb674faa8f` | db | `postgres:17-bookworm` | 0 | `vq360-ms07-l10-qa_database_data` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-ms07-l11-qa-db-1` | `1321d315f4aa` | db | `postgres:17-bookworm` | 0 | `vq360-ms07-l11-qa_database_data` | C | qualification terminée ; volumes nommés à conserver |
| `vq360-frontend-frontend-1` | `34e88d1ff75f` | frontend | `vq360-frontend:l15` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms01-l11-qa-data-1` | `44f47cd033e6` | data | `visionquality360-data-engineering:l06` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms01-l11-qa-gateway-1` | `7e5f3c87ed51` | gateway | `nginx:stable-alpine@sha256:83cc137be6094da` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms02-api-1` | `ba863714c718` | api | `vq360-ms02-computer-vision:l09` | 255 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms02-l09-negative-api-1` | `1b2c4af19476` | api | `vq360-ms02-computer-vision:l09` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms02-l10-qa-api-1` | `a546afa55ecb` | api | `vq360-ms02-computer-vision:l09` | 255 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms02-l11-qa-api-1` | `4d8ca1f707d4` | api | `vq360-ms02:l15` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms03-data-api-1` | `fbb77fceea3e` | api | `visionquality360-data-engineering:l05` | 137 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms03-data-engineering` | `cc67c3ba608b` | vq-data-engineering | `visionquality360-data-engineering:dev` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms03-data-migrate-1` | `ed5a7de1642b` | migrate | `visionquality360-data-engineering:l05` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms03-data-object-init-1` | `cee454121ebe` | object-init | `vq360-ms03-minio:l05` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms03-l051-qa-migrate-1` | `d40952a137d6` | migrate | `visionquality360-data-engineering:l051` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms03-l051-qa-object-init-1` | `b0948ef34562` | object-init | `vq360-ms03-minio:l05` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-api-1` | `b6bc4478f30f` | api | `visionquality360-authentication:dev` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l051-qa-api-1` | `3f9b314bbacf` | api | `visionquality360-authentication:l051` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l051-qa-authority-1` | `36157579c7cc` | authority | `visionquality360-authentication:l051` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l051-qa-migrate-1` | `f9567def80d4` | migrate | `visionquality360-authentication:l051` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l051-qa-short-api-1` | `79e6214a8151` | short-api | `visionquality360-authentication:l051` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l09-qa-api-1` | `28b4a98108b6` | api | `vq360-ms07-l09-qualification:runtime` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l09-qa-migrate-1` | `1a10c8e01dbd` | migrate | `vq360-ms07-l09-qualification:runtime` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l10-qa-api-1` | `dbaf2165c748` | api | `vq360-ms07-l10-qualification:runtime` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l10-qa-authority-1` | `ad5a05619767` | authority | `vq360-ms07-l10-qualification:runtime` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l10-qa-migrate-1` | `c76002bdca9e` | migrate | `vq360-ms07-l10-qualification:runtime` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l11-qa-api-1` | `3edda7df8286` | api | `vq360-ms07:l15b` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l11-qa-authority-1` | `e904061a974a` | authority | `vq360-ms07:l15b` | 143 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-l11-qa-migrate-1` | `d0095817decb` | migrate | `vq360-ms07:l15b` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-ms07-migrate-1` | `8ff5cb1a2b29` | migrate | `visionquality360-authentication:dev` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |
| `vq360-net4-ms03-publisher-1` | `0a12f01fc97f` | publisher | `visionquality360-data-engineering:net11` | 0 | — | D | qualification terminée, aucun volume nommé, aucune image de retour arrière |

### 2.2 Conteneurs supprimables proposés (46)

Classes C et D, soit **46 conteneurs** (28 en D, 18 en C). Suppression **sans `-v`** : aucun volume n'est retiré. Gain direct : ≈ 0.9 Mo.

Les identifiants de la section 2.1 (colonne `Id`) servent de liste exacte. Commande prévue, non exécutée :

```bash
# Vérifier d'abord : état arrêté, identifiant attendu, aucun volume anonyme, aucun volume partagé
while read -r id name; do
  [ "$(docker inspect --format '{{.State.Running}} {{.Name}}' "$id")" = "false /$name" ] || { echo "DIFFÉRENT : $name" >&2; continue; }
  docker rm "$id"   # sans -v, sans -f
done <<'LISTE'
34e88d1ff75f vq360-frontend-frontend-1
44f47cd033e6 vq360-ms01-l11-qa-data-1
7e5f3c87ed51 vq360-ms01-l11-qa-gateway-1
54dbfe4a656e vq360-ms01-l11-qa-inspections-1
ba863714c718 vq360-ms02-api-1
1b2c4af19476 vq360-ms02-l09-negative-api-1
a546afa55ecb vq360-ms02-l10-qa-api-1
4d8ca1f707d4 vq360-ms02-l11-qa-api-1
fbb77fceea3e vq360-ms03-data-api-1
9503135421f2 vq360-ms03-data-db-1
cc67c3ba608b vq360-ms03-data-engineering
ed5a7de1642b vq360-ms03-data-migrate-1
cee454121ebe vq360-ms03-data-object-init-1
90c6fc896aae vq360-ms03-data-object-storage-1
9ef9c7e79000 vq360-ms03-l051-qa-db-1
d40952a137d6 vq360-ms03-l051-qa-migrate-1
b0948ef34562 vq360-ms03-l051-qa-object-init-1
fb2c52c5e96c vq360-ms03-l051-qa-object-storage-1
2c1e59c17125 vq360-ms03-l051-qa-publisher-1
21db8cceaa7b vq360-ms04-l10-qa-api-1
9a6eac22b774 vq360-ms04-l11-qa-api-1
268c4eb2f19d vq360-ms04-tracking-mlflow-1
f6635a29a51a vq360-ms05-l12-qa-api-1
579ed932052e vq360-ms05-l12-qa-prefect-1
cd7a4b6cc2a7 vq360-ms05-l12-qa-worker-1
1c5182960c79 vq360-ms06-l14-qa-assistant-1
b6bc4478f30f vq360-ms07-api-1
ccaed5194f6e vq360-ms07-db-1
3f9b314bbacf vq360-ms07-l051-qa-api-1
36157579c7cc vq360-ms07-l051-qa-authority-1
574ce0cc93d6 vq360-ms07-l051-qa-db-1
f9567def80d4 vq360-ms07-l051-qa-migrate-1
79e6214a8151 vq360-ms07-l051-qa-short-api-1
28b4a98108b6 vq360-ms07-l09-qa-api-1
9576024942de vq360-ms07-l09-qa-db-1
1a10c8e01dbd vq360-ms07-l09-qa-migrate-1
dbaf2165c748 vq360-ms07-l10-qa-api-1
ad5a05619767 vq360-ms07-l10-qa-authority-1
ccdb674faa8f vq360-ms07-l10-qa-db-1
c76002bdca9e vq360-ms07-l10-qa-migrate-1
3edda7df8286 vq360-ms07-l11-qa-api-1
e904061a974a vq360-ms07-l11-qa-authority-1
1321d315f4aa vq360-ms07-l11-qa-db-1
d0095817decb vq360-ms07-l11-qa-migrate-1
8ff5cb1a2b29 vq360-ms07-migrate-1
0a12f01fc97f vq360-net4-ms03-publisher-1
LISTE
```

### 2.3 Images qui deviendraient inutilisées

Après retrait des 46 conteneurs, **13 images** n'auraient plus aucun conteneur et aucune autre protection. Elles deviendraient des candidats de niveau 3 :

| Image | Étiquettes | Conteneurs retirés |
|---|---|---|
| `6e921757495f` | `visionquality360-authentication:dev` | 1 |
| `eeb6724d3155` | `visionquality360-authentication:l051` | 3 |
| `213bf09a5cbc` | `visionquality360-data-engineering:l05` | 1 |
| `5a690786be6e` | `visionquality360-data-engineering:l06` | 2 |
| `b38036903e5f` | `vq360-frontend:l15` | 1 |
| `ee7814876142` | `vq360-ms01:l12bis` | 1 |
| `27cab0a39ac4` | `vq360-ms02-computer-vision:l09` | 1 |
| `75c08533614f` | `vq360-ms04-registry:l10` | 1 |
| `7c53e14a716c` | `vq360-ms04-tracking:l07` | 1 |
| `fc7625d2975d` | `vq360-ms05:l12bis` | 3 |
| `dfcce9a7f7f8` | `vq360-ms06:l15b` | 1 |
| `38866260823f` | `vq360-ms07-l09-qualification:runtime` | 2 |
| `033107a5f2b6` | `vq360-ms07-l10-qualification:runtime` | 3 |

1 autre(s) image(s) resteraient protégées malgré le retrait (retour arrière) :

- `372cf2c133f9` : `vq360-ms07:l15b`, `vq360-ms07:pre-l16-1b-20261229`, `vq360-ms07:pre-net5` (rollback pre-*)

Aucune de ces images ne serait supprimée par le retrait des conteneurs : une seconde décision serait nécessaire.

## 3. Alias obsolètes et niveau 2 (T6)

### 3.1 Les 13 alias

Étiquettes en double sur une image qui reste protégée. Les retirer libère **0 Go** et ne change que la lisibilité. Aucune n'est nécessaire à un retour arrière, mais plusieurs portent un nom de retour arrière documenté : **proposition : les conserver**, sauf `local`/`net4` redondants si vous adoptez la convention du chapitre 4.

| Étiquette | Image protégée |
|---|---|
| `visionquality360-data-engineering:net4` | `7b9ba660ea11` |
| `vq360-frontend:fb` | `d88812cc8c42` |
| `vq360-frontend:net6` | `944ef1e3e399` |
| `vq360-ms03-dvc:net4` | `f0f65bcdd246` |
| `vq360-ms03-dvc:net6` | `cf40d2b71ed0` |
| `vq360-ms03-minio:net4` | `4d96c6fee2cc` |
| `vq360-ms03-minio:net6` | `1f613803e4ea` |
| `vq360-ms04-registry:net4` | `11d0ce6c303e` |
| `vq360-ms04-tracking:net4` | `13cf8043a580` |
| `vq360-ms06:net4` | `01eb65017248` |
| `vq360-ms07:net4` | `4c4be64bd9a2` |
| `vq360-studio-workbench:net4` | `df1bf5d96ca4` |
| `vq360-studio-workbench:net6` | `51653a67fab9` |

### 3.2 Les 31 images du niveau 2

Espace réellement récupérable, calculé par couches sur l'état actuel (après CLEAN.2) :

| Groupe | Images | Taille logique | **Récupérable** | Rôle | Avis |
|---|---:|---:|---:|---|---|
| Caches des tests `vq360-ci-*:latest` | 9 | 10,99 Go | **≈ 1,39 Go** | `tools/ci/service_tests.py` les reconstruit à chaque exécution | Supprimable : coût = temps de reconstruction des tests locaux |
| Tag `local` | 9 | 8,68 Go | **≈ 1,35 Go** | tag par défaut de `deploy/vq360.py` (profil portable) et des Dockerfiles du workbench | **Conserver** : nécessaire au démarrage portable sans reconstruction |
| Tag `net4` | 4 | 5,59 Go | **≈ 0,00 Go** | tag par défaut de `docker/net4/net4.py` (piles isolées, docker-smoke) | Supprimable seulement si vous acceptez de reconstruire à la prochaine qualification isolée |
| Tag `net6` | 7 | 8,01 Go | **≈ 0,72 Go** | retour arrière de la couche de base (`L15C_IMAGE_TAG=net6`), cité par `net6-migration-report.md` | **Conserver** tant que ce retour arrière est jugé utile |
| `vq360-ms02-base:net14` | 1 | 2,77 Go | **≈ 0,00 Go** | base MS02 de DEP.3D.B, non référencée par un lanceur | Supprimable ; gain réel ≈ 0 Go (couches partagées) |
| `vq360-ms03-test:net6` et `:net7` | 1 | 0,87 Go | **≈ 0,04 Go** | image de tests MS03 des migrations NET.6/NET.7 | Supprimable ; gain réel ≈ 0,04 Go |

Les 31 images ensemble : **≈ 5,77 Go** récupérables (les groupes partagent des couches, leur somme dépasse donc ce total).

**Recommandation :** ne retirer que le groupe `ci` (≈ 1,4 Go) et `ms03-test`/`net14` si besoin de place. Les groupes `local`, `net4` et `net6` sont des tags par défaut ou de retour arrière : les retirer économise ≈ 2 Go pour un coût réel de reconstruction. Rien n'est à décider avant d'avoir statué sur la convention ci-dessous.

**Références préservées** (aucune suppression ne les touche) : rollbacks `pre-*`, chaîne `net7`–`net17`, manifestes Kubernetes (`net11`, `net12`), builds (`docker/migration/main_stack.py`, `docker/net4/net4.py`), tests CI (`tools/ci/service_tests.py`, workflows).

## 4. Convention de nommage et de versionnement proposée (T7)

**Proposition pour les futures images. Aucune ressource existante n'est renommée.**

| Élément | Règle | Exemple |
|---|---|---|
| Dépôt | `vq360-<service>` unique par microservice, sans variante `visionquality360-*` ni suffixe de phase | `vq360-ms03-data`, `vq360-ms07` |
| Release | `netN` actuel conservé, **un entier croissant, jamais réutilisé pour un autre contenu** | `vq360-ms02:net18` |
| Retour arrière | `rollback` + release précédente, **un seul par service**, remplacé à chaque migration | `vq360-ms02:rollback-net17` |
| Construction CI | `ci-<sha7>` (court identifiant de commit), supprimé à la fin de la tâche | `vq360-ms02:ci-4224d65` |
| Qualification | `qual-<phase>`, temporaire, supprimé après archivage des preuves | `vq360-ms05:qual-dep3d` |
| Interdits | `latest`, `test`, `local` hors lanceur portable, suffixes datés empilés (`pre-pre-…`) | — |
| Libellés OCI | `org.opencontainers.image.revision`, `.version`, `.source` renseignés au build | commit et release |
| Projets Compose | `vq360-<pile>` | `vq360-l15c-ms03` |

Règles de conservation : garder la release en service, **une** release de retour arrière par service et le tag par défaut du lanceur portable. Revue à chaque clôture de phase : inventaire par identifiant SHA-256, jamais par nom. Une étiquette qui change d'identifiant est un défaut : la CI devra le signaler (outil d'inventaire à écrire, hors de ce plan).

## 5. Ressources protégées (rappel)

Conteneurs et images de la pile principale (24 sains), projets `vq360-l15c-*` et `vq360-l15b-verify-*`, tous les `pre-*` et `netN` (N ≥ 7), manifestes Kubernetes, volumes, réseaux, cache de build, VeriFlow X, VarPath AI, CVAT, images partagées, 35 fichiers gelés.

## 6. Décisions attendues

1. Retirer les **46 conteneurs** des classes C et D (volumes conservés) ?
2. Les **13 images** libérées ensuite : statuer dans un second temps.
3. Niveau 2 : retirer seulement le groupe `ci` (≈ 1,4 Go) ?
4. Alias : les conserver ?
5. Adopter la convention du chapitre 4 ?
6. Rejeu des 150 scores : quand 8 Gio sont disponibles.
