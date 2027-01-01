# L15C.4B - Consolidation du module vidéo (exploratoire, simulation, qualifié en pile isolée net9)

> **Mise à jour (L17.B.1bis) :** les mentions d'une fenêtre de révocation WebSocket de 90 s décrivent l'état de cette phase. Depuis DEP.3A.2 le flux présente un jeton renouvelé toutes les 2 s et une révocation de session le coupe en 4,1 à 4,2 s (`docs/refactoring/dep3a2-report.md`, T5). Le reste du document est inchangé.


Développé et testé **dans la pile isolée** (`vq360-net4-*`, images `:net9` pour MS01, MS02 et le portail). **La pile principale n'est ni modifiée ni recréée.** Aucun entraînement, aucune promotion, aucun push, aucun cloud. Les NO-GO sont préservés: Screw n'est jamais analysé, aucun modèle non qualifié ne parle, `conformity_claimed` vaut toujours `false`.
Verdicts: **technique GO en pile isolée** (déploiement principal en attente de votre GO); **validation physique: en attente** (tout reste de la simulation); **qualification scientifique: NO-GO**.

## T1 - Persistance dans MS01 (idempotente, avec provenance et contrôle d'accès)
- **Conception sans nouvelle identité technique:** le portail ne fait que **nommer** la session (`POST /ms01/v1/video-sessions {session_id}`); **MS01 va chercher l'enregistrement clos auprès de MS02** avec sa propre identité de service (`svc-ms01-vision`) via une route interne `GET /v1/video-sessions/{id}` réservée aux identités de service (jamais un jeton humain, et **non exposée par la passerelle**: 404 vérifié). Un client ne peut donc pas forger un enregistrement.
- **Contrôles de MS01 avant d'écrire:** session humaine encore active (introspection MS07), `owner` de l'enregistrement = appelant (la session d'un autre ressemble à une session inconnue: 404), forme, portée expérimentale, aucune conformité, origine connue, aucune image conservée, SHA-256 canonique recalculé (un enregistrement altéré: 503 `invalid_video_session_provenance`, rien n'est stocké).
- **Idempotence:** clé naturelle (propriétaire, identifiant de session). Un rejeu répond **200** avec l'enregistrement stocké, **sans solliciter MS02** (qui a pu redémarrer); 8 persistances simultanées: un seul 201. Un enregistrement stocké est immuable.
- **Contenu stocké** (tables `video_sessions` et `video_events`): session (origine, source déclarée, produit déclaré, horodatages, motif de fin, images traitées et abandonnées, pistes uniques, sorties, empreinte de l'enregistrement, tête de chaîne, détecteur, suivi, politique), pistes confirmées (classe, images, confiance maximale, motif de routage, résultat, analyse), événements (`enter`, `exit`, `line_crossing`), abstentions et analyses, provenance (`fetched_from`, `images_kept: false`).
- **Accès:** création `inspections:create`; lecture de ses propres sessions (`inspections:read`); un relecteur voit tout; un autre utilisateur: liste vide et détail 404; sans jeton: 401; jeton en lecture seule: 403.
- **Vérifié via la passerelle (TLS validé):** 201 puis 200, enregistrement identique; opérateur 3 sessions, lecteur 0 et détail 404, relecteur 200; session inconnue 404; identifiant invalide 422; anonyme 401; lecteur seul 403.
- **Redémarrage:** après `docker restart` de MS01 et MS02, la session persistée est intacte (même SHA-256 et même `persisted_at`), son rejeu répond 200, la liste la contient; une session **non persistée** est perdue avec la mémoire de MS02 (404, documenté: le portail persiste à l'arrêt; pendant l'indisponibilité de MS02, 503).

## T2 - Cadence du portail: échantillonnage adaptatif, contre-pression, mesure réelle
Une seule image en vol (contre-pression native), délai calculé pour suivre la cadence cible, et **AIMD**: la cadence effective recule de 30 % si le serveur abandonne des images, suit le débit réel si les réponses dépassent 1,5 intervalle, remonte de 0,5 image/s vers la cible. Cadences 5, 8 et 10 images/s sélectionnables. Mesures dans un Chrome réel (source simulée à 15 images/s, pile isolée, machine chargée):

| Cadence cible | Images reçues par s | Aller-retour p50 / p95 | MS02 (total médian) | Images abandonnées |
|---|---|---|---|---|
| 5 | 3,6 | 133 / 342 ms | 113 ms | 0 |
| 8 | **6,2** | 104 / 153 ms | 81 ms | 0 |
| 10 | **7,0** | 104 / 153 ms | 81 ms | 0 |

Le plafond réel est d'environ 7 images/s (détecteur 60-65 ms plus réseau et rendu): au-delà de 8 la cible n'apporte rien. Le gain par rapport à L15C.4 (2,5 images/s) vient de la suppression de l'intervalle fixe de 200 ms. Le suivi reste exact jusqu'à environ 24 px de déplacement par image traitée (L15C.4): à 15 images/s de source, 8 et 10 images/s d'échantillonnage restent dans cette limite (30 et 24 px nominaux, moins en pratique vu les 6 à 7 images/s reçues), 5 images/s non (48 px). **Recommandation: 8 images/s** (défaut du portail).

## T3 - Révocation des sessions WebSocket via MS07: fenêtre bornée, fail-closed
MS02 reste sans introspection (aucune nouvelle identité technique). Mécanisme: le flux doit présenter à intervalles bornés un **jeton neuf minté par MS07** (MS07 ne mint rien pour une session révoquée).
- Le serveur coupe (**4401**) tout flux dont le jeton n'est pas renouvelé en **90 s** (`reauth_requested` à 45 s). Le portail renouvelle toutes les 45 s avec un jeton minté à l'instant (`freshToken`).
- Un jeton de renouvellement doit être **strictement plus récent** (`iat`) que le jeton courant, de même sujet et même session, âgé de 120 s au plus: recycler l'ancien jeton ne prouve rien (`stale_token`).
- **Mesure réelle** (révocation de la session puis flux maintenu): MS07 refuse de minter (401), le jeton recyclé est refusé, le flux est coupé **90,1 à 90,6 s après la révocation** (fenêtre configurée 90 s), l'écriture MS01 avec la session révoquée est refusée (401, introspection). Un client silencieux est coupé à l'échéance.
- **Limite documentée:** la fenêtre est de 90 s au plus, pas zéro. Une révocation immédiate exigerait que MS02 interroge MS07 (introspection): nouvelle identité technique MS07, à décider.

## T4 - Analyse d'anomalies expérimentale asynchrone par piste
Demandée par la poignée de main (`analyze: true`, produit déclaré obligatoire). Conditions cumulatives: identité confirmée par le produit déclaré, politique de routage (`decide`), modèle au statut `experimental_candidate` (Screw `predictive_no_go` jamais), cadrage valide (une seule pièce en vue et assez grande, sinon `waiting` et nouvel essai plus tard sans rien soumettre). **Une seule analyse par identifiant de piste, jamais répétée** (réservée avant la soumission), une à la fois dans un thread dédié, **sans bloquer le flux**; échec = abstention définitive; résultat = signal expérimental (`anomaly_suspected`, `no_anomaly_signal_experimental`, `human_review_required`), jamais une conformité; l'image n'est gardée en mémoire que le temps de l'analyse.
Vérifié avec les **vrais modèles gelés** (détecteur scripté qui nomme l'image « Nut », car le vrai détecteur n'appelle jamais « Nut » une pièce MVTec): une analyse exactement pour la piste (score 2,313 sous le seuil 2,342, signal sans anomalie), flux jamais bloqué (image médiane 26 ms), Screw déclaré: `model_not_qualified` et 0 analyse, analyse non demandée: 0, plus 6 tests unitaires.

## T5 - Portail
Cadence, produit déclaré, analyse par piste, renouvellement automatique, enregistrement à l'arrêt (rejouable) et panneau **Historique vidéo**: sessions (origine: **SIMULATION** ou « physique non vérifiée », images, pistes, sorties, durée, fin), détail (compteurs, classes, **motifs d'abstention**, pistes, événements, **preuves**: empreinte de l'enregistrement, tête de chaîne, détecteur, suivi, politique, « aucune image conservée »). Analyseur strict (conformité, image conservée, hachage mal formé: refusés). Vérifié dans Chrome: l'historique grossit à chaque session (5, 6 puis 7 lignes), badge SIMULATION, abstentions « pièce trop petite: 3 », « identité de la pièce non confirmée: 2 ».

## T6 - Événements pour MS05
`GET /v1/analytics/video-events` (identité de service avec `inspections:analytics` seulement; un jeton humain: 403; sans jeton: 401): événements `enter`, `exit`, `line_crossing`, `abstention`, `analysis`, `eligible`, **sans propriétaire ni image**, paginés de façon stable par (`persisted_at`, `session_id`, `seq`), filtre `origin`. **Simulation et physique non vérifiée sont séparées** (4 et 2 événements, aucun mélange, pagination complète et sans doublon, vérifié avec l'identité `svc-ms05-analytics`). L'origine vient de la source **déclarée par le client** (`simulation`, ou `webcam`/`video_file` = physique non vérifiée): une étiquette, pas une preuve. La consommation par MS05 n'est pas implémentée (préparation).

## T7 - Tests et mesures
MS02: 67 tests (32 de suivi et WebSocket, dont renouvellement, enregistrement, analyse). MS01: 11 (6 nouveaux: persistance, forge, isolation, redémarrage et concurrence, flux MS05). Frontend: 31 (Node), typage, construction. Pile isolée: 2 parcours de passerelle (persistance et révocation), flux MS05, redémarrage (deux phases), 3 parcours Chrome (5/8/10) plus un sous mesure de ressources. Ressources de la pile isolée (12 conteneurs): MS02 610 Mio (CPU 91-123 % sous flux), MS01 51 Mio, passerelle 4 Mio; RAM hôte libre minimale 4,1 Gio.

## T8 - net9, rollback net8, non-régression
- **Qualification net9:** images `vq360-ms01:net9`, `vq360-ms02:net9`, `vq360-frontend:net9` construites depuis les fichiers suivis et qualifiées en pile isolée (12 conteneurs sains).
- **Pile principale (inchangée, GO requis):** MS01 `:net7`, MS02 `:net8`, portail `:net8` (les images restent présentes: retour arrière possible sans reconstruction). Déploiement prévu: (1) sauvegarde de la base MS01 (volume `inspections`, SQLite) et de la configuration; (2) déclarer MS01 comme service `net9` dans `l15c_stack.py` (comme pour le détecteur), recréer MS01, MS02, le portail, recharger la passerelle (`nginx.conf` contient les routes `/ms02/v1/live/tracking` et `/ms01/v1/video-sessions`); (3) `check`, 150 scores, parcours HTTP et Chrome; (4) **retour arrière:** relancer ces trois projets avec les étiquettes `:net7`/`:net8` et la `nginx.conf` précédente, mêmes volumes. Les tables `video_*` de MS01 sont additives (`CREATE TABLE IF NOT EXISTS`): l'ancienne image les ignore, aucune migration destructive.
- **Non-régression:** 150 scores identiques, 35 fichiers gelés identiques, pile principale 19/19 saine (voir le bilan).

## Limites et décisions
Simulation seulement. Révocation bornée à 90 s, pas immédiate. Les sessions non persistées sont perdues si MS02 redémarre. La source (simulation, webcam, fichier) est déclarée par le client. Analyse par piste limitée aux produits déclarés avec un modèle candidat (metal_nut, bottle): aucune pour Bolt, Nut non déclaré, Screw, Washer. Le suivi reste limité par la cadence (jusqu'à 24 px par image traitée).
Décisions pour vous: (1) GO pour déployer net9 dans la pile principale; (2) introspection MS07 pour MS02 (révocation immédiate, nouvelle identité technique) ou fenêtre de 90 s acceptée; (3) branchement de MS05 sur le flux d'événements.
