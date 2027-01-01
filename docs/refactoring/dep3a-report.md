# DEP.3A — Sécurité et authentification

Pile principale `net11` **non modifiée** (aucun déploiement, aucun arrêt). Tout le code ci-dessous est développé en dépôt et testé en environnement jetable ou isolé.

| Tâche | Verdict | Résumé |
|---|---|---|
| T1 `backup_main.py` | GO | argparse, aide sans effet, validation préalable, `--dry-run`, récupération après échec, redémarrage seulement avec `--restart` ; 10 tests |
| T2 secrets et dumps | GO | 158 commits analysés (`scan_history.py 338daa04..HEAD`), 0 résultat ; aucun dump, clé privée ni kubeconfig suivi ; sauvegardes locales limitées à l'utilisateur et SYSTEM |
| T3 TLS strict et 404 | GO partiel | TLS strict vérifié côté Python ; Chrome strict **en attente de votre confirmation** (import du CA) ; cause de la 404 trouvée et corrigée en source |
| T4 clés API | GO (dépôt) | MS07 : empreintes, scopes, expiration, rotation, révocation, audit, 60 échanges/min ; 10 tests, suite MS07 de 51 tests passée deux fois sur PostgreSQL réel ; **non déployé** |
| T5 révocation WebSocket | GO (dépôt) | borne de 9 s au pire (3 s + 6 s), configurable et validée sous 10 s ; indisponibilité de MS07 : le flux se ferme (code 4401) ; rejeu refusé ; **non déployé** |
| T6 publication HTTPS MS03 | GO | vrais JWT MS07 dans une pile isolée, TLS strict (CA de session) |
| T7 tests de sécurité | GO | voir T4 à T6 |
| T8 non-régression | GO | 24 conteneurs (23 sains, `obs-alert-sink` sans healthcheck par conception), `check` OK, 11 cibles Prometheus sur 11, 35 fichiers gelés identiques, 150 scores identiques (bottle 42, metal_nut 44, screw 64) |

## T1 — `backup_main.py`
`--help` lançait auparavant une vraie sauvegarde (24 conteneurs arrêtés, restaurés ensuite par `l15c_stack.py up`). Désormais : arguments validés, 11 volumes et conteneurs de base de données contrôlés avant tout arrêt, cible refusée si elle est dans un dépôt Git ou existe déjà, récupération automatique si l'échec survient après l'arrêt. `--dry-run <dossier>` : « would dump ms07, ms03, stop 24 containers, archive 11 volumes », 24 conteneurs toujours actifs. Tests : `tools/ci/tests/test_backup_main.py`.

## T2 — Secrets
Aucune exposition constatée dans l'arbre ni dans l'historique. Fichiers locaux sensibles non suivis : `deploy/terraform/terraform.tfstate*` et `vq360.tfplan` (ignorés par Git, cluster détruit), `%TEMP%\q165` (secrets jetables de la pile supprimée, conservé). Dossiers de sauvegarde `../VisionQuality-Backups/*` : droits restreints. Historique non réécrit.

## T3 — TLS et 404 du portail
- Deux CA locaux : celui de la passerelle (nom contraint, valable jusqu'au 2031-12-20) et celui des services. Le CA de la passerelle n'est **pas** dans le magasin Windows (CurrentUser\Root : 0 entrée).
- Vérifications Python strictes sur le portail : OK avec le CA local, rejet avec le magasin système, rejet d'un mauvais nom d'hôte, rejet du CA de session.
- 404 : Data Studio sélectionne le premier jeu (`mvtec_ad-bottle`) et demande `/catalogue/<id>/versions` ; MS03 répond 404 pour un jeu jamais publié (comportement voulu). Correction en source dans `studios.tsx` (liste vide, message « Aucune version publiée »). Typecheck et build du portail réussis. **Non déployée.**
- Reste à faire par vous : approuver l'import du CA pour une qualification Chrome sans erreur de certificat (procédure dans `deploy/trust-local-ca.ps1`, retrait avec `-Remove`).

## T4 — Clés API
Voir `services/ms07-authentication/docs/api-keys.md`. L'OpenAPI MS07 gagne 4 chemins, aucun existant n'est modifié.

## T5 — Révocation WebSocket
Constantes de `live_tracking.py` : `MS02_REAUTH_MAX_S` (6 s), `MS02_REAUTH_HINT_S` (3 s), `MS02_REFRESH_MAX_AGE_S` (3 s), refusées au démarrage si leur somme (âge max + délai) atteint 10 s. Côté portail, renouvellement toutes les 2 s (`REAUTH_EVERY_MS`). Auparavant : 90/45/120 s. Pire cas : jeton émis juste avant la révocation et présenté à la fin de son âge autorisé, soit 9 s. Charge ajoutée : un jeton MS07 toutes les 2 s par flux actif. Suite MS02 : 326 réussis, 3 ignorés.
Limite : cette borne se mesure dans les tests avec des délais réduits ; elle n'a pas été chronométrée en pile réelle, car l'image MS02 n'est pas redéployée.

## T6 — Publication HTTPS MS03
Pile isolée `vq360-net4-*` (MS07 + MS03 + éditeur), éditeur en `net11`, certificat vérifié avec le CA de session. Preuve : `docs/refactoring/dep3a/t6-https-publication.json`.
Sans jeton 401 · jeton falsifié 401 · mauvaise audience 401 · viewer 403 · session révoquée 401 (même jeton 200 juste avant) · data engineer 200, deux appels, même opération `3aad0801-…` (85 références, 83 objets).
Limites : la première publication de cette pile a réutilisé une publication déjà présente (`uploaded: 0`), elle n'a donc pas démontré le transfert initial (qualifié en L16.5). Un jeton expiré n'a pas été produit à la demande (couvert par les tests unitaires). Deux défauts relevés dans `compose.persistence.yaml` : le service `publisher` n'a pas `MS03_JWT_ISSUER` aligné sur l'émetteur de la pile et n'a pas le montage `config/`, ce qui impose un fichier d'override.

## Décisions et déploiements en attente (votre GO)
1. Import du CA de la passerelle dans CurrentUser\Root pour Chrome strict.
2. Migration `0005` et image MS07 (clés API), image MS02 (révocation 9 s), image portail (404 + renouvellement 2 s).
3. Correction du service `publisher` dans `compose.persistence.yaml`.
