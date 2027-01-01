# Démarrage reproductible du portail

`bootstrap.ps1` crée depuis un environnement vide la pile d’identité du portail :
secrets, identité TLS locale, base MS07 neuve avec son administrateur et un
compte par rôle, assistant MS06, portail et gateway HTTPS. Docker est le seul
prérequis. Rien n’est repris des piles QA précédentes : chaque conteneur, réseau,
volume et secret est créé sous le nom choisi. L’instance principale MS07
(`visionquality360-authentication:dev`, port 8107) n’est ni reconstruite ni
retaguée.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File services/visionquality-frontend/deploy/bootstrap.ps1
```

Les ports par défaut (gateway 9443, MS07 9134, MS06 9136) coexistent avec la
pile QA, qui occupe 8443. `-Name`, `-GatewayPort`, `-Ms07Port`, `-Ms06Port` et
`-SubnetBase` permettent une seconde copie indépendante. Le script est
idempotent : relancé, il conserve les secrets et les comptes, et renouvelle le
certificat serveur s’il expire dans moins de 30 jours (redémarrer alors la
gateway pour qu’elle le recharge).

| Commande | Effet |
| --- | --- |
| `... bootstrap.ps1 -Down` | arrête la pile, conserve données et secrets |
| `... bootstrap.ps1 -Down -Purge` | supprime aussi volumes, réseau et secrets générés |
| `... bootstrap.ps1 -Rebuild` | reconstruit les images avant le démarrage |

## Ce qui est généré

`deploy/.state/<nom>/` (hors Git) contient `secrets/` (mots de passe de base,
clé de signature RSA, un fichier `vq-<compte>-password` par compte) et `tls/`.
Sur Windows, le bootstrap coupe l’héritage ACL et limite l’accès hôte à votre
compte, SYSTEM et Administrators. Docker Desktop lit les bind mounts avec votre
compte; PostgreSQL (uid 999) et MS07 (uid 10001) voient uniquement leurs fichiers
montés en lecture seule dans leurs conteneurs. Ne partagez pas le dossier
`.state`. Les comptes sont `vq-admin`, `vq-operator`, `vq-quality`, `vq-data`,
`vq-ml` et `vq-viewer`. Changez leur mot de passe depuis Administration.

## Certificat HTTPS local

`gen_local_tls.py` crée une autorité locale de cinq ans dont les contraintes de
noms limitent la confiance à `localhost`, `127.0.0.1` et `::1`, puis un
certificat serveur d’un an. Pour que Chrome ou Edge l’acceptent sans avertissement
(et autorisent la caméra), importez l’autorité dans le magasin de l’utilisateur :

```powershell
powershell.exe -NoProfile -File services/visionquality-frontend/deploy/trust-local-ca.ps1 -CaFile services/visionquality-frontend/deploy/.state/vq360/tls/ca/ca.pem
```

Windows affiche sa propre confirmation : comparez l’empreinte affichée par le
script. `-Remove` retire l’autorité. Firefox utilise un magasin distinct.

## Services métier et qualification des sept microservices

Ce bootstrap vierge ne démarre que MS06 et MS07, le portail et la gateway.
MS01 à MS05 exigent les artefacts qualifiés hors Git : volumes MLflow et poids
gelés, jeux de données et rapports MS03, exclusions L08, backbone ResNet-18,
identités de service et réseau de confiance. Il ne clone ni ne réentraîne ces
artefacts. La pile QA `start-qa.ps1` les réutilise et ses sept services passent
les contrôles de santé. Le démarrage complet des sept microservices dans un
nouvel espace isolé reste NO-GO jusqu’à la qualification d’un bundle de ces
artefacts et de leurs volumes/identités; voir le bilan L15 bis consolidé.
