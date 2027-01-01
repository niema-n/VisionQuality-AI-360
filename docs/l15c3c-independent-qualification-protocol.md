# L15C.3C - Protocole de qualification indépendante sur pièces physiques (T6) - à pré-enregistrer avant toute capture

Objet: obtenir ce que ni la moitié CONFIRM de MVTec ni la simulation ne peuvent donner: une mesure indépendante de la détection d'anomalie Screw par le candidat E2a. **Rien n'est capturé ni évalué à ce stade; aucune validation humaine n'est simulée.** La moitié CONFIRM MVTec est déjà dépensée et ne doit jamais servir à ajuster E2a.

## Cohorte
- Pièces **physiques distinctes**, jamais présentes dans MVTec ni dans une partition d'entraînement: au moins 30 vis par état, états OK et défectueux (défauts réels ou fabriqués, avec la cause documentée), plusieurs lots si possible.
- Unité de partition = la pièce physique (toutes ses prises de vue dans la même partition). Sessions de capture, éclairage, fond et caméra consignés.
- Trois lots disjoints: **CALIBRATION** (pièces OK seulement, pour recalibrer le seuil sur la nouvelle caméra: le seuil MVTec 1,9636 n'est pas transférable), **TEST** (pièces OK et défectueuses, ouvert une seule fois), **PRÉ-TEST** facultatif (pour régler l'éclairage, jamais compté).
- Taille: voici l'intervalle de Wilson 95 % attendu pour un rappel observé: avec 60 défauts, 0,90 donne une borne basse de 0,80 et 0,95 donne 0,86; avec 100 défauts, 0,826 et 0,888; avec 30 défauts, 0,744 et 0,787. Zéro fausse alerte sur 60 pièces OK donne un plafond de 0,06 (30 pièces: 0,11). **Minimum recommandé: 60 défauts et 60 pièces OK dans TEST.**

## Étiquetage
- Deux relecteurs humains **indépendants** de l'IA et l'un de l'autre, à l'aveugle de la sortie du modèle et de l'état d'origine; désaccords arbitrés par un troisième avis humain. L'arbitrage IA de L15C.1 ne compte pas.
- Étiquette image: OK ou NG, et type de défaut parmi la liste fermée (`thread_side`, `manipulated_front`, `scratch_head`, `scratch_neck`, `thread_top`, autre). Accord inter-relecteurs (kappa) rapporté.
- Les pièces ambiguës sont exclues avec leur raison, sans retrait silencieux.

## Évaluation (règles fixées avant la capture)
- Modèle: E2a, poids SHA-256 `13f6095e...`, aucune modification. Seuil: quantile 0,95 de CALIBRATION (même règle `val_q95`), calculé **avant** d'ouvrir TEST, puis gelé. Une seule évaluation de TEST.
- Mesures: AUROC, rappel et taux de fausses alertes avec intervalles de Wilson, rappel par type et par taille, latence.
- **GO exploratoire fort** si la borne basse du rappel >= 0,80 **et** le plafond de fausses alertes <= 0,10 **et** l'AUROC >= 0,95. Sinon **NO-GO**, sans retouche du seuil ni des paramètres.
- Même un GO ne déclenche **aucune promotion**: Screw reste `predictive_no_go` dans MS02 jusqu'à une décision humaine documentée; l'abstention du routage reste active, et aucune pièce n'est jamais déclarée conforme sur la base de ce modèle seul.

## Artefacts et outils existants
Collecte: `webcam_collection.py` et le serveur de capture (identifiants, SHA-256, flou, luminosité, doublons); revue: CVAT (projet dédié) ou l'interface locale `review_ui`; partitions: `anomaly_dataset_gate.py` (par pièce); suivi: MLflow `l15c3c-physical-screw`.

## Décisions du propriétaire avant lancement
Accès aux pièces et à une caméra; deux relecteurs humains nommés; nombre de pièces; validation du protocole avant la première capture.
