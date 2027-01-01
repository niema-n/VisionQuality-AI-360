# L13 · Sélection locale et contrat d’outils

Le benchmark compare deux modèles multimodaux déjà présents dans Ollama. Chaque
modèle traite les mêmes cinq cas, en français, avec six threads, un contexte de
4096 jetons, une graine 42, une température de 0 et `num_gpu=0`. Les cas couvrent
un appel de catalogue à froid, le même type d’appel à chaud, les arguments d’un
appel KPI, une image synthétique avec couleur connue et une abstention. Le cas à
froid doit terminer sous 90 s et chaque cas à chaud sous 60 s. Le seuil mémoire
est de 6 Gio pour le modèle chargé selon `/api/ps`, avec zéro octet de VRAM.
Les appels et les réponses de contrôle doivent tous être exacts. Le temps mur
inclut l’inférence et les coûts locaux HTTP. Ces mesures couvrent un échantillon
ciblé, avec une exécution de chaque cas par candidat.

```powershell
uv run --no-project --python 3.13 services/ms06-assistant/benchmark.py --output evidence/ms06-l13/benchmark.json qwen3-vl:2b-instruct qwen3-vl:4b-instruct
```

## Résultats

Ollama 0.40.22, Intel Core i7-1365U, code de sortie `0`.

| Modèle | Cas exacts | Mémoire Ollama | Catalogue froid / chaud | KPI chaud | Image | Décision |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen3-VL 2B Instruct | 5/5 | 2,02 Go | 12,56 / 1,21 s | 1,89 s | 59,58 s | GO |
| Qwen3-VL 4B Instruct | 5/5 | 3,59 Go | 17,22 / 2,78 s | 3,74 s | 84,21 s | NO-GO sur le seuil image |

MS06 épingle `qwen3-vl:2b-instruct`, digest
`afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e`.
L’image se situe près du seuil de qualification sur cette machine.

## Contrat métier

| Service | Outils et données autorisées | Droit utilisateur |
| --- | --- | --- |
| MS01 | Historique récent et fiche d’inspection, modèle exact et revue | `inspections:read` |
| MS02 | Inventaire des modèles et inférence éphémère d’une image fournie | `inspections:read`, `inspections:create` pour inférer |
| MS03 | Catalogue et métadonnées des jeux de données | `datasets:read` |
| MS04 | Catalogue de produits et inventaire des versions de modèles | `models:read` |
| MS05 | Indicateurs, alertes et prévisions opérationnelles | `quality:read` |

Chaque délégation utilise un JWT humain émis pour le service destinataire, du
même sujet que le JWT MS06. MS06 vérifie signature, audience et permission avant
l’appel. Le service source applique ses règles habituelles, dont la visibilité
des inspections. Les en-têtes de délégation restent en mémoire pour le tour en
cours. Les outils sélectionnent des chemins définis dans le code, avec des
arguments typés et un budget d’appels. La seule requête métier POST autorisée
effectue une inférence MS02 en mémoire sur une image fournie par l’utilisateur.

La sélection des outils traite le texte de la demande et les références
récentes vérifiées, comme un code produit ou un identifiant d’inspection.
Une image, un document ou une réponse d’outil fait
l’objet d’une analyse sans outils disponibles. Les résultats authentifiés
sont structurés et accompagnés d’une référence de source. Une observation
générée reste une hypothèse. En l’absence de données ou de droit, la réponse
exprime une abstention. Les recommandations gardent une validation humaine,
obligatoire dans le cas Screw.

La qualification L14 exige des appels réels aux cinq services, une inférence
et une description visuelle, l’isolation des historiques, le refus d’une
identité déléguée tierce, le refus des chemins et outils hors contrat, une
abstention en cas de panne et une preuve de persistance Docker.

Voir le [contrat Chat Ollama](https://docs.ollama.com/api/chat), le [contrat
Tool Calling](https://docs.ollama.com/capabilities/tool-calling) et la [mesure du
modèle en mémoire](https://docs.ollama.com/api/ps).
