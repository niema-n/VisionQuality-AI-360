# L16.5B - Catalogue MS03 peuplé dans la pile principale

Date: 2026-12-30. Aucun push, entraînement, promotion ni nettoyage Docker global; pas de DEP.3; autres projets non touchés. Authentification inchangée.

## Incident à signaler

En cherchant l'aide de `docker/migration/backup_main.py`, j'ai lancé `--help`. Le script a pris cette option pour le dossier de sauvegarde, a exécuté une vraie sauvegarde et a arrêté les 24 conteneurs avant d'échouer. J'ai relancé la pile avec `l15c_stack.py up` (24 conteneurs, 23 sains) et déplacé le dossier `--help` créé par erreur (dumps PostgreSQL de MS07 et MS03, inutiles) hors du dépôt, dans `VisionQuality-Backups/accidental-backup-run-20261230`, sans le supprimer. Le script refuse désormais toute option (`usage:` puis code 1, rien n'est arrêté). La coupure a duré environ 4 minutes; aucune donnée perdue (volumes intacts).

## T1 Sauvegarde et actionlint (GO)

- Sauvegarde `VisionQuality-Backups/pre-l16-5b-20261230`: `ms03.pgdump` (`pg_dump -Fc`, cohérent, restauré dans un PostgreSQL jetable: 0 jeu, comme en production), `ms03_objects.tgz` (volume MinIO, 42 fichiers internes, aucun objet de publication) et `SHA256SUMS`. Le volume PostgreSQL n'est pas archivé à chaud: le dump logique est la copie cohérente.
- actionlint (image épinglée par digest) sur les 5 workflows: code retour 0, aucun message.

## T2 Publication dans le catalogue principal (GO)

- `config/catalog.json` déclare `synthetic-disc` (CC0-1.0, description « Synthetic qualification dataset (60 images, 10 masks). Not a real product. ») avec `config/synthetic_disc.json`. Le dépôt suivi est la source unique du catalogue.
- `compose.ms03-l15c.yaml` et `compose.ms01-l15c.yaml` montent `config/` en lecture seule dans l'API de catalogue PostgreSQL (MS03) et dans le service de fichiers (`ms01-data`) qui alimente Data Studio; `l15c_stack.py` fournit `MS03_CONFIG_HOST_DIR`. Aucune image reconstruite.
- Données locales (ignorées par Git): `datasets/synthetic-disc`, rapports d'audit sous `evidence/ms03-l06/reports/synthetic-disc`, Silver et Gold sous `evidence/l165b/`. Les versions sont identiques à celles de la pile isolée (Silver `99a94932...`, Gold `5a0c219f...`), ce qui confirme la reproductibilité.
- Publication par `ms03-persistence publish` dans le projet `vq360-l15c-ms03` (job éphémère sur l'image `:net11`): opération `3aad0801-353d-5e76-8a33-6a4585e7b90f`, 85 références, 83 objets uniques envoyés. Rejouée trois fois: 0 objet envoyé, `reused_publication: true`.
- Tests MS03: 163 passent (le test du catalogue attend désormais 4 jeux, avec un test dédié sur la provenance synthétique).

## T3 Catalogue, lignage et RBAC avec de vrais jetons MS07 via la passerelle (GO)

`tools/verify_catalogue_gateway.py`, résultats dans `docs/refactoring/l16-5b/catalogue_gateway_*.json`:

- `vq-data` (data engineer): catalogue 200 (`synthetic-disc`), versions 200 (Gold avec parent Silver, Silver sans parent), publications 200 (gold PASS, 8 références), `datasets` 200 (4 jeux, dont `synthetic-disc` CC0-1.0).
- `vq-operator` et `vq-viewer`: connexion 200 mais 403 sur toutes les routes du catalogue.
- Sans jeton 401, jeton altéré 401, jeu inconnu 404.

## T4 Chrome, persistance, idempotence (GO)

- Chrome (Playwright, canal Chrome) connecté en `vq-data`, Data Studio: les quatre jeux sont listés, `vq360_synthetic` CC0-1.0 affiche deux versions (Gold avec son parent Silver) et le message « Aucune version publiée » n'apparaît pas. Capture: `docs/refactoring/l16-5b/data-studio-synthetic.png`. Limite: le navigateur est lancé avec `--ignore-certificate-errors` (CA local non importé, reporté à DEP.3). Une ressource a répondu 404 dans la console, sans que je l'aie attribuée (les rapports profil et qualité renvoient 200).
- Persistance: redémarrage de PostgreSQL, du stockage objet puis de l'API MS03; les réponses via la passerelle sont identiques avant et après; comptes en base inchangés (1 jeu, 2 versions, 3 publications, 85 références, 83 objets, 1 opération).

## T6 Non-régression (GO)

24 conteneurs en marche, 23 sains (`obs-alert-sink` sans healthcheck par conception); `check` OK; 150 scores identiques (bottle 42, metal_nut 44, screw 64); 35 fichiers gelés identiques; 11 cibles Prometheus sur 11.

## Limites

- Le catalogue ne contient qu'un jeu synthétique sans valeur scientifique. Les trois jeux MVTec restent sans version publiée (usage non commercial, droits de redistribution non confirmés).
- La publication a été faite par l'outil de ligne de commande, pas par la route HTTPS à session MS07.

## T5 Suppression de la pile isolée `vq360q165` (GO)

Après réussite des validations, commit des preuves (`b39e8a4d`) et conservation des sauvegardes, seules les ressources autorisées ont été supprimées, par identifiant: 4 conteneurs arrêtés (`vq360q165-db-1`, `-object-storage-1`, `-object-init-1`, `-migrate-1`), volumes `vq360q165_catalogue` et `vq360q165_objects`, réseaux `vq360q165_database` et `vq360q165_storage`. Aucun nettoyage global. Contrôle après coup: 0 conteneur, 0 volume et 0 réseau `vq360q165`; la pile principale garde ses 24 conteneurs et ses volumes `vq360-l15c-ms03_*`. Le dossier temporaire Windows `q165` (secrets jetables et jeux générés de la pile isolée) n'a pas été supprimé.
