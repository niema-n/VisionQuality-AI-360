# L15C.4C - Déploiement et clôture vidéo (net9 dans la pile principale; simulation; NO-GO scientifiques maintenus)

> **Mise à jour (L17.B.1bis) :** les mentions d'une fenêtre de révocation WebSocket de 90 s décrivent l'état de cette phase. Depuis DEP.3A.2 le flux présente un jeton renouvelé toutes les 2 s et une révocation de session le coupe en 4,1 à 4,2 s (`docs/refactoring/dep3a2-report.md`, T5). Le reste du document est inchangé.


La pile principale tourne maintenant avec **MS01, MS02, MS05 et le portail en `:net9`** (MS02 et le portail étaient en `:net8`, MS01 et MS05 en `:net7`). Volumes, comptes, secrets et données préservés. Aucun entraînement, push, cloud, promotion ni sous-agent; aucun autre projet touché. Screw reste `predictive_no_go`, aucune conformité n'est jamais déclarée. Tout reste de la simulation: validation physique en attente.

## T1 - Sauvegarde, restauration, rollback
- **MS01 (SQLite):** copie en ligne puis **copie à froid** après arrêt du conteneur (deux copies successives et la copie à froid sont **identiques**, SHA-256 `b1b642cd…`), `integrity_check` ok, contenu 38 images, 222 inspections, 1 revue, 222 cartes. **Restauration réelle** dans un volume jetable: base ouverte par le code de MS01, mêmes effectifs, intégrité ok, volume supprimé. MS05 (`quality.db`, 2,7 Mo) sauvegardée et vérifiée de la même façon. Dossier `..\VisionQuality-Backups\l15c4c-pre-net9\` (manifeste, images et états des conteneurs avant déploiement, `nginx.conf` d'avant L15C.4). Les sauvegardes ne contiennent aucun secret (bases d'inspection et de qualité; pas de mots de passe ni de clés).
- **Rollback préparé puis rejoué pour de vrai:** `L15C_VIDEO=off python docker/migration/main_stack.py up ms01 ms02 ms05 portal` ramène `net7`/`net8` avec les mêmes volumes.

## T2 - Déploiement net9
Construction depuis les fichiers suivis (`net4.py build` avec l'étiquette `net9`), puis, service par service: MS01 (arrêt propre, copie à froid, recréation), MS02 (nouveau volume `vq360-l15c-ms02_spool`, propriété 10002), MS05 (api, worker, prefect), portail; **Nginx rechargé** (`nginx -t` puis `nginx -s reload`, conteneur inchangé). `l15c_stack.py` déclare le groupe `VIDEO_SERVICES` en `net9` (`L15C_VIDEO=off` pour le retour arrière). Seules les données de l'état ont changé par ajout: tables `video_sessions` et `video_events` de MS01 (additives, ignorées par net7) et tables vidéo de MS05; aucune donnée existante modifiée.

## T3 - Cadence fixée à 8 images/s
Le sélecteur disparaît du portail: cible fixe de 8 images/s avec l'échantillonnage adaptatif. Mesuré dans Chrome sur la **pile principale**: 6,55 images/s reçues, aller-retour p50 92 ms / p95 142 ms, MS02 77,7 ms par image, 0 erreur, une session, conformité jamais déclarée, historique et voie classique `/v1/live` intacts.

## T4 - MS05 consomme le flux d'événements vidéo
- **Séparation stricte:** un curseur et un flux **par origine** (`simulation`, `physical_unverified`), clé primaire (origine, session, rang), aucune addition entre origines, aucun KPI alimenté; une page contenant un événement d'une autre origine est refusée entière (source et magasin).
- **Pagination et reprise:** pages de 200, curseur (`persisted_at`, session, rang) enregistré **dans la même transaction** que les événements: un plantage ne peut que rejouer une page, jamais en sauter une.
- **Idempotence:** `INSERT OR IGNORE`; un second passage récupère 0 événement (vérifié).
- **Panne de MS01 puis reprise (vérifié sur la pile principale):** MS01 arrêté, le cycle MS05 enregistre `source_unavailable` pour les deux origines et ne change aucun compteur; MS01 relancé et deux nouvelles sessions (une simulation, une physique non vérifiée) persistées, le cycle suivant ingère **exactement** leurs 2 + 2 événements, erreurs effacées.
- Visible par un humain `quality:read` via `GET /v1/video-events/summary` (routé par la passerelle): effectifs, sessions, types et curseur par origine. Étapes dans le flux Prefect `quality_cycle` (une panne vidéo ne bloque pas les KPI). 5 tests unitaires et 15 tests MS05 au total.

## T5 - Récupération des sessions non persistées
- **Après une déconnexion:** MS02 conserve l'enregistrement clos en mémoire (24 h au plus).
- **Après un incident (redémarrage de MS02):** un **spool durable** (un fichier JSON atomique par session, 24 h, 500 fichiers au plus, volume dédié) relu au démarrage; un fichier qui ne correspond pas à son propre SHA-256 est **ignoré**, jamais servi.
- **Récupération sans falsification:** `GET /v1/video-sessions/recoverable` et `POST /v1/video-sessions/recover` de MS01: MS01 demande à MS02 (identité de service) les sessions du **sujet du jeton** (jamais un propriétaire fourni par le client; un corps de requête est ignoré), écarte celles déjà stockées, puis fait passer chaque enregistrement par le **même chemin vérifié** que la persistance normale (session active, propriétaire, hash, portée, aucune image). Un enregistrement altéré est refusé et listé (`failed`).
- **Vérifié sur la pile principale après `docker restart` de MS01 et MS02:** la session persistée reste identique; les sessions fermées normalement (`client_end`) ou coupées net (`disconnect`) sont proposées puis récupérées; lecteur seul 403, anonyme 401, corps falsifié ignoré, seconde récupération vide, session d'un autre utilisateur 404. Le portail affiche l'avis de récupération et un bouton (vérifié dans Chrome: 2 sessions récupérées, l'avis disparaît).
- Limite: le spool vit dans un volume de MS02 (supprimer le volume le vide); passé 24 h une session non récupérée est perdue.

## T6 - Révocation: 90 s conservées, correction renvoyée à DEP.3
Fenêtre mesurée sur la pile principale: **90,2 à 90,5 s** entre la révocation et la coupure (4401), MS07 ne mint plus (401), l'écriture MS01 est refusée (401). Correction cible, **DEP.3**: introspection MS07 par MS02 (nouvelle identité technique, nouvel `Audience`/portée dans le contrat JWT, point d'introspection et provisionnement MS07, secret monté dans MS02), puis contrôle de session à chaque image ou toutes les quelques secondes avec arrêt **fail-closed**; critère: coupure en moins de 10 s après la révocation, mesurée comme ci-dessus. Voir `docs/refactoring/dep3-backlog.md`.

## T7 - Vérifications (pile principale)
JWT (handshake, rôles, origines): jetons invalides 4401, lecteur 4403, origine étrangère 403, paramètres invalides 1003. Persistance: 201 puis 200, relu après redémarrage. Isolation: lecteur 0 session / détail 404, relecteur 200, sessions de suivi indépendantes. Surcharge: rafale de 6 images, 2 analysées et 4 abandonnées et comptées; quatrième flux refusé. Débit séquentiel 12,7 images/s (p50 79 ms, p95 100 ms). **Rollback réel:** MS01 `net7`, MS02 `net8`, MS05 `net7`, portail `net8` (santé, `check` ok, voie `/v1/live` classique et détecteur intacts, routes vidéo absentes: 404 et 403, historique MS01 200, **base inchangée** 222 inspections et 21 sessions), 150 scores identiques; **redéploiement net9** (21 sessions et 87 événements conservés, routes vidéo de nouveau actives).
**Final:** 150 scores identiques, 35 fichiers gelés identiques, `check` ok, 19 conteneurs permanents sains (22 conteneurs au total, dont les tâches d'initialisation arrêtées). Tests: MS02 70, MS01 12, MS05 15, déploiement 29, frontend 33 (Node), ruff et typage propres.

## Réserves
Simulation seulement; source déclarée par le client (étiquette, pas preuve); révocation 90 s; les 21 sessions de qualification de la pile principale sont des sessions de **simulation** (ou « physique non vérifiée » déclarée pour tester la séparation) créées par les scripts, visibles dans l'historique; spool: voir T5.
