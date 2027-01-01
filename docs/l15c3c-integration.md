# L15C.3C - Intégration contrôlée et extension des anomalies (exploratoire, NO-GO scientifique maintenu)

Candidat: **E2a** (PatchCore resnet18, couches 2-3, entrée 384, coreset 0,005, graine 42). Rien n'est promu, déployé dans la pile principale, ni poussé; aucun entraînement.
Seuil RAM: la valeur par défaut du lanceur est 8 Gio (l'exception à 5 Gio ne valait que pour la série L15C.3B, terminée; aucun lanceur n'est actif).

## T1 - Intégrité, reproductibilité, traçabilité (`tools/e2a_candidate.py`, `docs/refactoring/l15c3c/e2a_candidate.json`)
Tous les contrôles passent: SHA-256 du modèle identique dans le verrou, le résultat DEV et le résultat CONFIRM (`13f6095e...`); plan et découpage préenregistrés; poids resnet18; seuils recalculés depuis les scores de validation (écart < 1e-12); métriques DEV et CONFIRM recalculées avec les seuils verrouillés; verrou écrit avant le résultat CONFIRM; un seul regard CONFIRM.
**Reproductibilité:** E5, un second ajustement indépendant avec les mêmes paramètres, donne un `model.pt` octet pour octet identique et des scores de validation et de DEV identiques (CPU, déterministe).

## T2 - MLflow
Expérience `l15c3c-e2a-candidate`, run `3a3d4596e1bc4dac947a6e7056dad611`, statut FINISHED. Étiquettes: `promotable=false`, `status=experimental_non_promotable`, `scientific_verdict=NO-GO`, `model_registry=not_registered`. Contient paramètres, métriques DEV et CONFIRM, limites, provenance, verrou, sélection, résultats, vérification MS02 et deux incrustations. Le Model Registry n'est pas utilisé.

## T3 - E2a dans MS02, environnement isolé (`tools/e2a_ms02_check.py`)
Conteneur `vq360-ms02:net8` jetable, hors réseau, dépôt en lecture seule; E2a est enregistré à la main comme spécification `diagnostic_only` dans un `ModelStore` temporaire. Le Screw gelé n'est pas remplacé (4 fichiers de `ms02-l09/models` inchangés avant/après).
- 82 images DEV (jamais CONFIRM): scores MS02 **identiques** à l'expérience (écart maximal 0,0).
- Décision toujours `human_review_required`, qualification `predictive_no_go`, aucune conformité affirmée.
- HTTP: sans jeton 401, jeton invalide 401, jeton lecture seule 403, jeton de création 200.
- Routage avec abstention: Screw déclaré `model_not_qualified`, Screw non déclaré `part_identity_unconfirmed`; analysées 0, abstentions 1, `conformity_claimed` faux.
- Latence en conteneur: p50 270 ms, p95 399 ms (machine chargée).
- **Preuves visuelles: limite importante.** Les incrustations (`docs/refactoring/l15c3c/overlays/`) montrent une carte de chaleur normalisée par image qui se répand sur le fond, pas sur le défaut: **la localisation n'est pas validée**. Le candidat ne sert qu'à un score d'image.

## T4/T5 - Datasets, licences, Pandera/DVC, partitions
Voir `docs/l15c3c-datasets-licences.md`. En résumé: M2 screw et SDNET 2025 sont en CC BY 4.0 (API Mendeley) mais pèsent 4,01 et 3,04 Go (non ciblés, non téléchargés); Flat washers (Edge Impulse, licences permissives en conflit BSD-3-Clause-Clear/Apache-2.0) est téléchargé (37 Mo): 217 train, 54 validation, 191 test, 2 en quarantaine, Pandera PASS, pointeur DVC poussé. Aucun jeu d'anomalies Bolt.

## T6 - Protocole physique
`docs/l15c3c-independent-qualification-protocol.md`: cohorte par pièce, seuil recalibré sur la nouvelle caméra, deux relecteurs humains, une seule évaluation, règle de décision fixée avant capture (borne basse du rappel >= 0,80, plafond de fausses alertes <= 0,10, AUROC >= 0,95).

## T7 - Non-régression
Tests MS02 (vision, routage, détecteur, registre, expériences Screw): 35 passent. 5 tests du lanceur et 5 de la porte Pandera passent. Pile principale: 19/19 sains, `check` OK, 35 fichiers gelés identiques.

## Décisions restantes (propriétaire)
1. Télécharger M2 screw (4,01 Go, CC BY 4.0) pour une évaluation inter-domaines de Screw, ou attendre la cohorte physique?
2. Utiliser Flat washers pour un essai exploratoire de Washer (une pièce, sans types de défauts)?
3. Accès aux pièces et à la caméra, deux relecteurs humains nommés pour le protocole physique.
4. Screw reste `predictive_no_go`: aucune promotion d'E2a sans qualification indépendante.
