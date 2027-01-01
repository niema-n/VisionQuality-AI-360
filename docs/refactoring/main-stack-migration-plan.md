# Plan de migration de la pile principale (à exécuter seulement après autorisation)

**Statut : exécuté le 2026-12-25 (voir `net6-migration-report.md`).** Ce document reste le plan de référence ; La pile principale (projets `vq360-l15b-verify-*` et `vq360-l15c-*`, state `services/visionquality-frontend/deploy/.state/vq360-l15b-verify`) n'a été ni modifiée ni recréée pendant NET.4 et NET.5.

## 0. État constaté avant migration (2026-12-25)

| Élément | État |
|---|---|
| Conteneurs en cours d'exécution | MS07 (api, authority, db), MS03 (api, db, MinIO), MS05 (api, worker, Prefect), MS06 (sain depuis l'installation du modèle Ollama) |
| Conteneurs **arrêtés** (`Exited (255)`, depuis le 2026-12-23, pas de politique de redémarrage) | MS01 (inspections, data, gateway), MS02, registre MS04, MLflow, portail (frontend, workbench), passerelle HTTPS |
| Conséquence | le chemin utilisateur de la pile principale (portail → passerelle → MS01/MS02/MS04) est déjà arrêté ; la migration est donc aussi une remise en service |
| Images locales actuelles | `vq360-ms07:l15b`, `vq360-ms01:l12bis`, `vq360-ms02:l15`, `vq360-ms04-registry:l16`, `vq360-ms04-tracking:l07`, `vq360-ms05:l12bis`, `vq360-ms06:l16`, `vq360-frontend:l15`, `vq360-studio-workbench:l15`, `visionquality360-data-engineering:l05/l06`, `vq360-ms03-minio:l05` |
| Volumes à préserver | `vq360-l15b-verify-ms07_database_data`, `…-ms06_history`, `…-portal_studio`, `vq360-l15c-bundle-ms04_{tracking,artifacts,governance}`, `vq360-l15c-ms01_inspections`, `vq360-l15c-ms03_{catalogue,objects}`, `vq360-l15c-ms05_{prefect,quality}` |

## 1. Prérequis (à valider avant de commencer)

1. Autorisation écrite du propriétaire, fenêtre sans utilisateur actif.
2. RAM libre ≥ 4 Go et disque ≥ 25 Go (images `:net5` en plus des anciennes).
3. Modèle Ollama `qwen3-vl:2b-instruct` présent (digest `afc393e3…b573e`).
4. Commit de départ noté : `git rev-parse HEAD` et `git status` propre.
5. Pile isolée `net4` arrêtée (`python docker/net4/net4.py down`) pour libérer la mémoire.

## 2. Sauvegarde (avant toute action)

Dans un dossier hors dépôt `<backups>\pre-net5-<horodatage>\` :

1. **Volumes** (lecture seule, un par un, conteneurs arrêtés ou en lecture) :
   `docker run --rm -v <volume>:/v:ro -v <dossier>:/b --entrypoint tar <image> czf /b/<volume>.tgz -C /v .` pour chacun des 11 volumes ci-dessus ; pour les bases SQLite/PostgreSQL, arrêter d'abord le service propriétaire (MS07 db : `pg_dump` plutôt que copie à chaud).
2. **SHA-256** de chaque archive dans `SHA256SUMS.txt`, puis test de lecture (`tar tzf`).
3. **State** : copie de `services/visionquality-frontend/deploy/.state/vq360-l15b-verify` (secrets, TLS) avec ACL restreintes ; ne jamais l'afficher.
4. **Configuration** : `docker compose config` de chaque projet (`python services/visionquality-frontend/deploy/l15c_stack.py check` pour l'état de dérive) enregistré, et `docker inspect` des conteneurs.
5. **Images** : retag de sécurité sans suppression : `docker tag vq360-ms02:l15 vq360-ms02:pre-net5` (idem pour chaque image de la liste), ce qui permet le retour arrière sans reconstruction.
6. **Git** : `git bundle create … --all` et note du commit.

## 3. Construction des nouvelles images (sans toucher aux anciennes)

Tags neufs `:net5` (jamais `:l15`/`:l16` existants) construits depuis les fichiers suivis, avec le script de la pile isolée comme référence (`docker/net4/net4.py build`, tags à adapter). Contrôler les tailles et les empreintes. Aucune image existante n'est écrasée.

## 4. Application par étapes (un service à la fois, vérification entre chaque)

Ordre (dépendances) et vérification de santé après chacun :

1. **MS07** : inchangé (même image) ; seule vérification `GET /health/ready`.
2. **MLflow** puis **registre MS04** (image `:net5`, qualification **désactivée**).
3. **MS03** (api) : alias `ms03-catalogue` ajouté par l'override.
4. **MS01** (inspections, data, passerelle MS01) avec le contrat JWT corrigé (réutilisation du bearer).
5. **MS02** avec `registry.compose.yaml` (déjà dans `l15c_stack.py`) et `websockets`.
6. **MS05**, **MS06**.
7. **Portail** (frontend, workbench) puis **passerelle HTTPS** avec la nouvelle route du catalogue.

Commande par service : `python services/visionquality-frontend/deploy/l15c_stack.py up <clé>` avec `MS02_RUNTIME_IMAGE`, `MS01_IMAGE`, `MS04_RUNTIME_IMAGE`, `MS05_RUNTIME_IMAGE`, `MS06_IMAGE` pointant vers les tags `:net5` ; `down` n'efface jamais les volumes.

## 5. Vérification après migration

Mêmes scripts que la qualification isolée, adaptés aux noms et ports de la pile principale (`docker/net4/verify_services.py`, `verify_rollback.py` sur un produit de qualification, `verify_assistant.py`, `browser_net4.py`) : portail à travers la passerelle, MS02 en HTTP authentifié (150 images), résolution MS04, catalogue MS03 via la passerelle, assistant MS06, rollback positif **sur un produit de qualification seulement**, 35 fichiers gelés identiques, compte des volumes et empreintes des bases comparés à la sauvegarde.

## 6. Retour arrière

| Déclencheur | Action |
|---|---|
| un service ne devient pas sain | `l15c_stack.py down <clé>` puis `up` avec les variables d'image pointant vers les tags `:pre-net5` (ou les anciens tags) ; données inchangées |
| données incohérentes | arrêter le service, restaurer son volume depuis l'archive vérifiée (`tar xzf` dans un volume vide **nouveau**, puis basculer), jamais par-dessus l'ancien tant que la cause n'est pas comprise |
| configuration | `git checkout <commit de départ> -- <fichiers>` (nouveau commit, pas de réécriture d'historique) |
| ensemble | tout remettre aux tags `:pre-net5` et au commit de départ ; les volumes d'origine sont intacts puisque rien n'y est supprimé |

## 7. Décisions à prendre avant l'exécution

1. Recréer ou non les conteneurs arrêtés depuis le 23 décembre (portail, MS01, MS02, MS04) : la migration les remet en marche.
2. Garder `MS04_QUALIFICATION=false` en production (seuls les produits de qualification isolés en ont besoin).
3. Politique de redémarrage des conteneurs (`unless-stopped`) pour éviter de retomber dans l'arrêt silencieux constaté.
