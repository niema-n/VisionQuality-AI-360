# L16.F.C — Qualification finale et déploiement frontend (net15)

## Corrections (T1 à T3)

- **Source par défaut : « Opérationnel »** (avant : Qualification). Le tableau de bord vide dit pourquoi : aucune inspection
  opérationnelle enregistrée ; les données de qualification restent consultables en changeant de source, sans jamais être mélangées.
- **Noms commerciaux conservés** (Quality Intelligence, Data Studio, ML Studio, Active Learning) avec sous-titre français
  (infobulle du menu, onglet « Active Learning · apprentissage actif »). Les quatre défauts ouverts de L16.F.B sont clos : 12 et 15 (sans objet), 13 (corrigé), 14 (décision appliquée).
- **404 de Data Studio évité** sans masquer d'erreur : l'index du catalogue est lu d'abord ; un jeu absent de l'index est « jamais publié »
  sans appel à `/versions`. Un 404 tardif reste traité, toute autre erreur reste « Catalogue indisponible ». Plus aucune erreur console.

## Qualification isolée net15 (T4 à T6) — pile `vq360q15`

| Contrôle | Résultat |
|---|---|
| 6 rôles × pages autorisées (Chrome) | 11 / 6 / 8 / 7 / 3 / 3 pages, aucune erreur console, aucun débordement horizontal |
| 7 services (API réelles, JWT MS07) | 7/7 |
| Assistant avec Qwen3-VL réel et Tool Calling | 5/5 |
| 150 scores MS02 net15 | identiques (écart maximal 0, décisions 150/150) |
| Trivy MS02 / MS06 net15 | identique à net14 : 2 CRITICAL sans correctif Debian, 25 HIGH dont 5 corrigibles (copies de `pip`) |
| Trivy portail net15 | 19 vulnérabilités, les mêmes que net12 (0 nouvelle) |
| RAM minimale observée | 3,15 Gio (suspension à 3, arrêt à 2 : non déclenchés) |

**Limite TLS** : le navigateur n'approuve pas le CA de la pile isolée (le magasin Windows n'a pas été modifié). Chrome a donc été lancé avec
l'épinglage de la clé publique de ce seul certificat (`--ignore-certificate-errors-spki-list`), pas avec une ignorance générale. Le TLS strict
complet (CA approuvé, aucune option) a été exercé sur la pile principale, voir plus bas.

### Trois flux vidéo simulés : mesure non concluante (à traiter)

Avec 3 flux simultanés non cadencés, une exécution sur deux montre soit un flux dont les images sont en `error`
(`analysis_capacity_reached`, plafond partagé de 2 analyses), soit un échec de poignée de main WebSocket (« no valid HTTP response »)
avant d'atteindre MS02. **Le même comportement est mesuré avec MS02 net14 dans la même pile** : ce n'est donc pas une régression de net15.
La cause des échecs de poignée de main n'est pas établie. Les limites 3/2 sont conservées, aucune file équitable n'a été ajoutée.
La lecture de PDF concurrente n'a été vérifiée qu'au niveau des tests (0,34 s pour 4 lectures parallèles), pas par l'API.

## Déploiement et rollback (T7)

- Sauvegarde vérifiée avant déploiement : volumes `vq360-l15c-ms02_spool` et `vq360-l15b-verify-ms06_history` archivés
  (SHA-256 contrôlés, restauration d'essai : 15 et 1 fichiers) dans `VisionQuality-Backups/pre-l16fc-20261231`. La pile principale n'a pas été arrêtée.
- Déployés (seuls composants changés) : MS02 `net14 → net15`, MS06 `net14 → net15`, portail `net12 → net15`. Nouvelle option
  `L15C_FINISH` dans `l15c_stack.py` ; `L15C_FINISH=off` est le retour arrière.
- **Rollback réel** (`L15C_FINISH=off`) : MS02 net14, MS06 net14, portail net12 ; 150 scores identiques (écart 0) ; puis **restauration de net15**.

## État final (T8)

24 conteneurs sains, `check` OK, 11/11 cibles Prometheus (aucune alerte en cours), 35 fichiers gelés identiques,
150 scores identiques sur net15 restauré. Chrome en TLS strict sur la pile principale : 6 rôles, 11 pages, 0 erreur ;
captures finales dans `evidence/l16fc/screens/` (`final-*` pile isolée, `main-*` pile principale ; non suivies par Git).
Pile isolée arrêtée, volumes `vq360q15_*` conservés (aucune suppression).

## Backlog résiduel

1. Cause des échecs intermittents de poignée de main WebSocket sous 3 connexions simultanées (déjà présents en net14).
2. Équité entre flux sous plafond partagé (file équitable : décision reportée, interdite dans cette phase).
3. Lecture de PDF concurrente via l'API MS06 (mesure réelle sous charge bornée).
4. Qualification TLS stricte de la pile isolée avec un CA approuvé (au lieu de l'épinglage de clé).
5. Suppression éventuelle des volumes `vq360q15_*` et des images `:q15` (sur autorisation).
