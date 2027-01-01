"""Run the guided capture page in Chrome with its FAKE camera: page, gates and server together.

Everything goes to a temporary folder that is deleted afterwards, and the server is started with --allow-fake-device,
which exists only for this test: a real session refuses a camera that calls itself fake, so none of these frames can
enter the capture set. Usage: python capture_browser.py --plan pilot_plan.csv [--shots 3]
"""

import argparse
import csv
import hashlib
import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))
import webcam_capture_server as cs  # noqa: E402

CONSTANTS = {"operator": "QA", "camera_id": "chrome-fake-device", "lighting": "fake", "background": "fake",
             "consent_ref": "TEST-ONLY", "lot_id": "PILOT", "exposure_ms": "auto", "white_balance_k": "auto",
             "focus_locked": "no", "scale_target_outside_boxes": "yes"}  # fmt: skip


def main(options):
    work = Path(tempfile.mkdtemp(prefix="capture-test-"))
    try:
        with options.plan.open(encoding="utf-8-sig", newline="") as handle:
            plan = list(csv.DictReader(handle))
        session = cs.CaptureSession(plan, plan[0]["session_id"], work / "captures", work / "manifests", CONSTANTS,
                                    angles=2, allow_fake_device=True)
        server, token = cs.serve(session, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/?t={token}&still=999&move=0&stable=500&blur=1"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", args=["--use-fake-device-for-media-stream",
                                                                        "--use-fake-ui-for-media-stream"])
            page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
            page.set_default_timeout(30_000)
            page.goto(url)
            page.get_by_role("button", name="Démarrer la caméra").click()
            first = session.parts[0]["part_id"]
            page.wait_for_function(f"document.querySelector('#progress').innerText.includes('{first}')")
            for _ in range(options.shots * 40):
                if len(session.events) >= options.shots:
                    break
                page.wait_for_timeout(250)
            messages = page.evaluate("document.querySelector('#msg').innerText")
            gates = page.evaluate("document.querySelector('#gates').innerText")
            instruction = page.evaluate("document.querySelector('#instr').innerText")
            page.screenshot(path=work / "page.png")
            browser.close()
        rows = []
        if session.manifest_path.is_file():
            with session.manifest_path.open(encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
        digests = all(hashlib.sha256((session.dir / r["image"]).read_bytes()).hexdigest() == r["sha256"] for r in rows)
        report = {
            "fake_camera_test": True, "shots_saved": len(session.events), "last_message": messages,
            "gates_line": gates, "next_instruction": instruction, "manifest_rows": len(rows),
            "resolutions": sorted({r["resolution"] for r in rows}), "sha256_match_files": digests,
            "parts": sorted({r["part_id"] for r in rows}), "auto_captures": sum(1 for e in session.events if e["auto"]),
        }
        print(json.dumps(report, indent=2))
        server.shutdown()
        return 0 if len(session.events) >= options.shots and report["sha256_match_files"] else 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--shots", type=int, default=3)
    raise SystemExit(main(parser.parse_args()))
