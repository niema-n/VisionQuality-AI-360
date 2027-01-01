# TLS local : autorité de certification de la pile de qualification

Mesuré le 2026-12-26 sur `.vq360/state-full/tls/` du clone vierge `VQ360 clean test` (profil `full`, préfixe `vq360fullb`).

| Élément | Valeur |
|---|---|
| Fichier à importer (certificat public seulement) | `<clean-clone>\.vq360\state-full\tls\ca\ca.pem` |
| Sujet | `O=VisionQuality AI 360 local, CN=VisionQuality local CA` (auto-signé) |
| Validité | 2026-12-25 00:21 UTC → 2031-12-26 |
| Empreinte SHA-256 | `05:82:3E:65:01:B4:5F:3A:E1:76:79:B4:43:E9:0A:B3:68:31:60:A4:36:1B:55:05:E6:03:08:B4:D8:DD:DA:A0` |
| Empreinte SHA-1 (thumbprint Windows) | `DC789E70E4BDC781DCC5C87E3197596B3BFB1E72` |
| Contraintes | `CA:TRUE, pathlen:0` ; usages Certificate Sign / CRL Sign ; **Name Constraints critiques : seulement `localhost`, `127.0.0.1`, `::1`** |
| Origine | générée au premier démarrage par `deploy/vq360.py` (aucun secret dans Git) ; sa clé privée `ca-key.pem` reste dans le même dossier, ACL limitée à l'utilisateur et à SYSTEM |
| Certificat de la passerelle | `CN=localhost`, SAN `DNS:localhost, IP:127.0.0.1, IP:::1`, usage serveur, valide jusqu'au 2027-12-26 ; `openssl verify` contre ce CA : **OK** |
| Certificats internes (autorité MS07, éditeur MS03) | signés par un second CA « session » (non importé, usage interne aux conteneurs), SAN `ms07-authority` et `localhost,127.0.0.1` ; `openssl verify` : OK |

Le portail est joint par `https://127.0.0.1:9843/` : l'adresse figure dans les SAN. Le CA ne peut signer, par construction, que des noms locaux; même en cas de fuite de sa clé, il ne permet pas d'usurper un site public.

## Importer (utilisateur Windows courant, sans droits administrateur) — À FAIRE PAR VOUS APRÈS CONTRÔLE
1. Contrôler l'empreinte du fichier :
   `certutil -hashfile "<clean-clone>\.vq360\state-full\tls\ca\ca.pem" SHA256`
   Le résultat doit être `05823e6501b45f3ae17679b443e90ab3683160a4361b5505e60308b4d8dddaa0`.
2. Importer dans le magasin « Autorités de certification racines de confiance » **de l'utilisateur** (Windows demande une confirmation) :
   `certutil -user -addstore Root "<clean-clone>\.vq360\state-full\tls\ca\ca.pem"`
3. Ne jamais importer `ca-key.pem` ni un fichier `*-key.pem`.

## Valider sans ignorer les erreurs de certificat
Pile démarrée (`start.ps1 -Profile full`), puis :
`.venv-vq360\Scripts\python.exe deploy\tls_browser_check.py https://127.0.0.1:9843/ "<clean-clone>\.vq360\state-full"`
Chrome est lancé sans `--ignore-certificate-errors` : un CA non approuvé fait échouer le script avec l'erreur de certificat.

## Retirer le CA après la qualification
`Get-ChildItem Cert:\CurrentUser\Root | Where-Object Thumbprint -eq 'DC789E70E4BDC781DCC5C87E3197596B3BFB1E72' | Remove-Item`
(ou `certutil -user -delstore Root DC789E70E4BDC781DCC5C87E3197596B3BFB1E72`). Supprimer le dossier `state-full` régénère un autre CA au prochain démarrage : il faudra alors réimporter la nouvelle empreinte.

Statut : **aucune modification du magasin de confiance n'a été faite.**
