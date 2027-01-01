"""Check the published MS03 catalogue through the HTTPS gateway with real MS07 tokens (never prints secrets).

Run it in the gateway network namespace with `docker/net4` mounted at /g, the secrets at /s/secrets and the CA
at /s/ca.pem, as the other gateway checks do. Writes one JSON report to the path given as the first argument.
"""

import json
import sys

sys.path.insert(0, "/g")
from gw import SECRETS, call  # noqa: E402

DATASET = "synthetic-disc"
GOLD = "5a0c219f1b27671370f5073bb6646784ab7197d85f014740ed699686b182077b"


def login(user: str, audience: str = "vq360-ms03") -> tuple[int, str | None]:
    password = (SECRETS / f"{user}-password").read_text().strip()
    status, body, _ = call("POST", "/ms07/v1/auth/login", {"username": user, "password": password, "audience": audience})
    return status, body.get("access_token") if isinstance(body, dict) else None


def get(path: str, token: str | None = None):
    status, body, _ = call("GET", path, token=token)
    return status, body


report: dict = {}
for user in ("vq-data", "vq-viewer", "vq-operator"):
    status, token = login(user)
    report[f"login_{user}"] = status
    if token is None:
        continue
    for name, path in (("catalogue", "/ms03/api/v1/catalogue"), ("datasets", "/ms03/api/v1/datasets"),
                       ("versions", f"/ms03/api/v1/catalogue/{DATASET}/versions"),
                       ("publications", f"/ms03/api/v1/catalogue/{DATASET}/versions/{GOLD}/publications")):
        code, body = get(path, token)
        if user == "vq-data":
            if name == "catalogue":
                body = [row["id"] for row in body]
            elif name == "datasets":
                body = [(row["dataset_id"], row["license"]) for row in body["datasets"]]
            elif name == "publications":
                body = [{"layer": row["layer"], "decision": row["quality"].get("decision"),
                         "references": row["reference_count"]} for row in body]
            report[f"{user}_{name}"] = {"status": code, "body": body}
        else:
            report[f"{user}_{name}"] = code
    if user == "vq-data":
        report["unknown_dataset"] = get("/ms03/api/v1/catalogue/does-not-exist/versions", token)[0]
        report["tampered_token"] = get("/ms03/api/v1/catalogue", token[:-4] + "AAAA")[0]
report["no_token"] = get("/ms03/api/v1/catalogue")[0]
json.dump(report, open(sys.argv[1], "w"), indent=1, sort_keys=True)
print(json.dumps({key: (value["status"] if isinstance(value, dict) else value) for key, value in report.items()}, sort_keys=True))
