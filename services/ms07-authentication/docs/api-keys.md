# Clés API des identités techniques (DEP.3A T4)

Statut : **déployé dans la pile principale en `net12`** (migration `0005_api_keys`), exposé par la passerelle (`/ms07/v1/auth/api-key-tokens`, `/ms07/v1/api-keys`). Qualification HTTPS : `docs/refactoring/dep3a2/t4-api-keys-https.json`.

## Principe

Une clé API n'appelle jamais directement MS01 à MS06. Elle s'échange contre un **jeton JWT court** (RS256, audience du service demandé),
de sorte que JWT et RBAC restent l'unique mécanisme d'autorisation des services. Le contrat partagé `vq360-jwt-contract` est inchangé.

| Élément | Règle |
|---|---|
| Format | `vqk_<8>_<43>` (secret affiché une seule fois à la création) |
| Stockage | empreinte SHA-256 et préfixe seulement, jamais le secret |
| Porteur | compte de type SERVICE uniquement (jamais un humain, jamais une identité d'introspection) |
| Scopes | intersection des scopes de la clé et des scopes du compte |
| Expiration | `ttl_days` de 1 à 90 (30 par défaut) |
| Quota | 5 clés actives par compte |
| Rotation | `POST /v1/api-keys/{id}/rotation` ; `grace_seconds` 0 à 3600 (0 = ancienne clé révoquée aussitôt) |
| Révocation | `DELETE /v1/api-keys/{id}` (idempotent) ; compte désactivé = clé inutilisable |
| Jeton émis | `POST /v1/auth/api-key-tokens`, durée min(durée d'accès, 300 s), aucun jeton de rafraîchissement |
| Limitation | 60 échanges par minute et par clé (429 + `Retry-After`), verrouillage par pair après échecs répétés |
| Audit | `api_key_created/rotated/revoked/token_issued/rejected/rate_limited`, sans secret |
| Erreur | réponse uniforme « Invalid API key » (pas d'énumération) |
| Administration | permission humaine existante `users:manage` |

## Preuves

`services/ms07-authentication/tests/test_api_keys.py` : 10 tests sur PostgreSQL réel. La suite MS07 complète passe (51 tests, deux exécutions consécutives).

## Limites

- Un JWT déjà émis reste valable jusqu'à son expiration (300 s au plus) après la révocation de la clé : 296,5 s mesurées avant le refus. Seuls les nouveaux échanges sont refusés aussitôt.
- Rollback : la migration 0005 se défait (`downgrade`) ; les lignes de `api_keys` doivent être sauvegardées avant (voir le rapport DEP.3A.2).
- L'échange par clé API ne remplace pas la connexion humaine ; les rôles humains restent protégés par JWT/RBAC.
- Aucun test de charge réel sur le taux de 60 par minute.
