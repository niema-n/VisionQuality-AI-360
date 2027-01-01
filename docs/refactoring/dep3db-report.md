# DEP.3D.B - Clôture sécurité

Date : 2026-12-31. Référence : DEP.3D (`67e5e5e0`). Aucun push, aucune réécriture d'historique, aucun entraînement, aucune rotation de secret, aucun autre projet touché.

## T1 - MS06 net14 (Pillow corrigé) et MS02 net14

| Composant | Avant | Après (net14) |
|---|---|---|
| MS06 `vq360-ms06` | net11 : Pillow 12.3.0, pypdf 6.21.4, paquets Debian en retard (12 CRITICAL, 92 HIGH) | `4b86bfa837f9` : Pillow 13.0.0, pypdf 7.4.2, `apt-get upgrade` ciblé (2 CRITICAL, 25 HIGH) |
| MS02 `vq360-ms02` | net12 : pyarrow 23.0.1 (base), paquets Debian en retard (3 CRITICAL, 43 HIGH) | `ee3726cfb7a0` : base `vq360-ms02-base:net14` (`75ca3e3bc830`, pyarrow 26.0.1), `apt-get upgrade` ciblé (2 CRITICAL, 25 HIGH) |

Changements suivis par Git : `docker/ms02-base/constraints.txt` (pyarrow 26.0.1), `services/ms06-assistant/pyproject.toml` et `uv.lock` (pypdf 7.4.2 ; Pillow 13.0.0 déjà verrouillé), `Dockerfile` MS02 et MS06 (une couche `apt-get upgrade`), `l15c_stack.py` (`L15C_HARDENING`, tag `net14`, retour arrière exact).

Qualification isolée (pile `vq360q4`, 12 images alias `:q4`, Qwen3-VL 2B réel, JWT MS07 réels, plancher exceptionnel de 5 Gio, RAM minimale observée 4,0 Gio) :

- `verify_assistant.py` : 5/5 (Tool Calling réel avec citations et provenance MS01/MS04, abstention sans délégation, mauvaise audience refusée 401, aucun outil d'écriture ni fuite de secret, isolation des sessions).
- `verify_services.py` : 7/7 (registre MS04 et empreintes, RBAC et rollback autorisé, inspection MS01 -> MS02 -> MS04, workbench, catalogue MS03, MS05, MS06). Un premier passage avait échoué sur le seul workbench, que je n'avais pas démarré ; après démarrage du portail : 7/7.
- 150 scores sur MS02 net14 : bottle 42, metal_nut 44, screw 64, **identiques** aux références (erreur de score maximale 0,0 ; accord d'alerte 150/150).
- Tests MS06 dans l'image net14 : 29 passés, deux passages consécutifs. Un premier passage avait signalé un échec de `test_pdf_text_extraction` (422) avec `pytest-asyncio` en plus ; il ne s'est pas reproduit (net11 : 29 passés, net14 : 29 passés deux fois). Cause non établie, artefact d'environnement de test probable ; à garder comme réserve.
- `test_ollama_ensure.py` est exclu de ce passage : il lit `deploy/ollama_ensure.py`, absent de l'image. Il n'est pas concerné par net14.
- Screw reste `human_review_required` (assertion de `verify_services.py`).

## T2 - Vulnérabilités CRITICAL et HIGH (Trivy 0.67.2, mises à jour ciblées)

Corrigé : paquets Debian publiés (glibc, util-linux, PAM, zstd), pyarrow (MS02), pypdf (MS06), Pillow (MS06, déjà en DEP.3D). Aucune mise à niveau massive.

Restant sur les deux images (identique) : 2 CRITICAL, 25 HIGH.

| Élément | Sévérité | Correctif | Exposition | Mesure compensatoire |
|---|---|---|---|---|
| `libsqlite3-0`, `zlib1g` (Debian bookworm) | CRITICAL | non publié par Debian | bibliothèques système ; aucun service n'ouvre de base SQLite ni ne décompresse de flux externe non fiable hors des bibliothèques Python | conteneurs non-root, réseau interne, aucun port publié hors passerelle ; à rebuilder dès publication |
| autres paquets Debian (`libc`, `ncurses`, `perl-base`, `libsystemd`, `gzip`, `dpkg`, `libacl1`...) | HIGH | non publié | outils système, non appelés par les services | idem |
| `msgpack` 1.1.2, `urllib3` 2.7.0 (et `setuptools` 70.3.0, signalé sans répertoire importable) | HIGH | publié | **copies embarquées dans `pip/_vendor`** du Python système de l'image de base (`/usr/local/lib/python3.13/site-packages/pip/_vendor`) ; absentes de l'environnement virtuel du service | `pip` n'est jamais exécuté au démarrage ni en service ; utilisateur non-root ; la version `urllib3` utilisée par les services est celle de leur lock |

Résidu non traité dans cette phase (hors périmètre MS02/MS06) : images MS01, MS03, MS04, MS05, MS07, portail, workbench (Debian et copies de `pip`), images tierces (MinIO, PostgreSQL, Grafana, Prometheus, Alertmanager, cAdvisor, nginx). Chiffres inchangés dans `dep3d/trivy-summary.md`. L'ajout d'une couche `apt-get upgrade` aux autres images ou la suppression de `pip` du runtime est la suite naturelle, sans urgence démontrée.

Gates : le job Trivy du workflow garde `exit-code: "0"` (inchangé, non affaibli).

## T3 - Permissions des secrets sous Ubuntu 24.04 WSL2 (non-root)

Clone natif Linux à jour (67e5e5e0), pile jetable `vq360q4l` (MS07 : API, authority, base), état dans le système de fichiers natif Ubuntu (`~/vq4out/state`).

- Racine d'état : `700 nassi` (posé par `protect_state()`).
- `audit_secret_permissions.py` : 35 fichiers lisibles par d'autres, **0 exposé, 35 contenus** par la racine fermée.
- Services non-root : `ms07-api` et `ms07-authority` en 10001:10001, base en 999:999, tous sains ; création des comptes réussie (lecture des secrets 0644 par les utilisateurs non-root).
- Périmètre : Linux sous WSL2 (pas Linux natif), MS07 seul ; ressources supprimées par préfixe (conteneurs, 1 volume, réseau, dossier d'état).

## T4 - Historique Git complet dans `security.yml`

- Étape gitleaks sur tout l'historique (image épinglée par digest, `--log-opts="--all"`, `--redact=100`, lecture seule) avec `.gitleaks.toml` (règles par défaut conservées + 3 exceptions limitées à un fichier précis).
- Étape `scan_history.py --all` (garde par commit) avec 14 exceptions exactes dans `.secretscan-allow` (fichiers de l'historique hérité d'Anomalib et de workflows générés, chacun justifié).
- Mesuré en local : gitleaks 1 433 commits scannés, **0 fuite** ; `scan_history.py --all` 1 458 commits, **0 constat** ; `check_workflows.py` : 5 workflows conformes.
- Note : la forme `condition = "AND"` avec `targetRules` n'est pas appliquée par gitleaks 8.28 sur un scan git (les 6 faux positifs persistaient) ; l'exception est donc limitée au chemin du fichier. Les 6 constats concernent un faux JWT de test, des empreintes de 64 caractères hexadécimaux dans des rapports et une ligne JSON listant un nom de service. Aucun secret de projet.
- Ces étapes n'ont jamais tourné sur GitHub (validation locale seulement).

## T5 - Droits de redistribution du futur dépôt (historique inclus)

- Historique : 106 fichiers image, dont 2 recouvrements dérivés de MVTec AD (`docs/refactoring/l15c3c/overlays/*mvtec_ad*`, CC BY-NC-SA 4.0), une base `application/backend/data-local/anomalib_studio.db` héritée du dépôt amont, des images de documentation Anomalib (Apache-2.0), nos graphiques et captures, et des manifestes CSV (métadonnées seules). Aucun poids ni jeu de données dans l'historique.
- Recommandation inchangée : **publier le cliché produit par `tools/prepare_delivery.py`** (nouvelle histoire, recouvrements MVTec exclus via `NOT_DELIVERED`, provenance documentée) et non l'historique complet. Publier l'historique actuel exposerait les 2 recouvrements MVTec (licence non commerciale) et la base amont ; je n'ai rien réécrit.
- Les 7 artefacts externes restent `not_established` pour la redistribution ; la demande à MVTec reste préparée et non envoyée.

## T6 - Déploiement et retour arrière

- Sauvegarde vérifiée avant l'arrêt de la pile : `VisionQuality-Backups/pre-dep3db-20261231` (`ok: true`, 515 s). Tags exacts consignés : MS02 net12, MS06 net11 (autres services inchangés : MS01/MS03/MS04 registre net11, MS04 suivi net7, MS05 net13, MS07 net12, portail net12).
- Déploiement par `l15c_stack.py up` (`L15C_HARDENING` actif par défaut) : seuls MS02 et MS06 changent (net14). 24 conteneurs sains, `check` OK, 11/11 cibles Prometheus, 35 fichiers gelés identiques.
- Qualification sur la pile principale : 150 scores identiques (bottle 42, metal_nut 44, screw 64) ; `verify_assistant.py` 5/5 avec Qwen3-VL réel et Tool Calling réel.
- Retour arrière réel `L15C_HARDENING=off up` : MS02 `net12` et MS06 `net11` en service, 24 conteneurs ; inférences à 3 images par produit identiques aux références ; `check` signale volontairement `DRIFT` pour ces deux seuls services (le tag diffère du tag déclaré), tous les autres services OK.
- Restauration de net14 : MS02 `net14`, MS06 `net14`, 24 conteneurs sains, `check` OK.
- Les images `net12` et `net11` restent disponibles pour un nouveau retour arrière.

## T7 - SBOM et Trivy

- Deux nouveaux SBOM CycloneDX (`vq360-ms02_net14`, `vq360-ms06_net14`) ajoutés à `dep3d/sbom-index.json` (empreintes SHA-256) ; fichiers dans `evidence/dep3d/sbom/` (ignorés par Git).
- Compte Trivy net14 : MS02 et MS06, 2 CRITICAL et 25 HIGH chacun, dont 5 avec correctif (copies de `pip`).

## Décisions nécessitant votre autorisation

1. Étendre la couche `apt-get upgrade` aux autres images propres (MS01, MS03, MS04, MS05, MS07, portail) et retirer `pip` du runtime : reconstruction et déploiement sans changement fonctionnel, à planifier.
2. Publication : retenir le cliché `prepare_delivery.py` (histoire neuve) plutôt que l'historique actuel.
3. Garder ou non le test `test_pdf_text_extraction` sous surveillance (un échec isolé non reproduit).
