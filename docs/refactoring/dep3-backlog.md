# DEP.3 - Réserves reportées (dernier état: après L15C.4C)

| Réserve | Origine | Critère de clôture |
|---|---|---|
| Qualification Linux (WSL2 puis Linux natif) | DEP.2B | `start.sh` et `stop.sh` testés réellement, intégration Docker Desktop activée |
| Validation TLS stricte dans le navigateur (CA approuvée) | DEP.2B, L15C.4 | Chrome sans `--ignore-certificate-errors`, import et retrait du CA documentés (`docs/refactoring/tls-local-ca.md`) |
| Réponse de MVTec (redistribution des poids) | DEP.2B | décision écrite des titulaires |
| Parcours synthétique du catalogue MS03 | DEP.2B | publication de données synthétiques autorisées, lecture et persistance |
| **Révocation immédiate des flux vidéo (MS02 introspecte MS07)** | L15C.4B-4C | voir ci-dessous |

## Révocation immédiate des WebSocket vidéo
État actuel: fenêtre mesurée de 90 s (MS07 ne mint plus pour une session révoquée, MS02 coupe un flux dont le jeton n'est pas renouvelé en 90 s).
Plan: (1) contrat JWT: nouvel `Audience` d'introspection pour MS02, portée `sessions:introspect:ms02`, entrée dans `INTROSPECTION_CLIENTS`; (2) MS07: point `/video-introspection` calqué sur `/inspection-introspection`, identité technique `svc-ms02-video`; (3) provisionnement (`net4.py`, `l15c_stack.py`, compose de MS02) du secret et du CA; (4) MS02: `SessionAuthority` (comme MS01 et MS05), contrôle périodique (toutes les 5 à 10 s) dans la boucle du flux, arrêt **fail-closed** si MS07 est injoignable; (5) tests: révocation, expiration, identité désactivée, indisponibilité de MS07; (6) mesure réelle comme dans `verify_video.py`. Critère: coupure en moins de 10 s. Risques: nouvelle identité technique (surface de sécurité), charge sur MS07, couplage MS02-MS07.
