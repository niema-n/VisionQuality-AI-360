# L15C MS06 bootstrap gate

## Diagnostic from `e8055d4d`

The isolated assistant still has `MS06_OLLAMA=http://host.docker.internal:11434`. The URL and Docker Desktop host alias are configured as intended, but the dependency does not exist in the current host session:

- `http://127.0.0.1:11434/` refuses the connection from Windows.
- A TCP probe from the isolated MS06 container to `host.docker.internal:11434` also returned `ConnectionRefusedError`; the published MS06 `/health/ready` endpoint returned HTTP 503.
- `ollama list` and `ollama ps` cannot connect; no Ollama command, Windows service, or process is installed/running.
- `%USERPROFILE%\.ollama\models` exists but contains no model files. There is no `ollama/ollama` image or container in the current Docker inventory.
- The L13 receipt records a previous Ollama 0.40.22 run of `qwen3-vl:2b-instruct`, digest `afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e`, and 2,019,054,058 resident bytes. That historical receipt does not prove the model is present now.
- The isolated MS06 readiness probe remains unhealthy because its qualified model endpoint is unavailable.

No image or model was pulled and no model files, assistant volumes, MS07 instance, or frozen vision weights were modified. No real assistant consultation can be run until an Ollama server with the exact qualified model digest is made available. After that prerequisite, verify `/api/tags` and `/api/ps`, compare the model digest, check MS06 readiness, then create an authenticated conversation and submit one real consultation against an allowed service. Capture response provenance, limitations, latency, and the model digest. Do not claim an assistant test from a health probe alone.

**Lot A result: NO-GO for a complete seven-service bootstrap.** MS01–MS05, MS07, Studio, gateway and isolated artefact restore remain healthy per the prior checkpoint; this update does not restart or change them. MS06 is the sole unresolved dependency.

## Re-entry criteria

1. A locally installed or already-running Ollama endpoint is reachable from the isolated MS06 container without copying or re-downloading model data.
2. Its exact `qwen3-vl:2b-instruct` digest matches the L13 receipt.
3. MS06 readiness passes and an authenticated, real service consultation returns grounded sources or a documented abstention.
4. The seven microservices and Studio stay healthy together for the qualification window; primary MS07, frozen models, and active volumes remain unchanged.

## Resolution on 2026-12-21 (Lot B)

The diagnostic above was incomplete: Ollama **was installed** (`%LOCALAPPDATA%\Programs\Ollama`, version 0.40.25) and `%USERPROFILE%\.ollama\models` holds four models (about 25 GB). Only the server process was not running; the earlier check did not find it because it was stopped, and the models directory was misread as empty. Nothing was installed, pulled or copied.

- `ollama serve` was started from a shell on `127.0.0.1:11434` (default binding; no firewall or bind change). It is not a Windows service: after a reboot it must be started again with `ollama serve`.
- `qwen3-vl:2b-instruct` is present with digest `afc393e3572c07db0bc84aa460d928a16c75f3fbb9ca9e0dccc4fbd2dafb573e`, identical to the L13 receipt and to MS06's pinned `MS06_MODEL_DIGEST`. All manifest blobs exist with the declared sizes. `/api/ps` reported 2,019,054,058 resident bytes after the consultation, the same figure as L13.
- The MS06 → Ollama connection needed no configuration change: `host.docker.internal:11434` is reachable from the isolated MS06 container with Ollama bound to loopback. `GET /health/ready` returns 200.
- Consultations (authenticated `vq-quality` user, access token for audience `vq360-ms06`, delegated per-service tokens in `X-ms0N-Authorization`):
  - No delegated token: documented abstention (0.1 s, model not invoked).
  - Delegated MS05 token, question on KPIs and alerts: status `evidence`, 2 sources (`kpis`, `alerts` on ms05), no limitations, 13.4 s. The model planned the tool calls; the facts come from MS05, not from the model.
  - Delegated MS04 token, question on registry models: abstention with `source_access_denied`. The isolated MS04 registry and MS01 containers are configured with issuer `http://127.0.0.1:8107` (the primary MS07) while tokens from the isolated MS07 carry `http://127.0.0.1:9234`; MS02, MS03 and MS05 use 9234. This mismatch is consistent with the refusal but was not isolated as the cause.

**Result: MS06 readiness GO, real model consultation GO for MS05-grounded evidence.** The seven-service bootstrap remains **not fully qualified**: MS01 and MS04 in the isolated stack must be recreated with `MS01_ISSUER`/`MS04_ISSUER=http://127.0.0.1:9234` and re-tested with delegated tokens before a GO is declared. This was not done here because it requires recreating those containers with the full isolated environment.

## Issuer correction and seven-service qualification (2026-12-21)

The isolated `vq360-l15c-ms01` (inspections, data) and `vq360-l15c-ms04-registry` (api) containers were recreated with `MS01_ISSUER` / `MS04_ISSUER` = `http://127.0.0.1:9234` (and therefore `MS03_JWT_ISSUER` on the MS01 data container). Only the issuer changed: same images, volumes, secrets, networks and ports (mount counts 6/2/3 unchanged), JWKS URLs were already `http://ms07-auth:8000/...`. Compose projects `vq360-l15c-ms01` and `vq360-l15c-ms04-registry` were used with the original override files; the primary MS07, CVAT, MS02, MS03, MS05, Studio and frozen models were not touched.

Verification:

- Through the isolated HTTPS gateway with the local CA: MS01, MS02, MS03, MS04, MS05 and MS06 each return 401 without a token and 200 with a user access token of their own audience (users `vq-quality` / `vq-data`); MS07 issues those tokens. This replaces the earlier 401-only probes.
- MS06 consultation delegated to MS04 and MS01: status `evidence`, sources `models` (ms04, 12 items) and `inspections` (ms01, "insufficient data": no inspections in the restored base), 7.7 s, no limitation. The earlier `source_access_denied` is resolved. An initial test round reported `no_verified_source` only because the test script was still sending a KPI question without an MS05 grant; the model, instrumented in the container, selected the `models` tool correctly.
- Application: portal `/` (HTML), `/runtime-config.json`, `/health/live` return 200 through the gateway; Studio `:8300` and MS06 `/health/ready` return 200; all 22 `vq360-l15b-verify-*` / `vq360-l15c-*` containers are healthy or exited 0 (one-shot migrations). `/ms02/v1/live` answers 426 because it expects a WebSocket upgrade.
- Ollama is still a manually started process (see above); the model was reloaded on demand within the MS06 30 s limit except for one cold reload (`model_unavailable`) after its 5 min keep-alive.

**Result: seven-service isolated bootstrap GO** (MS01–MS07 healthy together, JWTs verified per audience, MS06 consulting two services through the real model). This is infrastructure qualification only; it does not lift the dataset or model gates.
