# 3. Pipelines de Data Engineering (MS03)

Service : `services/ms03-data-engineering`. Outils en ligne de commande : `ms03-audit`, `ms03-pipeline`, `ms03-gold`, `ms03-persistence`, `dvc-tool`. Protocole scientifique : `services/ms03-data-engineering/docs/scientific-protocol.md` et `services/ms03-data-engineering/docs/gold-consumption.md`. Qualification du parcours complet : `docs/refactoring/l16-5-report.md`.

## Chaîne de traitement

| Étape | Outil | Ce qui est fait | Contrôles |
|---|---|---|---|
| Audit | `ms03-audit` | inventaire des fichiers, images, masques, formats | erreurs de lecture, masques incohérents avec l'image, aire d'anomalie déclarée |
| Bronze | `ms03-pipeline` | manifestes Parquet des fichiers sources (`bronze/files.parquet`, `bronze/manifest.parquet`) avec identité et empreintes | SHA-256 de chaque fichier, identité du lot |
| Silver | `ms03-pipeline` | manifeste Silver validé par **Pandera**, avec `provenance.json` et `quality.json` | schémas Pandera, quarantaine des éléments invalides (0 sur le jeu synthétique) |
| Gold | `ms03-gold` | partitions scientifiques `train / validation / test` sans fuite | doublons exacts et perceptuels, groupes intacts, graine fixe |
| Publication | `ms03-persistence` | versions, publications et références d'objets dans PostgreSQL, objets dans MinIO | idempotence, empreintes SHA-256, lignage Gold → Silver |
| Registre DVC | `dvc-tool` | remote local des objets | restauration octet pour octet |

Les versions sont adressées par contenu : rejouer `ms03-pipeline` ou `ms03-gold` renvoie `reused` avec la même version.

## Partitions Gold (protocole scientifique 1.0)

- Le découpage officiel de MVTec AD est conservé dans `original_split` ; seules les images normales du train officiel participent au découpage seedé (graine 42, 20 % de validation).
- Bottle : 167 images de train, 42 de validation, 83 de test officiel (sous-ensemble primaire séparé). Metal Nut et Screw appliquent le même calcul indépendamment ; les tests officiels comptent 115 (Metal Nut) et 160 (Screw) images.
- **Doublons :** SHA-256 des fichiers encodés, SHA-256 des pixels décodés, et empreinte perceptuelle `dHash` 256 bits (distance de Hamming ≤ 8) confirmée par comparaison de miniatures 64×64 (écart moyen ≤ 1). Les groupes de doublons ne sont jamais séparés entre partitions.

## Publication et catalogue

- `GET /api/v1/catalogue` lit la table `datasets`, alimentée seulement par une publication réussie ; un catalogue vide n'est pas une panne (cause documentée dans `l16-5-report.md`).
- Les jeux sont publiés en trois publications par version (`bronze`, `silver`, `gold`), avec `parent_version` pour le lignage.
- La publication depuis le portail (Data Studio) passe par `ms03-publisher`, service HTTPS optionnel : `L15C_PUBLISHER=on python services/visionquality-frontend/deploy/l15c_stack.py up`. Réservée aux rôles `data_engineer` et `admin`.

## Qualification du parcours (jeu synthétique)

Jeu `synthetic-disc` (`services/ms03-data-engineering/tools/synthetic_dataset.py`) : 60 images PNG 64×64 et 10 masques, licence **CC0-1.0**, **sans valeur scientifique**, créé uniquement pour qualifier la chaîne.

| Étape | Résultat mesuré (pile isolée, `l16-5`) |
|---|---|
| Audit | PASS, 60 images, 10 masques valides |
| Silver | publié, 71 fichiers source, 0 quarantaine |
| Gold | publié : 32 train, 8 validation, 20 test |
| Publication | 85 références, 83 objets uniques envoyés |
| Catalogue | 1 jeu, 2 versions, 3 publications PASS, lignage Gold → Silver |
| Idempotence | seconde publication : même opération, 0 objet renvoyé |
| Restauration DVC | remote de 175 objets ; source 71/71, Bronze/Silver 7/7, Gold 9/9 identiques octet pour octet |
| RBAC | publication refusée aux rôles non autorisés |

## Jeux de données du projet et statut

| Jeu | Usage | Licence | Statut |
|---|---|---|---|
| MVTec AD (Bottle, Metal Nut, Screw) | entraînement et évaluation PatchCore ; classes Nut et Screw du détecteur | CC BY-NC-SA 4.0 | **non redistribué** ; poids dérivés : redistribution non établie (demande préparée à MVTec, sans réponse) |
| Mendeley Bolts | classe Bolt du détecteur | CC BY 4.0 | utilisé |
| Roboflow Mechanical Fasteners | classe Washer du détecteur | CC BY 4.0 (déclarée par le déposant) | utilisé ; une seule source |
| Edge Impulse « Flat washers » | anomalies Washer | conflit de licence documenté (BSD-3-Clause-Clear ou Apache-2.0) | `TRAINING_ALLOWED_LOCAL_ACADEMIC`, redistribution non établie |
| `ARG_FIXINGS_3` | — | — | en quarantaine |
| `synthetic-disc` | qualification de la chaîne | CC0-1.0 | livrable |

Détail : `docs/l15c1-resume-decisions.md`, `docs/l15c3c-datasets-licences.md`, `artifacts/manifest.json`, `docs/refactoring/models-and-redistribution.md`.

## Jeu du détecteur de pièces (YOLO26n)

Bundle de 2 809 images avec taxonomie Bolt / Nut / Screw / Washer, partitions groupées par source physique et provenance, sans fuite. Liste d'entraînement de 2 521 entrées (Washer sur-échantillonné de 200 à 378 par répétition, **train seul**), validation de 496 images inchangée. Convention Bolt/Screw « v2 » (boulon à tête hexagonale = Bolt, même entièrement fileté) adoptée comme convention opérationnelle, pas comme définition mécanique. Revue Bolt/Screw par IA, explicitement non indépendante. Sources : `docs/l15c-taxonomy-rules.md`, `docs/l15c1-closure.md`.
