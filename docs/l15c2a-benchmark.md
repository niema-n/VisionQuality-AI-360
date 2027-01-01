# L15C.2A : benchmark YOLO26n CPU (2026-12-26)

Référence: commit `aa11d304`. Verdicts: **benchmark technique GO** (terminé, sans erreur); **qualification exploratoire GO** (inchangée); **qualification scientifique NO-GO / non applicable**.

## Ressources
Chrome fermé par vous: **10,9 Go libres** (≥ 8 Go exigés), preflight sans refus. **Aucun arrêt n'a été nécessaire**: CVAT (14 conteneurs, aucune requête d'import/export active) et la pile VisionQuality (19 conteneurs, net7) sont restés en marche; Ollama n'avait aucun modèle chargé; VarPath, VeriFlow X et les autres projets n'ont pas été touchés; ni Docker Desktop, ni WSL, ni `.wslconfig`. Seuil de 8 Go et plafond de 6 Go de RSS conservés.

## Benchmark (`local_train.py benchmark --execute`, `.venv-train`, torch 2.16.0+cpu, ultralytics 8.4.250)
| Paramètre | Valeur |
|---|---|
| Modèle / calcul | YOLO26n (`yolo26n.pt`), CPU local, XPU indisponible |
| imgsz / batch / workers demandés | 416 / 4 / 2 (Ultralytics journalise `workers = 0` en effectif sur CPU Windows) |
| Époques / graine | 1 / 42, déterministe |
| **Sous-ensemble** | **256 entrées de train** (liste équilibrée de 2 521 entrées issue de 2 313 images uniques; 64 itérations) et **50 images de validation** (sur 496); les quatre classes présentes |
| Budget / plafond | 2 h (utilisé 187,5 s) / 6 Go (pic mesuré 1,05 Go, processus et workers) |
| Statut final | terminé, `stopped_because: null`, aucune erreur |

Durées réelles: total **187,5 s**; entraînement **147,1 s** (2,30 s par itération en moyenne sur 64 itérations, 1,6 à 2,1 s en régime établi avec des pics à 6,9 s); validation **11,5 s** pour 50 images (0,23 s par image); époque Ultralytics 153,5 s.
Pertes (époque 1, sous-ensemble): train box 1,743, cls 8,936, l1 0,0146; val box 1,710, cls 5,037. Métriques de validation (50 images): précision 0,370, rappel 0,549, mAP50 0,395, mAP50-95 0,193. **Ces chiffres n'ont aucune valeur scientifique** (une époque, 256 entrées, 50 images, une seule session de prise de vue): ne rien en déduire sur le modèle final.
Consommation CPU: **non mesurée par `local_train.py`**, donc non enregistrée (aucune valeur inventée); la machine dispose de 12 threads.

## MLflow (local, sans redémarrer la plateforme)
Backend SQLite existant `runs/l15c2/mlflow/mlflow.db` (le MLflow de la pile principale n'est pas utilisé).
- **Experiment ID 1** `l15c2-benchmark`; **run ID `d7b9c2d2c21c432fb003f20738d0819e`**, statut `FINISHED`, consultable (relu par l'API).
- Paramètres: hyperparamètres Ultralytics complets. Métriques: pertes, précision/rappel/mAP, `benchmark/seconds_total`, `train_seconds`, `val_seconds`, `peak_tree_rss_gb`, `train_entries`, `valid_images`.
- Ajouts après coup (mêmes run): 25 étiquettes dont empreintes du dataset (bundle `a5aa201a11e1…`, assignations, groupes, liste de train `c2d36ff6…`, liste de validation), reçu, versions, taille du sous-ensemble, statut de revue Bolt/Screw (`AI_DELEGATED_EXPLORATORY_ACCEPTED`) et « non destiné à la qualification, à la promotion ni à la distribution».
- Artefacts: courbes, matrice de confusion, `results.csv`, `args.yaml`, poids, journaux, plus `benchmark/` (résultat, empreinte, budget, listes). Les sorties Ultralytics sont aussi dans `runs/detect/runs/l15c2/benchmark/run/` (chemin imbriqué par Ultralytics).

## Estimation de l'entraînement complet (aucun lancement)
Base: 0,575 s par entrée de train mesuré (147,1 s / 256) et 0,23 s par image de validation, appliqués à la **liste complète de 2 521 entrées (630 itérations) et 496 images de validation**. Le sous-ensemble du benchmark n'est pas une époque complète.
| | Durée par époque (train + validation) | 10 époques | 20 époques | 30 époques |
|---|---|---|---|---|
| Bas (1,7 s/itération) | 20 min | 3,3 h | 6,6 h | 9,9 h |
| **Central (mesure du benchmark)** | **26 min** (train 24,1 + valid. 1,9) | **4,3 h** | **8,7 h** | **13,0 h** |
| Haut (2,6 s/itération) | 29 min | 4,9 h | 9,7 h | 14,6 h |
Coût de validation par époque: ~1,9 min (7 % de l'époque). Incertitude: environ ±25 % (démarrage et échauffement inclus dans la mesure; mosaïque désactivée sur les 10 dernières époques, plus rapide; classes du sous-ensemble différentes du reste; machine partagée avec d'autres projets; portable i7-1365U qui peut ralentir en charge longue). Arrêt anticipé possible (patience 10).
**Faisabilité:** oui sur cette machine (mémoire 1 Go, très en dessous des 6 Go; point de contrôle à chaque époque et reprise), mais 30 époques occupent le CPU **de 10 à 15 h**: prévoir `max_hours` d'environ 18 h dans le reçu (plafond local 48 h), plusieurs sessions avec reprise, et ne pas lancer d'autres charges lourdes. Recommandation: approuver L15C.2B seulement après avoir choisi la durée acceptable (par exemple 10 puis 20 époques d'abord).

## Vérifications après benchmark
19/19 conteneurs VisionQuality sains (net7), `l15c_stack.py check` OK, **150 scores: 0 différence**, 35 fichiers gelés identiques, **CVAT: 14/14 conteneurs inchangés, 12 projets, 111 tâches, 27 119 formes, 0 tâche différente (empreintes)**, run MLflow disponible. Aucune annotation ni partition modifiée; aucun push, transfert cloud, entraînement complet ni promotion.
