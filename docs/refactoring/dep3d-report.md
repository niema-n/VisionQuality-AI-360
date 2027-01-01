# DEP.3D - Securite finale et livraison

Verdict global : **GO partiel**. Aucun secret actuel exposé, aucun risque bloquant restant dans le code livré, mais des réserves documentées (secrets historiques inoffensifs signalés, vulnérabilités d'images à traiter au prochain rebuild, artefacts externes).

## T1 - Secrets (dépôt, 1 457 commits, toutes les branches locales)

- Gitleaks 8.28.0 sur tout l'historique (`git --all`, 1 432 commits, valeurs masquées) : **6 alertes, toutes des faux positifs** : 2 jetons JWT factices d'un test de la garde (`FAKE_JWT`), 3 empreintes SHA-256 de 64 caractères dans des rapports (`mlflow_ms04.json`, listes d'images, clés de run), 1 ligne de JSON sans secret.
- `tools/security/scan_history.py --all` (règles de la garde de pré-commit, chaque commit examiné seul) : **16 constats, tous dans l'historique hérité d'Anomalib ou de ses workflows** : 13 `url_credentials` (un identifiant `guest` public d'un FTP amont, présent dans les anciens `Dockerfile`, `config.yaml` et `mvtec.py` du dépôt d'origine ; ce n'est pas un secret du projet, et il n'est plus dans l'arbre actuel ; **aucune rotation possible ni nécessaire**) et 3 `assigned_secret_literal` (références `${GITHUB_MCP_SERVER_TOKEN}` de workflows verrouillés hérités, sans valeur).
- **Aucun secret du projet dans l'historique. Rotation requise : aucune.** Historique non réécrit. Les fichiers d'état locaux (`.state`) sont ignorés par Git ; leur contenu n'est pas dans l'historique.

## T2 - Trivy (images réellement utilisées, 19 images, sequentiel)

Détail : `docs/refactoring/dep3d/trivy-summary.md`. Sur les 11 images du projet : 645 constats HIGH/CRITICAL, 59 versions de paquets distinctes.

| Classe | Constat | Décision |
|---|---|---|
| **Bloquant, corrigé** | `pillow` 12.3.0 dans MS06 (5 CRITICAL, analyse d'images jointes par des utilisateurs authentifiés) | `pyproject.toml` `pillow>=13,<14`, `uv.lock` (un seul paquet change : 12.3.0 -> 13.0.0), image de test `vq360-ms06:dep3d` construite et rescannée : les CRITICAL Pillow ont disparu (restent 2 CRITICAL Debian sans correctif) ; tests MS06 20/20. **Non déployé** (la pile principale garde `vq360-ms06:net11`) : déploiement à décider |
| Non corrigeable | `libsqlite3-0` (CVE-2025-7458), `zlib1g` (CVE-2023-45853, sans correctif Debian) dans les 10 images Debian ; `orjson` dans le workbench | Paquets système ou sans version corrigée ; la surface (module minizip de zlib, SQLite avec entrées contrôlées par l'attaquant) n'est pas utilisée par les services ; à suivre |
| Tiers non maîtrisé | MinIO (11 CRITICAL, dont 2 sans correctif), cAdvisor (4), Postgres 15/16 (1), Grafana, Prometheus, Alertmanager, nginx, `python:3.13-slim` | Images amont épinglées par digest ; le correctif est une mise à jour d'image amont (profil d'observabilité optionnel, pas exposé hors boucle locale) ; à planifier, pas de montée de version en masse maintenant |
| Lot de maintenance | `urllib3` 2.7.0 -> 2.8.0 et `msgpack` 1.1.2 -> 1.2.x (HIGH, 10 images) ; `pyarrow` 23.0.1 -> 26.0.1 (MS02 et workbench ; MS03 est déjà en 26.0.1) ; `libc6` Debian | Mise à jour des locks `uv` au prochain rebuild groupé, avec non-régression complète : pas de montée de version massive dans cette phase |

L'exploitabilité n'est pas mesurée (pas de score EPSS hors ligne) : classement par exposition réelle (service accessible par le réseau et authentifié, bibliothèque cliente, paquet système non utilisé).

## T3 - SBOM CycloneDX

11 SBOM (format CycloneDX 1.6) générés par Trivy depuis les images livrables : `evidence/dep3d/sbom/*.cdx.json` (ignorés par Git, 7,6 Mo) ; index versionné avec empreintes SHA-256, nombre de composants et licences : `docs/refactoring/dep3d/sbom-index.json`. La CI (`security.yml`) en produit déjà comme artefacts de workflow.

## T4 - Permissions des secrets

- Constat : plusieurs secrets d'état sont en 0644 volontairement (lus par des utilisateurs non-root de conteneurs via des montages) ; la protection réelle est le **dossier racine d'état**.
- Windows : l'ACL de `.state` est déjà limitée à SYSTEM, Administrateurs et le propriétaire (`icacls`) : pas d'exposition.
- Linux et pile jetable : `docker/net4/net4.py` appelle désormais `protect_state()` en fin d'`init` (0700 sur POSIX, `icacls` sur Windows) ; le lanceur portable le faisait déjà pour son propre état (qualifié sous Ubuntu 24.04 WSL2 : 11 conteneurs sains).
- Nouvel outil `tools/security/audit_secret_permissions.py` (n'affiche jamais de valeur) : distingue `contained` (0644 sous une racine fermée) et `EXPOSED` ; 3 tests passent sous Linux (WSL), ignorés sous Windows. La pile principale n'est pas modifiée (aucun `chmod` ni `icacls` appliqué ici).

## T5 - Licences

| Élément | Licence | Livraison |
|---|---|---|
| Code du projet | Apache-2.0 (`LICENSE`, `NOTICE`) | oui |
| Anomalib | Apache-2.0, dépendance PyPI figée `2.9.0` ; attributions dans `NOTICE` et `third-party-programs.txt` | conservées |
| Datasets (MVTec AD CC BY-NC-SA 4.0 ; sources L15C : licences par source dans `docs/l15c-source-qualification.md`) | non redistribués | exclus (aucun dataset suivi) |
| Poids PatchCore, graine MS04, manifeste figé | redistribution `not_established` (demande MVTec préparée, non envoyée) | exclus |
| Poids YOLO26n | AGPL-3.0 (Ultralytics) ; accord d'usage local seulement | exclus |
| ResNet-18, Qwen3-VL | téléchargement public, vérification SHA-256 / digest | non redistribués par le dépôt |
| Images tierces dans l'arbre suivi | 2 recouvrements d'images **MVTec AD** (`docs/refactoring/l15c3c/overlays/*mvtec_ad*`, CC BY-NC-SA) | **exclus de la livraison** : `tools/prepare_delivery.py` les supprime et le dit dans `PROVENANCE.md` (test ajouté) ; ils restent dans l'archive de travail |
| Licences des composants des images | SBOM : composants Debian en GPL/LGPL (paquets système, non liés au code du projet) ; MinIO et Grafana sont AGPL-3.0 (services séparés, images amont non modifiées) | à mentionner dans la livraison |

Aucun poids ni dataset n'est suivi par Git (recherche par extension, plus gros blobs de l'historique : un GIF de documentation Anomalib et d'anciens `uv.lock`).

## T6 - GitHub Actions

`tools/ci/check_workflows.py` : 5 workflows, `permissions: {}` au niveau racine, permissions minimales par job, actions épinglées par SHA, Dependabot configuré, `uv.lock`/`poetry.lock` cohérents (`check_local_locks.py`). **Écart connu** : la porte gitleaks de `security.yml` scanne l'arbre suivi (HEAD), pas l'historique ; le scan d'historique est local (ci-dessus) : à ajouter si le dépôt de livraison conserve l'historique. Les workflows n'ont jamais tourné sur GitHub (validation locale uniquement).

## T7 - Clone propre (local, depuis le dépôt actuel)

Clone `git clone` hors du projet : 1 125 fichiers suivis, `doctor` fonctionne (affiche : mémoire insuffisante sur cette machine ; artefacts manquants), `artifacts verify` : **7 artefacts externes manquants (3 poids PatchCore, manifeste figé, 3 archives de graine MS04), tous `not_established`**, 1 présent (`excluded-sha256.txt`, redistribuable). 177 tests passent dans le clone (`deploy/tests`, `tools`), garde des fichiers suivis OK, locks cohérents. **Ceci ne constitue pas une livraison autonome** : sans ces 7 artefacts, la démonstration d'inférence réelle n'est pas possible ; ils ne peuvent être transmis qu'après confirmation des droits (MVTec) ou reconstruits par la procédure L07 à partir du dataset téléchargé par le destinataire.

## T8 - Non-régression

Pile principale inchangée : 24 conteneurs (`check` OK, aucun conteneur hors `healthy` hormis le sink, désormais sain), images `net13` (MS05), `net12` (MS07, MS02, portail) et `net11` (autres), 11 cibles Prometheus sur 11, 35 fichiers gelés identiques, 150 scores identiques (voir fin de ce rapport). Tests : `deploy/tests` + `tools/security/tests` 160 passés, 3 ignorés (Windows).

## Décisions nécessitant votre autorisation

1. Déployer MS06 avec Pillow 13 (`:net14`), ou attendre le prochain rebuild groupé.
2. Appliquer `audit_secret_permissions.py` et un durcissement des permissions à la pile principale Linux (sans objet sous Windows).
3. Mettre à jour les images tierces (MinIO, cAdvisor, Postgres) et le lot `urllib3`/`msgpack`/`pyarrow`.
4. Ajouter le scan d'historique à `security.yml` avant toute publication.

## Vérifications finales

150 scores identiques (bottle 42, metal_nut 44, screw 64) ; 35 fichiers gelés identiques ; 11 cibles Prometheus sur 11 ; `check` OK ; 24 conteneurs ; aucun conteneur ni volume créé ou supprimé pendant cette phase (seul le cache Trivy `vq-trivy-cache` et l'image `aquasec/trivy:0.67.2` ont été ajoutés ; l'image de test `vq360-ms06:dep3d` n'est pas déployée). Plancher de RAM de 8 Gio : aucun démarrage de pile n'a eu lieu.
