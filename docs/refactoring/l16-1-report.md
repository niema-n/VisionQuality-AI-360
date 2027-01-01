# L16.1 — Observabilité : rapport de qualification

Date : 2026-12-29. Périmètre : instrumentation des sept microservices, profil Prometheus / Alertmanager / Grafana, qualification en **pile isolée** (`vq360-net4-*`, images `:net11`). **La pile principale (net10, 19 conteneurs) n'a pas été modifiée.** Aucun entraînement, aucune promotion, aucun push.

## Verdicts

| Tâche | Verdict | Preuve |
|---|---|---|
| T1 Inventaire et contrat | **GO** | Contrat commun dans `docs/observability/README.md` ; aucune métrique Prometheus n'existait (matrice : ligne 11 « Non réalisé ») ; les KPI de MS05 restent en API |
| T2 Instrumentation | **GO partiel** | 7 services exposent `/metrics` (7 cibles `up` ; 59 métriques déclarées, 28 puis 39 familles exposées après trafic). Vidéo, dérive, erreurs de vision, revues : code couvert par tests unitaires mais **aucun trafic réel** pendant la qualification ; MLflow et l'autorité MS07 non instrumentés |
| T3 Profil Compose | **GO** | `observability/compose.yaml`, versions verrouillées par digest, volumes nommés, provisionnement Grafana automatique ; 5 conteneurs sains ; `docker compose config` valide |
| T4 Cinq tableaux de bord | **GO partiel** | 5 tableaux, 57 requêtes exécutées par Grafana, 0 erreur, 41 avec données ; 16 vides faute d'évènements (voir ci-dessous) |
| T5 Alertes | **GO** | 23 règles ; `promtool test rules` : 7 scénarios réussis (déclenchement et résolution) ; `amtool check-config` valide ; chaîne réelle mesurée (ci-dessous) |
| T6 Sécurité | **GO** | `/metrics` : 404 sans jeton configuré (test unitaire), 401 sans jeton ou avec un faux jeton (4 services testés en pile isolée) ; aucun port publié sauf Grafana sur 127.0.0.1 ; 0 secret et 0 label interdit dans les 7 expositions ; Grafana : API anonyme 401, mauvais mot de passe 401, inscription refusée ; rechargement et API d'administration de Prometheus refusés |
| T7 Qualification isolée | **GO partiel** | Collecte, panne simulée, récupération, persistance, ressources, surcoût : voir ci-dessous. Non qualifié : charge élevée, chemin vidéo réel, `ms04-tracking` |
| T8 Non-régression et clôture | **GO** | 19/19 conteneurs sains, `l15c_stack.py check` ok, 150 scores identiques (42 bottle, 44 metal_nut, 64 screw), 35 fichiers gelés identiques ; matrice mise à jour (ligne 11 : **Partiel**, pas « Réalisé ») |

## Mesures

- **Collecte** : 7 cibles applicatives `up` + cAdvisor, Prometheus et Alertmanager ; chemins PostgreSQL réels de MS03 et MS07 exercés (compteurs d'audit lus en base).
- **Alerte de sécurité réelle** : 12 connexions échouées avec un compte inexistant (5 comptées `login_failed`, les suivantes refusées en 429 par la limitation de débit) → `VQLoginFailureBurst` déclenchée → reçue par le récepteur sur le canal « warning » → résolue et notifiée une fois la fenêtre écoulée.
- **Panne simulée (MS06 arrêté)** : `VQTargetDown` passe en attente à +23 s, se déclenche à environ +81 s (1 min de `for` + scrape), notification sur le canal « critical » ; après redémarrage, l'alerte est résolue environ 35 s plus tard et la résolution est notifiée.
- **Persistance** : `docker compose down` puis `up` ; les points de mesure datant de 12 minutes (avant l'arrêt) restent lisibles ; les 5 tableaux sont reprovisionnés.
- **Ressources du profil** (au repos, pile isolée) : Prometheus 118 Mio, Grafana 143 Mio, cAdvisor 42 Mio (9 % d'un cœur), Alertmanager 23 Mio, récepteur 22 Mio, soit environ 350 Mio ; images : environ 700 Mo. Pile isolée entière (7 services, infrastructures, portail, passerelle, observabilité) : environ 3,1 Gio.
- **Surcoût d'instrumentation** (`observability/overhead_bench.py`, route asynchrone triviale en mémoire, minimum sur 9 tours entrelacés) : sans instrumentation 1 182 µs, interrupteur coupé 995 µs, activée 1 203 µs, soit **+21 µs par requête (1,8 %)** sur une machine chargée. Le bruit de mesure (± 150 µs) dépasse l'effet : c'est une **borne haute**, pas une mesure précise ; les médianes donnent « activée » plus rapide que « sans », ce qui confirme que l'effet est sous le bruit. Une première mesure avec route synchrone était inexploitable (bruit du pool de threads) et a été écartée.

## Points d'attention

- **Corrections faites en qualification** : les évènements d'audit s'appellent `login_succeeded` (le tableau de sécurité utilisait `login_success`) ; la limitation de débit n'est pas un évènement d'audit mais l'erreur `vq360_auth_errors_total{code="rate_limited"}` ; le seuil d'échecs de connexion a été abaissé de 10 à 4 en 5 minutes parce que MS07 verrouille une identité après 5 échecs, donc le seuil de 10 ne pouvait jamais être atteint par une seule identité. Ce seuil reste un choix d'ingénierie.
- **MS02 dans la pile isolée** a l'alias `ms02-vision` (pas `ms02-api`) ; le réseau d'authentification est un /28 saturé : Prometheus ne rejoint que le réseau de services, où les sept API sont présentes.
- **Docker** a refusé de créer un réseau (« address pools fully subnetted ») : le profil fournit `observability/compose.subnet.yaml` pour imposer un sous-réseau libre ; cette limite de la machine existera aussi pour la pile principale.
- Le test de la clé « un jeton JWT utilisateur n'est pas un jeton de scrape » repose sur un test unitaire, pas sur un essai en pile isolée.
- Les règles d'inhibition d'Alertmanager sont validées syntaxiquement mais n'ont pas été exercées.
- Les seuils d'alerte ne sont calibrés sur aucun trafic de production.

## État de la pile isolée

Profil d'observabilité supprimé (conteneurs) et conteneurs `vq360-net4-*` **arrêtés, non supprimés** ; les 3 volumes d'observabilité et les volumes `vq360-net4-*` sont conservés.

## Pour passer à la pile principale (sur GO uniquement)

1. Reconstruire les sept images en `:net11` (déjà construites localement) et en garder `:net10` pour le retour arrière.
2. Générer un jeton de scrape pour la pile principale (`evidence/…/secrets`), monté en lecture seule dans les sept API.
3. Ajouter les conteneurs d'observabilité au périmètre de `l15c_stack.py check` (le contrôle compare les conteneurs en marche aux conteneurs déclarés ; aujourd'hui toute modification sans cela le ferait échouer).
4. Vérifier la mémoire : environ 350 Mio de plus, avec 5 à 6 Gio de RAM libre sur cette machine.
5. Rejouer les 150 scores et les 35 fichiers gelés ; `l15c_stack.py check`.

Je ne commence pas L16.2.
