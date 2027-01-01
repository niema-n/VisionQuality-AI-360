# ruff: noqa: E501
"""L15ter.G T2 - export the two local MLflow runs (fit, test) to a neutral payload for MS04's tracking server.

Host tool (`.venv-train`, read-only on the local MLflow store). It copies parameters, tags, finite metrics and the
artifacts exactly as recorded, with a content key per run so that publishing is idempotent. It trains nothing.
"""

import hashlib
import json
import math
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "evidence" / "l15ter" / "mlflow_export"
RUNS = REPO / "evidence" / "l15ter" / "run" / "mlflow_runs.json"
STORE = "sqlite:///" + (REPO / "runs" / "l15c2" / "mlflow" / "mlflow.db").as_posix()


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def main() -> int:
    import mlflow  # noqa: PLC0415
    from mlflow.tracking import MlflowClient  # noqa: PLC0415

    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    mlflow.set_tracking_uri(STORE)
    client = MlflowClient()
    ids = json.loads(RUNS.read_text(encoding="utf-8"))
    protocol = hashlib.sha256((REPO / "ml" / "l15ter" / "protocol.json").read_bytes()).hexdigest()
    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "artifacts").mkdir(parents=True)
    payload = {"experiment": ids["experiment"], "protocol_sha256": protocol, "runs": {}}
    for kind, run_id in ids["runs"].items():
        run = client.get_run(run_id)
        metrics = {k: v for k, v in run.data.metrics.items() if math.isfinite(v)}
        skipped = sorted(k for k, v in run.data.metrics.items() if not math.isfinite(v))
        artifacts = []
        for info in client.list_artifacts(run_id):
            folder = [info] if not info.is_dir else client.list_artifacts(run_id, info.path)
            for item in folder:
                source = Path(client.download_artifacts(run_id, item.path))
                flat = item.path.replace("/", "__")
                shutil.copyfile(source, OUT / "artifacts" / flat)
                artifacts.append({"name": flat, "source_path": item.path,
                                  "sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "bytes": source.stat().st_size})
        body = {"kind": kind, "run_name": run.info.run_name, "tags": {k: v for k, v in run.data.tags.items()
                                                                         if not k.startswith("mlflow.")},
                "params": dict(run.data.params), "metrics": metrics, "skipped_non_finite_metrics": skipped,
                "artifacts": sorted(artifacts, key=lambda a: a["name"])}
        key = hashlib.sha256(canonical({"protocol": protocol, "run": body})).hexdigest()
        payload["runs"][kind] = {"source_run_id": run_id, "source_start_ms": run.info.start_time, "key": key, **body}
    (OUT / "payload.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"out": str(OUT), "runs": {k: {"key": v["key"][:16], "metrics": len(v["metrics"]),
                                                     "params": len(v["params"]), "artifacts": len(v["artifacts"]),
                                                     "skipped": len(v["skipped_non_finite_metrics"])}
                                                for k, v in payload["runs"].items()}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
