# L15C.3D - Résultats de la campagne Washer (C1, C2, C3): NO-GO exploratoire, NO-GO scientifique

Protocole préenregistré appliqué sans modification (`experiments/l15c3d/washer_comparison.json`, SHA-256 `d5dce927...`). Exception de plancher RAM à 5 Gio, limitée à cette campagne, tracée dans le journal (`ram_floor_exception`) et dans les étiquettes MLflow; plancher standard de 8 Gio inchangé par défaut (une exécution sans l'option y revient). Budget: 527 s de conteneur sur 3 600 s. C4 non lancé. Aucun déploiement, aucune promotion, aucun push.
Preuves: `docs/refactoring/l15c3d/` (journal, verrou, résultats de chaque candidat). MLflow, expérience `l15c3d-washer-anomaly`: ajustement C1 `f142447f...`, C2 `bdeace60...`, C3 `6a02145f...`; test C1 `5b67dece...`, C2 `6a33b738...`, C3 `5dcc504d...`.

## Déroulement
- Portes de validation (validation seulement): les trois candidats passent (demi-validation 0,074 / 0,148 / 0,148 pour un maximum de 0,15; latence p95 et mémoire conformes).
- Le verrou a été écrit à 18:45:07, **avant** l'ouverture du test (premier test à partir de 18:46). Candidat verrouillé: **C1 PatchCore 256** (premier de l'ordre a priori). Aucune image de test lue pendant les ajustements. Un regard unique par candidat.

## Comparaison sur le test officiel (88 normales, 103 anomalies), seuil `val_q95` figé
| | C1 PatchCore 256 (verrouillé) | C2 PaDiM 256 | C3 kNN 256 |
|---|---|---|---|
| AUROC | **0,828** | 0,595 | 0,660 |
| Rappel (Wilson 95 %) | **0,767** (0,677-0,838), 79/103 | 0,068 (0,033-0,134), 7/103 | 0,078 (0,040-0,146), 8/103 |
| Fausses alertes (Wilson 95 %) | **0,318** (0,230-0,421), 28/88 | 0,068 (0,032-0,141), 6/88 | 0,057 (0,025-0,126), 5/88 |
| À `val_q99`: rappel / FPR | 0,621 (0,525-0,709) / 0,261 (0,181-0,362) | 0,010 / 0,011 | 0,010 / 0,011 |
| Ajustement | 163 s, 1,88 Gio | 51 s, 1,15 Gio | 7 s, 0,51 Gio |
| Latence p50 / p95 (test) | 116 / 258 ms | 116 / 252 ms | 18 / 32 ms |
| Pic mémoire conteneur (moniteur 2 s) | 1,71 Gio | 0,96 Gio | 0,37 Gio |
| RAM hôte libre minimale | 6,16 Gio | 6,09 Gio | 5,97 Gio |

Le classement est net: PatchCore >> kNN > PaDiM. PaDiM et kNN ont un AUROC proche du hasard et un rappel inférieur à 10 %.

## Verdicts
- **GO exploratoire: non.** La cible préenregistrée (AUROC >= 0,90, rappel >= 0,70, FPR <= 0,10) est manquée par le candidat verrouillé: AUROC 0,828 et FPR 0,318 (le rappel de 0,767 passe).
- **Qualification scientifique: NO-GO** (une seule rondelle, un laboratoire, pas de types de défauts, pas de cohorte indépendante).
- **C4 (PatchCore 384):** la condition de déclenchement (cible manquée) est remplie par la règle, mais il **n'est pas lancé** (GO explicite requis, plancher de 8 Gio ou au moins 6,5 Gio, second regard du test).

## Analyse des erreurs (diagnostic post hoc, sans effet sur les seuils ni la sélection)
- **Le seuil ne se transfère pas de la validation au test.** À `val_q95`, C1 donne 2 fausses alertes sur 54 normales de validation (4 %) mais 28 sur 88 normales de test (32 %). Les normales de test ont des scores plus élevés (médiane 1,98 contre 1,90 en validation; q95 de 2,44 contre 2,16).
- **Le décalage est concentré sur le fond blanc.** FPR de C1 par fond: fond texturé sombre **0,073** (4 sur 55), fond blanc **0,727** (24 sur 33). Rappel: 0,683 sur fond sombre, 0,884 sur fond blanc. 24 des 28 fausses alertes sont sur fond blanc; 19 des 24 anomalies manquées sont sur fond sombre. AUROC: 0,933 sur fond sombre, 0,767 sur fond blanc.
- **Interprétation prudente:** le train (92 images blanches sur 271) et le test ont été capturés à des moments distincts (identifiants d'ingestion différents): les normales blanches du test paraissent hors distribution (éclairage ou position). Les performances par fond mêlent donc défaut et décalage de capture: **on ne peut pas les séparer avec ces données.** Un seuil par fond, calibré après consultation du test, serait une nouvelle procédure et exigerait un nouveau test: **il n'a pas été fait.**
- **Résolution:** rien n'indique que la résolution soit la cause principale ici (les images natives sont de 512 px et le décalage est de fond), contrairement à Screw: le gain attendu de C4 est incertain.
- **Types de défaut:** non étiquetés, donc aucune analyse par type ni par taille (limite du jeu).
- **Intervalles:** les bornes de Wilson sur 103 anomalies sont d'environ +-8 points pour le rappel et sur 88 normales d'environ +-9 points pour le FPR.

## Limites scientifiques
Une seule pièce, deux fonds, capture de laboratoire; le test officiel n'est pas séparé de l'entraînement par session de façon contrôlée (métadonnées insuffisantes); l'étiquette d'anomalie est unique; aucun test indépendant. Ces chiffres n'autorisent aucune conclusion sur des rondelles industrielles et aucune utilisation en production. Washer reste sans modèle d'anomalie qualifié dans MS02 (le routage s'abstient toujours).

## Recommandation
Ne pas poursuivre avec ce jeu seul. La suite utile est une capture physique avec normales de calibration **de la même séance** que les pièces testées, plusieurs fonds et séances réparties, deux relecteurs humains (voir le protocole de `docs/l15c3c-independent-qualification-protocol.md`). Un C4 ne se justifierait qu'après cela, ou sur votre décision explicite.

## Tests et non-régression
17 tests (lanceurs Screw et Washer) passent, dont l'option d'exception (5 Gio minimum, jamais pour C4, tracée), l'échantillonnage à 2 s, le verrou avant test et le regard unique. Pile principale: voir le rapport final.
