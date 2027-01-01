# L16.F.G — Correction finale et déploiement net17

Base : commit `2f51e801`. Aucune publication GitHub, aucun entraînement, aucun seuil modifié.

## Verdicts

| Tâche | Verdict | Preuve |
|---|---|---|
| T1 Route de publication de la passerelle | GO | `services/ms01-inspection/gateway/nginx.conf` : le POST de publication part vers `ms03-publisher:8443` en HTTPS avec vérification contre la CA de session, le GET reste sur l'API. |
| T2 Qualification isolée | GO | `evidence/l16fg/` : Chrome (2 POST 200, le second idempotent), API (401, 403, 200), base et SHA-256. |
| T3 Notes net17 | GO | `analysis-limits` (flou, éclairage) et `detection-limits` (scènes à plusieurs pièces) présents ; 49 tests du portail réussis. |
| T4 Sauvegarde et déploiement | GO | Sauvegarde `pre-l16fg-20261231` (base MS03 en format personnalisé, restaurabilité contrôlée, configuration de passerelle, tags), portail `net17` déployé, passerelles rechargées. |
| T5 Rollback et publication principale | GO | Retour réel à `net16` (publication de nouveau 503, comme avant), puis `net17` restauré ; publication par le portail principal en TLS strict : 200, 0 objet envoyé. |
| T6 Non-régression | GO | `check` ok, 24 conteneurs sains, 35 fichiers gelés identiques, 11 cibles sur 11, 150 scores identiques. |
| T7 Documentation | GO | Ce rapport, matrice pédagogique, commit local. |

Les preuves sont archivées localement dans `evidence/l16fg/` (dossier ignoré par Git, comme pour les phases précédentes) ; la sauvegarde est dans `<dossier-sauvegardes>/pre-l16fg-20261231`.

## Cause du défaut

Dans la première version du correctif, `rewrite … break` arrêtait le module de réécriture avant le bloc `if ($request_method = POST)` : la requête continuait vers l'API HTTP, qui répond 503 par conception. La correction supprime le `rewrite` et utilise une capture nommée du chemin.

## Résultats mesurés

- Pile isolée : 1 jeu, 2 versions, 3 publications (bronze, silver, gold), 85 références (73 bronze, 8 gold, 4 silver), 83 objets, 1 opération ; 12 fichiers Silver et Gold sur 12 identiques en SHA-256.
- Seconde publication : même opération, `uploaded: 0`, `reused_publication: true`.
- Refus : sans jeton 401, mauvaise audience 401, viewer, operator, quality et ml 403.
- Pile principale : la base contenait déjà la publication de L16.5B ; le test est donc une rejouabilité. Compteurs inchangés avant et après (1, 2, 3, 85, 83).
- Rôles dans Chrome : seuls `data` et `admin` voient le formulaire ; `ml` voit la page sans formulaire ; viewer, operator et quality n'ont pas la page.

## Limites et réserves

- La publication initiale à partir d'un catalogue vide a été exercée en pile isolée ; sur la pile principale elle avait déjà eu lieu en L16.5B, seule l'idempotence a été rejouée.
- Le service de publication est un profil optionnel : `L15C_PUBLISHER=on python services/visionquality-frontend/deploy/l15c_stack.py up`. Arrêté après la qualification pour garder les 24 conteneurs permanents ; son démarrage monte les racines Silver et Gold du jeu synthétique.
- Kubernetes : la route est exclue du rendu de la passerelle Kubernetes (`docker-only-publication`), inchangé.
- La CA de session expire le 2027-01-20.
- Réserves scientifiques et CVE sans correctif inchangées ; Screw reste `predictive_no_go`.
- Rollback : `L15C_PORTAL_TAG=net16` et configuration de passerelle sauvegardée (`nginx.conf.net16`).
- Ressources isolées `vq360q16-*` : conteneurs arrêtés, volumes et réseaux conservés dans l'attente de votre accord.
