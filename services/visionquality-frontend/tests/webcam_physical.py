"""Qualify the portal live inspection with a physical camera, without keeping any image of the feed.

Chrome opens the default camera, the portal streams frames to the real MS02 WebSocket and this script
records measurements only: devices, resolution, mean brightness of the first frame (to catch a black or
infrared feed), frames analysed and FPS. No screenshot is taken because the preview shows the room.
A human must still confirm that the preview matched the scene: see the checklist printed at the end.
"""

import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

PROBE = """async () => {
  const video = document.querySelector('video');
  const canvas = document.createElement('canvas');
  canvas.width = 64; canvas.height = 36;
  const context = canvas.getContext('2d');
  context.drawImage(video, 0, 0, 64, 36);
  const pixels = context.getImageData(0, 0, 64, 36).data;
  let sum = 0;
  for (let i = 0; i < pixels.length; i += 4) {
    sum += 0.2126 * pixels[i] + 0.7152 * pixels[i + 1] + 0.0722 * pixels[i + 2];
  }
  const track = video.srcObject?.getVideoTracks()[0];
  const settings = track?.getSettings() ?? null;
  const capabilities = track?.getCapabilities() ?? null;
  if (settings) { delete settings.deviceId; delete settings.groupId; }
  return { brightness: Math.round(sum / (64 * 36)), width: video.videoWidth, height: video.videoHeight,
           label: track?.label ?? null, settings,
           exposure: capabilities ? { modes: capabilities.exposureMode ?? [],
             time: capabilities.exposureTime ?? null, compensation: capabilities.exposureCompensation ?? null } : null,
           white_balance_modes: capabilities?.whiteBalanceMode ?? [] };
}"""

CAPTURE_LIVE_RESULTS = """(() => {
  window.__vqLiveResults = [];
  const NativeWebSocket = window.WebSocket;
  window.WebSocket = new Proxy(NativeWebSocket, { construct(target, args) {
    const socket = new target(...args);
    socket.addEventListener('message', (event) => {
      try {
        const result = JSON.parse(event.data);
        if (['unknown', 'result', 'error'].includes(result.status)) window.__vqLiveResults.push(result.status);
      } catch (_) { /* ignore non-JSON control messages */ }
    });
    return socket;
  }});
})()"""


def run(options):
    password = options.admin_password_file.read_text(encoding="utf-8").strip()
    report = {"physical_camera": True, "images_saved": False}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=not options.headed)
        context = browser.new_context(ignore_https_errors=True, viewport={"width": 1280, "height": 800})
        context.grant_permissions(["camera"], origin=options.url.rstrip("/"))
        page = context.new_page()
        page.add_init_script(CAPTURE_LIVE_RESULTS)
        page.set_default_timeout(45_000)
        page.goto(options.url)
        page.get_by_label("Identifiant", exact=True).fill("l11-qa-admin")
        page.get_by_label("Mot de passe", exact=True).fill(password)
        page.get_by_role("button", name="Se connecter").click()
        expect(page.get_by_role("heading", name="Vue d’ensemble")).to_be_visible(timeout=60_000)
        devices = page.evaluate("""async () => {
          const stream = await navigator.mediaDevices.getUserMedia({video: true}).catch((e) => ({error: e.name}));
          if (stream.error) return {error: stream.error};
          stream.getTracks().forEach((t) => t.stop());
          const all = await navigator.mediaDevices.enumerateDevices();
          return all.filter((d) => d.kind === 'videoinput').map((d) => ({label: d.label, id: d.deviceId}));
        }""")
        report["video_inputs"] = [item["label"] for item in devices] if isinstance(devices, list) else devices
        if isinstance(devices, dict):
            report["result"] = f"camera refused by the system or browser: {devices['error']}"
            print(json.dumps(report, indent=2))
            return 1
        requested_label = options.camera_label.casefold() if options.camera_label else None
        selected = next(
            (item for item in devices if requested_label and requested_label in item["label"].casefold()), None
        )
        if options.camera_label and not selected:
            report["result"] = "requested RGB camera label not found"
            print(json.dumps(report, indent=2))
            return 1
        if not selected and len(devices) == 1:
            selected = devices[0]
        if selected:
            page.evaluate("""async (deviceId) => {
              const stream = await navigator.mediaDevices.getUserMedia({video: {deviceId: {exact: deviceId}}});
              const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
              navigator.mediaDevices.getUserMedia = async (constraints) => constraints?.video
                ? stream : original(constraints);
              return true;
            }""", selected["id"])
            report["camera_selection"] = "label match" if options.camera_label else "only available camera"
        else:
            report["camera_selection"] = "default; multiple cameras require --camera-label for controlled selection"
        page.get_by_role("link", name="Inspection en direct", exact=True).click()
        page.get_by_role("button", name="Webcam", exact=True).click()
        expect(page.get_by_text("Connecté", exact=True)).to_be_visible()
        frames = page.get_by_text("Images traitées", exact=True).locator("..").locator("strong")
        deadline = time.monotonic() + options.seconds
        page.wait_for_function("document.querySelector('video')?.videoWidth > 0")
        report["first_frame"] = page.evaluate(PROBE)
        while time.monotonic() < deadline and int(frames.inner_text()) < options.frames:
            page.wait_for_timeout(500)
        report["frames_analysed"] = int(frames.inner_text())
        report["fps"] = float(page.get_by_text("FPS analysés", exact=True).locator("..").locator("strong").inner_text())
        report["round_trip_latency_ms_last"] = float(
            page.get_by_text("Latence aller-retour", exact=True)
            .locator("..")
            .locator("strong")
            .inner_text()
            .removesuffix(" ms")
        )
        report["round_trip_latency_ms_p95"] = float(
            page.get_by_text("Latence aller-retour p95", exact=True)
            .locator("..")
            .locator("strong")
            .inner_text()
            .removesuffix(" ms")
        )
        statuses = page.evaluate("window.__vqLiveResults")
        classified = [status for status in statuses if status in ("unknown", "result")]
        report["live_status_counts"] = {status: statuses.count(status) for status in ("unknown", "result", "error")}
        report["unknown_rate"] = round(statuses.count("unknown") / len(classified), 4) if classified else None
        # A room scene is not a catalogue product, so the honest outcome is usually "unknown" without a score.
        report["analysis_visible"] = page.get_by_text("Score expérimental", exact=True).count() > 0
        report["unknown_reported"] = page.get_by_text("Produit inconnu").count() > 0
        report["errors_shown"] = page.get_by_role("alert").count()
        page.get_by_role("button", name="Arrêter", exact=True).click()
        expect(page.get_by_text("À l’arrêt")).to_be_visible()
        stopped = page.evaluate("document.querySelector('video').srcObject === null")
        report["camera_released_after_stop"] = stopped
        browser.close()
    brightness = report["first_frame"]["brightness"]
    report["result"] = (
        "measurements ok"
        if (
            report["frames_analysed"] >= 1
            and (report["analysis_visible"] or report["unknown_reported"])
            and brightness > 8
            and stopped
            and not report["errors_shown"]
        )
        else "check"
    )
    print(json.dumps(report, indent=2))
    if options.output:
        options.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        "\nManual checklist (the person at the workstation confirms): camera LED on while streaming "
        "and off after Arrêter; "
        "preview matches the scene; no error banner; the analysis cards update about every second."
    )
    return 0 if report["result"] == "measurements ok" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://127.0.0.1:8443/")
    parser.add_argument("--admin-password-file", type=Path, required=True)
    parser.add_argument("--frames", type=int, default=10)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--camera-label", help="Case-insensitive substring for the physical RGB camera label")
    parser.add_argument("--output", type=Path)
    raise SystemExit(run(parser.parse_args()))
