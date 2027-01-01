"""DEP.3C.B: prediction -> review -> validated label -> MS05 evaluation, in an isolated qualification stack (run inside the gateway).

The labels are QUALIFICATION labels: the ground truth of the public MVTec AD test split (good/ vs broken_*/), written through
the real MS01 review endpoint with a reason that says so. They are not human reviews and never touch an operational stack.
Writes /out/labels-run.json: what was created and the confusion computed independently from the MS01 responses.
"""
# ruff: noqa: E501

import json
import os
import sys
import time
import uuid

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402


def fresh_png(path):
    """The evaluation images are excluded from operational use (422): a perturbed copy is a new operational image."""
    import io

    from PIL import Image

    image = Image.open(path).convert("RGB")
    image.putpixel((0, 0), (1, 2, 3))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()

REASON = "DEP3C qualification label: ground truth of the public test split, not a human review"
PLAN = {  # product -> (good images, defect images, left unreviewed, marked unresolved)
    "bottle": ("good", ["broken_large", "broken_small"], 5, 5, 2, 1),
    "metal_nut": ("good", ["bent", "color"], 3, 3, 1, 0),
    "screw": ("good", ["scratch_head"], 2, 2, 0, 0),
}


def expectation(created, before, before_abstained=None):
    before_abstained = before_abstained or {}
    """Independent expectation, computed only from the MS01 responses and the labels written above."""
    expected = {}
    for product in PLAN:
        cell = {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "abstained_defect": 0, "abstained_normal": 0}
        counts = {"reviewed": 0, "pending": 0, "unresolved": 0, "abstained": 0}
        mine = [c for c in created if c["product"] == product]
        for item in mine:
            label = item["label"]
            counts["abstained"] += item["decision"] == "human_review_required"  # orthogonal to the labelling state
            if label is None:
                counts["pending"] += 1
            elif label == "unresolved":
                counts["unresolved"] += 1
            else:
                counts["reviewed"] += 1
                if item["decision"] == "human_review_required":
                    cell["abstained_defect" if label == "defect" else "abstained_normal"] += 1
                else:
                    cell[("tp" if item["above_threshold"] else "fn") if label == "defect" else ("fp" if item["above_threshold"] else "tn")] += 1
        counts["pending"] += before[product]
        counts["abstained"] += before_abstained.get(product, 0)
        expected[product] = {"records": len(mine) + before[product], "labels": counts, "confusion": cell}
    return expected


def main():
    operator = login("operator", "ms01")
    created = []
    before = {}  # unreviewed inspections already in the throw-away stack (counted as pending, never labelled)
    for product in PLAN:
        status, listing, _ = call("GET", f"/ms01/v1/inspections?product={product}&source=operational&limit=50", token=operator)
        before[product] = len([r for r in listing if r.get('product') == product]) if status == 200 and isinstance(listing, list) else 0
    for product, (good, bad, n_good, n_bad, *_rest) in PLAN.items():
        items = [(good, f"{good}/{i:03d}.png", "normal") for i in range(n_good)]
        items += [(bad[i % len(bad)], f"{bad[i % len(bad)]}/{i:03d}.png", "defect") for i in range(n_bad)]
        for kind, rel, truth in items:
            path = f"/ds/{product}/test/{rel}"
            if not os.path.exists(path):
                continue
            data = fresh_png(path)
            key = str(uuid.uuid4())
            for _attempt in range(4):
                status, body, _ = call("POST", f"/ms01/v1/inspections?product={product}&source=operational", raw=data, token=operator, headers={"Content-Type": "image/png", "Idempotency-Key": key})
                if status in (200, 201):
                    break
                time.sleep(3)
            assert status in (200, 201), f"{product} {rel}: {status} {str(body)[:200]}"
            result = body.get("result", body)
            created.append({"id": body["id"], "product": product, "kind": kind, "truth": truth, "revision": body.get("revision", 0),
                            "decision": result.get("decision"), "above_threshold": bool(result.get("above_threshold")),
                            "registry_version": result.get("registry_version"), "model_version": result.get("model_version")})
    # review: the last `pending` items of each product stay pending, the first `unresolved` are labelled unresolved
    reviewer = login("quality", "ms01")  # inspections:review belongs to quality_manager and admin, not to operators
    reviews = {"posted": 0, "replay_statuses": []}
    for product in PLAN:
        mine = [c for c in created if c["product"] == product]
        pending, unresolved = PLAN[product][4:]
        keep = len(mine) - pending
        for index, item in enumerate(mine[:keep]):  # noqa: B007
            verdict = "unresolved" if index < unresolved else item["truth"]
            item["label"] = verdict
            body = {"expected_revision": item["revision"], "verdict": verdict, "reason": REASON}
            status, event, _ = call("POST", f"/ms01/v1/inspections/{item['id']}/reviews", body, token=reviewer)
            assert status == 201, f"review {item['id']}: {status} {str(event)[:200]}"
            reviews["posted"] += 1
            if index == 0:  # replay of the same revision must not create a second label
                status2, _, _ = call("POST", f"/ms01/v1/inspections/{item['id']}/reviews", body, token=reviewer)
                reviews["replay_statuses"].append(status2)
        for item in mine[keep:]:
            item["label"] = None
    manager = login("quality", "ms05")
    runs = []
    for _ in range(2):  # the second cycle must change nothing (idempotence)
        status, run, _ = call("POST", "/ms05/v1/runs", {}, token=manager)
        runs.append({"status": status, "run": str(run)[:160]})
        time.sleep(20)
    expected = expectation(created, before)
    json.dump({"created": created, "reviews": reviews, "runs": runs, "expected": expected, "before": before}, open("/out/labels-run.json", "w"), indent=1)
    print(json.dumps({"inspections": len(created), "reviews": reviews, "runs": runs}, indent=1)[:900])


def recount():
    """After the fact: unreviewed inspections created by earlier attempts in this throw-away stack count as pending."""
    run = json.load(open("/out/labels-run.json"))
    operator = login("operator", "ms01")
    listing_all = []
    for product in PLAN:
        status, listing, _ = call("GET", f"/ms01/v1/inspections?product={product}&source=operational&limit=50", token=operator)
        assert status == 200 and len(listing) < 50, (status, len(listing))
        if not listing_all:
            listing_all = [row for row in listing]
        mine = [row for row in listing if row.get("product") == product]
        run["before"][product] = len(mine) - len([c for c in run["created"] if c["product"] == product])
    ids = {c["id"] for c in run["created"]}
    abstained = {product: 0 for product in PLAN}
    for row in listing_all:
        if row["id"] not in ids:
            decision = (row.get("result") or row).get("decision")
            abstained[row["product"]] += decision == "human_review_required"
    run["expected"] = expectation(run["created"], run["before"], abstained)
    json.dump(run, open("/out/labels-run.json", "w"), indent=1)
    print(json.dumps(run["before"]))


recount() if "--recount" in sys.argv else main()
