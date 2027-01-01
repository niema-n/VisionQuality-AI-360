# L15C.3C - Datasets d'anomalies Bolt, Washer, Screw: licences et pertinence (T4)

Licences lues sur les sources officielles le 2026-12-27 (copies dans `docs/refactoring/l15c3c/`). Une licence permissive établit le droit d'utiliser et de modifier; elle n'établit pas la propriété des images sous-jacentes (la CC BY 4.0 le précise elle-même).

| Source | Licence (source) | Utilisation académique locale | Redistribution | Pertinence | Décision |
|---|---|---|---|---|---|
| Edge Impulse "Visual Anomaly Detection - Flat washers" (464 images, 512x512, 1 rondelle, 2 fonds; train 273 normales, test 88 normales + 103 anomalies) | **conflit**: BSD-3-Clause-Clear (page docs actuelle) contre Apache-2.0 (page Studio du projet 497653). Les deux sont permissives | oui | oui avec conservation de l'avis de licence et de la citation; le conflit reste à noter | seul jeu d'anomalies **Washer** trouvé, mais étroit: un seul type de rondelle, aucune typologie de défaut (étiquette unique `anomaly`), capture de laboratoire | **téléchargé** (37 Mo, ZIP public du CDN, SHA-256 `4a9c9b8b...`), `datasets/external/edge_impulse_flat_washers_497653/`; pas d'entraînement |
| Mendeley M2 screw defect (`2y6mcsyrpy`, DOI 10.17632/2y6mcsyrpy.2, Univ. Airlangga) | **CC BY 4.0** (API publique Mendeley) | oui, avec attribution | oui, avec attribution et indication des modifications | vis M2 réelles, Body/Head, OK/NG (5 536 images, train 1 000 OK + 1 000 NG par région): **seule source indépendante de MVTec pour Screw**; domaine différent (autres vis, autre caméra) | **non téléchargé**: 2 archives RAR, 4,01 Go au total, indivisibles; pas un téléchargement ciblé. Décision du propriétaire |
| Mendeley SDNET 2025 (`cxnj6cp4rb`, DOI 10.17632/cxnj6cp4rb.1) | **CC BY 4.0** (API publique) | oui, avec attribution | oui, avec attribution | boulons et écrous de charpentes en acier, photos de téléphone à 30 cm-2 m, défauts de structure (manquants, desserrés, corrodés): détection supervisée sur le terrain, pas de conformité d'une pièce isolée | **non téléchargé** (3,04 Go): pertinence faible pour Bolt/Nut au sens du projet |
| MVTec AD Screw (déjà utilisé) | CC BY-NC-SA 4.0 | oui, non commercial | ShareAlike, non commercial | source des modèles gelés et d'E2a | inchangé; demande MVTec toujours non envoyée |

Aucun jeu d'anomalies Bolt n'a été trouvé: Bolt reste sans modèle d'anomalie et sans aucun routage vers l'analyse.
Pour Washer, le jeu Edge Impulse permettrait un essai exploratoire, pas une qualification (une seule pièce, un seul laboratoire, pas de types de défauts).

## Pipeline de qualité et partitions (T5)
`tools/anomaly_dataset_gate.py` (image MS03: Pandas, Pandera, PyArrow, Pillow), tests `tests/test_anomaly_dataset_gate.py` (5 passent).
- Manifeste Gold: SHA-256 de chaque image, dimensions, fond (blanc ou texturé sombre), groupe de quasi-doublons (dHash 256 bits, distance de Hamming <= 8 %), licence, source.
- Schéma Pandera: aucune image anormale en train ou validation, TEST = l'ensemble officiel `testing`, hashes uniques, aucun groupe de doublons sur deux partitions utilisées. Un premier essai a **échoué** sur un cas réel (2 images d'entraînement quasi dupliquées d'images de test): elles sont maintenant mises en **quarantaine**.
- Partitions par groupe, graine 42, stratifiées par fond: **train 217**, **validation 54**, **test 191** (88 normales + 103 anomalies), quarantaine 2. Aucun recouvrement de groupe, aucun doublon exact.
- DVC (image `vq360-ms03-dvc:net7`, remote local `../VisionQuality-AI-DVC/l15c3c-remote`): pointeur `gold.dvc` (md5 `c8deacfd...`), `dvc push` et `dvc status -c` synchronisés.
- Limites: les métadonnées ne séparent pas les sessions de capture; le fond est déduit de la luminosité moyenne.
