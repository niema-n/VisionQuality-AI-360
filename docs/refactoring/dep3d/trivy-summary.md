# Trivy 0.67.2 (image `aquasec/trivy@sha256:e2b22eac59c02003d8749f5b8d9bd073b62e30fefaef5b7c8371204e0a4b0c08`), vulnérabilités HIGH et CRITICAL, 2026-12-31

Noms d'images : `_` remplace `/` et `:`. Compte de vulnérabilités (une même CVE compte une fois par paquet et par cible).

| Image | CRITICAL | HIGH | avec correctif |
|---|---:|---:|---:|
| `gcr.io_cadvisor_cadvisor_v0.55.1` | 4 | 104 | 105 |
| `grafana_grafana_12.4.18` | 0 | 15 | 15 |
| `nginx_stable-alpine` | 0 | 9 | 9 |
| `postgres_15-alpine` | 1 | 32 | 33 |
| `postgres_16-alpine` | 1 | 32 | 33 |
| `prom_alertmanager_v0.35.1` | 0 | 14 | 14 |
| `prom_prometheus_v3.17.0` | 0 | 12 | 12 |
| `python_3.13-slim` | 0 | 59 | 5 |
| `visionquality360-data-engineering_net11` | 2 | 25 | 5 |
| `vq360-frontend_net12` | 0 | 9 | 9 |
| `vq360-ms01_net11` | 2 | 43 | 23 |
| `vq360-ms02_net12` | 3 | 43 | 24 |
| `vq360-ms03-minio_l05` | 11 | 174 | 157 |
| `vq360-ms04-registry_net11` | 2 | 43 | 23 |
| `vq360-ms04-tracking_net7` | 2 | 43 | 23 |
| `vq360-ms05_net13` | 2 | 43 | 23 |
| `vq360-ms06_net11` | 12 | 92 | 82 |
| `vq360-ms07_net12` | 2 | 43 | 23 |
| `vq360-studio-workbench_net7` | 4 | 45 | 24 |

## DEP.3D.B : images net14 (2026-12-31, Trivy 0.67.2, mêmes options)

| Image | CRITICAL | HIGH | avec correctif |
|---|---:|---:|---:|
| `vq360-ms02_net14` | 2 | 25 | 5 |
| `vq360-ms06_net14` | 2 | 25 | 5 |

Les 5 correctifs restants sont les copies de `msgpack`, `urllib3` (et `setuptools`) embarquées dans `pip/_vendor` du Python système ; les 2 CRITICAL (`libsqlite3-0`, `zlib1g`) n'ont pas de correctif Debian publié. Détail et mesures compensatoires : `docs/refactoring/dep3db-report.md`.
