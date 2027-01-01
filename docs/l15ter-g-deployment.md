# L15ter.G — Déploiement et clôture du module de qualité prédictive

Date : 2026-12-29. Verdict : **GO technique** (déploiement, rollback et non-régression), **NO-GO scientifique maintenu**.
Le module reste expérimental : `qualified=false`, `promotable=false`, `automatic_action="none"`, aucune alerte industrielle.

## Ce qui a changé

| Tâche | Résultat |
|---|---|
| T1 Traduction | Libellés, motifs de non-promotion, statuts, variables (31) et sens de la règle traduits dans le portail (`predictive.ts`). L'API garde ses codes stables ; l'interface choisit la langue. Aucun terme anglais résiduel au contrôle Chrome. |
| T2 MLflow MS04 | Deux runs L15ter publiés dans le MLflow MS04 principal (expérience `l15ter-predictive-quality`, id 5) : ajustement `a8009560632e49f4a69789d851c60f98` (89 métriques), test `245ca5d54fb14cbf8ee2d35200e48a01` (343 métriques). Étiquettes `promotable=false`, `origin=synthetic`, `model_registry=not_registered`, `l15ter_key` (clé de contenu). Idempotent : une seconde publication renvoie `existing` ; un run interrompu est supprimé puis refait. **Model Registry inchangé (13 modèles avant et après).** Reçu : `docs/refactoring/l15ter/cd/mlflow_ms04.json`. |
| T3 Chemin B2 éligible | Qualifié en pile isolée avec des produits de qualification `qa_l15ter_b2` et `qa_l15ter_b2_calm` (faits contrôlés, identifiants `qa-l15ter-*`), enregistrés uniquement dans le catalogue et le volume MS05 **isolés**. Référence calculée 0,40 contre un seuil de 0,3636 (au-dessus) et 0,025 pour le produit calme (en dessous) ; la source qualification s'abstient pour le même produit ; cycle Prefect réussi (5 périmètres, 3 abstentions, 0 alerte) ; Evidently détecte la dérive seulement pour `qa_l15ter_b2` ; aucune alerte ne mentionne un produit QA. Aucune donnée QA dans la pile principale. |
| T4 Déploiement | Sauvegarde vérifiée avant publication (`ms05-quality.db` et `ms04-mlflow.db`, SHA-256 dans `evidence/l15ter/backup-manifest.json`). MS05 (api, worker, prefect) et le portail déployés en `:net10` par `l15c_stack.py up ms05 portal`, puis `nginx -t` et rechargement de la passerelle. Volumes, secrets, ports et réseaux inchangés. |
| T5 Vérifications | 30 contrôles HTTP sur la pile principale (JWT, mauvaise audience refusée, RBAC : quality/admin/ml lisent, viewer/operator/data refusés, paquet scellé, abstentions, cycle Prefect, 7 alertes avant et après). Parcours Chrome réel : 7 modèles, aucune faute, aucun anglais, entrée invisible pour l'opérateur. |
| T6 Rollback réel | `L15C_PREDICTIVE=off` : images revenues en `:net9`, routes prédictives 404, `/alerts` 200 ; puis `:net10` restauré et les 30 contrôles refaits sans échec. |
| T7 Non-régression | 19 conteneurs sains, `l15c_stack.py check` OK, 150 scores identiques (bottle 42, metal_nut 44, screw 64), 35 fichiers gelés identiques, MS05 sans perte (alertes 7, événements vidéo 87, rapports 2 843 contre 2 810 avant, car ils ne font que croître), registre MLflow à 13 modèles. |

## Images déployées

MS05 (api, worker, prefect) : `vq360-ms05:net10`. Portail : `vq360-frontend:net10`. Les autres services restent inchangés (MS01/MS02 en `:net9`, détecteur en `:net8`). Retour arrière : `L15C_PREDICTIVE=off python services/visionquality-frontend/deploy/l15c_stack.py up ms05 portal`, puis rechargement de la passerelle.

## Réserves

- Dans la pile principale, l'historique réel est trop court (quelques jours) : le chemin « éligible » n'y est pas exercé ; il est qualifié en pile isolée avec des faits contrôlés.
- Les runs L15ter sont centralisés dans MLflow MS04 comme suivi seulement. MS05 sert un export scellé du paquet, pas une lecture en direct.
- Le parcours Chrome ignore les erreurs de certificat (limite connue, validation TLS stricte reportée à DEP.3).
- Le test synthétique reste NO-GO : aucun modèle ne bat la meilleure baseline. La règle B2 n'est pas qualifiée et ne l'est pas sur données réelles.
- Le script `score150.ps1` est bloqué par la politique d'exécution PowerShell, non contournée : la commande `docker run` sous-jacente est lancée directement.

## Preuves

`evidence/l15ter/` (ignoré par Git) : `publish-main/`, `publish-net4/`, `mlflow_export/`, `backup-manifest.json`, `browser/` et `browser-main/`. Sauvegardes : `VisionQuality-Backups/l15ter-g-*`.

## Suite

Aucune suite lancée. L16.1 n'est pas commencée : en attente du bilan du propriétaire.
