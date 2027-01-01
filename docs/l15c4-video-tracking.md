# L15C.4 - Inspection vidéo et suivi multi-objets (exploratoire, simulation, isolé)

Développé et testé **dans une pile isolée** (`vq360-net4-*`, images `:net9`, ports 9643/8553...). **La pile principale n'est ni modifiée ni recréée** (19/19 conteneurs sains, `check` OK, 150 scores identiques, 35 fichiers gelés identiques). Aucun entraînement, aucune promotion, aucun push.
Verdicts: **technique GO** (chaîne complète testée en simulation), **validation physique: en attente** (aucune caméra, aucun convoyeur), **qualification scientifique: NO-GO**. Le suivi dit « cette piste existe », jamais « cette pièce est conforme ».

## T1 - Réutilisation
Flux WebSocket de MS02 (mêmes garde-fous que `/v1/live`), détecteur YOLO26n OpenVINO (`detection.py`, lui-même exploratoire et non promu), routage avec abstention (`routing.decide`), mode Simulation et lecteur de pack du portail, passerelle HTTPS/JWT, pile `net4`. Nouveautés: `tracking.py`, `live_tracking.py` (route `WS /v1/live/tracking`, présente seulement si un détecteur est configuré), un emplacement de passerelle, un panneau du portail.

## T2 - ByteTrack: licence et compatibilité CPU
- **Licence:** le dépôt de référence ByteTrack est sous **MIT** (Copyright 2021 Yifu Zhang; texte vérifié et copié dans `docs/refactoring/l15c4/bytetrack_LICENSE.txt`). Le tracker d'Ultralytics est **AGPL-3.0** et le filtre de Kalman de DeepSORT **GPL-3.0**: ni l'un ni l'autre n'est importé ni copié.
- **Implémentation originale** du schéma publié (Zhang et al., ECCV 2022): association par IoU et assignation hongroise, d'abord des boîtes à score élevé, puis des pistes restantes avec les boîtes à score faible (ce qui récupère les occultations); filtre de Kalman à vitesse constante (modèle linéaire standard, écrit ici). Dépendances: `numpy` et `scipy` 1.18.1, **déjà présents** dans l'image MS02; CPU seulement; coût du suivi environ 1 ms par image. Attribution ajoutée à `NOTICE`.

## T3 - Identifiants, occultations, entrées/sorties, comptage sans doublons
Paramètres (versionnés): confirmation après 3 correspondances (`min_hits`), tampon d'occultation 30 images, score de nouvelle piste 0,6, seuil bas 0,1, suppression des doublons (une boîte confiante qui recouvre une piste vivante à IoU >= 0,7 ne crée pas de second identifiant), vote de classe pondéré et amorti, ligne de comptage facultative avec hystérésis de 1 %.
- Un identifiant n'est **jamais réutilisé** dans une session et **jamais partagé** entre sessions. Un battement d'une ou deux images ne crée ni piste ni comptage. Une occultation de moins de 30 images conserve l'identifiant (position prédite, statut « masquée »).
- Événements `enter`, `exit` (motif `left_frame` ou `lost_timeout`) et `line_crossing` (une fois par piste, même avec du bruit autour de la ligne).
- **Limite documentée:** on compte des **pistes uniques, pas des pièces physiques**: une pièce qui sort puis revient, ou une occultation de plus de 30 images, reçoit un nouvel identifiant; aucune ré-identification par apparence.
- **Tests:** 11 tests unitaires déterministes (`test_tracking.py`).

## T4 - Routage avec abstention obligatoire
Pour chaque piste confirmée, `decide(...)` applique la politique `l15c3-1`: résultat `abstained` (avec la raison: `no_anomaly_model` pour Bolt et Washer, `part_identity_unconfirmed` ou `declared_product_mismatch` pour Nut/Screw sans produit déclaré, `model_not_qualified` pour Screw déclaré, `crop_too_small`...) ou `eligible_not_run_in_stream` (produit déclaré avec un modèle candidat disponible). **Aucune analyse d'anomalie n'est exécutée dans le flux** (elle coûterait des secondes par image): les modèles non qualifiés s'abstiennent toujours et `conformity_claimed` vaut toujours `false`. Vérifié en test unitaire, en HTTP via la passerelle et dans le navigateur (toutes les lignes du tableau sont en abstention).

## T5 - Frontend
Case « Suivi multi-objets (expérimental) » dans l'Inspection en direct, avec la source (webcam, vidéo locale, **simulation**). Cadres avec identifiant, classe et confiance (pointillés pour une piste masquée), tableau des pistes (identifiant, classe, confiance, statut, routage), compteurs (visibles, masquées, uniques, sorties, franchissements), FPS serveur et reçus, latence détection et suivi, aller-retour p95, images abandonnées, identifiant de session et début de la chaîne de trace. Bandeaux **EXPÉRIMENTAL** et, en simulation, **SIMULATION** (« ce n'est pas une validation physique »). Un analyseur strict refuse toute réponse qui affirmerait la conformité, une portée autre qu'expérimentale, une classe inconnue, des identifiants en double ou une boîte mal formée. 6 tests Node + typage + construction.

## T6 - Traçabilité, JWT, isolation des sessions, surcharge
- **Sécurité:** même périmètre que `/v1/live`: origine autorisée, `inspections:create` requis (lecteur seul: 4403), jeton invalide 4401, poignée de main mal formée 1003, produit déclaré, source et ligne validés; jeton **revérifié à chaque image**; au plus 3 flux simultanés (compteur partagé), images <= 2 Mio, délai d'inactivité de 30 s. Comportement hérité: une session révoquée reste acceptée jusqu'à l'expiration du jeton (300 s).
- **Isolation:** un suivi, un compteur et une chaîne par session; aucun état partagé (testé et vérifié via la passerelle).
- **Traçabilité:** chaque réponse porte le SHA-256 de l'image et une **chaîne de hachage** (session, rang, image, pistes); le message final `summary` donne la tête de chaîne, recalculable côté client (vérifié); une ligne d'audit `tracking_session_closed` (compteurs et tête de chaîne, sans jeton ni image) est écrite dans le journal du service. La source (`webcam`, `video_file`, `simulation`) est **déclarée par le client**: une étiquette, pas une preuve. MS02 reste sans état: l'enregistrement durable dans MS01 serait un travail distinct.
- **Surcharge:** une image qui arrive pendant qu'une analyse est en cours n'est jamais mise en file: seules les plus récentes sont analysées, les périmées sont abandonnées et comptées (`dropped`, `stale_frame`); plafond de 30 images/s par session; capacité d'analyses refusée avec `analysis_capacity_reached` sans fermer la session. Tests unitaires et rafale de 6 images via la passerelle: 2 analysées, 4 abandonnées.

## T7 - Mesures (simulation; pas une validation physique)
Pile isolée, détecteur YOLO26n OpenVINO FP32, machine chargée (Chrome, VS Code, autres projets).
**Scénarios synthétiques** (photos du pack de simulation en bandes de pleine hauteur; une photo contient plusieurs pièces, donc la vérité terrain est celle du détecteur sur la photo statique: on mesure le suivi, **pas** la précision du détecteur):

| Scénario | Instances | Pistes | Erreur de comptage | Changements d'identifiant | Fragmentations |
|---|---|---|---|---|---|
| A deux photos statiques | 2 | 2 | 0 | 0 | 0 |
| B tapis de 4 photos (entrées, sorties, ligne à 50 %) | 9 | 9 | 0 | 0 | 0 |
| C occultation de 12 images (< tampon) | 9 | 10 | +1 | 0 | 0 |
| D occultation de 40 images (> tampon) | 9 | 19 | +10 (nouveaux identifiants, comportement documenté) | 7 | 5 |
| E deux photos en sens opposés, recouvrement | 2 | 2 | 0 | 0 | 0 |

**Vitesse** (même tapis, déplacement par image traitée): parfait jusqu'à 24 px par image traitée (9/9 pistes, 0 changement); à 32, 48 et 64 px, 7, 6 et 6 pistes sur 9: les pièces restent trop peu d'images dans le champ pour atteindre `min_hits` (sous-comptage, pas de confusion d'identifiants). **Conséquence:** l'échantillonneur du portail (une image en vol, 200 ms, soit environ 2,5 images/s) est trop lent pour un convoyeur rapide; il faudra une cadence plus élevée ou un déplacement plus lent.
**Via la passerelle (TLS validé par l'autorité locale, JWT):** séquentiel 60 images: 11,2 à 12,4 images/s, aller-retour p50 77-84 ms, p95 113-129 ms, p99 119-190 ms; MS02 total médian 71-77 ms dont détection 56-65 ms.
**Navigateur Chrome réel** (simulation, 25 images, portail): 2,5 à 2,7 images/s reçues (limite de l'échantillonneur), aller-retour p50 125-145 ms, p95 216-338 ms; 0 erreur, une seule session, conformité jamais déclarée, bandeaux visibles, panneau remis à zéro à l'arrêt; la voie classique `/v1/live` est inchangée.
**Ressources:** MS02 587 Mio au repos et 624 Mio sous flux, CPU 59-67 % (sur 400 %); pile isolée d'environ 1,4 Gio au repos; RAM hôte libre au plus bas 3,65 Gio pendant le test navigateur.
Navigateur: Chrome a été lancé avec `--ignore-certificate-errors` (validation TLS stricte du navigateur reportée à DEP.3); les scripts de passerelle, eux, valident le certificat avec l'autorité locale.

## T8 - Vérifications
150 scores identiques (0 différence), 35 fichiers gelés identiques, 19/19 conteneurs sains (`check` OK). Tests: MS02 58 (dont 11 de suivi et 12 du WebSocket), déploiement 29, frontend 25 (Node), HTTP/WS via passerelle 6 parcours, navigateur 1 parcours. Matrice pédagogique mise à jour.

## Déploiement dans la pile principale (non fait, GO requis)
1. Reconstruire `vq360-ms02:net9` et `vq360-frontend:net9` (déjà construits pour l'essai) puis les recréer dans la pile principale; 2. recharger la passerelle (`nginx.conf` du dépôt contient le nouvel emplacement `/ms02/v1/live/tracking`, non rechargé); 3. contrôle de santé et `l15c_stack.py check`, 150 scores. Retour arrière: étiquettes `:net8` conservées. Le fichier `nginx.conf` modifié n'a pas été rechargé dans la pile principale.

## Limites
Simulation seulement; photos du pack en partie copiées de l'entraînement (29/40); détecteur exploratoire non qualifié; pistes et non pièces; cadence trop basse pour un convoyeur rapide; une session révoquée reste valable jusqu'à l'expiration du jeton; pas d'enregistrement durable de la trace dans MS01; webcam réelle non qualifiée.
