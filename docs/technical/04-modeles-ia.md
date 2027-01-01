# 4. Modèles d'IA

Aucun modèle n'est promu en production. Tous les résultats ci-dessous sont **exploratoires** ; les validations indépendantes (pièces physiques, revue humaine indépendante) n'ont pas eu lieu. Aucun modèle ne déclare une pièce conforme (`conformity_claimed` est toujours faux).

## 4.1 Détection d'anomalies : PatchCore, PaDiM et référence de base (L07, L08)

- **Bibliothèque :** Anomalib 2.9.0 (Apache-2.0), externe et figée. Backbone ResNet-18 (poids TorchVision `resnet18-f37072fd.pth`, SHA-256 contrôlé), PatchCore sur les couches 2 et 3, ratio de coreset 0,005. Prétraitement : redimensionnement 256×256.
- **Données :** MVTec AD, produits Bottle, Metal Nut et Screw, partitions Gold (chapitre 3). Seuils d'image et de pixel gelés avant toute ouverture du test (`frozen-l08.json`).
- **Protocole d'évaluation :** `services/ms04-ml-lifecycle/docs/l08-evaluation.md` (AUROC, AP, rappel, précision, FPR avec intervalles de Wilson, AUROC/AP par bootstrap de 2 000 réplicats, graine 42, AUPRO, Dice et IoU de pixels, latence CPU).
- **Résultats sur le test officiel** (`evidence/ms04-l08/results.json`, non redistribué) :

| Produit | Modèle | AUROC | Rappel | FPR | Latence p95 (ms) | Images |
|---|---|---|---|---|---|---|
| Bottle | Référence image | 0,967 | 0,952 | 0,150 | 92 | 83 |
| Bottle | PaDiM | 0,981 | 0,889 | 0,050 | 242 | 83 |
| Bottle | **PatchCore** | **1,000** | **1,000** | **0,100** | 286 | 83 |
| Metal Nut | Référence image | 0,693 | 0,591 | 0,273 | 91 | 115 |
| Metal Nut | PaDiM | 0,909 | 0,677 | 0,091 | 236 | 115 |
| Metal Nut | **PatchCore** | **0,994** | **0,978** | **0,045** | 278 | 115 |
| Screw | Référence image | 0,214 | 0,034 | 0,049 | 91 | 160 |
| Screw | PaDiM | 0,618 | 0,067 | 0,024 | 233 | 160 |
| Screw | **PatchCore** | **0,894** | **0,555** | **0,000** | 197 | 160 |

- **Statuts de qualification (MS02/MS04) :** Bottle et Metal Nut PatchCore = `experimental_candidate` (cibles indicatives AUROC ≥ 0,90, rappel ≥ 0,90, FPR ≤ 0,10, p95 ≤ 2 s ; aucune confirmation indépendante). **Screw = `predictive_no_go` / `human_review_required`** : rappel 0,555, les faux négatifs couvrent les cinq types de défauts.
- **Exposition historique :** le statut « aveugle » du test reste inconnu ; le sous-ensemble primaire ne l'établit pas.

## 4.2 Remédiation expérimentale de Screw (L15C.3B) — NO-GO scientifique maintenu

Protocole préenregistré (`experiments/l15c3/screw_remediation.json`), découpage DEV/CONFIRM **a posteriori** (82/78 images, graine 42). Seuil gelé `val_q95` calibré sur 64 images bonnes de validation.

| Expérience | Statut | AUROC (DEV) | Rappel (DEV) |
|---|---|---|---|
| E0 PatchCore L08 gelé | référence | 0,864 | 0,557 |
| E2a — taille d'entrée 384 | réussie | **0,985** | **0,934** |
| E4 Wide ResNet50-2 | réussie, écartée (p95 3 484 ms > 2 000) | 0,875 | 0,525 |
| E5 combinaison | identique à E2a, plus lente | 0,985 | 0,934 |
| E1, E2b, E3 | **échec mémoire** (plafond 7 Gio), consigné, non relancé | — | — |

Évaluation CONFIRM unique (78 images) : E2a AUROC 0,999, rappel 0,862 (50/58), 0 fausse alerte sur 20 bonnes. Points faibles : `thread_side` 0,73 et `manipulated_front` 0,67. Limites : les 160 images avaient été vues par le modèle gelé (pas de cohorte indépendante), un seul jeu de laboratoire, aucune pièce physique. **Aucun modèle promu ni déployé** ; E2a n'est qu'un candidat expérimental non promouvable. Détail : `docs/l15c3b-screw-remediation.md`.

## 4.3 Anomalies Washer (L15C.3D) — NO-GO exploratoire et scientifique

Protocole préenregistré `experiments/l15c3d/washer_comparison.json`, verrou écrit avant l'ouverture du test. Données : Edge Impulse Flat washers (train 217, validation 54, test officiel 191 = 88 normales + 103 anomalies).

| | C1 PatchCore 256 (verrouillé) | C2 PaDiM 256 | C3 kNN 256 |
|---|---|---|---|
| AUROC | **0,828** | 0,595 | 0,660 |
| Rappel | 0,767 | 0,068 | 0,078 |
| Fausses alertes | 0,318 (28/88) | 0,068 | 0,057 |
| Latence p50 / p95 | 116 / 258 ms | 116 / 252 ms | 18 / 32 ms |

La cible préenregistrée (AUROC ≥ 0,90, rappel ≥ 0,70, FPR ≤ 0,10) est manquée. Le seuil ne se transfère pas de la validation au test (FPR 0,073 sur fond sombre, 0,727 sur fond blanc). PatchCore 384 (C4) n'a pas été lancé. Détail : `docs/l15c3d-washer-results.md`.

## 4.4 Détecteur de pièces YOLO26n (L15C.2) — exploratoire, non promu

- **Tâche :** détecter Bolt, Nut, Screw, Washer. Dit « un objet de cette classe est probablement ici » ; **ne dit rien de la qualité**.
- **Entraînement :** 10 époques, CPU, imgsz 416, batch 4, graine 42, 11 311 s (3 h 08, budget 6 h) ; MLflow expérience `2`, run `99cdf78d3b3e46a39d0948737cebc81b`. Dépasser 10 époques exigerait un nouveau calendrier et l'accord du propriétaire.
- **Résultats sur les 496 images de validation (`best.pt`) :**

| Classe | Précision | Rappel | mAP50 | mAP50-95 |
|---|---|---|---|---|
| Bolt | 0,826 | 0,802 | 0,816 | 0,524 |
| Nut | 0,990 | 0,996 | 0,996 | 0,824 |
| Screw | 0,959 | 0,942 | 0,973 | 0,687 |
| Washer | 0,987 | 1,000 | 1,000 | 0,792 |
| **Global** | 0,940 | 0,935 | 0,947 | 0,707 |

- **Biais mesurés :** Mendeley = 100 % Bolt, MVTec = Nut et Screw, Washer = une seule source ; la source révèle la classe, donc aucune confusion Bolt↔Screw n'est une preuve d'apprentissage de la règle v2. 54 des 55 faux négatifs Bolt viennent de Mendeley (31 boîtes très petites). Aucune image de caméra réelle n'a été évaluée.
- **Export OpenVINO FP32 :** mAP50 0,9484 (PyTorch 0,9466), 1 975 détections appariées sur 1 983, classes identiques, latence p50 78,8 ms contre 120,9 ms (PyTorch, machine chargée). INT8 **non réalisé** (NNCF non installé).
- **Licences :** Ultralytics et poids (préentraînés et affinés) AGPL-3.0, donc usage académique non commercial ; MS02 n'importe pas Ultralytics (NumPy + OpenVINO), ce qui ne change pas la nature dérivée des poids. Détail : `docs/l15c-yolo-license.md`, `docs/l15c2d-deployment.md`.
- **Déploiement :** MS02 `net8` puis suivantes, poids vérifiés par SHA-256 (`best.bin` `84726bc9…ff9ce`), retour arrière `L15C_DETECTOR=off`.

## 4.5 Routage avec abstention (L15C.3)

`services/ms02-computer-vision/src/ms02_vision/routing.py` applique une politique versionnée (`l15c3-1`) : une classe du détecteur n'est qu'un indice sur le type d'objet ; un modèle d'anomalie non qualifié ne parle pas. Résultats possibles : `abstained` (raisons `no_anomaly_model` pour Bolt et Washer, `part_identity_unconfirmed`, `declared_product_mismatch`, …) ou `no_anomaly_signal_experimental`, qui n'est **pas** une décision de conformité.

## 4.6 Qualité prédictive (L15ter) — NO-GO exploratoire et scientifique

Données **exclusivement synthétiques** (`promotable=false`) : voir le chapitre 6.

## Limites communes

Aucun test indépendant ; aucune pièce physique ; jeux de laboratoire ; revue Bolt/Screw par IA ; Washer mono-source ; plusieurs jeux sous licence non commerciale. Statut officiel de chaque modèle : [chapitre 8](08-catalogue-des-preuves.md).
