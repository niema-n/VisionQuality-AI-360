"""Qualify the portal's SIMULATION mode against the real MS02 live WebSocket: latency, FPS and coverage.

The 40 authorised images of the simulation pack are played as a video feed by the portal (canvas stream), sampled
and sent through the existing WebSocket. Nothing here is a physical capture and nothing is kept from the feed except
measurements: per-frame round trip, MS02 status, image caption. A screenshot is taken to show the SIMULATION banner;
it holds dataset images only. The real webcam qualification stays pending.
"""

import argparse
import json
import math
import statistics
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

RECORD = """(() => {
  window.__sim = { events: [], pending: [] };
  const Native = window.WebSocket;
  window.WebSocket = new Proxy(Native, { construct(target, args) {
    const socket = new target(...args);
    const send = socket.send.bind(socket);
    socket.send = (data) => {
      if (typeof data !== 'string') {
        const caption = document.querySelector('[data-testid=simulation-caption]')?.textContent ?? null;
        window.__sim.pending.push({ sent: performance.now(), caption, bytes: data.size ?? data.byteLength ?? 0 });
      }
      return send(data);
    };
    socket.addEventListener('message', (event) => {
      try {
        const reply = JSON.parse(event.data);
        if (!['unknown', 'result', 'error'].includes(reply.status)) return;
        const frame = window.__sim.pending.shift();
        if (!frame) return;
        window.__sim.events.push({ ...frame, received: performance.now(), status: reply.status,
          code: reply.code ?? null, product: reply.recognition?.product ?? null,
          inference_ms: reply.analysis?.inference_ms ?? null });
      } catch (_) { /* control message */ }
    });
    return socket;
  }});
})()"""


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * q) - 1))] if ordered else None


def run(options):
    password = options.admin_password_file.read_text(encoding="utf-8").strip()
    pack = options.pack
    manifest = json.loads((pack / "simulation_pack.json").read_text(encoding="utf-8"))
    assert manifest["simulation"] is True
    files = [str(p) for p in sorted(pack.iterdir()) if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".json"}
             and p.name.startswith(("SIM-", "simulation_pack"))]
    options.output.mkdir(parents=True, exist_ok=True)
    report = {"simulation": True, "physical_camera": False, "images_saved": False, "url": options.url,
              "pack_images": len(manifest["images"]), "source_fps": options.fps}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--ignore-certificate-errors"])
        context = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 960})
        page = context.new_page()
        page.add_init_script(RECORD)
        page.set_default_timeout(45_000)
        page.goto(options.url)
        page.get_by_label("Identifiant", exact=True).fill(options.admin_user)
        page.get_by_label("Mot de passe", exact=True).fill(password)
        page.get_by_role("button", name="Se connecter").click()
        expect(page.get_by_role("heading", name="Vue d’ensemble", exact=True)).to_be_visible(timeout=60_000)
        page.get_by_role("link", name="Inspection en direct", exact=True).click()
        expect(page.get_by_role("button", name="Webcam", exact=True)).to_be_visible()
        # 1. a manifest that does not declare a simulation is refused, nothing starts
        bad = options.output / "not_a_simulation.json"
        bad.write_text(json.dumps({"simulation": False, "images": []}), encoding="utf-8")
        page.get_by_label("Pack de simulation").set_input_files([files[0], str(bad)])
        expect(page.get_by_text("pack refusé")).to_be_visible()
        report["refused_non_simulation_manifest"] = True
        # 2. the real pack
        page.get_by_label("Images par seconde simulées").fill(str(options.fps))
        page.get_by_label("Pack de simulation").set_input_files(files)
        banner = page.get_by_test_id("simulation-banner")
        expect(banner).to_be_visible()
        assert "SIMULATION" in banner.inner_text() and "aucune capture physique" in banner.inner_text()
        expect(page.get_by_text("Connecté", exact=True)).to_be_visible()
        report["banner"] = banner.inner_text()
        report["mode_label"] = page.locator("p.muted").first.inner_text()
        deadline = time.time() + options.timeout
        while time.time() < deadline:
            if len(page.evaluate("window.__sim.events")) >= options.frames:
                break
            page.wait_for_timeout(250)
        ui = {}
        for label in ("Images traitées", "FPS analysés", "Latence aller-retour p95"):
            ui[label] = page.get_by_text(label, exact=True).locator("..").locator("strong").inner_text()
        report["ui_metrics"] = ui
        page.screenshot(path=options.output / "simulation-mode.png", full_page=True)
        assert banner.is_visible(), "the SIMULATION banner must stay visible while the stream runs"
        events = page.evaluate("window.__sim.events")
        page.get_by_role("button", name="Arrêter", exact=True).click()
        expect(banner).to_be_hidden()
        report["banner_hidden_after_stop"] = True
        page.get_by_role("button", name="Se déconnecter", exact=True).click()
        browser.close()
    trips = [e["received"] - e["sent"] for e in events]
    span = (events[-1]["received"] - events[0]["sent"]) / 1000 if events else 0
    expected = {i["file"].split(".")[0]: i["expected_class"] for i in manifest["images"]}
    seen = {e["caption"].split(" ")[0].split(".")[0] for e in events if e["caption"]}
    by_class = {}
    for event in events:
        name = (event["caption"] or "").split(" ")[0].split(".")[0]
        klass = expected.get(name, "?")
        slot = by_class.setdefault(klass, {"frames": 0, "unknown": 0, "result": 0, "error": 0})
        slot["frames"] += 1
        slot[event["status"]] += 1
    inference = [e["inference_ms"] for e in events if e["inference_ms"] is not None]
    report.update({
        "frames_analysed": len(events), "seconds": round(span, 2),
        "fps_analysed": round(len(events) / span, 2) if span else 0,
        "round_trip_ms": {"p50": round(statistics.median(trips)), "p95": round(percentile(trips, 0.95)),
                          "max": round(max(trips))} if trips else None,
        "ms02_inference_ms_median": round(statistics.median(inference), 1) if inference else None,
        "statuses": {s: sum(1 for e in events if e["status"] == s) for s in ("unknown", "result", "error")},
        "products_recognised": sorted({e["product"] for e in events if e["product"]}),
        "distinct_images_analysed": len(seen), "pack_images": len(expected),
        "frames_by_expected_class": by_class,
        "sampling_interval_ms_configured": 200,
        "note": "FPS is capped by the portal's sampler (one frame in flight, 200 ms interval), not by the source",
    })  # fmt: skip
    (options.output / "simulation-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    ok = len(events) >= options.frames and not report["statuses"]["error"] and report["round_trip_ms"] is not None
    return 0 if ok else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="http://127.0.0.1:5173/")
    parser.add_argument("--admin-user", default="vq-admin")
    parser.add_argument("--admin-password-file", type=Path, required=True)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fps", type=int, default=5)
    parser.add_argument("--frames", type=int, default=120, help="analysed frames to wait for")
    parser.add_argument("--timeout", type=int, default=240)
    raise SystemExit(run(parser.parse_args()))
