# L15C.2B — entraînement exploratoire YOLO26n (CPU)

**Statut:** entraînement technique terminé (10 époques, GO technique). **Qualification scientifique: NO-GO.**
Exploration académique locale, non commerciale. Aucun modèle promu. Aucun test indépendant.

## Exécution
- Superviseur `train_supervisor.py` → `local_train.py train --execute`; 10 époques, CPU, imgsz 416, batch 4, workers 2 (Ultralytics: 0 effectif), seed 42.
- Dataset: bundle 2 809 images; liste d'entraînement 2 521 entrées (Washer 200 → 378 par répétition, train seul), validation 496 images (43 boîtes Washer), inchangée.
- Durée réelle: 11 311 s (3 h 08), 0 redémarrage, RAM libre minimale observée ≈ 4,4 Go, pic mémoire du processus 1,15 Go (plafond 6 Go).
- Budget 6 h respecté (52 %). Le benchmark prévoyait 4,3 h (3,3–4,9): l'estimation était pessimiste (~18 min/époque mesurées contre 26).
- MLflow: experiment `2` (`l15c2-exploratory-cpu`), run `99cdf78d3b3e46a39d0948737cebc81b`, FINISHED; 116 paramètres, 15 métriques, courbes, checkpoints (SHA-256), séries de ressources, évaluation (`evaluation/`).
- La consommation CPU n'est pas mesurée par l'outil; elle n'est pas rapportée.

## Évaluation sur les 496 images de validation (best.pt)
| Classe | Précision | Rappel | mAP50 | mAP50-95 |
|---|---|---|---|---|
| Bolt | 0,826 | 0,802 | 0,816 | 0,524 |
| Nut | 0,990 | 0,996 | 0,996 | 0,824 |
| Screw | 0,959 | 0,942 | 0,973 | 0,687 |
| Washer | 0,987 | 1,000 | 1,000 | 0,792 |
| **Global** | 0,940 | 0,935 | 0,947 | 0,707 |

Erreurs par classe à conf 0,25 / IoU 0,5 (instances de validation):
| Classe | Réelles | Détectées | Manquées | Confondues | Faux positifs fond |
|---|---|---|---|---|---|
| Bolt | 328 | 277 | 51 | 0 | 76 |
| Nut | 541 | 539 | 1 | 1 | 2 |
| Screw | 1 056 | 1 008 | 44 | 4 | 65 |
| Washer | 43 | 43 | 0 | 0 | 0 |

Matrices: `runs/l15c2/eval/val/` (conf 0,001) et `val_conf025/`. Aucune confusion Bolt↔Screw mesurée, mais **la taille/forme de la boîte révèle la classe dans cette source**: ce n'est pas une preuve que la taxonomie v2 est apprise.
Le point faible est Bolt (rappel 0,80, 76 faux positifs): classe sensible à la convention v2.

## Latences CPU (PyTorch, i7-1365U, bout-en-bout par image, imgsz 416)
1 thread p50 69,9 ms / p95 122 ms; 4 threads p50 70,4 / p95 99,9; 12 threads p50 87,3 / p95 108,8 (machine non au repos). Inférence seule en validation: ~33–37 ms. OpenVINO non exécuté.
Prédictions visuelles (12 images de validation): `runs/l15c2/eval/predictions/`.

## Vérifications finales
19/19 conteneurs sains, `l15c_stack.py check` OK, 35 fichiers gelés identiques, 150 scores de référence identiques (0 différence), CVAT inchangé (12 projets, 111 tâches, 27 119 formes, 0 tâche différente), reçu et bundle non modifiés.

## Limites scientifiques
Validation issue des mêmes sources que le train, sans split TEST; Washer = une seule source (Roboflow, déclarée par le déposant) et une session de prise de vue; arbitrage Bolt/Screw IA non indépendant (`AI_DELEGATED_EXPLORATORY_ACCEPTED`); mAP50 élevé sur dataset à fond simple, pas de généralisation démontrée; pas d'évaluation webcam réelle. Ces chiffres ne qualifient pas le modèle.

## Ordonnanceur / extension
LR linéaire décroissant lié à `epochs` (0,0100 → ~0,000136); `close_mosaic=10` ⇒ mosaïque désactivée d'emblée. Reprise = mêmes arguments du checkpoint. Dépasser 10 époques exige un **nouveau calendrier** (nouveau run depuis `best.pt`/poids, nouveau reçu) et votre approbation: pas de simple continuation.

## Recommandation
1. Ne pas lancer 20–30 époques tout de suite: la courbe de validation plafonne (mAP50 0,945 → 0,947 sur les 3 dernières époques).
2. Priorité: Bolt (rappel/faux positifs) → revue humaine indépendante des annotations Bolt/Screw, puis éventuel nouveau run.
3. Collecte webcam réelle pour une évaluation indépendante; export OpenVINO (INT8 calibré sur le train) pour la latence.
4. Aucune promotion du modèle avant validation indépendante.
