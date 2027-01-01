# NET.4 : qualification de l'application autonome (pile isolée complète)

Une seconde pile VisionQuality AI 360 complète, construite **uniquement depuis les fichiers suivis dans Git**, sans l'ancienne image Anomalib Studio, sans le dossier `application/` et sans rien partager avec les piles existantes (QA, l15c, principale). Elle est pilotée par `docker/net4/net4.py`, qui réutilise les déclarations de `services/visionquality-frontend/deploy/l15c_stack.py` (projets, surcharges Compose, attente de santé) en renommant projets, réseaux, volumes, ports, sous-réseaux et images.

## Isolation

| Élément | Pile net4 | Pile principale (inchangée) |
|---|---|---|
| Projets Compose | `vq360-net4-*` | `vq360-l15c-*`, `vq360-l15b-verify-*` |
| Réseaux | `vq360-net4-auth`, `vq360-net4-services`, réseaux de projet (sous-réseaux 10.252.42.0/24 et 10.252.43.0/24) | 10.239.x |
| Volumes | `vq360-net4-*` (11) | `vq360-l15c-*` |
| Ports (loopback) | portail 9643, MS01 gateway 8553, MS07 9334, MS02 8229, MS03 8233, registre MS04 8234, MLflow 5605, MS06 9336 | 9543, 8453, 9234, 8129, … |
| Images | 12 images `:net4` construites depuis les sources suivies | tags `l06`, `l12bis`, `l15`, `l16`… |
| Secrets et TLS | générés dans `evidence/net4/state` (ignoré par Git, valeurs jamais affichées) | `deploy/.state/vq360-l15b-verify` |

Seules données copiées : les trois volumes MS04 (base MLflow, magasin d'artefacts, registre de gouvernance), copiés depuis les volumes qualifiés montés en lecture seule. Les poids gelés et les jeux de données sont montés en lecture seule depuis `evidence/` et `datasets/`.

## Commandes (Windows et Linux, Python 3.11+ et Docker)

```
python docker/net4/net4.py start      # construit, génère secrets/TLS, copie le volume MS04, démarre tout (idempotent)
python docker/net4/net4.py verify     # parcours du portail à travers la passerelle HTTPS
python docker/net4/net4.py run docker/net4/verify_services.py
python docker/net4/net4.py run-internal docker/net4/verify_internal.py
python docker/net4/net4.py status | stats | down     # down conserve volumes et images
```

Le test navigateur utilise Playwright et Chrome : voir `docker/net4/browser_net4.py` (arguments dans l'en-tête du fichier).

## Résultats mesurés (2026-12-25)

| Vérification | Résultat |
|---|---|
| Services | MS07 (api, authority, db), MS04 (MLflow, registre), MS03 (api, db, minio), MS01 (inspections, data, gateway), MS02, MS05 (api, worker, Prefect), MS06, portail (front, workbench), passerelle : **19 conteneurs, tous sains** sauf MS06 (voir blocages) |
| Mémoire | 19 conteneurs : 2 606 MiB au total au repos (RAM hôte libre mesurée 6,7 Go) |
| Portail via passerelle (`verify`) | 8 parcours sur 9 : anonymes refusés (401 ×6), connexions par rôle et jetons par audience, lectures MS01-MS05 (MS02 3 modèles, MS04 16), mauvaise audience refusée, rotation de refresh avec détection de réutilisation, révocation à la déconnexion, viewer refusé en écriture. Le 9ᵉ (assistant qui consulte MS04/MS01) échoue : aucun modèle Ollama installé |
| MS02 en HTTP authentifié (jetons MS07 réels) | 150 images : écart de score maximal 0,0 par rapport aux valeurs L07, décisions identiques ; Screw `human_review_required` + `predictive_no_go` ; 401/403/404/413/415/422/503 conformes |
| MS04 | 16 versions ; les 3 PatchCore gelés enregistrés avec leur SHA-256 ; MS02 s'authentifie comme `svc-ms02-registry`, résout Bottle et Metal Nut et télécharge les poids : SHA-256 identiques au manifeste figé L08 ; Screw non résolu (HTTP 422, jamais déployé) |
| MLflow | Tracking : 5 expériences ; Model Registry : 13 modèles enregistrés ; `test_tracking.py` 5 réussis |
| MS01 → MS02 → MS04 | inspection Bottle `experimental_no_anomaly` avec `registry_name`/`registry_version` vérifiés et génération de résolution 1 ; Screw `human_review_required`, `predictive_no_go`, mode `diagnostic` ; rejeu idempotent identique ; viewer 403 |
| Rollback MS04 | viewer, ml_engineer, quality_manager : 403 ; administrateur : 409 `model_not_eligible` (version sans artefact). **Rollback positif non rejoué** |
| Workbench | `GET /studio/v1/limits` et `/releases` : 200 avec les deux jetons exigés ; viewer refusé ; aucun entraînement lancé |
| MS03 | API de persistance directe : `info`, `datasets` (3) et catalogue 200 ; via la passerelle le catalogue répond 503 (la route vise le service fichier de MS01 sans PostgreSQL, disposition identique à la pile principale) |
| MS05 | exécution manuelle acceptée (202), trois exécutions `succeeded` via Prefect, KPI calculés sur les inspections MS01 ; jeton non autorisé 401 |
| MS06 | conversation créée (201) et supprimée (204) ; la réponse d'un tour sans modèle abstient ; l'analyse par modèle n'est pas testable |
| Navigateur réel (Chrome) | opérateur : connexion, image inconnue, carte thermique et masque, enregistrement MS01 (201/200), historique, flux vidéo WebSocket (connecté, 200+ images, ≈ 4 images/s, aller-retour p95 ≈ 40 ms), mobile ; administrateur : catalogue, Data Studio (qualité), ML Studio, série simulée MS05, flux, administration, mobile |
| Fichiers gelés | 35 fichiers identiques |

## Défauts trouvés et corrigés par cette qualification

1. `services/ms04-ml-lifecycle/Dockerfile` ne se construisait pas (chemin relatif du contrat JWT hors du répertoire de travail) : corrigé.
2. `services/visionquality-frontend/workbench/Dockerfile` dépendait de quatre images locales non reconstruisibles : paramétré par `ARG`.
3. **WebSocket MS02** : la bibliothèque `websockets` était fournie par l'ancienne image Studio sans être déclarée par MS02 ; l'image épinglée ne la contenait pas (`No supported WebSocket library`). Ajoutée à `services/ms02-computer-vision/pyproject.toml` (version 17.4, identique) et au verrou.
4. L'image de base manquait `pyarrow` et `joblib` (workers MS04) : ajoutés (phase précédente).
5. `l15c_stack.py` déclare MS02 **sans** le recouvrement `registry.compose.yaml` : sans lui MS02 ne renvoie pas `registry_name`/`registry_version` et MS01 refuse la provenance (`invalid_inference_provenance`). net4 ajoute le recouvrement. **La pile principale a la même déclaration** : ses inspections Bottle/Metal Nut enregistrées via MS01 échoueraient de la même façon ; je n'ai pas modifié ni testé la pile principale.

## Blocages et limites

- **MS06** : aucun modèle Ollama n'est installé (`/api/tags` vide ; l'assistant de la pile principale est aussi `unhealthy` depuis 40 h). Le parcours « l'assistant consulte MS04 et MS01 » est NO-GO ; le télécharger (≈ 2 Go) n'a pas été fait. Correction : installer le modèle qualifié `qwen3-vl:2b-instruct`, puis relancer `net4.py verify`.
- **Délais de 3 s** : l'appel à l'autorité de session (MS07) a un délai de 3 s ; sur ce poste chargé, il a échoué par intermittence (503 `session_authority_unavailable`, 3 fois lors des essais). Les tests réessaient et consignent les tentatives. Premier appel MS02 à froid : le client MS01 (délai de 10 s) a renvoyé `upstream_unavailable` avant que le modèle soit chargé.
- **Politique de source du portail** : le portail démarre sur la source « qualification » ; MS01 avec la qualification désactivée refuse alors l'enregistrement (403 `source_disabled`). Les tests choisissent « operational ».
- **Reconnaissance du produit** (flux vidéo) : le catalogue de prototypes de couleur ne reconnaît pas la vidéo d'essai ; le flux fonctionne (WebSocket, images traitées, latence) mais les images sont classées « produit inconnu », sans score.
- **Latence d'inférence** : non évaluable (machine chargée), verdict inconclusif conservé.
