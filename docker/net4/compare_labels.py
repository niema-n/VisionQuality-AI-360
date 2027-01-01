"""DEP.3C.B host-side check: the metrics MS05 exports (read from Prometheus) against the expectation computed independently by
verify_labels.py from the MS01 responses. Usage: compare_labels.py LABELS_RUN_JSON PROMETHEUS_CONTAINER [OUT_JSON]."""
# ruff: noqa: E501

import json
import subprocess
import sys
import urllib.parse


def query(container, expression):
    url = "http://127.0.0.1:9090/api/v1/query?query=" + urllib.parse.quote(expression)
    out = subprocess.run(["docker", "exec", container, "wget", "-qO-", url], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)["data"]["result"]


def metric(container, name, origin="production"):
    return {tuple(sorted((k, v) for k, v in r["metric"].items() if k not in {"__name__", "instance", "job", "service", "data_origin"})): float(r["value"][1])
            for r in query(container, f'{name}{{data_origin="{origin}"}}')}


def main(path, container, out):
    run = json.load(open(path))
    labels, confusion = metric(container, "vq360_quality_labelled_records"), metric(container, "vq360_quality_confusion_records")
    coverage, ratios = metric(container, "vq360_quality_label_coverage_ratio"), metric(container, "vq360_quality_performance_ratio")
    records = metric(container, "vq360_quality_records")
    rows, ok = [], True
    for product, exp in run["expected"].items():
        for state, value in exp["labels"].items():
            got = labels.get((("product", product), ("state", state)))
            rows.append((product, f"labels.{state}", value, got))
        for cell, value in exp["confusion"].items():
            rows.append((product, f"confusion.{cell}", value, confusion.get((("cell", cell), ("product", product)))))
        rows.append((product, "records", exp["records"], records.get((("product", product),))))
        total, reviewed = exp["records"], exp["labels"]["reviewed"]
        cov = reviewed / total if total else None
        rows.append((product, "coverage", cov, coverage.get((("product", product),))))
        c = exp["confusion"]
        decided = c["tp"] + c["fp"] + c["fn"] + c["tn"]
        expected_ratios = {"precision": c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else None,
                           "recall": c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else None,
                           "false_positive_rate": c["fp"] / (c["fp"] + c["tn"]) if c["fp"] + c["tn"] else None,
                           "accuracy": (c["tp"] + c["tn"]) / decided if decided else None}
        for name, value in expected_ratios.items():
            rows.append((product, f"ratio.{name}", value, ratios.get((("metric", name), ("product", product)))))
    result = []
    for product, name, expected, got in rows:
        same = (expected is None and got is None) or (expected is not None and got is not None and abs(expected - got) < 1e-9)
        ok &= same
        result.append({"product": product, "metric": name, "expected": expected, "exported": got, "match": same})
        if not same:
            print("MISMATCH", product, name, expected, got)
    json.dump({"ok": ok, "rows": result}, open(out, "w"), indent=1)
    print("checked", len(result), "values; all match" if ok else "MISMATCHES")
    return 0 if ok else 1


sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "compare-labels.json"))
