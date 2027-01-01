"""Qualify the provisioned Grafana dashboards through Grafana itself (L16.1): list, then run every panel expression
via the provisioned Prometheus datasource. Reports panels with data, empty panels and query errors (parse errors fail).
Usage: python observability/qualify_dashboards.py <grafana-url> <admin-password-file>
"""
# ruff: noqa: E501
from __future__ import annotations

import base64
import json
import sys
import urllib.parse
import urllib.request


def get(url: str, auth: str):
    request = urllib.request.Request(url, headers={"Authorization": "Basic " + auth})
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 - loopback Grafana
        return json.load(response)


def main(base: str, secret_file: str) -> int:
    password = open(secret_file, encoding="utf-8").read().strip()
    auth = base64.b64encode(f"admin:{password}".encode()).decode()
    found = get(f"{base}/api/search?type=dash-db", auth)
    errors = 0
    total = with_data = empty = 0
    for item in sorted(found, key=lambda i: i["uid"]):
        dash = get(f"{base}/api/dashboards/uid/{item['uid']}", auth)["dashboard"]
        counts = [0, 0, 0]
        for panel in dash["panels"]:
            for target in panel.get("targets", []):
                expr = target["expr"].replace("$data_origin", ".*")
                query = urllib.parse.urlencode({"query": expr})
                try:
                    data = get(f"{base}/api/datasources/proxy/uid/vq360-prometheus/api/v1/query?{query}", auth)
                except Exception as error:  # noqa: BLE001
                    print("  QUERY ERROR", panel["title"], str(error)[:120])
                    errors += 1
                    continue
                counts[0] += 1
                if data["data"]["result"]:
                    counts[1] += 1
                else:
                    counts[2] += 1
        print(f"{item['uid']:16} folder={item.get('folderTitle')!s:24} queries={counts[0]} with_data={counts[1]} empty={counts[2]}")
        total += counts[0]
        with_data += counts[1]
        empty += counts[2]
    print(f"dashboards={len(found)} queries={total} with_data={with_data} empty={empty} errors={errors}")
    return 1 if errors or len(found) != 5 else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1].rstrip("/"), sys.argv[2]))
