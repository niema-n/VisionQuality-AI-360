# ruff: noqa: E501
"""L15ter.G T2 - publish the two L15ter runs to the MS04 MLflow tracking server (tracking only, never the Model Registry).

Runs inside a throw-away container that shares the network namespace of the MLflow container (the server is private
and only accepts its declared hosts), with these read-only mounts: /t/tracking.py (MS04's REST client), /export (the
payload written by ml/l15ter/mlflow_export.py) and this script; /out receives the receipt.

Idempotent: every run carries `l15ter_key` (content hash). A complete run with that key is left alone; an interrupted
upload (state != complete) is deleted and redone. Experiment and runs are tagged promotable=false, origin=synthetic.
"""

import hashlib
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, "/t")
from tracking import Tracking  # noqa: E402

ORIGIN = "http://127.0.0.1:5000"
EXPORT = Path("/export")
OUT = Path("/out")
KEY_TAG = "l15ter_key"
publisher = "docker/migration/publish_l15ter_mlflow.py"


def chunks(items, size):
    items = list(items)
    for start in range(0, len(items), size):
        yield dict(items[start:start + size])


def registered_models(api):
    return len(api.call("registered-models/search", query={"max_results": 100}).get("registered_models", []))


def find(api, experiment_id, key):
    found = api.call("runs/search", {"experiment_ids": [experiment_id], "filter": f"tags.{KEY_TAG} = '{key}'", "max_results": 10})
    return found.get("runs", [])


def publish():
    api = Tracking(ORIGIN)
    payload = json.loads((EXPORT / "payload.json").read_text(encoding="utf-8"))
    experiment = api.experiment(payload["experiment"])
    models_before = registered_models(api)
    receipt = {"experiment": payload["experiment"], "experiment_id": experiment, "tracking": "MS04 MLflow (central)",
               "protocol_sha256": payload["protocol_sha256"], "runs": {}, "model_registry": {"before": models_before}}
    for kind, run in payload["runs"].items():
        existing = find(api, experiment, run["key"])
        complete = [r for r in existing if r["data"]["tags"] and {t["key"]: t["value"] for t in r["data"]["tags"]}.get("l15ter_state") == "complete"
                    and r["info"]["status"] == "FINISHED"]
        for stale in existing:
            if stale not in complete:
                api.call("runs/delete", {"run_id": stale["info"]["run_id"]})
        if complete:
            info = complete[0]["info"]
            receipt["runs"][kind] = {"run_id": info["run_id"], "key": run["key"], "action": "existing", "status": info["status"]}
            continue
        tags = {**run["tags"], KEY_TAG: run["key"], "l15ter_state": "uploading", "source_tracking": "local-host-sqlite",
                "source_run_id": run["source_run_id"], "protocol_sha256": payload["protocol_sha256"],
                "model_registry": "not_registered", "promotable": "false", "origin": "synthetic", "published_by": publisher,
                "published_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        info = api.create(experiment, run["run_name"], tags)
        run_id = info["run_id"]
        for batch in chunks(run["params"].items(), 90):
            api.log(run_id, batch, {})
        metrics = {k: v for k, v in run["metrics"].items() if math.isfinite(v)}
        for batch in chunks(metrics.items(), 500):
            api.log(run_id, {}, batch)
        uploaded = []
        for artifact in run["artifacts"]:
            path = EXPORT / "artifacts" / artifact["name"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != artifact["sha256"]:
                raise SystemExit(f"artifact digest mismatch: {artifact['name']}")
            api.upload(info, path)
            uploaded.append(artifact["name"])
        api.call("runs/set-tag", {"run_id": run_id, "key": "l15ter_state", "value": "complete"})
        api.status(run_id, "FINISHED")
        receipt["runs"][kind] = {"run_id": run_id, "key": run["key"], "action": "created", "status": "FINISHED",
                                 "metrics": len(metrics), "params": len(run["params"]), "artifacts": uploaded}
    receipt["model_registry"]["after"] = registered_models(api)
    receipt["model_registry"]["unchanged"] = receipt["model_registry"]["before"] == receipt["model_registry"]["after"]
    # read back what the server holds
    for entry in receipt["runs"].values():
        stored = api.get(entry["run_id"])
        tags = {t["key"]: t["value"] for t in stored["data"]["tags"]}
        entry["stored"] = {"status": stored["info"]["status"], "metrics": len(stored["data"]["metrics"]), "params": len(stored["data"]["params"]),
                           "promotable": tags.get("promotable"), "state": tags.get("l15ter_state"), "artifact_uri": stored["info"]["artifact_uri"]}
    return receipt


if __name__ == "__main__":
    result = publish()
    (OUT / "mlflow_ms04.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result)[:1800])
