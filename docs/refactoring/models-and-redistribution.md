# Models needed by the demonstration profile, rights and retrieval

## Inventory (CPU demo profile: MS02 serving three experimental models)

| File | Size | SHA-256 | Origin |
|---|---|---|---|
| `bottle.pt` | 12 499 014 B | `854dc5d088a6b49132576ec9d3caa614cc70ca1eab7ed77c84ae66ba470f170d` | PatchCore trained on MVTec AD Bottle (L07 run `cac7f008…`) |
| `metal_nut.pt` | 12 569 670 B | `e570b24b2e46b87cbb29bde62ed14c52e15fbdafb586bbce7018e3c0c4c77e57` | PatchCore trained on MVTec AD Metal Nut (run `276230bc…`) |
| `screw.pt` | 13 197 894 B | `2319989ab2030bfed82f3775e8fc8f498f08ddf903ad173ec1e8e4b233a49c08` | PatchCore trained on MVTec AD Screw (run `8f7d42ef…`), diagnostic only |
| `frozen-l08.json` | 24 389 B | `61544055326a6d967bd94a12826062593adfe68102566a4b49e8651acde9d619` | frozen manifest; its hash is pinned in `prepare_models.py` (`FROZEN_SHA256`) and checked by MS02 at start |

The backbone for training and evaluation is torchvision ResNet-18 (`resnet18-f37072fd`, SHA-256 `f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec`, pinned in the frozen configuration); it is not needed to serve the three models.

MS02 refuses any file whose SHA-256 differs from the manifest (HTTP 503 `model_unavailable`, verified in the isolated qualification with invalid models).

## Redistribution rights: NOT established, so the weights are not published

- The weights are trained on MVTec AD images. **Corrected 2026-12-25:** the official MVTec AD page states that the data is released under CC BY-NC-SA 4.0 (no commercial use) and asks to contact MVTec when unsure about the non-commercial clause. Whether a trained PatchCore memory bank (which stores image feature patches) is an adaptation that must be shared alike under the same licence, and whether academic delivery to a professor is a permitted non-commercial share, is **not established** and is part of the written request (`mvtec-permission-request.md`).
- Decision taken here: **no weight file is added to Git, to a release, or to any shared location.** They stay in the git-ignored `evidence/` tree.

## Reproducible retrieval (to implement in the deployment phase, once rights are cleared)

1. The owner decides how the three files are delivered (private transfer, or a release asset if the licence allows).
2. The recipient places them in `evidence/ms02-l09/models/`.
3. `sha256sum -c` against the table above (a `SHA256SUMS` file can be generated from this table) before starting; MS02 repeats the check at start-up.
4. Alternative without redistribution: the recipient downloads MVTec AD from the publisher after accepting its licence, then rebuilds the models with the documented L07 procedure; the result must match the SHA-256 values (training is deterministic only on the same environment, so a mismatch would need a new qualification, not an automatic acceptance).

## DEP.1B : droits vérifiés et stratégie de livraison (2026-12-25)

Principe : aucune licence n'est tenue pour validée sur une supposition. « Vérifié » = lu sur une source officielle ; « non confirmé » = indice indirect seulement. Aucun fichier n'a été transféré, publié ni entraîné.

### Ce que contiennent les artefacts

| Artefact | Contenu réel (inspecté) | Origine des données |
|---|---|---|
| `bottle.pt`, `metal_nut.pt`, `screw.pt` (≈ 12,5 Mo chacun) | état d'un PatchCore Anomalib 2.9.0 : banque de mémoire de caractéristiques d'images d'entraînement **et** poids ResNet-18 ImageNet intégrés | images d'entraînement MVTec AD (Bottle, Metal Nut, Screw) ; backbone torchvision pré-entraîné sur ImageNet |
| `frozen-l08.json` | descriptions des exécutions gelées (empreintes, seuils, versions des jeux) | nos métadonnées |
| graine MS04 : `tracking.tgz` (118 Ko) | base MLflow : expériences, paramètres, versions enregistrées ; contient le mot « secret » dans au moins un champ (à examiner) | nos métadonnées, références aux exécutions MVTec |
| `artifacts.tgz` (380 Mo) | 328 fichiers : 16 poids `.pt` (253 Mo), cartes d'anomalie `.npy` (187 Mo), 43 PNG dont des **images d'exemples du jeu de test MVTec**, 230 JSON dont 4 `isolation.json` contenant **un chemin local personnel** (`C:/Users/<utilisateur>/Projects/…`), 19 journaux | MVTec AD + produits de qualification **synthétiques** (`qa_l15_*`, `ceramic_cap` : images générées, licence déclarée CC0-1.0/« fixture synthétique ») |
| `governance.tgz` (15 Ko) | registre d'approbations et de déploiements avec identifiants d'acteurs | nos métadonnées |

### Sources de licence

| Élément | Constat | Statut |
|---|---|---|
| MVTec AD (jeu) | **vérifié sur la page officielle le 2026-12-25** : CC BY-NC-SA 4.0 (usage non commercial interdit, attribution, partage dans les mêmes conditions) ; en cas de doute sur la clause non commerciale, MVTec demande de le contacter | licence **vérifiée** ; statut des poids dérivés (adaptation ?) et transmission au professeur **non confirmés** |
| Poids PatchCore et banque de mémoire | dérivés d'images MVTec ; la banque de mémoire contient des descripteurs d'images d'entraînement ; qualification juridique (adaptation ou non) **non tranchée** | non établi |
| ResNet-18 torchvision (ImageNet) | pas de licence officielle trouvée pour les poids : code BSD-3, mais ImageNet comporte une condition de recherche non commerciale ; discussion publique non concluante | non établi |
| Anomalib 2.9.0 | Apache-2.0 (code) ; ne régit pas les poids produits | vérifié (déjà dans `NOTICE`) |
| Qwen3-VL 2B Instruct (Ollama) | Apache-2.0 (page de la bibliothèque Ollama et dépôt amont) | vérifié |
| Produits synthétiques `qa_l15_*`, `ceramic_cap` | images générées par notre code ; mais leurs `.pt` embarquent le backbone ImageNet ci-dessus | partiellement établi |

### Droits : utiliser, modifier, redistribuer, transmettre au professeur

- **Utiliser** pour la recherche académique non commerciale : cohérent avec la mention de MVTec (usage non commercial). 
- **Modifier** (ré-entraîner, convertir) : non évalué ; interdit pendant ces phases.
- **Redistribuer publiquement** (dépôt GitHub, Hugging Face, release) : **non autorisé tant que MVTec n'a pas confirmé par écrit** les conditions ; ne jamais le faire.
- **Transmission privée académique au professeur** : probablement compatible avec un usage non commercial, mais **pas vérifié** ; à confirmer auprès de MVTec (formulaire de contact de leur site) avant tout transfert. Si la licence est bien CC BY-NC-SA 4.0, la partager non commercialement exige attribution, lien vers la licence et le même régime pour les adaptations.
- **Graine MS04** : ne pas livrer en l'état : chemins personnels, exemples d'images du test MVTec, identifiants d'acteurs, champ « secret » non examiné.

### Stratégie proposée (à décider par le propriétaire)

1. **Option A (recommandée)** : écrire à MVTec (usage académique, transmission privée d'un modèle dérivé à un enseignant) ; en attendant, ne rien transférer. Avec réponse positive : livrer hors Git, par canal privé, les 3 poids + manifeste figé + graine MS04 **assainie** (suppression des chemins personnels et des PNG d'exemples MVTec, relecture du champ « secret ») avec empreintes du manifeste.
2. **Option B** : le professeur télécharge MVTec AD lui-même (il accepte la licence) et reconstruit les modèles avec la procédure L07 documentée ; exige un entraînement, donc une autorisation distincte et une nouvelle qualification (les empreintes changeront).
3. **Option C (plateforme sans inférence réelle)** : `start --allow-missing-artifacts` (authentification, portail, RBAC, passerelle), clairement étiqueté comme sans inférence.
4. **Option D (démonstration d'inférence licite sans MVTec)** : graine **synthétique seule** (produits `qa_l15_*`/`ceramic_cap`, déjà entraînés, aucun nouvel entraînement) ; elle exige (a) un registre MLflow/gouvernance reconstruit sans les entrées MVTec et (b) la clarification de la licence du backbone ImageNet embarqué, et exécuterait MS02 en mode `MS04_QUALIFICATION` réservé aux produits de qualification : à concevoir, non faite.

Aucun artefact n'est considéré redistribuable avant la réponse de MVTec et la clarification du backbone ; `artifacts/manifest.json` porte désormais ces avertissements.
