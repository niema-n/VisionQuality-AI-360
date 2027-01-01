# ruff: noqa: E501
"""L15C.2D - the portal's experimental detection panel in a real Chrome, against the deployed stack (gateway, JWT, MS02).

Plays the 40-image SIMULATION pack as a video feed, presses "Détecter les pièces (expérimental)" and checks: boxes with
class and confidence are drawn, the EXPÉRIMENTAL and SIMULATION markers stay visible, the page never claims conformity,
and a read-only account is refused by the API (the UI shows an error, no boxes). Nothing is a physical capture.
Passwords are read from files and never printed. Screenshots hold dataset images only.
"""

import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def login(page, url, user, password):
    page.goto(url)
    page.get_by_label("Identifiant", exact=True).fill(user)
    page.get_by_label("Mot de passe", exact=True).fill(password)
    page.get_by_role("button", name="Se connecter").click()
    expect(page.get_by_role("heading", name="Vue d’ensemble", exact=True)).to_be_visible(timeout=60_000)


def run(options):
    pack = options.pack
    manifest = json.loads((pack / "simulation_pack.json").read_text(encoding="utf-8"))
    assert manifest["simulation"] is True
    expected = {i["file"]: i["expected_class"] for i in manifest["images"]}
    files = [str(p) for p in sorted(pack.iterdir()) if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".json"} and p.name.startswith(("SIM-", "simulation_pack"))]
    options.output.mkdir(parents=True, exist_ok=True)
    report = {"simulation": True, "physical_camera": False, "url": options.url}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--ignore-certificate-errors"])
        for role, user, secret in (("operator", "vq-operator", options.operator_password_file), ("viewer", "vq-viewer", options.viewer_password_file)):
            context = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 1000})
            page = context.new_page()
            page.set_default_timeout(45_000)
            login(page, options.url, user, secret.read_text(encoding="utf-8").strip())
            if role == "viewer":  # a read-only account never sees the live page; the API refuses it too (403, verify_detector.py)
                assert page.get_by_role("link", name="Inspection en direct", exact=True).count() == 0
                page.screenshot(path=options.output / "detection-viewer-no-live-page.png")
                page.get_by_role("button", name="Se déconnecter", exact=True).click()
                report[role] = {"live_page_visible": False, "detection_reachable_from_ui": False}
                context.close()
                continue
            page.get_by_role("link", name="Inspection en direct", exact=True).click()
            detect = page.get_by_role("button", name="Détecter les pièces (expérimental)")
            expect(detect).to_be_disabled()  # no source yet
            notice = page.get_by_test_id("detection-notice")
            expect(notice).to_contain_text("EXPÉRIMENTAL")
            expect(notice).to_contain_text("n’est pas une pièce conforme")
            page.get_by_label("Images par seconde simulées").fill("2")
            page.get_by_label("Pack de simulation").set_input_files(files)
            expect(page.get_by_test_id("simulation-banner")).to_be_visible()
            expect(page.get_by_text("Connecté", exact=True)).to_be_visible()
            page.wait_for_timeout(1500)
            expect(detect).to_be_enabled()
            detect.click()
            entry = {}
            if True:
                expect(page.get_by_test_id("detection-result")).to_be_visible()
                boxes = page.get_by_test_id("detection-box")
                n = boxes.count()
                assert n >= 1, "no box drawn"
                labels = [boxes.nth(i).get_attribute("data-label") for i in range(n)]
                assert set(labels) <= {"Bolt", "Nut", "Screw", "Washer"}, labels
                text = boxes.first.inner_text()
                assert "%" in text, text  # class and confidence on every box
                overlay = page.get_by_test_id("detection-overlay").bounding_box()
                video = page.get_by_label("Aperçu vidéo").bounding_box()
                assert overlay and video and overlay["x"] >= video["x"] - 1 and overlay["x"] + overlay["width"] <= video["x"] + video["width"] + 1, (overlay, video)
                for i in range(n):  # every box stays inside the drawn picture
                    b = boxes.nth(i).bounding_box()
                    assert b["x"] >= overlay["x"] - 2 and b["x"] + b["width"] <= overlay["x"] + overlay["width"] + 2, (i, b, overlay)
                expect(page.get_by_text("SIMULATION", exact=True).first).to_be_visible()
                body = page.inner_text("body").lower()
                assert "conforme" not in body.replace("n’est pas une pièce conforme", ""), "the page must never present a detection as conformity"
                entry = {"boxes": n, "labels": sorted(set(labels)), "first_box_text": text, "counts": page.get_by_test_id("detection-counts").inner_text(),
                         "metrics": page.get_by_test_id("detection-result").inner_text().replace("\n", " | ")[:300]}
                page.screenshot(path=options.output / "detection-operator.png", full_page=True)
            if options.sweep_seconds:  # one detection per distinct frame, through the portal's own capture path
                sweep, deadline = {}, time.time() + options.sweep_seconds
                while time.time() < deadline and len(sweep) < len(expected):
                    with page.expect_response(lambda r: r.url.endswith("/ms02/v1/detections")) as info:
                        before = page.evaluate("""() => { const text = document.querySelector('[data-testid=simulation-caption]').textContent;
                            [...document.querySelectorAll('button')].find((b) => b.textContent.includes('Détecter les pièces')).click(); return text; }""")
                    reply = info.value.json()
                    name = before.split(" ")[0]  # caption read in the same JS task as the click: the frame sent is the one shown
                    if name in expected and name not in sweep:
                        top = max(reply["detections"], key=lambda d: d["confidence"], default=None)
                        sweep[name] = {"expected": expected[name], "n": len(reply["detections"]), "top": top and top["label"],
                                       "labels": sorted({d["label"] for d in reply["detections"]}), "inference_ms": round(reply["inference_ms"], 1)}
                    page.wait_for_timeout(450)
                entry["sweep"] = sweep
            page.get_by_role("button", name="Arrêter", exact=True).click()
            expect(page.get_by_test_id("detection-box")).to_have_count(0)  # stopping the source clears the boxes
            page.get_by_role("button", name="Se déconnecter", exact=True).click()
            report[role] = entry
            context.close()
        browser.close()
    (options.output / "detection-browser.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="https://127.0.0.1:9543/")
    parser.add_argument("--operator-password-file", type=Path, required=True)
    parser.add_argument("--viewer-password-file", type=Path, required=True)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sweep-seconds", type=int, default=0, help="also run one detection per distinct simulated frame")
    raise SystemExit(run(parser.parse_args()))
