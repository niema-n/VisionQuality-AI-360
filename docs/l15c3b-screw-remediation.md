# L15C.3B - Remédiation expérimentale de Screw (exploratoire, NO-GO scientifique maintenu)

Protocole préenregistré (`experiments/l15c3/screw_remediation.json`, SHA-256 `8eaa8c65...`), découpage DEV/CONFIRM a posteriori (82/78 images, seed 42).
Série exécutée par `tools/screw_runner.py` (plancher RAM 5 Gio, exception du propriétaire tracée dans le journal; 8 Gio par défaut). Budget: 7 970 s sur 14 400 s.
Preuves: `docs/refactoring/l15c3b/` (journal, sélection, verrou, résultats), MLflow expérience `l15c3-screw-remediation`.

## Résultats DEV (seuil gelé val_q95, calibré sur 64 images bonnes de validation)
| Expérience | Statut | AUROC | Rappel | FPR | p95 (ms) |
|---|---|---|---|---|---|
| E0 PatchCore L08 gelé (rejeu) | référence | 0,864 | 0,557 | 0 | |
| E1 rotations x4 | échec mémoire (137, plafond 7 Go) | | | | |
| **E2a taille 384** | réussie | **0,985** | **0,934** (57/61) | 0,048 (1/21) | 377 |
| E2b taille 512 | échec mémoire (137) | | | | |
| E3 coreset 0,05 | échec mémoire (137) | | | | |
| E4 Wide ResNet50-2 | réussie, écartée (p95 3 484 ms > 2 000) | 0,875 | 0,525 | 0,048 | 3 484 |
| E5 combinaison (= E2a seul) | réussie, identique à E2a, plus lente (p95 1 221 ms) | 0,985 | 0,934 | 0,048 | 1 221 |

Les échecs E1, E2b, E3 sont des résultats consignés (non exécutables sous 7 Go); le plafond n'a pas été relevé (modification de protocole).
E4 apporte +0,011 AUROC (< 0,02). E5 n'ajoute rien à E2a.

## Évaluation CONFIRM (une seule, seuil 1,9636 gelé avant lecture, aucune recalibration, 78 images)
E2a: AUROC **0,999**, rappel **0,862** (50/58), 0 fausse alerte sur 20 bonnes. Référence E0 sur la même moitié: AUROC 0,928, rappel 0,552 (rejeu, non utilisé pour choisir).
Par type: thread_top 1,00, scratch_head 1,00, scratch_neck 0,92, thread_side 0,73 (11 images), manipulated_front 0,67 (12 images). Par taille: petits 0,75, moyens 0,90, grands 0,95.

## Lecture et limites
- Le gain vient de la résolution d'entrée (384 au lieu de 256): les défauts occupent 0,1-0,5 % d'une image de 1024 px. Les autres leviers (Wide ResNet50-2, combinaison) ne l'améliorent pas.
- thread_side et manipulated_front restent les points faibles (rappel 0,73 et 0,67 sur CONFIRM), malgré une forte amélioration par rapport à 0,25 et 0,50.
- Les 160 images ont toutes été vues par le modèle gelé L08: DEV/CONFIRM est un découpage a posteriori, pas une cohorte indépendante. Un intervalle de Wilson sur 58 défauts reste large (environ +-9 points).
- Un seul jeu d'images industrielles (MVTec AD, CC BY-NC-SA 4.0), conditions de laboratoire; pas de cohorte physique de vis. Aucun modèle promu ni déployé; Screw reste `predictive_no_go` / `human_review_required` dans MS02.
- Latence p95 377 ms (CPU, machine chargée), environ 3x celle du modèle gelé.

Verdict: exploratoire GO (E2a prometteur), qualification scientifique NO-GO. Prochaine étape possible (décision du propriétaire): cohorte physique indépendante, ou relance de E1/E2b/E3 sous un plafond mémoire plus haut (nouveau préenregistrement).
