# L15C.1: reprise (2026-12-26): droits, Washer, benchmark CPU

Point de reprise: commit `9f5abba2`. Aucun entraînement, aucun benchmark, aucune annotation ni partition modifiée.

## 1. Revue humaine des 11 images
File: `evidence/ms02-l15c/spot-check-v2/arbitration_queue.txt` (SC-004, 010, 019, 023, 031, 033, 039, 047, 053, 057, 060). Aucune n'a de décision humaine (`review_ui_events_adjudication.jsonl` et `adjudication.json` absents; les 3 événements de `review_ui_events.jsonl` concernent SC-001 à SC-003, hors file, non touchés). L'interface locale n'affiche ni la classe d'origine ni la proposition IA. Résultat du scoring: **en attente de votre revue**.

## 2. Licences et droits (académique local ≠ distribution future)
Aucun statut ci-dessous n'est une autorisation juridique: votre approbation ne remplace pas un droit manquant.

| Source | Licence déclarée / référence | Usage académique | Entraînement local | Redistribution | Incertitudes sur les images | Obligations sur modèles et dérivés | Décision restante |
|---|---|---|---|---|---|---|---|
| **Mendeley « Annotated Image Dataset for Vision-Based Bolt Detection… »** (Correia, Carvalho, 2026) | CC BY 4.0, DOI 10.17632/kg6gc5sx7y.1 (fiche Mendeley Data) | Oui | Oui | Permise avec attribution (même commerciale) | Une partie des photos produit semble copiée du web (observation de qualification, non prouvée): droits des images sous-jacentes non établis | Attribution; pas de ShareAlike. Les poids dérivés suivent aussi les autres sources du bundle | Déclaration écrite des droits (`source_rights_review`) |
| **Roboflow « Mechanical Fasteners »** (seule source Washer vérifiée) | « CC BY 4.0 » déclaré dans `README.dataset.txt` et `data.yaml` de l'export (**déclaré par le déposant, non vérifiable**); citation à copier depuis la page Roboflow après connexion | Oui, sous réserve de la déclaration | Oui | Permise avec attribution **si** la déclaration est exacte | Photos prises par le déposant sur papier blanc (même session 2024-07-12); droits invérifiables; plateforme tierce | Attribution; l'incertitude s'étend à tout poids entraîné dessus (donc au Washer) | Accepter le risque de la déclaration du déposant, ou exclure la source (plus aucun Washer) |
| **MVTec Screws** (Ulrich, Follmann, Neudeck, *Technisches Messen* 2019, DOI 10.1515/teme-2019-0076) | CC BY-NC-SA 4.0 (page officielle des jeux MVTec) | Oui (non commercial) | Oui (non commercial) | Seulement sous CC BY-NC-SA 4.0 (attribution, non commercial, **ShareAlike**) | Boîtes orientées converties en boîtes alignées (dérivé) | Tout dérivé (bundle, poids) doit rester CC BY-NC-SA 4.0; statut d'« adaptation » d'un modèle entraîné **non confirmé** (même question que MVTec AD: demande préparée, non envoyée) | Déclaration écrite; décision d'envoi de la demande à MVTec |
| **Ultralytics YOLO26n** (`ultralytics` 8.4.250, poids `yolo26n.pt`) | AGPL-3.0 (métadonnées du paquet lues); licence Enterprise payante en alternative | Oui, si le code qui l'utilise est publié sous AGPL-3.0 | Oui, idem | Poids et services dérivés soumis à l'AGPL-3.0 (offre de code source à la distribution et à l'usage réseau) | Poids préentraînés de départ: licence du dépôt Ultralytics | Les poids entraînés tombent sous AGPL-3.0 selon Ultralytics (interprétation de l'éditeur, non un jugement) | `ultralytics_license_review`: AGPL pour l'exploration seulement; Enterprise ou détecteur permissif avant toute diffusion |

Expérimentation locale: sources non commerciales, rapport seul, poids gardés dans le projet. Distribution future du produit: bloquée tant que (a) MVTec n'a pas répondu, (b) les droits des images Roboflow/Mendeley ne sont pas établis, (c) la licence YOLO n'est pas tranchée. `intended_use = academic_non_commercial` dans le reçu.

## 3. Washer (mesures du bundle qualifié, 2026-12-26)
| | Train | Valid |
|---|---|---|
| Images Washer | **200** (= **98 photos sources** uniques; copies augmentées ×3 par Roboflow pour 1 photo sur 2 environ) | **43** (43 photos sources uniques) |
| Boîtes Washer | 200 | 43 |
| Source / session | `roboflow_mechanical_fasteners`, une seule session (2024-07-12) | même source et même session, 0 photo commune avec le train |
Liste d'entraînement (facteur de répétition, seuil 0,3, plafond 3): **2 313 images uniques → 2 521 entrées** (+208, +9 %); images contenant un Washer **200 → 378** (3,9 entrées par photo source et par époque); Nut 627 → 657, Screw 823 → 826, Bolt inchangé. Seul le train est répété; **valid inchangé: 496 images, 43 Washer**.
Risques: sur-apprentissage aux 98 photos (même papier, même éclairage, une session): le Washer mesuré sur valid mesure surtout la reproduction de ce montage; aucune généralisation démontrable sans webcam réelle.
**Recommandation:** conserver la stratégie actuelle (répétition train seulement, plafond 3) pour l'exploration, **ne pas** la renforcer (déjà ~4 passages par photo source), signer `washer_strategy_review` en l'étiquetant « test de bon fonctionnement, pas une qualification Washer », et reporter toute conclusion Washer à la capture webcam. Stratégie inchangée sans votre accord.

## 4. Benchmark CPU: préparation (non lancé)
- `.venv-train`: `local_train.py env-check` contre `requirements-train.lock` → `ok: true`, aucune différence (torch CPU, ultralytics 8.4.250, OpenVINO, MLflow); rien à réinstaller.
- Paramètres du plan (inchangés): YOLO26n, CPU, `imgsz 416`, `batch 4`, `workers 2`, une époque sur 256 entrées de train et 50 images de valid, graine 42, budget 2 h, `max_rss_gb` 6, plancher disque 2 Go; MLflow local SQLite sous `runs/l15c2/mlflow`.
- Intégrité: `bundle.zip` SHA-256 `a5aa201a11e1…` = reçu; `assemble_yolo.py --verify`: 2 809 images, 5 621 fichiers, vérifié.
- Refus actuels (`would_refuse`): `decision` NO-GO; 5 validations `PENDING`; RAM libre insuffisante.
- **RAM** (mesures du 2026-12-26): 31,6 Go au total, **5,1 Go libres** pour 8 Go exigés. Consommation des conteneurs: autre projet VarPath 3,1 Go (dont MLflow 1,8), VeriFlowX 2,1 Go, **VisionQuality AI 360 (pile principale) 2,3 Go**, CVAT 1,8 Go, Ollama (Qwen3-VL) ~2,0 Go (se décharge seul après son délai d'inactivité).
- **Procédure séquentielle proposée (aucun arrêt sans votre accord):**
  1. `ollama stop qwen3-vl:2b-instruct` (≈ +2,0 Go → ~7,1 Go; inutile si le délai l'a déjà déchargé).
  2. Si < 8 Go: arrêter temporairement la pile VisionQuality (≈ +2,3 Go → ~9,4 Go) par `docker stop` des 19 conteneurs, avec reprise `python services/visionquality-frontend/deploy/l15c_stack.py up` puis `check` et contrôle des 150 scores. CVAT (1,8 Go) n'est pas nécessaire au benchmark mais l'est pour la revue Bolt/Screw dans CVAT (non requise pour le protocole adopté).
  3. Signatures du reçu (vous seul), puis `local_train.py benchmark … --execute`, `estimate`, votre `max_hours`, puis seulement les 30 époques.
  4. Reprise de la pile et d'Ollama après l'exécution.
