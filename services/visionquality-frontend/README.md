# VisionQuality AI 360 · Portail L15

Le portail React et TypeScript se connecte aux services VisionQuality via la
gateway TLS. Le menu suit les permissions du profil MS07. Les API vérifient
chaque autorisation côté serveur. Les données de qualification, les observations
opérationnelles et la prévision simulée portent leurs propres libellés.

## Démarrage de la pile QA existante

Docker Desktop, Ollama local et les projets QA L11 à L14 doivent être présents.
La commande démarre leurs conteneurs existants, construit les composants L15,
puis recharge la gateway QA. L’adresse du portail est `https://127.0.0.1:8443/`.
La gateway utilise le certificat QA existant. Le navigateur doit faire confiance
à son autorité locale pour accéder à la caméra.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File services/visionquality-frontend/start-qa.ps1
```

La commande avertit si MS06 n’est pas prêt, notamment quand Ollama est arrêté.
`-SkipBuild` réutilise les images locales. L’atelier utilise le registre QA
existant, le backbone ResNet‑18 épinglé et la liste d’exclusion L08 de cette
installation. Les volumes restent en place lors du démarrage.

## Comptes, inspections et assistant

- Le mot de passe de `l11-qa-admin` est généré et conservé hors Git. Cette
  commande PowerShell, lancée à la racine du dépôt, le copie sans l’afficher :
  `Get-Content -Raw evidence/ms01-l11/auth-secrets/qa-admin | Set-Clipboard`.
  Videz ensuite le presse-papiers avec `Set-Clipboard -Value $null`. Après cinq
  échecs, MS07 bloque le compte pendant cinq minutes.
- MS07 émet des jetons distincts selon les audiences attribuées au rôle.
  Le navigateur les conserve en mémoire, sérialise les refresh par audience
  et permet de révoquer les sessions. Après un rechargement, la session de
  l’onglet reprend : seuls les jetons de rafraîchissement à usage unique sont
  conservés dans `sessionStorage`, jamais les jetons d’accès, et chaque rotation
  est écrite avant l’emploi du nouveau jeton. La déconnexion les purge avant tout
  appel réseau. Un rechargement interrompu en pleine rotation, ou un onglet
  dupliqué, fait révoquer la famille de sessions : le portail demande alors une
  nouvelle connexion. Le stockage reste lisible par un script injecté ; la CSP
  `script-src 'self'` est la protection.
- L’inspection d’image affiche la réponse MS02. Une reconnaissance `unknown`
  conduit à l’abstention et permet de choisir le produit manuellement.
  L’enregistrement dans MS01 est une action distincte avec une clé d’idempotence.
  Screw conserve le NO-GO et la révision humaine obligatoire.
- Le direct envoie une image binaire à la fois par WebSocket. Le compteur FPS
  mesure les réponses du serveur. La déduplication regroupe les signaux du même
  produit sur dix secondes dans ce flux. L’inférence en direct est éphémère.
- Le portail conserve le flux actif en arrière-plan pendant une demande MS06.
  « Annuler le traitement » appelle `DELETE /v1/conversations/{id}/turns/current`.
  MS06 coupe les connexions amont du tour, décharge le modèle Ollama pour arrêter
  le calcul et n’enregistre pas le tour (réponse 409 `turn_cancelled`). Le tour
  suivant recharge le modèle : comptez quelques secondes de plus. Si aucun tour
  n’est en cours (404), le portail cesse simplement d’attendre.
- MS06 traite un tour à la fois pour toute l’instance : l’annulation vise ce
  tour unique.

## Données et entraînement

- Le Data Studio lit les rapports et publications MS03. L’atelier importe un
  ZIP de PNG de 7 Mio au plus, valide les splits et les empreintes par le pipeline
  Pandera existant, contrôle les exclusions L08 et crée une version DVC locale.
  Le jeu doit contenir `train/normal`, `validation/normal`, `evaluation/normal`
  et au moins une classe d’anomalie sous `evaluation/`. Les versions importées
  sont rattachées au compte qui les a déposées.
- ML Studio entraîne une version validée pour un nouveau produit expérimental
  déclaré. L’atelier exécute le script PatchCore existant et enregistre le modèle
  dans MLflow. L’entraînement et l’inspection live tournent dans des conteneurs
  distincts. Les permissions et la session courante sont contrôlées à la demande.
- ML Studio utilise le workflow MS04 pour les approbations, les déploiements et
  les rollbacks expérimentaux. Une version et une génération sont vérifiées
  par MS04 avant tout changement de modèle actif.

## Limites configurables

Le conteneur du portail publie `/runtime-config.json` à partir des variables
`VQ_IMAGE_MAX_MIB` (8), `VQ_IMAGE_MAX_DIMENSION` (4096), `VQ_IMAGE_MAX_PIXELS`
(4194304), `VQ_LIVE_INTERVAL_MS` (200) et `VQ_LIVE_MAX_WIDTH` (640). La webcam
demande aussi une capture maximale de 640 × 360 à 15 i/s; la boucle n’envoie
qu’une image en vol et attend au plus 200 ms après chaque réponse. Le portail
affiche la latence aller-retour courante et son p95 glissant sur 60 analyses.
Les valeurs
hors plage empêchent le démarrage. Le portail refuse aussi une image dont le PNG
converti dépasse la limite. Ces limites ne doivent pas dépasser celles des
services : MS02 (`MS02_MAX_BYTES`, `MS02_MAX_DIMENSION`) et MS01, dont la limite
de 8 Mio est fixe.

L’atelier lit `STUDIO_MAX_ZIP_MIB` (7, jusqu’à 64), `STUDIO_MAX_FILES` (120),
`STUDIO_MAX_IMAGE_MIB` (8) et `STUDIO_MAX_TOTAL_MIB` (72) et les expose sur
`/studio/v1/limits`. L’import accepte PNG et JPEG ; les JPEG sont décodés puis
enregistrés en PNG sans perte supplémentaire, car les versions DVC et
l’entraînement ne lisent que du PNG. Les refus portent un code lisible
(`archive_limits`, `unexpected_member`, `duplicate_member`, `image_decode`,
`image_dimensions`, `image_too_large`).

## Administration

Un administrateur crée un compte (rôle viewer), change son rôle, le désactive et
le réactive. La réactivation ne rétablit pas les anciennes sessions. Chacun peut
changer son mot de passe, ce qui révoque toutes ses sessions. La création avec
un rôle élevé reste refusée par conception : l’attribution passe par la gestion
des rôles.

## Démarrage vierge et certificat

Voir [deploy/README.md](deploy/README.md) : `deploy/bootstrap.ps1` crée la pile
d’identité, le portail et l’assistant depuis un environnement vide, et
`deploy/trust-local-ca.ps1` fait approuver l’autorité locale par Windows.

## Qualification navigateur

Les tests unitaires du frontend s’exécutent avec `npm test`. Le scénario
Playwright `tests/qualification.py` utilise un compte QA, les API déployées et
des images de qualification locales. La commande `--help` détaille les entrées.
`tests/l15b_browser.py` couvre la reprise de session, la réactivation,
le changement de mot de passe et de rôle, l’annulation de l’assistant, les
limites d’image et l’import JPEG. `tests/webcam_physical.py` mesure une caméra
physique sans conserver d’image. `tests/test_workbench.py` s’exécute dans l’image
de l’atelier. L’option `--train` importe un petit ZIP synthétique et enregistre un nouveau
modèle expérimental. Les captures et les résultats ont un répertoire de sortie
explicite. Les identifiants et les corpus restent hors Git.
