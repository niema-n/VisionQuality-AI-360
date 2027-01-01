# DEP.3A.3 — Chrome strict, réseau d'authentification et publication MS03

| Tâche | Verdict |
|---|---|
| T1 Chrome en TLS strict, Data Studio, correctif 404 | GO |
| T2 inventaire des réseaux Docker | GO |
| T3 recréation du réseau d'authentification en /26 | GO |
| T4 publisher et publication HTTPS dans la pile principale | GO |
| T5 non-régression | GO |
| T6 documentation | GO |

## T1 — Chrome strict (`chrome-strict.json`, captures `data-studio-*.png`)
Le CA local est dans `CurrentUser\Root` (SHA-1 `D01952776C36EC8401226A254179B5ABA20CD1B5`, confirmé par vous). Chrome lancé **sans aucune option de certificat** et sans `ignore_https_errors` : le portail `https://127.0.0.1:9543/` s'ouvre en contexte sécurisé, connexion `vq-data`, Data Studio.
Correctif 404 : le jeu sélectionné par défaut (`mvtec_ad-bottle`, jamais publié) affiche « Aucune version publiée dans ce catalogue. », sans bandeau d'erreur ; `vq360_synthetic` (CC0-1.0) affiche ses 2 versions. La réponse HTTP 404 de `GET /ms03/api/v1/catalogue/mvtec_ad-bottle/versions` existe toujours, c'est le comportement voulu de l'API, que le portail traite maintenant.
Limite : un test négatif (certificat refusé quand le CA est absent) n'a pas été rejoué ; il l'a été côté Python en DEP.3A.

## T2 — Réseaux Docker
66 réseaux inventoriés. Le réseau `vq360-l15b-verify-auth` (10.239.42.0/28, 13 conteneurs sur 14 adresses) chevauchait la plage 10.239.42.x occupée par 14 sous-réseaux /28 de la pile. Cible retenue : **10.239.46.0/26** (libre, aucun chevauchement : contrôlé par `auth_network.py plan`). Les autres plages 10.239.x : 43 services, 44 CVAT, 45 observabilité.

## T3 — Recréation (`docker/migration/auth_network.py`)
État avant : `dep3a3/auth-network-before.json` (13 conteneurs, alias, adresses). Déconnexion des 13 conteneurs, suppression du réseau, recréation par Compose (`VQ_AUTH_SUBNET` dans `compose.ms07.yaml` et `l15c_stack.py`), reconnexion avec leurs alias. Aucun conteneur ni volume supprimé ni recréé, hormis ceux de MS07 que Compose recrée. Coupure entre services : environ une minute. Résultat : `check` OK, 24 conteneurs, tous sains, réseau en 10.239.46.0/26 (adresses .2 à .14).
Rollback : rétablir `compose.ms07.yaml` et `l15c_stack.py`, puis `auth_network.py apply --subnet 10.239.42.0/28` (le script est le même dans les deux sens).

## T4 — Publisher dans la pile principale (`t4-publication-https-main.json`)
Le service démarre (sain) sur `127.0.0.1:8114`. Premier essai : 503 « Session authority unavailable ». Cause : le secret de service de MS03 (`tls/session/ms03-service-secret`) était un secret aléatoire distinct du compte technique `svc-ms03-publication` provisionné dans MS07 ; le publisher ne servait jamais en pile principale, personne ne l'avait aligné. Correction : le fichier de session reprend la valeur du compte provisionné, comme le fait déjà l'initialisation de la pile isolée ; l'ancienne valeur est conservée dans `tls/session/ms03-service-secret.before-dep3a3` (dossier d'état ignoré par Git).
Résultats avec de vrais JWT MS07 (TLS strict, CA de session) : sans jeton 401, jeton falsifié 401, mauvaise audience 401, viewer 403, session révoquée 401 (même jeton : 200 juste avant), data engineer 200 deux fois avec la même opération `3aad0801-…` (85 références, 83 objets, `uploaded: 0`). Base inchangée : 3 publications (bronze, silver, gold, toutes PASS), 83 objets, 85 références ; lignage : la version Gold `5a0c219f` a pour parent la version Silver `99a94932`.
Limite : la publication était déjà présente dans le catalogue principal (L16.5B), donc ce test prouve l'autorisation et l'idempotence, pas un premier transfert d'objets. Le publisher a été arrêté ensuite (conteneur conservé) : le profil `publication` reste optionnel.

## T5 — Non-régression
24 conteneurs attendus, `check` OK, 11 cibles Prometheus sur 11, 35 fichiers gelés identiques, 150 scores identiques (bottle 42, metal_nut 44, screw 64), images `net12` (MS07, MS02, portail).
