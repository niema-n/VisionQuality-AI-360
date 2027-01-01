"""Small MLflow REST client for the private L07 tracking server."""

import json
from pathlib import Path, PurePosixPath
from time import time
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener


class Tracking:
    def __init__(self, origin: str) -> None:
        parsed = urlsplit(origin)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.username
                or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            raise ValueError("Use the local MLflow tracking origin")
        self.origin = origin.rstrip("/")
        self.opener = build_opener(ProxyHandler({}))

    def call(self, resource, data=None, *, query=None):
        url = self.origin + "/api/2.0/mlflow/" + resource
        if query:
            url += "?" + urlencode(query)
        body = json.dumps(data).encode() if data is not None else None
        request = Request(url, data=body, headers={"Content-Type": "application/json"})
        with self.opener.open(request, timeout=30) as response:
            return json.load(response)

    def experiment(self, name):
        try:
            return self.call("experiments/get-by-name", query={"experiment_name": name})["experiment"]["experiment_id"]
        except HTTPError as exc:
            with exc:
                if exc.code != 404 or json.load(exc).get("error_code") != "RESOURCE_DOES_NOT_EXIST":
                    raise
        return self.call("experiments/create", {"name": name})["experiment_id"]

    def create(self, experiment, name, tags):
        return self.call("runs/create", {
            "experiment_id": experiment, "run_name": name, "start_time": int(time() * 1000),
            "tags": [{"key": key, "value": str(value)} for key, value in tags.items()],
        })["run"]["info"]

    def get(self, run_id):
        return self.call("runs/get", query={"run_id": run_id})["run"]

    def status(self, run_id, status):
        return self.call("runs/update", {"run_id": run_id, "status": status, "end_time": int(time() * 1000)})

    def log(self, run_id, params, metrics):
        now = int(time() * 1000)
        return self.call("runs/log-batch", {
            "run_id": run_id, "params": [{"key": key, "value": str(value)} for key, value in params.items()],
            "metrics": [{"key": key, "value": value, "timestamp": now, "step": 0} for key, value in metrics.items()],
        })

    def artifact_url(self, info, filename):
        uri = urlsplit(info["artifact_uri"])
        root = PurePosixPath(uri.path.lstrip("/"))
        if (uri.scheme != "mlflow-artifacts" or uri.netloc or uri.query or uri.fragment or not root.parts
                or ".." in root.parts or Path(filename).name != filename or filename in {"", ".", ".."}):
            raise ValueError("Unexpected MLflow artifact URI")
        return self.origin + "/api/2.0/mlflow-artifacts/artifacts/" + quote((root / filename).as_posix(), safe="/")

    def upload(self, info, file: Path):
        url = self.artifact_url(info, file.name)
        with file.open("rb") as source:
            request = Request(url, data=source, method="PUT", headers={
                "Content-Type": "application/octet-stream", "Content-Length": str(file.stat().st_size),
            })
            with self.opener.open(request, timeout=90) as response:
                response.read()
