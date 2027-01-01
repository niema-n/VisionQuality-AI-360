# DEP.2B — Stabilisation du déploiement et clôture du découplage Anomalib

Référence: commits `197386e9` à `4ca1331b` (+ le commit de ce rapport). Aucun push, aucun entraînement.

## Verdicts

| Tâche | Verdict |
|---|---|
| T1 Clone accidentel | **GO** (déplacé puis supprimé) |
| T2 Nettoyage Studio | **GO partiel** (conteneurs et `application/` traités; image conservée) |
| T3 Erreurs 503 | **GO**: cause démontrée et corrigée; 5 campagnes consécutives sans erreur |
| T4 Profil full | **NON EXÉCUTÉ** (RAM insuffisante; demande d'autorisation ci-dessous) |
| T5 Linux | **GO partiel**: Ubuntu et clone OK; Docker non intégré à Ubuntu, démarrage non testé |
| T6 Licences | **GO**: licence MVTec lue sur la page officielle, demande rédigée (non envoyée) |
| T7 Clôture | **GO partiel** (voir restes) |

## T1
Les processus `git`/`less` du terminal ont été libérés. Chemin résolu `<repo>\VisionQuality-AI-360` (HEAD `338daa04`, 0 commit unique, 0 stash, aucun modèle ni secret): déplacé dans un dossier temporaire, HEAD revérifié, supprimé, dossier temporaire retiré. Le projet principal, son `.git` et le clone de qualification `VQ360 clean test` sont intacts. VS Code pointe `.venv-vq360`; `.venv-poetry` (outil Poetry) est conservé.

## T2 — ce qui a été supprimé
| Ressource | Action |
|---|---|
| `application/` (230 Mo, 63 fichiers, non suivi par Git) | **archivé** dans `VisionQuality-Backups\studio-cleanup-20261225\application-dir.zip` (223 Mo, SHA-256 `ddef1fa129b6…`, manifeste par fichier), restauration testée (0 écart), puis supprimé |
| Conteneurs arrêtés `anomalib-studio-cpu`, `vq360-l15c-anomalib-studio`, `vq360-backend-dev`, `visionquality-restore`, `visionquality-restore-before-fix` | **supprimés** (leur `docker inspect` est archivé dans le même dossier); aucun montage de données supprimé |
| Image `anomalib-studio-cpu:baseline` (4,34 Go) | **conservée**: 19 conteneurs arrêtés `vq360-l07-*` (benchmarks L07 du 14 déc.) en dérivent encore. Les supprimer n'était pas couvert par votre autorisation |
| Volumes `vq360-dev_*`, `*_studio` | **conservés** (aucune autorisation distincte; les `*_studio` sont notre workbench) |
| Images `vq360-studio-workbench:l15`/`pre-net5`/`net6` | conservées (retour arrière) |
Espace réellement récupéré: couche d'écriture des conteneurs 1,28 Go → 14,5 Mo (`docker system df`) et 0,23 Go de `application/`. Le disque `C:` n'a gagné que ~0,2 Go (76,15 → 76,37 Go libres): le disque virtuel Docker ne se réduit pas seul. **Pour récupérer les 4,34 Go de l'image, il faut votre accord pour supprimer les 19 conteneurs `vq360-l07-*` (arrêtés, sans volume), puis l'image.**

## T3 — erreurs 503 intermittentes: cause démontrée
**Chemin:** passerelle → MS01 → (jeton de service MS07) → MS02. MS01 renvoie `503 upstream_unavailable` quand MS02 répond `401 invalid_access_token` ou dépasse 10 s.
**Instrumentation ajoutée (diagnostic seulement):** MS01 journalise chemin, classe d'erreur, statut HTTP et durée; MS02 journalise la classe d'exception d'un jeton refusé; le vérificateur JWKS journalise ses échecs.
**Observations:**
1. Les échecs `401` arrivent en 6 à 20 ms (jeton refusé immédiatement); les autres sont de vrais délais de 10 s (inférence saturée).
2. MS02 refusait ces jetons avec `ExpiredSignatureError` (27 refus en une série), alors que le jeton avait `exp − iat = 300 s` et que MS01 le réutilisait 295 s (`monotonic`).
3. **Mesure de dérive** dans un conteneur sous charge: `time.time() − time.monotonic()` a dérivé de **+7,5 s en 90 s** par sauts de ~2,5 s (horloge murale de la VM WSL2 qui avance plus vite que l'horloge monotone). Un jeton gardé « 295 s monotones » vit donc plus de 300 s murales: il est expiré pour le vérificateur.
**Hypothèses écartées:** pression mémoire (aucun OOM, 0 redémarrage), authentification MS07 (jetons valides et `expires_in` exact), JWKS (aucun échec journalisé; un test a pourtant révélé un risque de refus 5 s au bord de l'expiration du cache: corrigé aussi par un rafraîchissement 30 s avant l'expiration, sans jamais utiliser des clés au-delà de leur durée de vie), contention réseau.
**Correctifs (commits `7e3af313`, `4ca1331b`):** les services jugent un jeton réutilisé sur son propre `exp` et l'horloge murale (`access_token_seconds_left`, marge 20 s; 10 s pour les jetons d'introspection de 60 s), en plus de leur minuteur: MS01, MS02 (jeton du registre), MS03, MS05 et l'autorité de session partagée. Durées de vie, scopes, révocation et seuils sont inchangés; aucun délai relevé, aucun retry ajouté. Tests: `packages/vq360-jwt-contract/tests` (10 passés, dont deux nouveaux fichiers) et `ms03/test_authority_bearer.py` (6 passés).
**Mesures** (`docs/refactoring/dep2/campaigns-503.json`; 36 requêtes par campagne, 30 mesurées, mêmes 3 modèles et mêmes images; démarrage à froid = 2 premières requêtes par produit, hors statistiques):
- Avant correctifs, autres projets à 360–690 % de CPU: 3 campagnes sur 9 avec erreurs 503 (23 %, 20 %, 40 %).
- Après correctifs, avec **en plus 7 cœurs saturés artificiellement**, autres projets à 350–670 % de CPU, hôte à ~100 %: **5 campagnes consécutives, 0 erreur** (p50 0,84 à 1,22 s; p95 1,73 à 3,76 s; p99 1,75 à 5,64 s; débit 0,43 à 0,67 req/s). Aucun jeton refusé, aucun échec amont.
- Réserve: les deux séries intermédiaires (`fix1`/`fix2`, JWKS seul corrigé) montrent encore des délais de 10 s sous cette même charge; ces délais de calcul restent possibles si l'hôte est trop saturé (MS01 attend 10 s). Le critère visé (5 campagnes sans 503) est atteint dans les conditions ci-dessus; il n'est pas une garantie sous saturation plus forte.

## T4
Profil full non démarré: 3,7 à 3,9 Go de RAM libres, 6 Go requis, et la pile principale (19 conteneurs) plus l'autre projet occupent la machine. **Demande d'autorisation:** arrêter temporairement les 19 conteneurs `vq360-l15*` de la pile principale (`python services/visionquality-frontend/deploy/l15c_stack.py down`, sans option de suppression de volumes) libérerait environ 3 Go; reprise par `l15c_stack.py up` puis `check` (doit répondre `"ok": true`) et vérification des 150 scores. Je n'y touche pas sans votre accord. Ne sont pas qualifiés depuis un clone vierge: MS03, PostgreSQL, MinIO, DVC, Prefect, MS05, MS06/Qwen3-VL.

## T5 — Linux (WSL2)
- Ubuntu 24.04.5 LTS, utilisateur Linux de test, noyau WSL2 6.18; clone natif Linux (`~/vq360-linux`, depuis le dépôt local, HEAD `197386e9`); `start.sh`/`stop.sh` en mode 755, fins de ligne LF (0 CR), `bash -n` OK.
- Exécuté sous Ubuntu: `start.sh doctor` (Python 3.12.3, mémoire/disque mesurés, artefacts listés), `doctor --profile full`, détection de conflit de port, refus de démarrage.
- **Docker non intégré à Ubuntu:** `docker` y est le binaire Windows (`/mnt/c/.../docker`), pas de `/var/run/docker.sock`: le démon est « injoignable ». Il faut activer, dans Docker Desktop, Settings > Resources > WSL integration > Ubuntu-24.04 (ou `wsl --shutdown`, que vous avez interdit sans accord). Je n'ai pas installé de second moteur.
- 4 tests unitaires de génération échouent sous Linux faute de ce démon (`docker compose config` renvoie 1); 18 autres passent.
- Défaut trouvé et corrigé: `stop.sh` affichait « containers stopped » (code 0) même sans démon; il échoue maintenant (`3aec1c8f`).
- **Périmètre qualifié:** diagnostic et garde-fous sous Linux/WSL2. Non qualifié: construction, démarrage, arrêt, persistance sous Linux; et ce ne sera pas un Linux natif sans Docker Desktop.

## T6 — licences
- **Correction de mes constats antérieurs:** la page officielle MVTec AD (lue le 2026-12-25) affirme bien que le jeu est publié sous **CC BY-NC-SA 4.0**; j'avais écrit à tort que le nom n'apparaissait pas. Manifeste, `models-and-redistribution.md` et `linux-and-licences.md` corrigés.
- Reste non établi: si un banc de mémoire PatchCore est une adaptation, et si sa remise au professeur est un partage non commercial permis. D'où la demande à MVTec.
- **Destinataire officiel vérifié:** formulaire https://www.mvtec.com/contact (la page du jeu renvoie à « contact us » et ne publie pas d'adresse e-mail dédiée). **Objet, texte et pièces:** `docs/refactoring/mvtec-permission-request.md`. Rien n'est envoyé; aucun poids ni jeu de données transmis; SHA-256 maintenus.
- Alternative licite si MVTec refuse ou ne répond pas: plateforme seule (`--allow-missing-artifacts`) avec le professeur qui fournit ses propres poids, ou graine de démonstration synthétique (non réalisée).

## T7 — restes et limites
- **Navigateur et TLS:** les parcours Chrome (opérateur 6 écrans, administrateur 10, 0 erreur console) ont été exécutés avec `--ignore-certificate-errors`. Une validation avec le CA local approuvé (`.vq360/state/tls/ca/ca.pem` importé dans le magasin de confiance de l'utilisateur) reste à faire; elle demande une action de votre part (import du CA).
- **Reconnaissance vidéo:** le flux WebSocket fonctionne mais classe « produit inconnu » (reconnaissance par couleur non qualifiée, MS02 sans détecteur de fixations); ce n'est pas une inférence mécanique qualifiée.
- **venv/Poetry/uv:** inchangé et cohérent (`check_local_locks.py`).
- **Prérequis mesurés (Windows, Docker Desktop):** profil demo 1,7 Gio de RAM de conteneurs, ~4 Go libres exigés par le lanceur (il refuse à 3,7 Go; `-Force` passe outre), 15 Go de disque; première construction ~4,5 min en cache chaud (non mesurée à froid); démarrage de 4 à 13 min selon la charge; sous charge, inférence 0,8 à 1,2 s (p50) et 1,7 à 3,8 s (p95) via la passerelle.
- Pile principale: 19/19 sains, `l15c_stack.py check` OK, 35 fichiers gelés identiques; pile de qualification arrêtée (volumes `vq360dep2-*` et `vq360app-*` conservés).

## Décisions et actions pour vous
1. Autoriser la suppression des 19 conteneurs `vq360-l07-*` puis de l'image `anomalib-studio-cpu:baseline` (+4,34 Go logiques)?
2. Autoriser l'arrêt temporaire de la pile principale pour qualifier le profil full (procédure de reprise ci-dessus)?
3. Activer l'intégration WSL d'Ubuntu-24.04 dans Docker Desktop, puis me le dire.
4. Envoyer la demande à MVTec via le formulaire (texte prêt).
5. Importer le CA local dans le magasin de confiance de l'utilisateur pour la validation navigateur sans erreur de certificat.
6. Les 5 volumes `vq360app-*`, les 5 `vq360dep2-*` et `vq360-dep1` sont conservés: à supprimer ensemble seulement avec votre autorisation distincte.


---

# Clôture des tâches résiduelles (2026-12-26)

Référence: commits `d94bf555`, `cc0487bd` et le commit de cette section. Preuves: `docs/refactoring/dep2c/`.

| Tâche | Verdict |
|---|---|
| T1 Suppression finale Studio | **GO** (gain physique nul: couches partagées) |
| T2 Profil full | **GO partiel**: 7 microservices et infrastructures qualifiés; catalogue synthétique non réalisé |
| T3 Linux | **GO partiel**: Docker Desktop non intégré à Ubuntu |
| T4 TLS | **GO partiel**: CA identifié et documenté; import et test Chrome en attente de votre confirmation |
| T5 Licences | **GO** (demande conservée, statut « non confirmé » maintenu) |
| T6 Clôture | **GO partiel** |

## T1
19 conteneurs `vq360-l07-*` (ids archivés dans `studio-cleanup-20261225/l07/`): tous `Exited`, aucune donnée dans leurs couches (`docker diff` = seulement des points de montage), sorties en montages liés vers `evidence/`. Supprimés. Image `anomalib-studio-cpu:baseline`: sauvegardée en OCI (`anomalib-studio-cpu-baseline.tar`, 1,01 Go, SHA-256 `a28f37fb0c81…`, 29 entrées, `docker load` restaurable), puis étiquette supprimée. **Six images de rollback (`vq360-ms02:l15`/`pre-net5`, `vq360-studio-workbench:l15`/`pre-net5`, `vq360-ms02-computer-vision:l09`, `vq360-ms02:l12bis`, `vq360-ms02-l11:*`) partagent ses couches: elles sont conservées, donc aucun octet d'image n'est libéré** (`docker system df` images: 50,83 Go avant/après; conteneurs 18,4 → 18,0 Mo; disque `C:` inchangé à 74,37 Go). L'archive d'1 Go occupe, elle, du disque. 292 fichiers de preuves L07/L09 intacts; aucun volume supprimé.

## T2 — profil full (clone vierge, préfixe `vq360fullb`, état `state-full`, ports 98xx/88xx, sous-réseau 10.252.72)
Avant l'arrêt: 19 conteneurs sains, 150 scores de référence capturés (`dep2c/ref150-before.json`), `backup_main.py` (sauvegarde cohérente PostgreSQL + volumes, 526 Mo, SHA-256) puis `verify_backup.py` `ok: true` (316 artefacts MS04, aucun manquant); conteneurs arrêtés sans suppression.
| Contrôle | Résultat |
|---|---|
| Backbone ResNet-18 | SHA-256 `f37072fd…07ec` = manifeste. **`download.pytorch.org` injoignable (DNS) pendant le test**: copie locale vérifiée utilisée; le téléchargement officiel reste à rejouer |
| Démarrage | 19 conteneurs sains; 1er essai 575 s dont la construction, **échec de l'import de la graine MS04 (`gzip: Cannot allocate memory`)** puis 449 s avec images en cache (nouveau préfixe/sous-réseau); arrêt 45 s; reprise 360 s |
| 7 microservices (`verify_services.py`) | 7/7: MS04 (16 versions, empreintes, RBAC, rollback refusé aux non-autorisés), MS01→MS02→MS04, workbench en lecture seule, MS03 (catalogue 200, **0 entrée**), MS05 (exécution Prefect `Completed`), MS06 |
| PostgreSQL, MinIO, MLflow, Prefect, DVC, Evidently | sains (PostgreSQL MS03/MS07, MinIO, MLflow, registre MS04); Prefect: flux `Completed`; **DVC 3.67.1** exécutable (`vq360-ms03-dvc`); **Evidently 0.7.23** importé dans l'image MS05 (aucun parcours dédié) |
| MS06 + Qwen3-VL 2B (digest `afc393e3…b573e` vérifié) | 5/5: appels d'outils réels MS01 et MS04 avec citations, abstention, délégation refusée (401), pas d'outil d'écriture, isolation des sessions |
| Rollback positif | PASS sur le produit de qualification `qa_l15_c3a4d9` (v1→v2→v1, SHA et score identiques après restauration, générations 2→5, 5 refus RBAC, génération périmée 409); `MS04_QUALIFICATION=true` activé seulement le temps du test puis remis à `false` (vérifié) |
| Screw | `human_review_required` / `predictive_no_go` inchangé (parcours MS01) |
| Navigateur (Chrome) | opérateur 6 écrans, administrateur 10, 0 erreur console (certificat ignoré: voir T4) |
| Régression JWT/JWKS | 3 campagnes de 30 inférences: 0 erreur; p50 0,62 à 0,82 s, p95 1,40 à 2,78 s, p99 1,79 à 3,75 s, 0,57 à 0,80 req/s; 0 jeton refusé et 0 échec amont dans les journaux |
| Persistance | après `stop`/`start`: 30 inspections et 14 comptes **identiques**; 11 volumes conservés |
| Ressources | conteneurs 2,58 à 2,80 GiB (MS02 ~770 Mio, MLflow ~530 Mio); Ollama +2,0 Go; RAM libre de l'hôte 3,5 à 4,2 Go pendant le test (le lanceur exigeait 6 Go: `-Force` utilisé) |
| **Non réalisé** | catalogue MS03 avec une version synthétique: il faut un dataset synthétique déclaré au catalogue, puis audit → pipeline → Gold → `ms03-persistence publish`: développement non engagé. Le catalogue d'un clone vierge reste vide |
**Défaut corrigé:** une graine MS04 à moitié extraite était ensuite considérée « déjà initialisée »; le lanceur pose désormais un marqueur `.vq360-seed-incomplete` pendant l'extraction et refuse de continuer s'il subsiste (aucune suppression automatique). La logique est vérifiée par relecture, pas rejouée avec une vraie interruption. Les 3 volumes `vq360full-*` du premier essai (dont `bundle-ms04_artifacts` partiel) et le réseau `vq360full-services` sont conservés, inutilisés.
**Restauration de la pile principale:** `l15c_stack.py up` (images `:net6`), `check` → `ok: true`, 19/19 sains, 150 scores rejoués: **0 différence**, écart 0,0 (`dep2c/ref150-after.json`), 35 fichiers gelés identiques.
**Attention:** la pile principale tourne sur des images `:net6` construites **avant** les correctifs JWT/JWKS (`7e3af313`, `4ca1331b`): elle garde l'exposition aux 503 intermittents sous charge. Corriger demande une reconstruction (`:net7`), non faite sans votre accord.

## T3 — Linux (WSL2)
Ubuntu 24.04.5 démarre; `docker` y est le binaire Windows et Docker Desktop répond: « The command 'docker' could not be found in this WSL 2 distro » (intégration non activée); aucun `/var/run/docker.sock`. Je n'ai ni modifié les réglages de Docker Desktop ni installé de moteur. Clone Linux actualisé (`cc0487bd`). Les 4 tests de génération échouent car le `docker.exe` Windows appelé depuis WSL ne reçoit pas les variables d'environnement Linux (`docker compose config` → « service migrate has neither an image nor a build context », variables non définies): artefact de cette configuration, que le vrai CLI Linux de l'intégration supprime. Non testés sous Linux: construction, démarrage, arrêt réel, persistance. Périmètre: WSL2 sous Docker Desktop, pas un Linux natif.

## T4 — TLS
`docs/refactoring/tls-local-ca.md`: CA `VisionQuality local CA` de `state-full`, SHA-256 `05:82:3E:65:…:DA:A0`, valide jusqu'en 2031, **Name Constraints critiques limités à `localhost`, `127.0.0.1`, `::1`**; certificat de la passerelle signé par ce CA (`openssl verify` OK), SAN `localhost`/`127.0.0.1`/`::1` couvrant `https://127.0.0.1:9843/`. Procédure d'import (`certutil -user -addstore Root`), de test (`deploy/tls_browser_check.py`, sans option d'ignorance) et de retrait y sont écrites. **Aucune modification du magasin de confiance; test Chrome strict en attente de votre confirmation.** La pile full étant arrêtée, il faudra la redémarrer pour ce test.

## T5
`mvtec-permission-request.md` conservé; statut de redistribution des poids dérivés: **non confirmé**, rien transmis ni publié. Alternative licite si MVTec refuse: livraison « plateforme seule » (`--allow-missing-artifacts`), le destinataire fournit ses propres poids, ou graine synthétique (non réalisée).

## Reprise de L15C.1 / L15C.2
État inchangé: aucun entraînement lancé; notebooks, bundle exploratoire et reçu intacts; `.venv-train` conservé; piles Docker du projet à l'état: principale démarrée (19/19), qualification arrêtée. La RAM libre de l'hôte (3,5 à 4,7 Go) est inférieure au plancher de 8 Go du benchmark CPU: libérer de la mémoire sera nécessaire avant `local_train.py benchmark`.

## Décisions et actions pour vous
1. Autoriser la reconstruction de la pile principale en `:net7` avec les correctifs JWT/JWKS (rollback `:net6` documenté, mêmes volumes)?
2. Activer Docker Desktop > Settings > Resources > WSL integration > Ubuntu-24.04 (impact: applique un redémarrage partiel du moteur selon la version; à faire quand vos autres projets le permettent), puis me le dire.
3. Confirmer l'import du CA (empreinte ci-dessus) pour que je lance le test Chrome strict.
4. Envoyer la demande à MVTec.
5. Décider d'un développement pour le catalogue synthétique (MS03) et/ou de supprimer les 3 volumes `vq360full-*` du premier essai.


---

# Migration corrective de la pile principale vers `:net7` (2026-12-26)

Référence: commits `72de30e2` (tag net7, tests du marqueur) et le commit de cette section; état de départ: HEAD `2e9dab6f`, arbre propre, 19/19 sains, `check` OK, 35 fichiers gelés identiques, sauvegarde `pre-full-20261226` (vérifiée) prise la veille et restée à jour (aucune écriture de données depuis). Preuves: `docs/refactoring/net7/`, `docs/refactoring/dep2c/ref150-net7.json`.

## Images réellement déployées
| Service | Image avant | Image après |
|---|---|---|
| MS01 (inspections, data) | `vq360-ms01:net6`, `visionquality360-data-engineering:net6` | `vq360-ms01:net7` (`08377dd851ec`), `visionquality360-data-engineering:net7` |
| MS02 | `vq360-ms02:net6` | `vq360-ms02:net7` (`bd4fb35fc424`) |
| MS03 api | `visionquality360-data-engineering:net6` | `visionquality360-data-engineering:net7` |
| MS04 (registre, MLflow) | `:net6` | `vq360-ms04-registry:net7`, `vq360-ms04-tracking:net7` |
| MS05 (api, worker, prefect) | `vq360-ms05:net6` | `vq360-ms05:net7` |
| MS06 | `vq360-ms06:net6` | `vq360-ms06:net7` |
| Portail (frontend, atelier) | `:net6` | `:net7` = **alias** des mêmes images (aucune reconstruction) |
| MS07, MinIO, PostgreSQL, nginx | `vq360-ms07:l15b`, `vq360-ms03-minio:l05`, `postgres:17`, `nginx:stable-alpine` | **inchangés** (MS07 n'a pas été reconstruit: son contenu n'a pas changé) |
Sept images reconstruites (contrat JWT embarqué ou code modifié), cinq alias. Toutes les images `:net6` sont conservées (retour arrière). Même réseaux, ports, volumes (11), secrets et configurations; `l15c_stack.py` et `main_stack.py` pointent désormais `net7` par défaut.
**Retour arrière:** `L15C_IMAGE_TAG=net6 python services/visionquality-frontend/deploy/l15c_stack.py up ms04-tracking ms04-registry ms03 ms01 ms02 ms05 ms06 portal gateway` (mêmes volumes). Il n'a pas été nécessaire.

## Vérifications après migration
| Contrôle | Résultat |
|---|---|
| Conteneurs | 19/19 sains; `l15c_stack.py check` → `ok: true` (le DRIFT a disparu) |
| Images utilisées | 12 conteneurs sur `:net7`, identifiants d'images vérifiés par `docker inspect`; l'image de MS02 en marche est `bd4fb35fc424` = `vq360-ms02:net7`; le contrat embarqué expose `access_token_seconds_left` et `PREFETCH_SECONDS=30` |
| 150 scores, image par image | **0 différence** avec la référence d'avant migration, écart maximal 0,0, 150/150 décisions identiques (Bottle 42, Metal Nut 44, Screw 64); Screw reste `human_review_required` / `predictive_no_go` |
| Données persistantes | 5 inspections et 14 comptes identiques avant/après |
| 7 microservices (`verify_services.py`) | 7/7 (dont Screw en revue humaine, rollback refusé aux non-autorisés, MS05/Prefect, MS03 catalogue) |
| MS06 + Qwen3-VL (appels d'outils réels) | 5/5 |
| Tests ciblés | contrat JWT 10 passés **dans l'image `:net7` déployée** (expiration par `exp` murale, rafraîchissement JWKS avant expiration, échec transitoire sans refus, clés jamais utilisées au-delà de leur durée, bearer renouvelé) ; `ms03/test_authority_bearer.py` 6 ; marqueur d'extraction 4 (voir ci-dessous) |
| Fichiers gelés | 35 identiques |
| Durées de vie JWT, timeouts, seuils, modèles | inchangés |
**Cinq campagnes consécutives** (30 inférences chacune via la passerelle, même modèles/images; la 1ʳᵉ est la campagne 1 de six, immédiatement après le redémarrage de MS02):
| # | charge documentée | erreurs | p50 / p95 / p99 (s) | req/s |
|---|---|---|---|---|
| 1 | 7 cœurs saturés + autre projet 308 % + pile 343 % | **2 × 503** | 1,91 / 9,10 / 9,99 | 0,21 |
| 2 | idem, autre projet 157 % | 0 | 1,77 / 3,39 / 3,45 | 0,37 |
| 3 | idem, 110 % | 0 | 1,74 / 2,87 / 4,06 | 0,38 |
| 4 | idem, 238 % | 0 | 1,43 / 2,53 / 2,80 | 0,44 |
| 5 | idem, 170 % | 0 | 1,48 / 2,18 / 2,23 | 0,45 |
| 6 | charge synthétique terminée, autre projet 80 % | 0 | 1,12 / 3,06 / 3,60 | 0,47 |
Les deux 503 de la campagne 1 sont des **délais d'inférence de 10 s sur Bottle** (`TimeoutError`, 10,05 s et 10,09 s), juste après le redémarrage et sous saturation; **0 jeton refusé** (aucune erreur d'authentification, cause corrigée). Le critère « 5 consécutives sans 503 » est atteint par les campagnes 2 à 6; il n'est pas une garantie sous saturation plus forte (le délai MS01→MS02 de 10 s n'a pas été modifié).
Cas limites d'expiration: couverts par tests unitaires (jetons dont la vie murale est terminée alors que le minuteur monotone les croit valides; échec JWKS à la frontière du cache); un test en direct n'est pas possible sans modifier la durée de vie MS07 (≥ 15 s, 300 s ici), ce qui est exclu.

## Test du marqueur d'extraction interrompue (reproductible)
`deploy/tests/test_seed_marker.py` (4 tests, `pytest deploy/tests/test_seed_marker.py`): dossier hôte jetable monté dans un conteneur (`seed_target_state` / `seed_extract` de `deploy/vq360.py`); ni volume Docker créé ni volume principal touché. Cas: cible vide → extraction complète → « initialised » sans marqueur; archive corrompue → code ≠ 0, marqueur présent, état « partial »; archive tronquée → « partial » et aucune réextraction; cible peuplée sans marqueur (ancien volume) → « initialised ». Passés (avec Docker joignable; sinon ignorés).

## Réserves reportées à DEP.3 (aucune n'est levée)
- **Linux/WSL2:** intégration Docker Desktop non activée; start/stop réels non testés; les 4 tests de génération échouent sous WSL à cause du `docker.exe` Windows (variables d'environnement non transmises). Windows reste l'environnement principal.
- **TLS strict:** CA identifié (`tls-local-ca.md`), aucune importation, test Chrome strict **non fait**.
- **MVTec:** demande préparée, non envoyée; redistribution **non confirmée**.
- **Catalogue MS03 (parcours manquant):** déclarer un dataset synthétique au catalogue MS03, `ms03-audit` → `ms03-pipeline` (Bronze/Silver) → Gold (`gold_cli`) → `ms03-persistence publish <dataset_id> <gold_version>`, puis lecture via `/ms03/v1/catalogue` et persistance après redémarrage. Aucune publication de données n'est validée sur le profil full.
- Volumes `vq360full-*`, `vq360app-*`, `vq360dep2-*`, `vq360-dep1` et sauvegardes conservés; aucune suppression.

## Reprise de L15C
**Dernière tâche validée:** adoption par le propriétaire du protocole de revue assistée par IA (`d3d8f058`, usage académique exploratoire seulement). **Point exact de reprise:** la revue humaine des 11 images de `evidence/ms02-l15c/spot-check-v2/arbitration_queue.txt` (aucun `adjudication.json`; `review_ui_events.jsonl` contient 3 décisions antérieures), puis `assisted_review.py score`.
**Intégrité:** `bundle.zip` SHA-256 `a5aa201a11e1…` = reçu; `assemble_yolo.py --verify` → 2 809 images, 5 621 fichiers, `verified: true`. Annotations non modifiées.
**Blocages du benchmark YOLO CPU** (`local_train.py benchmark` sans `--execute`, 7 refus): `decision` = NO-GO; `exploratory_training_authorized`, `source_rights_review`, `bolt_screw_spot_check`, `ultralytics_license_review`, `washer_strategy_review` toutes `PENDING`; RAM libre **4,3 Go pour 8 Go** exigés (Ollama garde `qwen3-vl:2b-instruct` chargé, ~2 Go; plus gros conteneur d'un autre projet 1,8 Go; MS02 ~0,6 Go).
**Scénario séquentiel proposé:** (1) revue humaine des 11 images puis score; (2) vous écrivez les cinq `GO` et `decision` dans le reçu (je ne le fais pas); (3) `ollama stop qwen3-vl:2b-instruct` (hors décision de ma part) et, si la RAM reste < 8 Go, arrêt temporaire à votre choix des conteneurs lourds d'autres projets ou de la pile VisionQuality (reprise `l15c_stack.py up`, procédure ci-dessus); (4) benchmark d'une époque, puis `estimate`, puis votre `max_hours` définitif; (5) entraînement de 30 époques seulement après votre accord sur le benchmark; (6) restauration de la pile et d'Ollama.
**Décisions humaines nécessaires avant entraînement:** autorisation d'entraînement dans vos mots; déclaration écrite des droits de chaque source (Mendeley, Mechanical Fasteners, MVTec); licence Ultralytics (AGPL-3.0 acceptée ou non); stratégie Washer; verdict de la revue Bolt/Screw (revue humaine des 11 images); accord sur le benchmark avant les 30 époques.


---

# Identité propre du dépôt (2026-12-26)

Commit `5f2d5a77` et le commit de cette section. Les derniers fichiers hérités d'Anomalib étaient `tests/` (57 fichiers de tests de compatibilité) et `examples/configs/model/` (29 configs lues par un de ces tests): **déplacés (`git mv`, historique intact) vers `third_party/anomalib/`**, avec leurs en-têtes de copyright (56 fichiers `.py` sur 56), un `README.md` de provenance, le `NOTICE` mis à jour (chemins; `third-party-programs.txt` précisé comme fichier hérité d'Anomalib conservé sans modification), `.gitignore`, `pyproject.toml` et `docker/ms02-base/run_library_tests.sh` adaptés; 74 tests de compatibilité rejoués depuis le nouvel emplacement (passés). Rien n'est supprimé: ces tests servent à valider la bibliothèque épinglée `anomalib==2.9.0`, qui reste une dépendance Python. Conformité Apache-2.0: `LICENSE` (texte intégral), `NOTICE` (attribution Intel/Anomalib), en-têtes conservés, aucun fichier modifié dans `third_party/`, aucune ligne de code Anomalib dans le produit.
README: vue d'ensemble avec schéma Mermaid, liste détaillée des contributions originales, état de validation à jour.
**Dépôt de livraison préparé, non publié:** `tools/prepare_delivery.py --dest <delivery-folder>` (738 fichiers suivis, 11 Mo, hors du projet): `git init`, fichiers indexés, garde-fou de secrets OK, **aucun commit, aucun remote**, `PROVENANCE.md` (instantané du commit `5f2d5a77`, historique complet conservé ici comme archive, matériel tiers listé). Réserve: 14 fichiers de documentation ou de test contiennent un chemin local Windows contenant le nom d'utilisateur (aucune adresse e-mail). Pour livrer: relire, éventuellement nettoyer ces chemins, committer avec votre identité (adresse noreply) puis créer le dépôt privé.
Vérifications: 28 tests de `deploy/tests` passés, 19/19 conteneurs sains, `check` OK, 35 fichiers gelés identiques, 150 scores sans différence.

**Clôture du nettoyage (2026-12-26).** Les chemins Windows personnels des 11 documents concernés sont remplacés par des repères portables (`<repo>`, `<backups>`, `<clean-clone>`, `<temp>`, `<cvat-clone>`, `<delivery-folder>`, `<restore-test-folder>`, `<signed Python 3.12>`); le test `test_defaults_are_portable` vérifie désormais l'absence du dossier personnel de l'utilisateur courant au lieu d'un nom en dur; les URL de clonage du README sont génériques (`<url-du-dépôt-privé>`). `git grep` du nom d'utilisateur: 0 occurrence (hors le mot « unassigned »). `tools/prepare_delivery.py --refresh` remplace un instantané non commité de l'outil (jamais un dossier contenant un commit ni un dossier étranger). Historique et attributions inchangés.
