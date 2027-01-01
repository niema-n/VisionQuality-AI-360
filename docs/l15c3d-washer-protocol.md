# L15C.3D - Modélisation expérimentale des anomalies Washer: protocole préenregistré (PRÉPARÉ, NON LANCÉ)

Plan: `experiments/l15c3d/washer_comparison.json` (SHA-256 `d5dce927...`, verrouillé dans `washer_runner.py`). Aucun entraînement, aucun benchmark sur données n'a été lancé; seuls des essais de fumée de 4 à 8 images d'entraînement/validation ont vérifié le code. Rien n'est déployé ni promu, aucun push.
Données: Edge Impulse Flat washers (464 images, 512x512 JPEG): train 217, validation 54, test officiel 191 (88 normales + 103 anomalies), quarantaine 2 (voir `docs/l15c3c-datasets-licences.md`).

## T1 - Licences et droits d'entraînement (`docs/refactoring/l15c3d/flat_washers_licence_decision.json`)
Le conflit de la phase précédente est résolu par les sources officielles actuelles: la page de documentation **et** la page publique du projet Studio (version 7, modifiée le 2026-12-07) indiquent toutes deux **BSD-3-Clause-Clear**; l'Apache-2.0 venait d'une version plus ancienne (v6). Le ZIP téléchargé date de 2024-10-04, donc l'une ou l'autre licence a pu s'appliquer à sa publication; **toutes deux autorisent l'utilisation et la modification et ne réservent pas l'apprentissage automatique**.
Décision: `TRAINING_ALLOWED_LOCAL_ACADEMIC`. Incertitudes résiduelles: l'archive ne porte aucune ligne de copyright (attribution à "Edge Impulse", texte de licence conservé), la licence applicable à l'archive de 2024 n'est pas déterminable. Conditions: usage local académique, aucun poids redistribué avant décision, aucune promotion. **Verrou de blocage:** mettre `training_allowed` à `false` fait refuser `washer_runner.py --check` (code 2) et donc tout lancement.

## T2 - Partitions, Pandera/DVC, absence de fuite (`washer_runner.py --check`, `docs/refactoring/l15c3d/data_check.json`)
Recalculé depuis les fichiers: hashes des 4 fichiers Parquet identiques au préenregistrement, effectifs 217/54/191/2, train et validation normaux seulement, test = ensemble officiel `testing`, 464 images re-hachées (0 écart), 0 groupe de quasi-doublons partagé entre train, validation et test, 0 SHA-256 partagé entre partitions. DVC: `dvc status` et `dvc status -c` à jour et synchronisés. Pandera: porte du jeu validée en L15C.3C (5 tests).

## T3 - Protocole de comparaison
| Candidat | Configuration (celle de L07/L08, aucun réglage) |
|---|---|
| C1 PatchCore 256 | resnet18, couches 2-3, coreset 0,005, k=1 |
| C2 PaDiM 256 | resnet18, couches 1-3, 32 caractéristiques |
| C3 kNN 256 | HOG + histogramme couleur, k=5 |
- **Calibration:** quantile 0,95 (`val_q95`, principal) et 0,99 des **54 scores normaux de validation**. Pas de `norm_q90`, qui exigerait des normales du test.
- **Sélection sans accès au test:** le candidat retenu est le **premier de C1, C2, C3** (ordre a priori issu du classement L07/L08) qui passe les portes **calculées sur validation seulement**: taux de fausses alertes en demi-validation <= 0,15 (seuil sur une moitié, taux sur l'autre), latence p95 <= 2 000 ms, mémoire <= 7 Gio, ajustement <= 1 800 s. **Le verrou** (candidat retenu, seuils, SHA-256 des modèles) est écrit **avant** que le fichier Parquet du test soit ouvert (testé). Ensuite les candidats qui ont passé les portes sont notés **une fois** sur le test pour comparaison; rien n'est resélectionné après. Si aucun ne passe, le test n'est jamais ouvert (NO-GO).
- **Garde-fous de code:** la phase `fit` n'ouvre que train et validation; la phase `test` vérifie le SHA-256 du modèle contre le verrou; un regard déjà commencé n'est jamais refait, même après un plantage (tests).

## T4 - Benchmark léger et budget estimé
`washer_runner.py --benchmark` (16 images d'entraînement + 8 de validation par candidat, jamais une image de test, sans toucher au journal de la série) mesure durée, RAM et latence puis extrapole. **Il n'a pas pu être lancé**: le plancher de 8 Gio n'est pas atteint (6,6 Gio disponibles). Estimation **extrapolée** (pas mesurée sur ce jeu) à partir de L07 (Screw, 256 px: PatchCore 0,55-0,77 s/image, 1,6-2,1 Gio; PaDiM 0,1 s/image, 1,1-1,2 Gio; kNN 6,5 s au total, 0,25 Gio) et de L15C.3B (384 px: 6,5 s/image, 3,6 Gio):

| Candidat | Ajustement | RAM de pointe | Validation + test (245 images) |
|---|---|---|---|
| C1 PatchCore 256 | 2-3 min | 1,6-2,1 Gio | environ 45 s |
| C2 PaDiM 256 | 0,5 min | 1,1-1,2 Gio | environ 40 s |
| C3 kNN 256 | < 0,5 min | 0,3-0,5 Gio | environ 15 s |
| C4 PatchCore 384 (conditionnel) | 17-30 min | 3,6 Gio | environ 90 s |

**Budget demandé: C1-C3 environ 12-15 min de conteneur (plus 60 s d'attente de RAM par conteneur), plafond du préenregistrement 3 600 s au total; C4 en plus environ 25-35 min, seulement sur votre GO.** Marge d'incertitude +-40 % (le coreset PatchCore est sur-linéaire). Mémoire: plafond conteneur 7 Gio, surveillance hôte (arrêt sous 1 Gio libre).

## T5 - Suivi, arrêt, évaluation finale
- **MLflow:** expérience `l15c3d-washer-anomaly`, un run par candidat et par phase (ajustement, test), étiquettes `promotion=none`, `qualification=false`, hash du plan; paramètres, durées, RAM, latence, fausses alertes de validation, demi-validation, AUROC, rappel et FPR avec bornes de Wilson, par fond (blanc, texturé sombre).
- **Arrêts:** délai par exécution (1 800 s), arrêt de la série après deux arrêts mémoire (code 137), budget de 3 600 s, aucune reprise d'un échec définitif.
- **Évaluation finale (une seule):** AUROC, rappel et FPR à `val_q95` et `val_q99`, fond, latence. **GO exploratoire** seulement si le candidat verrouillé atteint AUROC >= 0,90, rappel >= 0,70 et FPR <= 0,10 à `val_q95`. **Qualification scientifique: NO-GO dans tous les cas** (une seule rondelle, un laboratoire, aucune typologie de défaut, pas de cohorte indépendante).

## T6 - PatchCore 384 conditionnel (préparé, non lancé)
`washer_runner.py --execute --conditional-c4 --owner-go-c4`, uniquement si C1-C3 ont fini leur regard unique, **si le candidat retenu manque la cible exploratoire** (le code le vérifie) et si vous donnez un GO explicite. Son évaluation sur le test est un **second regard**, étiquetée `second_look`, jamais éligible à un GO. Il est abandonné sans reprise s'il dépasse 7 Gio (trois variantes Screw ont été tuées à ce plafond).

## Tests
`tests/test_washer_runner.py` (9, faux Docker): blocage par la licence, retenu = premier candidat qui passe les portes, verrou écrit avant le test, aucun candidat = test jamais ouvert, regard unique malgré un plantage, C4 refusé sans GO ou si la cible est atteinte, C4 en second regard si déclenché, benchmark sans test ni écriture du journal, helpers purs.

## Décisions pour vous
1. GO pour la campagne C1-C3 (budget ci-dessus)? Il faut d'abord libérer environ 1,5 Gio: 6,6 Gio disponibles pour 8 Gio exigés (fermer VS Code ou autoriser un arrêt temporaire).
2. Lancer d'abord le benchmark léger (environ 5 min) pour remplacer l'estimation par une mesure?
3. Confirmer que `TRAINING_ALLOWED_LOCAL_ACADEMIC` vous convient, ou bloquer.

## Benchmark léger mesuré (2026-12-27, exception à 5 Gio pour ce benchmark seulement)
Exception tracée dans `benchmark.json` (`min_free_ram_gib: 5.0`, tenue 60 s; le lanceur de campagne refuse l'option; 8 Gio reste la valeur par défaut). 16 images d'entraînement et 8 de validation par candidat, **0 image de test lue**, plafond conteneur 7 Gio, garde d'arrêt à 1 Gio. Runs MLflow (`l15c3d-washer-anomaly`): C1 `8b5858c3...`, C2 `46e6d54a...`, C3 `f31d9220...`.

| Candidat | Durée totale (conteneur compris) | Ajustement par image | RAM de pointe du processus | Latence p50 / p95 | RAM hôte libre en fin |
|---|---|---|---|---|---|
| C1 PatchCore 256 | 44 s | 0,16 s | 838 Mio | 127 / 322 ms | 5,76 Gio |
| C2 PaDiM 256 | 37 s | 0,16 s | 864 Mio | 111 / 132 ms | 6,15 Gio |
| C3 kNN 256 | 22 s | 0,22 s | 465 Mio | 16 / 19 ms | 6,10 Gio |

La RAM libre de l'hôte est restée à 5,75 Gio au plus bas (départ 5,97): le conteneur a coûté environ 0,2 Gio à 16 images. Le moniteur du conteneur (échantillon toutes les 20 s) n'a recueilli qu'un ou deux points, donc seule la mesure de pointe du processus fait foi. Les trois exécutions respectent les contraintes préenregistrées (RAM < 7 Gio, p95 < 2 000 ms).

**Limite de l'extrapolation:** la mise à l'échelle linéaire de 16 à 217 images donne 27-54 s (C1), 27-53 s (C2), 36-73 s (C3). Elle **sous-estime** C1, dont le coreset est sur-linéaire: les mesures L07 (Screw, 167-256 images) donnent 120-170 s et 1,6-2,1 Gio pour PatchCore, 22 s et 1,1-1,2 Gio pour PaDiM. **Budget de planification retenu (prudent): C1 jusqu'à 3 min et 2,1 Gio, C2 0,5 min et 1,2 Gio, C3 0,5 min et 0,5 Gio; au total moins de 15 min de conteneur, bien sous les 3 600 s.**

### Plancher recommandé pour la campagne complète
Règle: plancher = pic attendu + garde d'arrêt (1 Gio) + marge Windows (environ 1,5 Gio).
- **C1-C3, un conteneur à la fois: 5 Gio suffisent** (2,1 + 1 + 1,5 = 4,6 Gio). Le conteneur ne peut pas dépasser 7 Gio, mais le pic attendu est d'environ 2 Gio.
- **C4 (3,6 Gio): au moins 6,5 Gio**, ou le plancher par défaut de 8 Gio.
- Le lanceur de campagne n'accepte pas aujourd'hui de plancher abaissé: il faudra votre autorisation explicite et une modification tracée (option limitée à 5 Gio minimum, inscrite dans le journal).
