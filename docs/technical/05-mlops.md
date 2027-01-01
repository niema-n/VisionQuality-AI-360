# 5. Pipelines MLOps

Documents de référence : `services/ms04-ml-lifecycle/docs/model-registry.md`, `docs/refactoring/net5-consolidation.md` à `dep3c-report.md`, `services/ms05-quality-intelligence/README.md`.

## MLflow Tracking et Model Registry (MS04)

- MLflow **3.18.1**, serveur sur la boucle locale (hôtes autorisés restreints, exécution de jobs désactivée), base SQLite persistante et artefacts servis par le proxy MLflow.
- Le registre contient **neuf versions** (3 produits × référence image, PatchCore, PaDiM) liées à l'entraînement L07 et à l'évaluation L08. Les étiquettes de version portent le run exact, le SHA-256 des poids, les références Gold et DVC, le prétraitement, les seuils et les preuves scientifiques. L'alias `candidate` alimente le catalogue.
- Expériences d'entraînement et d'analyse du détecteur : `l15c2-exploratory-cpu` (run `99cdf78d…`), `l15c2c-detector-analysis`, `l15c3-screw-remediation`, `l15c3d-washer-anomaly`, expériences L15ter (`promotable=false`). Le suivi est vérifié par `test_tracking.py`.

## Gouvernance, promotion et retour arrière

Machine d'états d'une version (stockée dans le SQLite de gouvernance) :

`REGISTERED → EVALUATED → CANDIDATE → APPROVED → DEPLOYED` ; `RETIRED` est terminal. Le remplacement d'une version déployée la ramène à `APPROVED`.

| Action | Condition |
|---|---|
| Approuver (`POST /v1/models/{id}/approvals`) | humain avec `models:publish` (responsable qualité), motif obligatoire |
| Sélectionner (`POST /v1/deployments/{env}/{produit}`) | humain distinct avec `models:deploy`, génération attendue (contrôle optimiste), motif |
| Retour arrière (`…/rollbacks`) | cible : un déploiement précédent encore éligible |
| Retirer (`…/retirements`) | humain avec `models:publish` ; efface la sélection active |
| Résoudre (`GET /v1/resolution/{env}/{produit}`) | `models:read` ; fournit l'identité, la version et le SHA-256 des poids |

MS02 ne sert que les versions **résolues par MS04** et vérifie la version exacte et le SHA-256 des poids. Un bail de résolution de 30 s est renouvelé ; si MS04 ou MLflow devient réellement indisponible après expiration du cache, MS02 **échoue fermé**. Un rollback positif complet (produit de qualification distinct des produits réels) a été exercé de bout en bout dans la pile isolée (`dep2b`, `net5`).

**Production :** exige confirmation indépendante, critères métier validés et approbation humaine. Aucun modèle n'y est éligible aujourd'hui.

## Révision humaine (MS01)

- `POST /v1/inspections/{id}/reviews` enregistre un verdict humain définitif (defect, normal, unresolved), réservé à un rôle autorisé (le rôle opérateur reçoit 403 sur la revue de qualité).
- `GET /v1/active-learning/candidates` propose les inspections à revoir ; `GET /v1/annotation-exports` exporte les annotations.
- Les verdicts définitifs sont la seule source de l'évaluation prédictive de MS05.

## Dérive et évaluation après réception des labels (MS05)

- **Deux questions distinctes :** la dérive (Evidently : descripteurs visuels, ratio de score, décision du modèle, entre une référence figée et les inspections récentes) et l'accord prédictif avec les verdicts humains définitifs. L'une peut exister sans l'autre.
- **Métriques après labels :** matrice de confusion, précision, rappel, F1, FPR, exactitude, couverture des labels, abstentions comptées séparément (`vq360_quality_*`).
- **Alertes :** `data_drift` et `predictive_degradation`, persistantes, avec `automatic_action: "none"` : rien n'est réentraîné, promu, annulé ou déployé automatiquement.
- **Qualification DEP.3C** (pile jetable, labels de qualification distincts des revues humaines) : 20 inspections réelles, 17 revues par `quality_manager`, 48 métriques exportées identiques à un calcul indépendant, dérive déclenchée (assombrissement ×0,45) puis résolue au retour à la distribution initiale, alerte `VQLabelCoverageLow` déclenchée en direct.
- **Limite :** les labels de qualification sont la vérité terrain du split de test public, **pas** des revues humaines.

## Orchestration (Prefect)

`ms05-prefect` et `ms05-worker` exécutent les cycles de qualité (historique persistant, PVC `prefect-home` en Kubernetes). Un cycle lit MS01 (faits anonymes), calcule KPI, dérive et rapports. Alerte `VQQualityCycleStale` si aucun cycle réussi récent. Cycles expérimentaux prédictifs : chapitre 6.

## Limites

Pas de promotion automatique ; pas de réentraînement automatique ; pas d'évaluation sur labels humains réels indépendants ; Feast et A/B testing non implémentés (`docs/pedagogical-compliance.md`).
