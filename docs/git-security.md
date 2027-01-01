# Git security: findings, guards and residual risk

Checked on 2026-12-21 after an accidental `git add -f services` (later undone with `git reset`). No value of any secret was printed or copied into this note.

## Findings

| Check | Result |
|---|---|
| Index | Empty (0 staged files). |
| Last three commits (`c24be5d3`, `47bc1b9a`, `36bcb37e`, 23 files) | No sensitive path (`.state`, `.secrets`, `.venv`, caches, keys, `.env`, password or token files). Content scan for private key blocks, JWT-shaped strings, cloud and VCS tokens and secret-like literals: no hit except one 43-character identifier that is a test function name (false positive). |
| Tracked files by name | None matches a forbidden path rule (`check_staged.py --tracked`). |
| Remote | Nothing was pushed. |

## Guards added

- `.gitignore` (secrets block): `**/.state/`, `**/.secrets/`, `**/service-secrets/`, `**/secrets/`, extension-less secret files (`*-password`, `*_password`, `*-secret`, `*_secret`, `*-token`, `*.secret`, `*.password`), `.git-credentials`, `*.p8`, `*.jks`, `*.kdbx`, on top of the existing `*.pem`, `*.key`, `.env.*`, `.secrets/`. The 38 tracked files that match ignore rules were already tracked before and are unchanged. Ignore rules never stop `git add -f`, hence the hook below.
- `tools/security/check_staged.py`: blocks a commit when the staged change contains a forbidden path or a secret-shaped added line. It reports `path:line [rule]` only. Escape hatches that stay reviewable are a trailing `secretscan: allow` comment or a glob in `.secretscan-allow`. 30 tests (`tools/security/tests`) cover every path rule, every content rule, placeholders, JSON keys, escape hatches, added-lines-only and the real repository.
- Installed locally with `sh tools/security/install_pre_commit.sh` (writes `.git/hooks/pre-commit`; it was installed here and proven to block a staged probe file). `core.hooksPath` is deliberately not used: this repository relies on the Git LFS hooks in `.git/hooks`, and `hooksPath` would disable them. The hook is not versioned, so each clone must run the installer; `.pre-commit-config.yaml` carries the same check (`vq-staged-guard`) for the pre-commit framework, and `.github/workflows/secret-scan.yml` (TruffleHog) remains the server-side net.

## Residual risk from the accidental index

`git add -f` wrote 3,904 loose objects into `.git/objects` on 2026-12-21. They are unreachable from every ref and reflog entry, so `git push` and `git fetch` will not transfer them. Measured with `tools/security/purge_sensitive_objects.py` (dry run):

- 105 sensitive-looking local files (all under ignored paths: `.state`, `.secrets`, `.env`, key material) were compared by content hash; 47 distinct loose blobs with exactly their content exist in the object store.
- The other loose objects are virtual-environment and cache files of no sensitivity.
- Two further matches are benign and reachable by design: `dev/.env` is byte-identical to the tracked `dev/.env.example`, and an empty log file equals the empty blob.

Exposure exists only if the `.git` directory itself is copied, archived or backed up to a shared location: the same secrets already sit in clear in the ignored working-tree folders on this disk. Git would delete the objects on its own after the default two-week prune expiry once a `gc` runs, which is not guaranteed soon (4,881 loose objects, below the 6,700 auto-gc trigger).

Do **not** run a blanket `git prune --expire=now`: three unreachable commits from 2026-12-09 and 2026-12-20 (a dev-environment commit and two stash/WIP snapshots) would be lost. The targeted option is `python tools/security/purge_sensitive_objects.py --apply`, which deletes only those 47 loose blobs, never commits, trees, refs or packs. It is irreversible, so it was not run. No secret rotation is needed: the secrets never left this machine, and the rotation decision would only change if the `.git` directory had been shared.
