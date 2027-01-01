# Inventaire final Anomalib Studio et plan de suppression ciblé (non exécuté)

Mesuré le 2026-12-25. Rien n'est supprimé par ce document. Anomalib 2.9.0 reste une bibliothèque externe épinglée dans `docker/ms02-base`; `LICENSE`, `NOTICE` et `third-party-programs.txt` sont conservés.

## Ressources liées à l'ancien Studio

| Ressource | Nature | Taille | Contenu / dépendances | Utilisée par la pile actuelle |
|---|---|---|---|---|
| Image `anomalib-studio-cpu:baseline` | image Docker | 4,34 Go | ancien environnement Studio (`application/backend/.venv`) | non (0 conteneur actif, aucune image active n'en dérive: `docker/ms02-base` la remplace) |
| Conteneur `anomalib-studio-cpu` | arrêté (137) | ~127 Mo | monte `application/backend/data` et `logs` | non |
| Conteneur `vq360-l15c-anomalib-studio` | arrêté (137) | ~127 Mo | monte `deploy/.state/vq360-l15b-verify/studio-isolated` (188 Ko) | non |
| Conteneur `vq360-backend-dev` | arrêté (255) | petit | monte les volumes `vq360-dev_*`, `src/`, `datasets/` | non |
| Conteneurs `visionquality-restore`, `visionquality-restore-before-fix` | arrêtés (143) | petits | montent `VisionQuality-Restore/test-20261208-233548/{data,logs}` | non |
| Dossier `application/` (ignoré par Git) | données locales | 231 Mo | `anomalib_studio.db`, `images/`, `models/`, `snapshots/`, `videos/`, `inference_demo/` | non; **contient des données d'expérience** |
| Dossier `<restore-test-folder>` | sauvegarde de test du 8 déc. | 513 Mo | données restaurées pour un test | non |
| Volumes `vq360-dev_vq360-dev-{artifacts,data,logs}`, `vq360-dev_vq360-uv-cache` | volumes | non mesurés | environnement de dev Studio | non |
| Volumes `vq360-frontend_studio`, `vq360-l15b-verify-portal_studio`, `vq360-net4-portal_studio` | volumes | non mesurés | **portent le nom « studio » mais appartiennent à notre workbench MS01**, pas à Anomalib Studio | **oui** (workbench); à ne pas supprimer |
| Images `vq360-studio-workbench:*` | images Docker | 3,55 à 5,16 Go | **notre** workbench (`net6` actif; `l15`/`pre-net5` sont des retours arrière) | `net6` oui |

Attention au nom: « studio » désigne dans ce projet notre workbench; seules les ressources de la section « Candidats » ci-dessous viennent d'Anomalib Studio.

## Candidats à la suppression (après votre autorisation, un par un)

| # | Ressource | Gain | Risque |
|---|---|---|---|
| 1 | Conteneurs arrêtés `anomalib-studio-cpu`, `vq360-l15c-anomalib-studio`, `vq360-backend-dev`, `visionquality-restore`, `visionquality-restore-before-fix` | ~0,4 Go (couche d'écriture) | nul pour les données: leurs montages (binds) restent sur disque |
| 2 | Image `anomalib-studio-cpu:baseline` (après 1) | **4,34 Go** | perd le retour arrière vers l'ancienne image; MS02 n'en dépend plus (prouvé NET.6) |
| 3 | Volumes `vq360-dev_*` | à mesurer | perte de l'environnement de dev Studio (inutile) |
| 4 | Dossier `application/` (231 Mo) | 0,23 Go | **perd la base et les modèles de Studio**: à archiver d'abord (zip + SHA-256) |
| 5 | `VisionQuality-Restore/` (513 Mo) | 0,5 Go | données de test de restauration, hors dépôt |

Espace récupérable estimé: **~5,5 Go** (cas 1 à 5), dont 4,34 Go pour l'image seule.
Hors périmètre Studio mais notable: le cache de build Docker (21,5 Go récupérables) et les images inutilisées (11,4 Go); aucun nettoyage global n'est proposé.

## Références résiduelles dans le dépôt suivi
Documentation et outils de détection seulement (`README.md`, `docker/migration/architecture_audit.py`, `tools/repo_inventory.py`, `docker/ms02-base/Dockerfile` (commentaire), tests de génération qui vérifient l'absence de Studio). Aucune dépendance d'exécution.

## Fonctions de sauvegarde
Aucune: Studio n'assurait pas de sauvegarde des données de la plateforme. Les sauvegardes NET.6 sont dans `VisionQuality-Backups/pre-net6-20261225-140801`.

## Exécution partielle (DEP.2B, 2026-12-25)
Supprimés: conteneurs 1 (5 conteneurs) et dossier `application/` (archivé, SHA-256 vérifié, restauration testée). Conservés: image `anomalib-studio-cpu:baseline` (encore référencée par 19 conteneurs `vq360-l07-*` arrêtés), volumes, `VisionQuality-Restore/`. Détail: `dep2b-report.md`.
