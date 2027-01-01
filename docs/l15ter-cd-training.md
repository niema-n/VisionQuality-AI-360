# L15ter.C/D — Entraînement et évaluation synthétique

Statut: **NO-GO exploratoire, NO-GO scientifique.** Données exclusivement synthétiques (`promotable=false`). Aucun modèle promu ni déployé, rien poussé.

## Ce qui a été exécuté
- Environnement isolé `vq360-ml:l15ter` (Python 3.13, dépendances verrouillées par empreintes, `pip check` propre). Licences vérifiées, aucune GPL/AGPL (`docs/refactoring/l15ter/cd/env_licences.json`): xgboost 3.5.0 (Apache-2.0), lightgbm 4.7.0 (MIT), shap 0.54.1 (MIT), scikit-learn 1.10.0 (BSD-3).
- Pilote `ml/l15ter/run_cd.py`, un conteneur à la fois (4 CPU, 6 Go, sans réseau), plancher de 8 Gio tenu 60 s avant chaque étape. Le plancher n'a jamais été abaissé.
- Étapes (rc=0): contrôles de conception 10,6 s, benchmark 14,9 s (projection haute 188 s sur 7 200 s), entraînement et verrou 102,7 s, évaluation unique 67,5 s, figures 6,5 s. Pic mémoire 365 à 372 Mio.
- Protocole préenregistré inchangé (SHA-256 `10ae75bf…`).

## T2 — Contrôles de conception (`design_checks.json`: pass=true)
Embargo et horizons d'étiquette respectés entre blocs, recalcul indépendant des fenêtres identique, cible indépendante des drapeaux et scores, noms de caractéristiques sûrs; biais des revues et écart cible observable / vérité latente mesurés.

## T4/T5 — Sélection et verrou
- Hyperparamètres, candidat, calibration isotonique et seuil F1 choisis sur la **validation seule** (6 456 lignes train, 2 074 validation). `selection_lock.json` écrit avant toute lecture du test (`test_rows_read: 0`); `test_opened.json` interdit un second regard.
- Candidat: **LightGBM** (PR-AUC validation 0,653; RF 0,636, XGB 0,633). Meilleure baseline: **B3** (régression logistique, 0,554 en validation).

## T6 — Résultats sur le test (campagne A, 2 136 lignes, 351 positifs, prévalence 0,164)

| Modèle | PR-AUC [IC95 par blocs de 7 j] | Rappel | Précision | F1 | MCC | Brier |
|---|---|---|---|---|---|---|
| B0 prévalence | 0,164 | 1,00 | 0,16 | 0,28 | 0,00 | 0,138 |
| B1 persistance | 0,429 | 0,29 | 0,44 | 0,35 | 0,26 | 0,136 |
| B2 taux de drapeaux | 0,517 [0,188 ; 0,763] | 0,48 | 0,64 | 0,55 | 0,48 | 0,115 |
| B3 logistique | 0,440 [0,180 ; 0,608] | 0,48 | 0,59 | 0,53 | 0,45 | 0,108 |
| Random Forest | 0,484 | 0,38 | 0,57 | 0,46 | 0,39 | 0,111 |
| XGBoost | 0,391 [0,174 ; 0,622] | 0,39 | 0,48 | 0,43 | 0,34 | 0,125 |
| **LightGBM (candidat)** | **0,425** [0,187 ; 0,674] | 0,24 | 0,54 | 0,33 | 0,28 | 0,125 |

- **Candidat − meilleure baseline: −0,015 (IC95 [−0,102 ; +0,075])**. La règle exploratoire exige +0,05 avec un intervalle au-dessus de 0 et un Brier non dégradé: les trois conditions échouent. **`exploratory_go = false`.**
- Surapprentissage de la sélection: PR-AUC du candidat 0,653 en validation, 0,425 sur le test.
- La règle simple B2 (taux de drapeaux) bat tous les modèles d'apprentissage sur ce test. Les intervalles se recouvrent largement: aucune différence n'est établie.
- Fausses alertes: 156 alertes dont 72 fausses (46 %), 0,73 fausse alerte par jour et par produit; aucune alerte pendant les fenêtres de dérive nuisible.
- Tranches: Bottle 0,60 contre 0,54 (baseline); Metal Nut 0,22 contre 0,26 (la baseline fait mieux). Épisodes en marche (`step_degradation`) 0,85; intermittents 0,24.
- Ablations (hyperparamètres verrouillés): sans retour humain 0,538 (mieux que 0,425 avec tout), sans signal du modèle 0,340, calendrier seul 0,187. Le retour humain n'améliore pas ici.
- Origine glissante (3 plis): le candidat gagne sur le pli 2 (0,696 contre 0,506) et perd sur le pli 3 (0,409 contre 0,514 pour le taux de drapeaux). Résultat instable.
- Latence: B3 5,5 ms, XGB 9,4 ms, LightGBM 22 ms, RF 37 ms par 1 000 lignes (médiane).
- SHAP (400 lignes): `margin_std_72h`, `reviewed_n_72h`, `n_72h`, `margin_mean_24h` dominent.

## Robustesse
- **control-0** (aucune dégradation, prévalence observable 0,041): PR-AUC du candidat à 0,051, écart à la prévalence 0,010, dans ±0,03. Ré-ajustement sur son propre train: 0,053. Le garde-fou de contrôle négatif est tenu: le modèle ne « voit » pas de signal là où il n'y en a pas.
- **stress-B** (149 lignes de test, 12 positifs): puissance trop faible. XGBoost sort à 0,445, mais son IC95 va jusqu'à 1,0, et LightGBM à 0,165. Observation, pas preuve. Le ré-ajustement sur son propre train tombe à 0,061.

## Traçabilité
MLflow `runs/l15c2/mlflow/mlflow.db`, expérience `l15ter-predictive-quality`: run d'ajustement `244612c6a70b42078c0e5e95f7074ad1` (89 métriques) et run de test `966cab8402ad42ee8ae3e75a3fcc27e8` (343 métriques), tous deux `promotable=false`, `scientific_verdict=NO-GO`, aucun modèle enregistré. Preuves compactes: `docs/refactoring/l15ter/cd/` (le pickle du modèle reste dans `evidence/`, ignoré par Git).

## Limites
- Données synthétiques: un bon score ne prouverait rien sur la production, et ici il n'y en a même pas.
- Bootstrap par blocs de 7 jours: intervalles larges; aucune différence entre modèles n'est significative.
- Le protocole impose `C` de la régression logistique, retiré de scikit-learn 1.14: avertissement conservé.
- Non-régression Docker non vérifiée à la date du commit (voir rapport final).

## Recommandation
Ne pas poursuivre vers L15ter.E sans décision: le signal exploitable vient surtout du taux de drapeaux, et les modèles d'apprentissage n'apportent rien démontrable sur ce simulateur. Pistes: (1) constater que la règle simple suffit et la retenir comme référence; (2) collecter de vraies données avant toute modélisation réelle.
