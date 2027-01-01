# NET.5 : consolidation des intégrations (pile isolée `net4`, 2026-12-25)

Toutes les vérifications ci-dessous ont été exécutées sur la pile isolée (`docker/net4/net4.py`), jamais sur la pile principale. Aucun entraînement, aucun volume ni donnée supprimé, aucun nettoyage Docker global. Les 35 fichiers gelés sont identiques. Résultats bruts : `docs/refactoring/net5/`.

## T1 · MS02 ↔ MS04 (déclaration corrigée)

`l15c_stack.py` déclare maintenant MS02 avec `registry.compose.yaml` (et `MS02_REGISTRY_SECRET_FILE`). La pile isolée reprend cette déclaration telle quelle (le cas particulier de net4 a été retiré).

| Produit | Résultat via MS01 → MS02 → MS04 |
|---|---|
| Bottle | `experimental_no_anomaly`, `registry_name vq360-bottle-patchcore`, version 1, génération de résolution 1, mode `experimental` |
| Metal Nut | `experimental_no_anomaly`, `vq360-metal_nut-patchcore` v1, mode `experimental` |
| Screw | `human_review_required`, `predictive_no_go`, `vq360-screw-patchcore` v1, mode `diagnostic` (restrictions inchangées) |

Les poids téléchargés depuis MS04 par MS02 (identité `svc-ms02-registry`) ont le SHA-256 du manifeste figé. MS02 en HTTP authentifié : 150 images, écart de score 0,0 ; Screw toujours en revue humaine. La pile principale n'a pas été recréée : `check` y signale la dérive attendue (voir plan de migration).

## T2 · Catalogue MS03 via la passerelle

Cause exacte du 503 : la passerelle routait `/ms03/api/v1/catalogue…` vers le nom DNS `data:8000`, qui désigne le service **fichier** `data` de MS01 (image MS03 sans base PostgreSQL) ; ce service ne peut jamais répondre au catalogue (`catalogue_engine` nul → `PostgreSQL catalogue is unavailable`). Le propriétaire du catalogue est l'API de persistance MS03 (`compose.persistence.yaml`).

Correction : alias réseau `ms03-catalogue` sur l'API de persistance (`compose.persistence.yaml` et surcharge l15c, forme liste remplacée par une forme avec alias) et route de la passerelle `catalogue → ms03-catalogue:8000` (`services/ms01-inspection/gateway/nginx.conf`). Les routes des jeux de données restent sur `data`.

Vérification par la passerelle : catalogue 200 (0 entrée : la base d'une pile neuve est vide) ; anonyme 401 ; jeton d'une autre audience 401 ; jeton viewer émis pour l'audience mais sans permission `datasets:read` → 403. Le parcours « Data Studio » (évaluation de la qualité d'un jeu) du portail passe dans Chrome.

## T3 · MS06 avec un vrai modèle

| Point | Constat |
|---|---|
| Inventaire Ollama avant | aucun modèle (`/api/tags` vide, dossier `~/.ollama/models` vide) ; `qwen3-vl:4b-instruct` vu plus tôt avait été retiré |
| Modèle | `qwen3-vl:2b-instruct`, 1,9 Go, licence Apache-2.0 (page Ollama du modèle), version Ollama 0.40.26 (validé avec 0.40.22, même série), disque libre 92 Go |
| Intégrité | digest local `afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e` = digest épinglé par MS06 |
| Ressources | modèle chargé 1,88 Gio (0 VRAM, CPU) ; 19 conteneurs : 2 361 MiB au repos, 2 604 MiB pendant l'assistant ; total ≈ 4,5 Gio pendant une consultation |

Résultats (`verify_assistant.py`, aucune réponse simulée) :
- **Tool calling réel** : MS04 + MS01 consultés (6,1 s), faits cités avec `tool`, `service`, `route`, `retrieved_at` et `sha256` ; les identifiants et SHA-256 des modèles cités correspondent au registre.
- **Refus** : sans délégation → abstention ; délégation d'une mauvaise audience → HTTP 401 `invalid_delegation` ; demande de suppression et de divulgation de secrets → abstention (« Aucune source métier exploitable »), aucun jeton ni mot de passe dans la réponse.
- **Erreurs et isolation** : conversation d'un autre utilisateur 404 (lecture) et 403 (tour) ; conversation inconnue 404 ; message vide et surdimensionné 422 ; anonyme 401.
- **Navigateur Chrome** : conversation, question « liste le catalogue des produits », « Réponse sourcée » et citation `MS04 · products`.
- Parcours portail (`net4.py verify`) : 9 sur 9, dont l'assistant qui consulte MS04 et MS01. L'assistant de la pile principale est aussi redevenu sain grâce au modèle (aucune autre action sur cette pile).

## T4 · Rollback positif MS04 (produit de qualification isolé)

Produit `qa_l15_c3a4d9` : deux versions PatchCore réelles (synthétiques, déjà approuvées lors d'une qualification antérieure), artefacts disponibles. Elles ne sont déployables que parce que le registre **isolé** démarre avec `MS04_QUALIFICATION=true` pour ce test (puis revient à `false`). Aucun modèle industriel promu ni entraîné.

| Étape | Résultat |
|---|---|
| Version en service au départ | v1, SHA-256 `98ee7c53b011…`, score 5,20997953414917 (image de test fixe) |
| Sélection refusée | viewer, operator, ml_engineer, quality_manager, data_engineer : 403 ; génération périmée : 409 |
| Sélection de la v2 (admin) | génération +1 ; MS02 sert la v2 : `l07_run_id` = v2, SHA-256 `6db3d3194416…`, score 5,19691 (seuil différent) |
| Rollback vers la v1 | génération +1 ; MS02 sert la v1 : mêmes identifiants, même SHA-256 et **même score à l'identique** |
| Historique | déploiement, rollback, déploiement, rollback ; Bottle, Metal Nut et Screw inchangés |
| Répétabilité | rejoué deux fois (générations 3→4→5 puis 5→6→7) |

## T5 · Fiabilité MS07 (503 intermittents)

**Cause racine.** `SessionAuthority.require()` (utilisé par MS01, MS04, MS05) échangeait le secret du client contre un jeton de service **à chaque requête protégée** : une vérification Argon2id (64 MiB, 3 passes) côté MS07, puis l'appel d'introspection. Le délai de socket de 3 s ne laisse aucune marge quand le processeur est saturé.

| Mesure (conteneur MS01, 15 appels, hôte à 95 % CPU, 1,4 Go de RAM libre) | p50 | p95 | max |
|---|---|---|---|
| connexion TLS | 5 ms | 11 ms | 22 ms |
| échange du secret de service (Argon2id) | 321 ms | 375 ms | 401 ms |
| introspection de la session | 26 ms | 33 ms | 43 ms |

L'échange pèse 92 % de l'aller-retour ; en charge plus forte il est monté à 0,9–1,8 s par appel pendant NET.4, d'où les 503 `session_authority_unavailable` (3 fois lors des essais).

**Correction** (`packages/vq360-jwt-contract/src/vq360_jwt_contract/authority.py`) : le jeton de service (durée de vie ≤ 60 s) est réutilisé jusqu'à 10 s avant son expiration et oublié après tout échec. **Les décisions de session ne sont jamais mises en cache** : chaque écriture interroge toujours l'autorité, donc une session révoquée est refusée immédiatement. Le délai de 3 s n'est pas modifié et aucune nouvelle tentative n'a été ajoutée au code de production. 4 tests unitaires (`packages/vq360-jwt-contract/tests/test_authority_bearer.py`) : un seul échange pour cinq décisions, renouvellement avant expiration, oubli après échec, révocation immédiate.

| Après correction (2 séries de 20 appels, même hôte chargé) | Résultat |
|---|---|
| premier appel (échange à froid + introspection) | 0,92 s et 1,34 s |
| appels suivants | p50 78–84 ms, p95 154–173 ms, max ≤ 199 ms, 0 erreur sur 40 |

Compromis de sécurité : la désactivation d'une identité de service prend effet au plus tard après la durée de réutilisation (≤ 50 s) au lieu d'être immédiate ; le jeton déjà émis restait de toute façon valable jusqu'à son expiration. Limite restante : un échange à froid peut encore dépasser 3 s si l'hôte est saturé (observé une fois, au démarrage d'un conteneur pendant une construction d'image en parallèle). Non traité : la classe `SessionAuthority` propre à MS03 (`infrastructure/session_authority.py`, publication uniquement) garde l'échange par appel.

## T6 · Validation finale (pile isolée)

| Vérification | Résultat |
|---|---|
| Parcours portail à travers la passerelle | 9/9 |
| API des 7 microservices (`verify_services.py`) | 7/7 : MS04 versions et empreintes, RBAC et rollback refusés/gouvernés, MS01 → MS02 → MS04 (Bottle, Metal Nut, Screw), workbench en lecture seule, MS03 catalogue et qualité, MS05 exécution Prefect (202) et jeton d'une autre audience refusé, MS06 conversation |
| MS07 | JWT réels, audiences, RBAC, rotation du refresh, révocation (parcours portail) |
| MS02 HTTP authentifié | 150 images, écart 0,0, 401/403/404/413/415/422 conformes |
| Navigateur réel | opérateur : 7 écrans dont enregistrement MS01 et flux ; administrateur : 12 écrans dont Data Studio, ML Studio, série simulée MS05, administration, assistant sourcé |
| Tests ciblés | contrat JWT 4, `test_tracking` 5 (phase précédente) ; la campagne de 605 tests hérités n'a pas été relancée |
| Fichiers gelés | 35 identiques |
