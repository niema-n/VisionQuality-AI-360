# Contrat de validation JWT MS07 · v1

MS07 signe les access tokens avec RS256. La clé privée reste dans MS07. Chaque consommateur configure l’émetteur et l’URL JWKS correspondante à l’installation, puis obtient les clés publiques sur `/.well-known/jwks.json` depuis cet emplacement de confiance. Rafraîchir le cache JWKS au plus tard après 60 secondes. Sur un `kid` inconnu, tenter un rafraîchissement borné en fréquence et refuser le jeton tant que la clé est absente.

## Validation

1. Accepter le jeton Bearer et l’en-tête JWT composé de `alg=RS256`, `typ=at+jwt` et d’un `kid` connu. Le `kid` est l’empreinte RFC 7638 du JWK public RSA. Résoudre la clé dans le JWKS configuré, avec `kty=RSA`, `use=sig`, `alg=RS256` et un module d’au moins 2048 bits.
2. Vérifier la signature avec une liste d’algorithmes limitée à RS256 et comparer exactement `iss` et l’unique chaîne `aud` à la configuration du consommateur. Vérifier `exp`, `iat` et `nbf` en secondes Unix entières, avec `iat=nbf` et une durée valide de 300 secondes au maximum. Synchroniser les horloges. Le vérificateur de référence n’applique aucune tolérance temporelle.
3. Exiger `sub` et `jti` sous forme d’UUID v4 canoniques. Pour `principal_type=user`, exiger également `sid` au même format. Pour `principal_type=service`, exiger des permissions comprises dans les droits techniques de l’audience et l’absence de `sid`. Chaque client technique a son propre `sub` et une seule audience.
4. Exiger `permissions` sous forme d’une liste unique de codes autorisés pour l’audience. Contrôler à chaque opération le code requis, le type de principal admis et la propriété de l’objet si applicable. Répondre `401` à un jeton invalide et `403` à un principal valide aux droits insuffisants.

Le paquet `vq360-jwt-contract` contient le vérificateur public, les audiences, les permissions et la structure du principal. Il requiert PyJWT avec son support cryptographique. MS03 utilise ce paquet directement. MS07 fournit également l’adaptateur `ms07_authentication.jwt_contract` pour ses propres routes. Voir aussi [RFC 8725](https://www.rfc-editor.org/rfc/rfc8725) et [la référence PyJWT](https://pyjwt.readthedocs.io/en/stable/api.html).

## Audiences et RBAC

| Audience | Service | Permissions exposées à cette audience |
| --- | --- | --- |
| `vq360-ms07` | Authentication | `users:read`, `users:manage`, `roles:manage`, `audit:read` |
| `vq360-ms01` | Inspection | `inspections:read`, `inspections:create`, `inspections:review`, `inspections:export`. Le service `svc-ms05-analytics` reçoit en plus `inspections:analytics`, jamais attribuée à un humain. |
| `vq360-ms02` | Computer Vision | `inspections:read`, `inspections:create` |
| `vq360-ms03` | Data Engineering | `datasets:read`, `datasets:write` |
| `vq360-ms04` | ML Lifecycle | `models:read`, `models:write`, `models:publish`, `models:deploy` |
| `vq360-ms05` | Quality Intelligence | `quality:read`, `quality:manage` |
| `vq360-ms06` | Diagnostic | `diagnostics:read`, `diagnostics:create` |
| `vq360-ms07-ms03-introspection` | Autorité de session MS07 | `sessions:introspect:ms03`, réservé à `svc-ms03-publication` |
| `vq360-ms07-ms04-introspection` | Autorité de session MS07 | `sessions:introspect:ms04`, réservé à `svc-ms04-governance` |
| `vq360-ms07-ms01-introspection` | Autorité de session MS07 | `sessions:introspect:ms01`, réservé à `svc-ms01-workflow` |
| `vq360-ms07-ms05-introspection` | Autorité de session MS07 | `sessions:introspect:ms05`, réservé à `svc-ms05-quality` |

| Rôle | Attribution |
| --- | --- |
| `admin` | Toutes les permissions du catalogue |
| `operator` | Lecture et création d’inspections, lecture des diagnostics |
| `data_engineer` | Lecture et écriture des datasets |
| `ml_engineer` | Lecture des datasets, lecture et écriture des modèles |
| `quality_manager` | Lecture des inspections, lecture et création des diagnostics, lecture et publication des modèles |
| `viewer` | Lecture des inspections |

Un humain demande une audience au login. Par défaut, son access token cible MS07. Le refresh conserve l’audience initiale. Un access token contient uniquement les permissions de son audience. La CLI permet de provisionner des identités techniques pour les audiences métier avec un sous-ensemble explicite des droits de lecture, de création ou d’écriture. Les opérations d’administration et la publication des modèles sont réservées à des principaux humains autorisés.

MS03 exige `datasets:read` pour ses routes de lecture. Dans Compose, son émetteur attendu par défaut est
`http://127.0.0.1:8107`, et le JWKS est chargé via `http://ms07-auth:8000/.well-known/jwks.json`.
MS03 conserve jusqu’à 16 clés pendant 60 secondes, limite les réponses à 32 KiB et les opérations
réseau à 2 secondes par délai socket. Les tentatives de rafraîchissement sont espacées de 5 secondes
au minimum, y compris après un échec. Un `kid` inconnu ou une clé dont le cache a expiré entraîne
un `401` tant que le JWKS de confiance ne permet pas la vérification.

MS02 utilise `inspections:read` pour consulter les candidats et
`inspections:create` pour déclencher une analyse en mémoire. Les audiences
MS01 et MS02 restent distinctes. Une future opération persistante sensible
nécessitera un contrat d’introspection dédié à MS02.

## Révocation et rotation des clés

Chaque refresh token est généré aléatoirement, présenté une seule fois au client et conservé sous empreinte SHA-256. La session a une durée absolue de 7 jours par défaut. Les clients sérialisent les demandes de refresh par session. Une demande concurrente peut être traitée comme une réutilisation et révoquer toute la famille, même après un premier succès. L’utilisateur doit alors se reconnecter.

Dans MS07, la désactivation, la déconnexion et la révocation invalident immédiatement les access tokens de la session après validation de l’état en base. Le changement de rôle et de mot de passe révoque toutes les sessions de la personne. Pour révoquer une session émise pour une audience métier, utiliser un jeton MS07 du même utilisateur avec l’endpoint de sessions. Les consommateurs qui vérifient localement un access token déjà émis continuent de l’accepter jusqu’à son expiration, au maximum 300 secondes, même après une désactivation, un changement de rôle ou une réutilisation de refresh token.

Les lectures MS03 appliquent cette fenêtre résiduelle. La publication MS03 exige une vérification
locale du JWT et une décision de session faisant autorité dans MS07.

En qualification Docker de T2.2 ter, MS07 a émis un jeton de 300 secondes puis révoqué sa session.
Le refresh a répondu `401` immédiatement et les lectures de contrôle MS03 avant échéance ont
répondu `200`. La première lecture après échéance a répondu `401`, 298,9 secondes après la révocation.

## Introspection interne de session MS01

Sur le même écouteur TLS, `POST /v1/internal/inspection-introspection`
vérifie l’état de la session humaine MS01 et le droit courant de créer,
réviser ou exporter. L’accès exige le jeton du client dédié
`svc-ms01-workflow`. La migration `0003_inspection_review` accorde les
droits de révision et d’export à `quality_manager` et `admin`.

## Introspection interne de session MS05

La migration `0004_quality_intelligence` fournit `quality:read` (`admin`,
`quality_manager`, `ml_engineer`) et `quality:manage` (`admin`,
`quality_manager`) pour l’audience `vq360-ms05`. Le client TLS
`svc-ms05-quality` appelle `POST /v1/internal/quality-introspection` avec
le jeton humain MS05 et le droit demandé `quality:manage` pour créer une
exécution, figer une référence ou acquitter une alerte. Une session révoquée
entraîne un `401`. Le service renvoie `403` si le droit manque et `503` si
l’autorité est indisponible. Les lectures conservent la fenêtre JWT résiduelle
de 300 secondes au maximum.

## Introspection interne de session MS04

Le même écouteur TLS fournit le jeton technique de `svc-ms04-governance`
via `POST /v1/internal/service-tokens`. L’audience
`vq360-ms07-ms04-introspection` est réservée à cette identité.
`POST /v1/internal/model-introspection` reçoit le jeton humain MS04 et
le droit demandé `models:publish` ou `models:deploy`. MS07 renvoie
l’état actif et l’autorisation courante. Le rôle qualité approuve.
Le droit de déploiement est réservé à l’administrateur.

## Introspection interne de session MS03

Les deux routes ci-dessous sont exposées uniquement sur l’écouteur TLS
`https://ms07-authority:8443` du profil Compose `authority`. Le client vérifie
le nom du serveur et la chaîne de confiance. Leur contrat s’inspire de
[RFC 7662](https://www.rfc-editor.org/rfc/rfc7662) et couvre ce seul échange interne.

| Route | Contrat |
| --- | --- |
| `POST /v1/internal/service-tokens` | Le client `svc-ms03-publication` présente son identifiant et son secret dans le corps JSON. MS07 délivre un JWT RS256 de 60 secondes au maximum, avec l’audience et la permission dédiées. |
| `POST /v1/internal/introspection` | Le JWT technique est transmis en Bearer. Le JWT humain est transmis dans le champ JSON `token`. MS07 valide les deux jetons et contrôle en base l’identité technique, le compte humain, la propriété de la session, son audience, son expiration, sa révocation et les droits actuels. |

L’introspection porte exclusivement sur un JWT humain pour `vq360-ms03`.
Elle renvoie `{"active":false}` pour un jeton ou une session invalide, et
`{"active":true,"write_allowed":true|false}` pour une session active. Le droit
d’écriture exige `datasets:write` à la fois dans le JWT et dans les droits
actuels en base. Les refus du jeton technique répondent `401` ou `403`.
L’API publique garde ses routes de jetons et de sessions ordinaires. Le
jeton technique dédié possède une audience distincte et ne permet ni lecture
ni écriture dans MS03.

La réponse est `no-store`. MS03 applique un délai socket de trois secondes
par échange, refuse les redirections et ne met aucune décision positive en
cache. Il vérifie la session à nouveau avant la publication. La fenêtre
résiduelle couvre l’intervalle entre la dernière décision et le commit MS03.
Voir le [contrat OpenAPI interne](introspection-openapi.json).

Pour une rotation planifiée, configurer un montage en lecture seule de clés publiques PEM via `MS07_PREVIOUS_PUBLIC_KEYS_DIR`. Prépublier la nouvelle clé publique avec l’ancienne clé encore active, puis laisser expirer les caches JWKS avant d’activer la nouvelle clé privée. Maintenir l’ancienne clé publique disponible pendant au moins la durée maximale des jetons signés avec elle. Pour une clé compromise, retirer la clé publique concernée et purger les caches des consommateurs. La persistance des clés et l’horloge de l’émetteur doivent être préservées entre redémarrages.
