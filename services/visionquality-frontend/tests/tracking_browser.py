# ruff: noqa: E501
"""Qualify the portal's multi-object tracking (SIMULATION) in a real Chrome against an ISOLATED stack: frontend -> gateway -> JWT -> MS02 -> detector -> ByteTrack.

The tracking pack (tools/tracking_pack.py) slides four authorised dataset photos over a canvas like parts on a belt. Nothing is a physical capture and nothing
is kept except measurements and a screenshot of dataset images. The real webcam / physical qualification stays pending.
"""

import argparse
import json
import math
import re
import statistics
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

RECORD = """(() => {
  window.__trk = { events: [], opened: [], pending: [], handshakes: [] };
  const Native = window.WebSocket;
  window.WebSocket = new Proxy(Native, { construct(target, args) {
    const socket = new target(...args);
    window.__trk.opened.push(String(args[0]));
    const send = socket.send.bind(socket);
    socket.send = (data) => {
      if (typeof data === 'string') { try { const h = JSON.parse(data); window.__trk.handshakes.push({ source: h.source ?? null, has_token: typeof h.token === 'string', keys: Object.keys(h).sort() }); } catch (_) {} }
      else window.__trk.pending.push(performance.now());
      return send(data);
    };
    socket.addEventListener('message', (event) => {
      try {
        const r = JSON.parse(event.data);
        const sent = window.__trk.pending.shift();
        window.__trk.events.push({ status: r.status, sent: sent ?? null, received: performance.now(), code: r.code ?? null, frame: r.frame_index ?? null,
          ids: (r.tracks ?? []).map((t) => t.id), states: (r.tracks ?? []).map((t) => t.state), labels: (r.tracks ?? []).map((t) => t.label),
          unique: r.counts?.unique_tracks_confirmed ?? null, conformity: r.conformity_claimed ?? null, scope: r.scope ?? null, session: r.session_id ?? null,
          server_total_ms: r.timing_ms?.total ?? null, detect_ms: r.timing_ms?.detect ?? null, server_fps: r.server_fps ?? null, dropped: r.dropped_frames ?? null,
          outcomes: (r.tracks ?? []).map((t) => t.outcome), reasons: (r.tracks ?? []).map((t) => t.route?.reason) });
      } catch (_) { /* control message */ }
    });
    return socket;
  }});
})()"""


def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * q) - 1))] if ordered else None


def run(o):
    password = o.admin_password_file.read_text(encoding="utf-8").strip()
    manifest = json.loads((o.pack / "simulation_pack.json").read_text(encoding="utf-8"))
    assert manifest["simulation"] is True
    files = [str(p) for p in sorted(o.pack.iterdir()) if p.suffix.lower() in {".png", ".json"} and p.name.startswith(("TRK-", "simulation_pack"))]
    o.output.mkdir(parents=True, exist_ok=True)
    report = {"simulation": True, "physical_camera": False, "images_saved": False, "url": o.url, "pack_frames": manifest["frames"], "source_fps": o.fps, "sampler_fps": o.sampler, "tls_note": "Chrome strict TLS, no certificate bypass" if o.strict else "Chrome ran with --ignore-certificate-errors on an isolated stack (its CA is not trusted by the machine)"}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=[] if o.strict else ["--ignore-certificate-errors"])
        ctx = browser.new_context(ignore_https_errors=not o.strict, viewport={"width": 1440, "height": 1100})
        page = ctx.new_page()
        page.add_init_script(RECORD)
        page.set_default_timeout(60_000)
        page.goto(o.url)
        page.get_by_label("Identifiant", exact=True).fill(o.admin_user)
        page.get_by_label("Mot de passe", exact=True).fill(password)
        page.get_by_role("button", name="Se connecter").click()
        expect(page.get_by_role("heading", name="Vue d’ensemble", exact=True)).to_be_visible(timeout=90_000)
        page.get_by_role("link", name="Inspection en direct", exact=True).click()
        expect(page.get_by_role("button", name="Webcam", exact=True)).to_be_visible()
        if o.expect_recoverable:  # sessions closed without being stored (browser closed, incident): offered, recovered through MS01 only
            expect(page.get_by_test_id("history-recoverable")).to_be_visible(timeout=30_000)
            report["recoverable_notice"] = page.get_by_test_id("history-recoverable").inner_text()
            page.get_by_test_id("history-recover").click()
            expect(page.get_by_test_id("history-recovered")).to_contain_text("récupérée", timeout=30_000)
            report["recovered_text"] = page.get_by_test_id("history-recovered").inner_text()
            page.wait_for_timeout(1500)
            report["recoverable_gone_after_recovery"] = page.get_by_test_id("history-recoverable").count() == 0
        # --- tracking OFF first: the classic live path must be unchanged (regression)
        page.get_by_label("Images par seconde simulées").fill(str(o.fps))
        page.get_by_label("Pack de simulation").set_input_files(files[:6] + [files[-1]])
        expect(page.get_by_text("Connecté", exact=True)).to_be_visible()
        deadline = time.time() + 40
        while time.time() < deadline and len([e for e in page.evaluate("window.__trk.events") if e["status"] in ("unknown", "result")]) < 4:
            page.wait_for_timeout(250)
        classic = page.evaluate("window.__trk")
        report["classic_live"] = {"ws": classic["opened"], "statuses": sorted({e["status"] for e in classic["events"]}), "tracking_panel_visible": page.get_by_test_id("tracking-notice").count() > 0}
        assert report["classic_live"]["ws"][0].endswith("/ms02/v1/live") and not report["classic_live"]["tracking_panel_visible"]
        page.get_by_role("button", name="Arrêter", exact=True).click()
        page.evaluate("window.__trk.events.length = 0; window.__trk.opened.length = 0; window.__trk.handshakes.length = 0; window.__trk.pending.length = 0")
        # --- tracking ON
        page.get_by_label("Suivi multi-objets").check()
        page.get_by_label("Pack de simulation").set_input_files(files)
        expect(page.get_by_test_id("simulation-banner")).to_be_visible()
        expect(page.get_by_test_id("tracking-notice")).to_be_visible()
        expect(page.get_by_test_id("tracking-simulation-notice")).to_be_visible()
        notice = page.get_by_test_id("tracking-notice").inner_text()
        assert "n’est pas une pièce conforme" in notice and "EXPÉRIMENTAL" in notice
        report["tracking_notice"], report["simulation_notice"] = notice, page.get_by_test_id("tracking-simulation-notice").inner_text()
        expect(page.get_by_test_id("tracking-result")).to_be_visible(timeout=90_000)
        deadline = time.time() + o.timeout
        while time.time() < deadline:
            if len([e for e in page.evaluate("window.__trk.events") if e["status"] == "tracking"]) >= o.frames:
                break
            page.wait_for_timeout(250)
        trk = page.evaluate("window.__trk")
        ui = {
            "tracks_visible": page.get_by_test_id("tracks-visible").inner_text(), "tracks_unique": page.get_by_test_id("tracks-unique").inner_text(),
            "fps_received": page.get_by_test_id("tracking-fps").inner_text(), "dropped": page.get_by_test_id("tracking-dropped").inner_text(),
            "counts_line": page.get_by_test_id("tracking-counts").inner_text(),
        }
        rows = page.get_by_test_id("tracking-row")
        row_texts = [rows.nth(i).inner_text() for i in range(rows.count())]
        boxes = page.get_by_test_id("track-box")
        box_ids = [boxes.nth(i).get_attribute("data-track-id") for i in range(boxes.count())]
        result_text = page.get_by_test_id("tracking-result").inner_text()
        page.screenshot(path=o.output / "tracking-simulation.png", full_page=True)
        assert page.get_by_test_id("simulation-banner").is_visible()
        page.get_by_role("button", name="Arrêter", exact=True).click()
        expect(page.get_by_test_id("simulation-banner")).to_be_hidden()
        report["after_stop"] = {"overlay_gone": page.get_by_test_id("tracking-overlay").count() == 0, "tracking_result_gone": page.get_by_test_id("tracking-result").count() == 0}
        # history (T5): the stopped session is persisted in MS01 and shown with its proofs
        expect(page.get_by_test_id("history-persisted")).to_contain_text("enregistrée", timeout=30_000)
        session_id = page.evaluate("window.__trk.events.find((e) => e.session)?.session")
        page.locator(f'button[title="{session_id}"]').click()  # the row button shows the short id; the full id is its title
        expect(page.get_by_test_id("history-detail")).to_be_visible(timeout=30_000)
        history = {"persisted_note": page.get_by_test_id("history-persisted").inner_text(), "notice": page.get_by_test_id("history-notice").inner_text(), "rows": page.get_by_test_id("history-row").count(),
                   "origin_badge_simulation": page.get_by_test_id("history-row").first.inner_text().count("SIMULATION") > 0, "abstentions": page.get_by_test_id("history-abstentions").inner_text(),
                   "classes": page.get_by_test_id("history-classes").inner_text(), "events": page.get_by_test_id("history-events").inner_text(), "proofs": page.get_by_test_id("history-proofs").inner_text(),
                   "detail_tracks": page.get_by_test_id("history-track").count(), "detail_text_conforme": bool(re.search(r"\bconforme\b", page.get_by_test_id("history-detail").inner_text(), re.I))}
        page.screenshot(path=o.output / f"history-{o.sampler}fps.png", full_page=True)
        report["history"] = history
        page.get_by_role("button", name="Se déconnecter", exact=True).click()
        browser.close()
    ev = [e for e in trk["events"] if e["status"] == "tracking"]
    trips = [e["received"] - e["sent"] for e in ev if e["sent"] is not None]
    span = (ev[-1]["received"] - ev[0]["received"]) / 1000 if len(ev) > 1 else 0
    seen_ids = sorted({i for e in ev for i in e["ids"]})
    last = ev[-1]
    report.update({
        "ws_opened": trk["opened"], "handshake": trk["handshakes"][:1], "tracking_replies": len(ev), "other_statuses": sorted({e["status"] for e in trk["events"] if e["status"] != "tracking"}),
        "errors": [e["code"] for e in trk["events"] if e["status"] == "error"], "seconds": round(span, 2), "fps_received": round((len(ev) - 1) / span, 2) if span else 0,
        "round_trip_ms": {"p50": round(statistics.median(trips)), "p95": round(percentile(trips, 0.95)), "max": round(max(trips))} if trips else None,
        "server_total_ms_median": round(statistics.median([e["server_total_ms"] for e in ev]), 1), "server_detect_ms_median": round(statistics.median([e["detect_ms"] for e in ev]), 1),
        "single_session": len({e["session"] for e in ev}) == 1, "conformity_ever_claimed": any(e["conformity"] is not False for e in ev), "scope_values": sorted({e["scope"] for e in ev}),
        "unique_tracks_final": last["unique"], "distinct_ids_seen": len(seen_ids), "ids_seen": seen_ids, "ids_monotonic_unique": last["unique"] >= len(seen_ids) - 0,
        "outcomes_seen": sorted({o_ for e in ev for o_ in e["outcomes"]}), "route_reasons_seen": sorted({r for e in ev for r in e["reasons"]}),
        "timeline": [{"frame": e["frame"], "unique": e["unique"], "ids": e["ids"], "states": e["states"]} for e in ev],
        "pack_duration_s": round(manifest["frames"] / o.fps, 1), "within_first_pass": span < manifest["frames"] / o.fps,
        "ui": ui, "ui_rows": len(row_texts), "ui_row_sample": row_texts[:3], "ui_overlay_box_ids": box_ids,
        "ui_text_mentions_conforme_positively": bool(re.search(r"\bconforme\b", result_text, re.I)),
        "ui_every_row_abstains_or_flags": all(("abstention" in t or "analyse non exécutée" in t or "signal" in t) for t in row_texts),
    })
    report["sampler_fps_selected"] = o.sampler
    report["history_ok"] = bool(report.get("history") and report["history"]["rows"] >= 1 and report["history"]["origin_badge_simulation"] and "Aucune image n’est conservée" in report["history"]["proofs"] and not report["history"]["detail_text_conforme"])
    (o.output / f"tracking-report-{o.sampler}fps.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    ok = (len(ev) >= o.frames and not report["errors"] and report["single_session"] and not report["conformity_ever_claimed"] and not report["ui_text_mentions_conforme_positively"]
          and report["ui_every_row_abstains_or_flags"] and report["after_stop"]["overlay_gone"] and report["history_ok"])
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", default="https://127.0.0.1:9643/")
    ap.add_argument("--admin-user", default="vq-admin")
    ap.add_argument("--admin-password-file", type=Path, required=True)
    ap.add_argument("--pack", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--fps", type=int, default=15, help="source (simulated camera) images per second")
    ap.add_argument("--sampler", type=int, default=8, choices=(8,), help="the portal samples at a fixed 8 images/s")
    ap.add_argument("--frames", type=int, default=60)
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--strict", action="store_true", help="main stack: the local CA is trusted by the machine, no certificate bypass")
    ap.add_argument("--expect-recoverable", action="store_true", help="a closed, unpersisted session of this account exists: check the recovery notice and recover it")
    raise SystemExit(run(ap.parse_args()))
