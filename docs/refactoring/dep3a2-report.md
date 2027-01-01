# DEP.3A.2 — Déploiement `net12`

Déployés dans la pile principale : MS07, MS02 et le portail en `net12` (images construites par `docker/net4/net4.py build` avec `VQ360_IMAGE_TAG=net12`). Les images `net11` restent présentes pour le rollback. Sauvegarde : `../VisionQuality-Backups/pre-dep3a2-20261230` (dump MS07 restauré dans un conteneur jetable : 17 comptes, révision 0004 ; droits restreints à l'utilisateur et SYSTEM).

| Tâche | Verdict |
|---|---|
| T1 CA local et Chrome strict | **Partiel : CA vérifié, import impossible sans vous** |
| T2 sauvegarde et rollback | GO |
| T3 déploiement | GO (publisher : voir T6) |
| T4 clés API par HTTPS | GO |
| T5 révocation WebSocket | GO |
| T6 Chrome strict, 404, publication | **Partiel** |
| T7 rollback réel et non-régression | GO |
| T8 documentation | GO |

## T1 — CA local
Fichier `deploy/.state/vq360-l15b-verify/tls/gateway/ca.pem` (sans clé privée). Sujet `CN=VisionQuality local CA, O=VisionQuality AI 360 local`, valable du 2026-12-19 au 2031-12-20, autorité avec longueur de chemin 0, **contraintes de nom : localhost, 127.0.0.1, ::1 uniquement**. Empreintes : SHA-1 `D01952776C36EC8401226A254179B5ABA20CD1B5`, SHA-256 `090487065DF4B7E9E98E2C0469C29CF2B1B106A8389725402A22DFC5667A34C1`. Certificat de la passerelle : `CN=localhost`, SAN localhost / 127.0.0.1 / ::1, valable jusqu'au 2027-12-20 ; la chaîne se construit (seule erreur : racine non approuvée).
**L'import dans CurrentUser\Root a échoué** : Windows exige une confirmation à l'écran (« L'interface utilisateur n'est pas autorisée pour cette opération ») et cette session n'a pas d'interface. Le magasin est inchangé (0 certificat VisionQuality). Chrome strict n'a donc pas été qualifié.
À faire par vous, dans un terminal PowerShell de la racine du dépôt :
`Import-Certificate -FilePath .\services\visionquality-frontend\deploy\.state\vq360-l15b-verify\tls\gateway\ca.pem -CertStoreLocation Cert:\CurrentUser\Root`
Comparez l'empreinte SHA-1 ci-dessus avec la boîte de dialogue avant d'accepter. Retrait : `Get-ChildItem Cert:\CurrentUser\Root | Where-Object Thumbprint -eq D01952776C36EC8401226A254179B5ABA20CD1B5 | Remove-Item` (ou `trust-local-ca.ps1 -Remove`).

## T2 — Rollback préparé
Tags exacts avant : `dep3a2/tags-before.txt`, après : `dep3a2/tags-after.txt`. Le rollback n'est pas une simple bascule d'images : la migration 0005 doit être défaite, car MS07 `net11` n'attend que la révision 0004. Procédure : (1) dump de `api_keys` (`pg_dump -t api_keys --data-only`), (2) `alembic downgrade 0004_quality_intelligence`, (3) `L15C_SECURITY=off l15c_stack.py up ms07 ms02 portal`. Retour : `up ms07 ms02 portal` (migration 0005), puis `pg_restore --data-only` du dump.

## T3 — Déploiement
`l15c_stack.py` : variable `L15C_SECURITY` (par défaut active, `off` = rollback), balise `net12` pour `vq360-ms02`, `vq360-frontend` et MS07. Passerelle : la liste blanche nginx expose maintenant `POST /ms07/v1/auth/api-key-tokens` (limitée par adresse comme la connexion) et `/ms07/v1/api-keys[/id[/rotation]]` (administration), rechargée à chaud ; le contrôle d'accès reste celui de MS07. Migration 0005 appliquée (17 comptes conservés).

## T4 — Clés API par HTTPS (`dep3a2/t4-api-keys-https.json`, TLS strict avec le CA de la passerelle)
- Création : 201, secret montré une fois ; la liste n'expose ni secret ni empreinte ; sans jeton 401, opérateur 403 ; une portée hors du droit du compte est refusée (403).
- Échange : JWT d'audience `vq360-ms02`, portée `inspections:create`, 300 s, sans session ni jeton de rafraîchissement. Prédiction MS02 `bottle` avec ce JWT : 200 (`experimental_no_anomaly`). Le même JWT est refusé par MS07 (401). Clé inconnue 401, clé mal formée 422.
- Rotation : pendant le délai de grâce, ancienne et nouvelle clés fonctionnent ; avec délai 0, l'ancienne est refusée (401).
- Limitation : 60 échanges par minute et par clé, le 61e reçoit 429 avec `Retry-After`.
- Révocation : 204, idempotente, nouveaux échanges refusés (401). **Validité résiduelle : un JWT déjà émis reste accepté 293 s après la révocation et est refusé à son expiration (401 constaté à 296,5 s).** C'est la fenêtre des jetons techniques sans session (300 s au plus).
- Audit : 139 événements `api_key_*` / `service_token_issued` ; aucun secret trouvé dans les événements.
- Non testé en réel : l'expiration d'une clé (durée minimale 1 jour ; couverte par les tests PostgreSQL).

## T5 — Révocation WebSocket (flux `simulation`, passerelle HTTPS, `dep3a2/t5-*.json`)
- Révocation de la session pendant le flux (3 essais) : fermeture 4401 après **4,18 s, 4,11 s et 4,16 s** ; sans révocation, le flux continue (renouvellement toutes les 2 s, 0 échec).
- Rejeu du même jeton : `stale_token`.
- MS07 arrêté (api, 20 s) pendant un flux : fermeture 4401 après **3,49 s** (fermeture sécurisée) ; MS07 redémarré et sain ensuite.
- Charge (8 images/s demandées) : 1 flux 5,75 images/s, p50 152 ms, p95 266 ms ; 3 flux 5,2 à 5,9 images/s chacun, p95 ≤ 350 ms. MS02 : CPU 0,3 % au repos, 182 % avec 1 flux, 348 % avec 3 flux (plafond 4 CPU), mémoire 640 à 680 MiB. MS07 : ≤ 4 % hors rafale de connexions, 75 MiB. Le plafond de la passerelle est 4 flux simultanés par adresse.

## T6 — Partiel
- **Chrome strict : non qualifié** (T1). Les erreurs de certificat ne sont pas ignorées.
- **404 du portail** : correctif livré dans l'image portail `net12` (typecheck et build réussis), mais non vérifié dans Chrome.
- **Publication HTTPS MS03** : le service `publisher` est corrigé dans `compose.ms03-l15c.yaml` (émetteur, montage `config/`, image `net11`), et son rendu Compose est vérifié. Je n'ai pas pu le démarrer dans la pile principale : le réseau `vq360-l15b-verify-auth` (sous-réseau /28) est plein (13 hôtes sur 14). La publication HTTPS reste donc qualifiée seulement dans la pile isolée (DEP.3A). Agrandir ce réseau est une décision à part.

## T7 — Rollback réel et non-régression
Rollback exécuté : sauvegarde de `api_keys` (4 lignes), downgrade 0005, MS07/MS02/portail en `net11` (sains, `check` OK, comptes et connexion conservés), retour en `net12`, migration 0005 réappliquée, 4 lignes restaurées (0 active). Fin : 24 conteneurs (23 sains, `obs-alert-sink` sans healthcheck), `check` OK, 11 cibles Prometheus sur 11, 35 fichiers gelés identiques, 150 scores identiques (bottle 42, metal_nut 44, screw 64).
Limites : le rollback détruit temporairement la table `api_keys` ; la restauration des lignes est manuelle. Aucun conteneur ni volume n'a été supprimé ; la pile isolée DEP.3A est arrêtée.
