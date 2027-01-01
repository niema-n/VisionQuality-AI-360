# L15C.3 — Spécialisation des anomalies (conception, diagnostic, routage)

**Statut:** préparation + routage développé et testé en environnement isolé. **Aucun entraînement**, aucun modèle gelé modifié, rien déployé dans la pile, aucun push.
**Règle absolue appliquée partout:** un modèle non qualifié ne parle jamais, et aucun résultat ne déclare une pièce « conforme ». Le meilleur résultat positif possible est `no_anomaly_signal_experimental` (un signal d'un modèle expérimental sur une image), jamais une conformité (`conformity_claimed: false` dans toutes les réponses).

## T1 — Inventaire (`tools/anomaly_inventory.py`, `evidence/l15c3/anomaly_inventory.json`)
| Produit | Jeu (MVTec AD, CC BY-NC-SA 4.0) | Images | Train / val / test officiel | Taille | Modèles gelés (L07/L08) |
|---|---|---|---|---|---|
| Bottle | `datasets/bottle` | 292 | 167 / 42 / 83 | 900×900 RGB | baseline (kNN), PatchCore, PaDiM; MS02 sert PatchCore |
| Metal Nut | `datasets/metal_nut` | 335 | 176 / 44 / 115 | 700×700 RGB | idem |
| Screw | `datasets/screw` | 480 | 256 / 64 / 160 | 1024×1024 L | idem; **MS02 sert PatchCore en `predictive_no_go`** |
| **Bolt, Washer** | — | — | **aucune donnée d'anomalie** | — | **aucun modèle** |

- Les poids servis par MS02 (`evidence/ms02-l09/models/*.pt`) ont leurs SHA-256 relevés dans l'inventaire (bottle 854dc5d0…, metal_nut e570b24b…, screw 2319989a…); ils ne sont pas modifiés.
- Les jeux de détection (Mendeley, Roboflow, MVTec Screws) n'ont **ni images « bonnes » ni défauts annotés**: ils ne peuvent entraîner aucun modèle d'anomalie. Bundle YOLO: Bolt 1 524+328, Nut 977+541, Screw 1 708+1 056, Washer 200+43 boîtes (train+validation).
- **« Nut » du détecteur ≠ Metal Nut MVTec**, et « Screw » ≠ MVTec Screw: le modèle d'anomalie couvre **une pièce précise**, pas une classe. Mesuré: sur 4 images d'entraînement Metal Nut et 2 Screw MVTec, le détecteur répond **« Bolt »** (écart de domaine): il ne déclenche donc jamais le routage Nut→metal_nut sur ces pièces.

## T2 — Licences, annotations, partitions, qualité (Pandera + DVC, réutilisation de MS03)
Les Gold, schémas Pandera et pointeurs DVC viennent de MS03 (L04/L06). Revérification en lecture seule dans l'image MS03 (`--network none`, dépôt monté en lecture seule):
- **Pandera** (schéma propre aux anomalies: étiquette ↔ défaut, aucun anormal en train/validation, un seul format d'image, SHA valides, licence constante): **PASS pour les 3 produits**.
- **Fichiers:** 292 + 335 + 480 images relues et hachées: 0 manquante, 0 SHA différent du Gold.
- **Fuite:** 0 SHA de fichier, 0 SHA de pixels et 0 groupe de doublons partagés entre train/validation et test (3 produits).
- **DVC 3.67.1:** version Gold = version du `release.json` et pointeur `gold.dvc` cohérent (Metal Nut, Screw); Bottle utilise le registre L04 historique (pointeurs `.dvc` présents).
- **Licence:** les 3 `license.txt` ont le même SHA-256 (CC BY-NC-SA 4.0). **Usage non commercial et ShareAlike**; la redistribution des poids dérivés reste non confirmée (demande MVTec non envoyée).
- **Statut historique du test:** Bottle `confirmed_not_used`; Metal Nut et Screw `unknown`.
- **Limite:** les 160 images de test Screw ont déjà été évaluées (L08); elles ne sont plus aveugles pour ce modèle.

## T3 — Pourquoi Screw est mauvais (`tools/screw_diagnosis.py`, scores L08 enregistrés, aucun modèle ni image rouverts)
PatchCore Screw (L08): AUROC 0,894, rappel 0,555, FPR 0, 66/41/0/53. Seuil figé 2,042 (quantile 0,95 des normaux de validation).
- **Le seuil est au-dessus de tous les bons du test** (max des bons 2,037, seuil 2,042): zéro fausse alerte, mais 53 défauts manqués. 44 des 53 manqués ont un score supérieur à la médiane des bons et 17 au-dessus de leur 95ᵉ centile: **la séparation est étroite, pas absente**.
- **Deux mécanismes distincts selon le défaut:**
  | Défaut | n | Rappel au seuil | AUROC vs bons | Lecture |
  |---|---|---|---|---|
  | thread_side | 23 | 0,30 | 0,77 | classement faible |
  | manipulated_front | 24 | 0,38 | 0,83 | classement faible |
  | scratch_head | 24 | 0,63 | 0,94 | bon classement, seuil trop haut |
  | thread_top | 23 | 0,65 | 0,97 | bon classement, seuil trop haut |
  | scratch_neck | 25 | 0,80 | 0,95 | bon classement |
- **Taille des défauts:** surface médiane 0,1 à 0,5 % de l'image (1 024 px). Rappel selon le tercile de surface: petit 0,35, moyen 0,56, grand 0,75 (corrélation de Spearman surface/score 0,41). À 256 px (réduction ×4 par côté) un défaut fait ~10 à 17 px.
- **Hypothèses non testées** (à vérifier par les expériences, pas des conclusions): résolution d'entrée trop basse, orientations arbitraires de la vis mal couvertes par la banque mémoire, coreset trop épars (0,5 %), backbone ResNet-18 léger, seuil calibré sans exemple de défaut.
- **Ce que l'analyse ne permet pas:** choisir un seuil ou un modèle sur cette cohorte (déjà exposée). Remédiation et protocole: `experiments/l15c3/screw_remediation.json` (T6).
- La restriction `human_review_required` / `predictive_no_go` pour Screw **reste inchangée**.

## T4 — Routage YOLO → modèles d'anomalies (`src/ms02_vision/routing.py`)
Principe: le détecteur propose, une **politique versionnée** (`l15c3-1`) dispose, et **l'abstention est l'état par défaut**. Chaque boîte reçoit `analyze` ou `abstain` avec une raison; garde-fous dans cet ordre:
1. classe inconnue → `unknown_detector_class`; confiance < 0,5 → `low_detection_confidence`; boîte < 64 px → `crop_too_small`;
2. **Bolt, Washer → `no_anomaly_model`** (aucune donnée ni modèle);
3. **Nut → metal_nut, Screw → screw n'existent que si l'opérateur déclare le produit** (`part_identity_unconfirmed` sinon; `declared_product_mismatch` si différent): une classe du détecteur ne prouve pas que la pièce est celle sur laquelle le modèle a été entraîné;
4. modèle indisponible → `model_unavailable`; qualification ≠ `experimental_candidate` (donc **Screw `predictive_no_go`**) → `model_not_qualified`;
5. **cadrage** (`framing_*`): voir ci-dessous; plus de 8 objets → `too_many_objects`;
6. erreur du modèle → `analysis_failed` (abstention, jamais une supposition).
Sortie par boîte: `abstained`, `human_review_required`, `anomaly_suspected` ou `no_anomaly_signal_experimental`. **Il n'existe aucun état « conforme »**; les réponses inconnues deviennent `human_review_required`.

**Mesure décisive sur le cadrage** (`tools/framing_probe.py`, images d'entraînement *bonnes* uniquement): les modèles PatchCore sont entraînés sur l'image entière.
| Produit | image entière | recadrage 90 % | recadrage 70 % | recadrage 50 % |
|---|---|---|---|---|
| Metal Nut (8 images) | 0 alerte | 5 alertes | 8 alertes | 8 alertes |
| Bottle (6 images) | 0 alerte | 6 alertes | 6 alertes | 6 alertes |
Recadrer sur la boîte du détecteur fait **crier au défaut sur des pièces bonnes**. La politique impose donc l'**image entière**, et seulement s'il y a exactement **un** objet confiant qui occupe au moins 10 % de l'image (sinon `framing_mismatch_multiple_objects` / `framing_mismatch_object_too_small`). Le recadrage n'est possible que par une politique explicite pour un modèle qualifié sur recadrages (aucun aujourd'hui).
Conséquence: le routage sert surtout de **porte** (qualification, identité de la pièce, nombre d'objets, cadrage), pas d'extracteur de régions. Une vraie inspection par pièce dans une scène à plusieurs objets exige des modèles entraînés sur des recadrages (jeux webcam futurs).

## T5 — PatchCore, PaDiM, EfficientAD (L07 entraînement CPU, L08 test officiel)
| Modèle | AUROC macro | Rappel macro | FPR macro | AUROC Screw | Latence p50/p95 | Ajustement | Mémoire de pointe | Taille |
|---|---|---|---|---|---|---|---|---|
| kNN (baseline image) | 0,625 | 0,526 | 0,157 | 0,214 | 54 / 91 ms | 5–6 s | ~0,24 Go | 2–3,5 Mo |
| PaDiM | 0,836 | 0,545 | 0,055 | 0,618 | 156 / 237 ms | 18–26 s | ~1,1–1,2 Go | 28,5 Mo |
| **PatchCore** | **0,963** | **0,844** | 0,048 | **0,894** | 160 / 254 ms | 91–197 s | ~1,6–2,1 Go | 12,5–13,2 Mo |
| EfficientAD | **non évalué** | — | — | — | — | **non mesuré** | — | — |
- PatchCore domine PaDiM et kNN sur les trois produits (Bottle 1,000, Metal Nut 0,994, Screw 0,894); seul Screw reste sous les objectifs (rappel 0,555).
- **EfficientAD** est différé depuis L07: il exige l'archive auxiliaire officielle (1 557 161 267 octets) et les poids du « teacher », absents. Je ne les ai pas téléchargés. **Aucune durée d'entraînement CPU n'a été mesurée**: je n'en annonce pas. Étape proposée (sur approbation): un essai de 20 pas pour mesurer la vitesse avant toute décision.
- Comparaisons faites sur le même protocole (L08 gelé, cohorte officielle, mêmes seuils: AUROC ≥ 0,90, rappel ≥ 0,90, FPR ≤ 0,10, P95 ≤ 2 s). Pas de nouvelle mesure ici.

## T6 — Configurations d'entraînement et d'évaluation (non lancées)
- `experiments/l15c3/screw_remediation.json`: expériences E0 à E7 (rotation/flip du banc, résolution 384/512, coreset 5 %, wide_resnet50_2, combinaison, PaDiM, EfficientAD en essai), politique de seuil préenregistrée, règle de sélection, règles d'abandon (p95 > 2 s, > 8 Go, > 3 600 s), règle d'arrêt (si E1–E3 n'apportent pas ≥ 0,03 d'AUROC sur DEV, le goulot est l'acquisition, pas le modèle), budget CPU proposé 4 h.
- `experiments/l15c3/screw_dev_confirm_split.json` (`tools/screw_split.py`, graine 42, depuis le Gold, groupes intacts): **DEV 82 images (61 anormales, 21 bonnes)**, **CONFIRM 78 (58 anormales, 20 bonnes)**. Découpage **a posteriori et déclaré**: les deux moitiés ont été notées par le modèle gelé en L08; elles servent à choisir sur DEV puis regarder CONFIRM une seule fois, pas à qualifier.
- **Suivi MLflow:** l'analyse de cette phase est déjà tracée (expérience `4` `l15c3-anomaly-specialisation`, run `aa9f8d0c5d8e44ddb3df6065072835ca`); les futures expériences utiliseront `l15c3-screw-remediation`, étiquettes `stage=exploratory`, `promotion=none`, `qualification=false`, paramètres, version Gold, SHA du découpage, SHA du modèle, durées, mémoire, métriques par type de défaut et par tercile de surface; exécution par le worker L07 et les métriques L08 réutilisés (adaptation nécessaire pour les rotations et la taille d'entrée, à écrire après approbation).
- **Coûts:** base mesurée L07 (Screw: ajustement 197 s, p50 150 ms, 2,06 Go à 256 px). L'extrapolation à 384/512 px et au banc augmenté est une **hypothèse** (proportionnelle aux pixels et au facteur d'augmentation); le risque principal est la mémoire à 512 px: sonde sur 1 image d'abord.
- **Qualification finale** de tout Screw amélioré: **uniquement** sur une cohorte physique indépendante (plusieurs lots, dates, postes, angles; groupes par pièce), relue par des humains indépendants. Aucune qualification ne sort de ces expériences.

## T7 — Routage développé et testé en isolé
- **API** (opt-in avec le détecteur, absente sinon): `POST /v1/routings?declared_product=<produit>&confidence=`, même JWT/RBAC (`inspections:create`) et mêmes limites que `/v1/detections`; réponse avec `conformity_claimed: false`, `scope: experimental_signal_only`, statut du détecteur non promu.
- **Tests:** `tests/test_routing.py` (6 tests: garde-fous un par un, qualification, cadrage, recadrage seulement par politique, aucune formulation « conforme » dans les réponses, erreur modèle → abstention, trop d'objets, endpoint 401/422/404) + détecteur + `test_vision` + `test_registry_models`: **31 passés** dans l'image `:net8`; Ruff propre.
- **Essai réel isolé** (`tools/routing_isolated_check.py`: conteneur sans réseau, vrai détecteur OpenVINO, vrais modèles gelés, images d'entraînement et pack de simulation): 12 cas, tous HTTP 200, **0 affirmation de conformité**, **tous abstenus** (`no_anomaly_model`, `model_not_qualified`, `crop_too_small`, `low_detection_confidence`) — le détecteur voit « Bolt » sur les pièces MVTec. La branche d'analyse a été exercée avec les vrais modèles par des boîtes placées à la main (images d'entraînement, plomberie): Metal Nut déclaré → `no_anomaly_signal_experimental` (score 2,139 < seuil 2,342), produit déclaré incohérent → abstention, Screw → `model_not_qualified`.
- **Non déployé** dans la pile principale (qui sert toujours `net8` de L15C.2D sans `/v1/routings`); le déploiement demandera de reconstruire MS02.

## Limites
Les modèles d'anomalie ne couvrent que trois pièces MVTec précises; aucune donnée d'anomalie pour Bolt/Washer; le test officiel Screw est exposé; la 3ᵉ licence (NC-SA) interdit tout usage commercial et la redistribution des poids n'est pas établie; EfficientAD non évalué; les coûts d'extrapolation sont des hypothèses; le routage n'a pas été essayé sur une scène réelle de pièces de fixation.

## Décisions pour vous (avant tout entraînement)
1. Approuver (ou ajuster) la liste d'expériences E1–E5 et le budget de 4 h CPU; libérer ≥ 8 Go de RAM au moment de lancer.
2. Autoriser le téléchargement des poids wide_resnet50_2 (E4, ~0,14 Go)? Autoriser l'archive EfficientAD (1,56 Go) + poids du teacher pour un essai de 20 pas (E7)?
3. Accepter le découpage DEV/CONFIRM a posteriori comme cadre **exploratoire**, en sachant que la qualification exige une cohorte physique indépendante.
4. Activer `/v1/routings` dans la pile (reconstruction de MS02 `net9`) ou le garder en code seulement?
5. Collecter un jeu **Screw** réel (pièces vues par la même caméra que les images d'entraînement) et des jeux « bons » pour Bolt/Washer si l'on veut des modèles d'anomalie pour ces classes.
