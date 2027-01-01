# L15ter.A/B - Préparation du Machine Learning prédictif (dataset, simulateur et protocole préenregistrés; AUCUN entraînement)

Périmètre: inventaire ciblé de MS01, MS03, MS04 et MS05, cible prédictive, risques, dataset temporel avec Pandas, Pandera et DVC, simulateur temporel strictement séparé, protocole préenregistré (split chronologique, baselines, Random Forest, XGBoost, LightGBM, métriques). Rien n'est entraîné, déployé, poussé ni promu. Pile principale en `net9`, 150 scores et 35 fichiers gelés inchangés.
Code: `ml/l15ter/` (schémas, caractéristiques, simulateur, construction, inventaire, protocole, 19 tests). Données (hors Git, versionnées par DVC): `datasets/ml/l15ter/` et `datasets/synthetic/l15ter/`.

## T1/T2 - Inventaire et quantification (instantanés SQLite en lecture seule du 2026-12-27)
| Source | Contenu exploitable | Quantité | Nature | Utilité prédictive |
|---|---|---|---|---|
| **MS01** inspections | score, décision, seuil, latence, descripteurs visuels, verdict humain | **222** inspections sur **3 jours** (97,7 % le 2026-12-26), bouteille 73, écrou métallique 74, vis 75 | images **réelles** de jeux de laboratoire (MVTec AD) passées par le portail et les scripts de qualification: **pas une ligne de production** | volume trop faible et concentré; la vis (`predictive_no_go`) ne porte aucun signal |
| MS01 revues humaines | verdicts `normal`, `defect` | **1** revue (1 verdict) | label humain réel | quasi nul |
| MS01 vidéo | sessions, pistes, événements | 21 sessions: **13 simulation**, **8 « physique non vérifiée »** (déclarées par le client, en fait des images de simulation), 87 événements | simulation | contexte seulement |
| **MS03** | 3 jeux d'images MVTec (bouteille, écrou métallique, vis), catalogue publié **vide** | 3 jeux, 0 version publiée | images, pas de série temporelle | substrat des modèles d'anomalie, pas de cible |
| **MS04** | MLflow: 5 expériences, 42 runs, 13 modèles enregistrés, 16 versions, 955 métriques | métadonnées d'entraînement | pas une série de qualité en production | aucune cible |
| **MS05** | copie de 222 enregistrements MS01, 1 946 rapports (KPI et performance), 7 alertes, 600 exécutions | dérivé de MS01 | **circulaire**: calculé avec les mêmes scores | contexte de surveillance, jamais une cible |
Par nature: réel de laboratoire 222; simulation vidéo 13; physique vérifié **0**; synthétique 0 avant le simulateur (3 jeux ensuite); labels humains réels **1**.

## T3 - Cible, horizon, faisabilité
- **Cible métier:** `degradation_next_24h` par (produit, heure t): « la prochaine fenêtre de 24 h contiendra-t-elle une dégradation de la qualité? ». **Observable** (`y_observable`): parmi les inspections créées dans (t, t+24 h] et revues par un humain avant t+24 h+72 h, taux de défauts confirmés >= **0,12** avec au moins 3 défauts, 15 revues et 20 inspections; sinon la ligne n'a pas de cible (jamais imputée). Cible d'**oracle** (`y_oracle`, vérité latente, simulation seulement), pour diagnostic.
- **Indépendance:** la cible vient de verdicts humains (ou de la vérité latente), jamais des drapeaux du modèle, des alertes ni des KPI de MS05 (circularité).
- **Faisabilité sur données réelles** (critères préenregistrés, **tous** requis): 2 000 inspections, 28 jours distincts, 200 verdicts, 1 500 lignes éligibles, 30 positifs par bloc, 2 produits à modèle qualifié, 50 % de provenance production. **Mesuré: 222, 3, 1, 0, 0, 2, 0 %**: seul le critère des deux produits est satisfait. **Verdict: NO-GO pour la modélisation sur données réelles**; seule la voie synthétique, étiquetée synthétique partout, est ouverte.

## T4 - Risques et parades
| Risque | Parade |
|---|---|
| Fuite temporelle (futur dans les caractéristiques) | fenêtres **fermées à droite** (t-W, t]; verdicts utilisés seulement si `verdict_known_at <= t`; références = les 14 jours **avant** la fenêtre courante; tests: modifier ou supprimer tout événement après t, ou tout verdict de la fenêtre cible, ne change **aucune** caractéristique à t |
| Fuite par le split | découpage **chronologique** sans mélange, 60/20/20, **embargo de 4 jours** (horizon 24 h + délai de revue 72 h); test lu une seule fois après un verrou |
| Circularité | cible issue d'humains ou de la vérité latente; KPI, alertes et dérive de MS05 exclus des caractéristiques et des cibles |
| Biais de sélection des revues (les cas incertains sont revus en priorité) | modélisé dans le simulateur; le jeu de contrôle montre un plancher de faux positifs de 4,9 %; rapporté avec la cible d'oracle |
| Déséquilibre | prévalence 14,6 % (campagne), 4,9 % (contrôle), 12 % (stress); métriques PR-AUC, MCC et Brier, poids de classes, seuil figé sur la validation |
| Dérive de nuisance prise pour une dégradation (éclairage) | scénarios de dérive d'acquisition qui élèvent les fausses alertes sans changer le taux réel de défauts (vérifié par test) |
| Circularité du simulateur (réglé sur le modèle) | paramètres **non ajustés** à MS01, jeu de contrôle sans dégradation, jeu de stress d'une autre graine; les résultats synthétiques ne valent jamais performance réelle |
| Mélange réel et synthétique | schéma Pandera: une seule `origin` par jeu, `provenance` cohérente, vérité latente absente des événements, sortie synthétique refusée hors d'un dossier `synthetic` |
| Vis `predictive_no_go` | exclue de la cible |

## T5 - Dataset temporel et caractéristiques (Pandas, Pandera, DVC)
`ml/l15ter/schemas.py` (événements, vérité, panneau), `features.py` (panneau horaire par produit: **31 caractéristiques** en 5 groupes: volume, signal du modèle, acquisition, retour humain, calendrier; ablations prévues), `real.py` (événements réels depuis un instantané de MS01, provenance `ms01_lab_dataset_not_production`), `build.py` (validation, panneau, découpage, Parquet, manifestes SHA-256). Panneau réel: 46 lignes, **0 éligible**. DVC (image `vq360-ms03-dvc`, remote local `../VisionQuality-AI-DVC/l15ter-remote`): pointeurs `datasets_ml.dvc` (md5 `9575b9bb…`, 12 fichiers) et `datasets_synthetic.dvc` (md5 `fc1f53ad…`, 9 fichiers), `dvc status -c` synchronisé.

## T6 - Simulateur temporel (strictement synthétique)
`ml/l15ter/simulator.py` + `scenarios.json` (versionné, graine par jeu, aucune lecture de données réelles): arrivées par poste et jour de semaine, taux de défauts latent, scénarios de **dégradation graduelle, en marche, intermittente** et de **dérive d'acquisition**, revues partielles avec biais, délai et bruit d'étiquette. La vérité latente est dans `truth.parquet`, jamais dans les événements.
| Jeu | Graine | Événements | Lignes éligibles | Prévalence observable / oracle |
|---|---|---|---|---|
| `campaign-A` (270 jours, 8 épisodes) | 20260101 | 85 855 | 10 945 | 14,6 % / 8,7 % |
| `control-0` (contrôle négatif, aucune dégradation) | 20260202 | 86 263 | 10 999 | 4,9 % / 0 % |
| `stress-B` (autre graine, signal plus rare et plus bruité) | 20260303 | 52 931 | 1 261 | 12,0 % / 6,6 % |
Reproductibilité: deux générations de la même graine sont **identiques octet pour octet** (test). Limite: `stress-B` n'a que 12 positifs de test: coup d'oeil de robustesse à faible puissance.

## T7 - Protocole préenregistré (`ml/l15ter/protocol.json`, SHA-256 `10ae75bf…`, verrouillé par test)
- **Split:** chronologique 60/20/20, embargo de 4 jours, validation glissante à 3 plis en complément; le test n'est lu qu'**après** `selection_lock.json`.
- **Baselines:** B0 prévalence, B1 persistance (taux de défauts revus des 72 dernières heures), B2 règle sur le taux de drapeaux, B3 régression logistique.
- **Modèles:** Random Forest (scikit-learn), XGBoost, LightGBM, grilles fixées d'avance (pas de recherche aléatoire), graine 42, calibration isotonique et seuil F1 figés sur la validation.
- **Métriques:** PR-AUC (principale), rappel, précision, F1, MCC, Brier, erreur de calibration, latence p50/p95 par 1 000 lignes (un coeur CPU); intervalles par bootstrap par blocs de 7 jours; tranches par produit et par type de scénario.
- **Décision:** GO exploratoire si le meilleur modèle dépasse la meilleure baseline de >= 0,05 de PR-AUC sur le test (intervalle de la différence au-dessus de 0), Brier non dégradé, contrôle négatif dans la prévalence ± 0,03 et toutes les portes de fuite passées. **Qualification scientifique: NO-GO tant que seules des données synthétiques existent.**
- **Arrêts:** échec d'une porte de fuite, mélange réel/synthétique, lecture du test avant le verrou, budget CPU de 2 h dépassé, fichier gelé modifié.
- **Environnement:** pandas 3.1.2, Pandera 0.36.0, PyArrow 26.0.1, NumPy 2.5.5, scikit-learn 1.10.0 disponibles; **XGBoost et LightGBM ne sont installés dans aucun environnement du projet**: un environnement verrouillé avec empreintes est à créer après votre validation (téléchargement des roues).

## T8 - Tests et vérifications
`ml/l15ter/tests` (19 tests, image MS03): schémas (mélange d'origines, vérité latente dans les événements, voyage dans le temps, oracle sur du réel refusés), **portes de fuite** (aucune caractéristique à t ne change si on modifie le futur, la fenêtre cible ou les verdicts non encore connus), événement exactement à t (connu, jamais dans la cible), seuils de la cible, étiquettes non mûres non imputées, split chronologique avec embargo, simulateur reproductible et strictement synthétique, effets des scénarios (une dérive de nuisance n'est pas un défaut), protocole verrouillé. Ruff propre. 150 scores, 35 fichiers gelés et `check`: voir le bilan.

## Décisions pour vous
1. Valider le **dataset** (31 caractéristiques, cible à 24 h, tau 0,12) et le **protocole** (ou demander des changements, qui créent une version 2).
2. Autoriser la création d'un environnement verrouillé avec XGBoost et LightGBM (téléchargement des roues, empreintes).
3. Accepter que les résultats soient **synthétiques** et sans valeur de performance réelle, ou lancer la collecte de vraies données (production, 28 jours, 200 verdicts) avant toute modélisation réelle.
