# L15C.1 : clôture exploratoire (2026-12-26) et L15C.2A : benchmark CPU

Référence: commit `9f5abba2`. Verdicts: **qualification exploratoire GO**; **benchmark technique NON LANCÉ** (RAM 5,0 Go libres pour 8 Go exigés, voir §4); **qualification scientifique NO-GO / non applicable** (aucune validation humaine indépendante, aucune webcam, aucun test).

## 1. Revue des 11 images : arbitrage IA délégué
À la demande écrite du propriétaire (qui déclare ne pas pouvoir juger Bolt/Screw), un assistant IA a décidé les 11 images de la file par inspection visuelle, **sans** `review_ui`, **sans** identité humaine, sans consulter ses propositions figées. Fichier conservé: `evidence/ms02-l15c/spot-check-v2/adjudication_ai_delegated.json` (`kind: ai_arbitration_owner_delegated`, `independent: false`, `human_validation: false`). Les 3 décisions humaines antérieures (`review_ui_events.jsonl`, SC-001 à SC-003) sont intactes; les annotations et partitions ne sont pas modifiées.

| Image | Décision IA | Indice | Proposition IA figée | Classe d'origine | Rôle |
|---|---|---|---|---|---|
| SC-004.jpg | Screw | flat_countersunk_head | screw | screw | audit |
| SC-010.jpg | Bolt | hex_head | bolt | bolt | audit |
| SC-019.jpg | Bolt | hex_head | bolt | bolt | audit |
| SC-023.jpg | Bolt | hex_head | bolt | bolt | audit |
| SC-031.jpg | Screw | flat_countersunk_head | screw | screw | audit |
| SC-033.jpg | Screw | flat_countersunk_head | screw | screw | arbitrage |
| SC-039.jpg | Screw | flat_countersunk_head | screw | screw | audit |
| SC-047.jpg | Bolt | hex_head | bolt | bolt | audit |
| SC-053.jpg | Screw | flat_countersunk_head | screw | screw | audit |
| SC-057.jpg | Screw | flat_countersunk_head | screw | screw | audit |
| SC-060.jpg | Bolt | hex_head | bolt | bolt | audit |

Résultat (`assisted_review.py score-delegated` → `report_ai_delegated.json`): **0 contradiction sur 10 cas d'audit** (seuil 1), 0 écart avec la classe d'origine, 11 décidées par l'IA, 49 reprises des propositions IA figées. Verdict **`AI_DELEGATED_EXPLORATORY_ACCEPTED`**, jamais `PASS_ASSISTED`; `independent: false`, `human_validation: false`, `final_qualification_eligible: false`. L'accord n'est pas une preuve indépendante (même système).

**Statut distinct et protocole adapté** (`taxonomy_rules.json` › `ai_delegated_exploratory`, accepté par le propriétaire le 2026-12-26, portée « exploration académique locale seulement »): nouvelle notation `score_delegated` (refuse un fichier se disant humain ou indépendant, un manifeste d'un autre échantillon, une file incomplète) et acceptation par le preflight **limitée aux reçus `stage = exploratory`**; un reçu de qualification finale reste bloqué. Tests: `tests/test_assisted_review.py` (+2 tests; deux assertions périmées depuis l'adoption du protocole, `status == "proposed"`, rendues indépendantes du statut réel): 32 passés avec `test_exploratory_preflight.py` et `test_light_review.py`.
**Exigence maintenue:** une validation humaine indépendante reste requise pour toute qualification scientifique finale et toute promotion d'un modèle.

## 2. Décisions du propriétaire enregistrées (reçu `datasets/external/_exploratory/qualification.local.json`, copie antérieure conservée)
Provenance: message écrit du 2026-12-26; champs `owner_decisions` et `source_rights_decisions`. Portée: entraînement exploratoire local non commercial et benchmark d'une époque; ni 30 époques, ni promotion, ni distribution. **Cet accord n'est pas une autorisation des titulaires des droits.**
| Gate | Valeur | Contenu |
|---|---|---|
| `exploratory_training_authorized` | GO | académique, local, non commercial, données dont les droits le permettent |
| Convention Bolt/Screw v2 | acceptée | convention opérationnelle du projet, pas une définition mécanique |
| `bolt_screw_spot_check` | GO | sur `AI_DELEGATED_EXPLORATORY_ACCEPTED`: contrôle exploratoire, **pas** une validation humaine |
| `washer_strategy_review` | GO | répétition train seulement (seuil 0,3, plafond 3), sans augmentation supplémentaire; test de bon fonctionnement |
| `ultralytics_license_review` | GO | AGPL-3.0 pour l'expérimentation locale |
| `source_rights_review` | GO | une décision distincte par source (ci-dessous) |
| `decision` | GO | exploratoire seulement |
| Redistribution | aucune | ni datasets ni poids aux droits incertains |

| Source | Décision | Licence | Réserve |
|---|---|---|---|
| Mendeley Bolts | GO entraînement académique local seulement | CC BY 4.0 (DOI 10.17632/kg6gc5sx7y.1) | images produit possiblement copiées du web, non vérifiées; attribution; pas de redistribution |
| Roboflow Mechanical Fasteners | GO entraînement académique local seulement | CC BY 4.0 **déclarée par le déposant** | non vérifiable; seule source Washer; pas de redistribution |
| MVTec Screws | GO entraînement local non commercial seulement | CC BY-NC-SA 4.0 | ShareAlike sur les dérivés; statut des poids entraînés non confirmé; demande MVTec préparée, **non envoyée** |
Aucune source n'a été jugée insuffisante pour l'entraînement local sur la base de ses licences déclarées; si l'une d'elles est exclue, retirer Roboflow supprime tout Washer (alternative licite: capture webcam propre, DEP/L15C.1 pilote).

## 3. Preflight
`local_train.py benchmark` (sans `--execute`) avec `--spot-report report_ai_delegated.json`: les 7 refus d'avant se réduisent à **un seul: RAM libre insuffisante**. Paramètres inchangés (YOLO26n, CPU, imgsz 416, batch 4, workers 2, budget 2 h, plafond 6 Go, 8 Go libres requis).

## 4. Ressources et arrêts
- Qwen3-VL: Ollama l'avait déjà déchargé (aucun modèle chargé, donc aucune requête active); aucun arrêt de ma part.
- Pile VisionQuality: sauvegarde `VisionQuality-Backups/pre-l15c2-20261226` (vérifiée `ok: true`, 316 artefacts MS04), conteneurs arrêtés sans suppression, puis **restaurée** (`l15c_stack.py up`, images net7).
- RAM libre mesurée: 4,2 → 3,5 Go avant arrêt; **4,5 à 5,0 Go pile arrêtée**. Cause: la VM WSL garde ~8 Go (conteneurs VarPath 3,1 Go et VeriFlow X 2,1 Go, CVAT 1,8 Go, cache de 5 Go) et ne les rend pas à Windows; Chrome 2,9 Go et VS Code 5,7 Go occupent aussi l'hôte. VarPath, VeriFlow X et les autres projets n'ont pas été arrêtés (interdit).
- **Benchmark non lancé, aucun contournement**: pas d'abaissement du seuil de 8 Go.
- Options pour atteindre 8 Go (à autoriser): (a) fermer Chrome (~+3 Go) puis arrêter la pile VisionQuality (+2,3 Go): environ 7,5 à 8 Go; (b) `autoMemoryReclaim=gradual` dans `.wslconfig` + `wsl --shutdown` (redémarre Docker Desktop et **tous** les projets); (c) arrêter VeriFlow X ou CVAT (refusé à ce stade); (d) abaisser le seuil (modifie un paramètre validé; le plafond de 6 Go de RSS reste surveillé en cours d'exécution).
- Quand la RAM est disponible: `docker stop` des 19 conteneurs `vq360-l15*` (données inchangées depuis la sauvegarde), benchmark, puis `l15c_stack.py up`, `check`, 150 scores.

## 5. Après restauration
19/19 conteneurs sains (images net7), `l15c_stack.py check` `ok: true`, 35 fichiers gelés identiques, **150 scores: 0 différence** (écart 0,0), inspections et comptes identiques avant/après (liste d'inspections identique).

## 6. Décisions et actions pour vous
1. Choisir l'option (a), (b), (c) ou (d) pour la RAM; dites « go » après avoir libéré la mémoire et je lance l'arrêt de la pile, le benchmark d'une époque, MLflow (identifiant de run), l'estimation des 30 époques et la restauration.
2. Envoyer ou non la demande MVTec; garder à l'esprit que votre accord n'est pas une autorisation des titulaires.
3. Aucun entraînement de 30 époques ni promotion tant que vous n'avez pas approuvé le résultat du benchmark.
