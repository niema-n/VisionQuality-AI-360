"""Idempotent MLflow registry enrollment and checksum-verified weight access."""

import hashlib
import json
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from tracking import Tracking

from .store import GovernanceError

MAX_WEIGHT_BYTES = 32 * 2**20


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def tag_pairs(values):
    return [{"key": key, "value": str(value)} for key, value in values.items()]


class Registry(Tracking):
    def __init__(self, origin: str):
        url = urlsplit(origin)
        if (url.scheme not in {"http", "https"} or url.hostname not in {"mlflow", "localhost", "127.0.0.1"}
                or url.path not in {"", "/"} or url.username is not None or url.query or url.fragment):
            raise ValueError("Invalid MLflow origin")
        self.origin = origin.rstrip("/")
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def checked(self, resource, data=None, *, query=None):
        try:
            return self.call(resource, data, query=query)
        except (OSError, HTTPException, ValueError, KeyError):
            raise GovernanceError("registry_unavailable", 503) from None

    def artifact(self, info, filename, maximum):
        try:
            with self.opener.open(self.artifact_url(info, filename), timeout=5) as response:
                payload = response.read(maximum + 1)
        except (OSError, HTTPException, ValueError, KeyError):
            raise GovernanceError("registry_unavailable", 503) from None
        if len(payload) > maximum:
            raise GovernanceError("artifact_size_invalid", 503)
        return payload

    def register(self, record) -> int:
        name, run_id = record["name"], record["l07_run_id"]
        source = record["artifact_uri"].rstrip("/") + "/" + record["artifact_name"]
        try:
            self.call("registered-models/get", query={"name": name})
        except HTTPError as exc:
            with exc:
                if exc.code != 404:
                    raise GovernanceError("registry_unavailable", 503) from None
            self.checked("registered-models/create",
                         {"name": name, "description": "Frozen L07/L08 experimental evidence"})
        except (OSError, HTTPException, ValueError):
            raise GovernanceError("registry_unavailable", 503) from None
        matches = self.checked("model-versions/search", query={"filter": f"name = '{name}'", "max_results": 100})
        if matches.get("next_page_token"):
            raise GovernanceError("ambiguous_registry_history")
        versions = [row for row in matches.get("model_versions", []) if row.get("run_id") == run_id]
        tags = {
            "vq360.l07_run_id": run_id, "vq360.l08_run_id": record["l08_run_id"],
            "vq360.product": record["product"], "vq360.algorithm": record["algorithm"],
            "vq360.gold_version": record["gold_version"], "vq360.gold_dvc": record["gold_dvc"],
            "vq360.sha256": record["model_sha256"], "vq360.preprocessing": record["preprocessing"],
            "vq360.configuration": json.dumps(record["configuration"], sort_keys=True),
            "vq360.threshold": record["threshold"], "vq360.pixel_threshold": record["pixel_threshold"],
            "vq360.compatibility": record["compatibility"], "vq360.limitations": record["limitations"],
            "vq360.official_metrics": json.dumps(record["official_summary"], sort_keys=True),
        }
        if not versions:
            result = self.checked("model-versions/create", {"name": name, "source": source, "run_id": run_id,
                                                          "tags": tag_pairs(tags)})
            versions = [result["model_version"]]
        if len(versions) != 1 or versions[0]["source"] != source:
            raise GovernanceError("registry_identity_conflict")
        version = versions[0]["version"]
        pinned = self.checked("model-versions/get", query={"name": name, "version": version})["model_version"]
        if pinned["status"] != "READY" or pinned["run_id"] != run_id or pinned["source"] != source:
            raise GovernanceError("registry_version_conflict")
        existing = {row["key"]: row["value"] for row in pinned.get("tags", [])}
        for key, value in tags.items():
            if existing.get(key) != str(value):
                self.checked("model-versions/set-tag", {"name": name, "version": version, "key": key,
                                                        "value": str(value)})
        if record["candidate"]:
            self.checked("registered-models/alias", {"name": name, "alias": "candidate", "version": version})
        return int(version)

    def weight(self, model: dict) -> bytes:
        record = model["evidence"]
        pinned = self.checked("model-versions/get", query={"name": model["name"], "version": model["version"]})
        version = pinned["model_version"]
        source = record["artifact_uri"].rstrip("/") + "/" + record["artifact_name"]
        if (version["status"] != "READY" or version["source"] != source
                or version["run_id"] != model["id"] or int(version["version"]) != model["version"]):
            raise GovernanceError("registry_version_conflict", 503)
        payload = self.artifact(record, record["artifact_name"], MAX_WEIGHT_BYTES)
        if hashlib.sha256(payload).hexdigest() != model["sha256"]:
            raise GovernanceError("artifact_integrity_error", 503)
        return payload
