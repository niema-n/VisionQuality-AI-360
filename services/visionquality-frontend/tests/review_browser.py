"""Qualify browser review and capture a simulated webcam feeding the real MS02 API."""

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def qualify(options):
    options.output.mkdir(parents=True, exist_ok=True)
    url = options.url.rstrip("/")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--ignore-certificate-errors",
                                                                    "--use-fake-device-for-media-stream"])
        context = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 960})
        context.grant_permissions(["camera"], origin=url)
        page = context.new_page()
        page.set_default_timeout(40_000)

        def login(username, password):
            page.goto(url)
            page.get_by_label("Identifiant", exact=True).fill(username)
            page.get_by_label("Mot de passe", exact=True).fill(password.read_text(encoding="utf-8").strip())
            page.get_by_role("button", name="Se connecter").click()
            expect(page.get_by_role("heading", name="Vue d’ensemble", exact=True)).to_be_visible(timeout=60_000)

        login(options.admin_user, options.admin_password_file)
        page.get_by_role("link", name="Inspection en direct", exact=True).click()
        page.get_by_role("button", name="Webcam", exact=True).click()
        expect(page.get_by_text("Connecté", exact=True)).to_be_visible()
        count = page.get_by_text("Images traitées", exact=True).locator("..").get_by_text(re.compile(r"^[1-9]\d*$"))
        expect(count).to_be_visible(timeout=50_000)
        analysed = int(count.inner_text())
        page.screenshot(path=options.output / "14-webcam-simulee.png", full_page=True)
        page.get_by_role("button", name="Arrêter", exact=True).click()
        page.get_by_role("button", name="Se déconnecter", exact=True).click()

        login(options.reviewer_user, options.reviewer_password_file)
        page.get_by_role("link", name="Historique & révisions", exact=True).click()
        if options.source == "operational":
            page.get_by_label("Source des inspections").select_option(label="Opérationnel")
        row = page.get_by_role("button", name=re.compile(rf"{re.escape(options.product)}.*à réviser", re.S)).first
        with page.expect_response(lambda response: re.search(r"/inspections/[a-f0-9-]{36}$", response.url)) as read:
            row.click()
        expected = json.loads(options.inspection_proof.read_text(encoding="utf-8"))["inspection"]
        assert read.value.status == 200 and read.value.url.endswith(f"/inspections/{expected}")
        expect(page.get_by_alt_text("Image archivée MS01")).to_be_visible()
        page.get_by_label("Motif", exact=True).fill("Revue QA du PNG synthétique normal de calibration.")
        with page.expect_response(lambda response: response.url.endswith("/reviews")
                                  and response.request.method == "POST") as review:
            page.get_by_role("button", name="Enregistrer la révision").click()
        assert review.value.status == 201
        expect(page.get_by_text("Révision humaine enregistrée par MS01.")).to_be_visible()
        page.screenshot(path=options.output / "15-revision-humaine.png", full_page=True)
        browser.close()
    result = {"simulated_webcam_frames": analysed, "review": "normal", "inspection": expected, "exit": 0}
    (options.output / "review-results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://127.0.0.1:8443/")
    parser.add_argument("--admin-user", default="l11-qa-admin")
    parser.add_argument("--reviewer-user", default="l11-qa-quality")
    parser.add_argument(
        "--product", default="ceramic_cap", help="product of the inspection to review (isolated: screw)"
    )
    parser.add_argument("--source", default="qualification", choices=["qualification", "operational"])
    parser.add_argument("--admin-password-file", type=Path, required=True)
    parser.add_argument("--reviewer-password-file", type=Path, required=True)
    parser.add_argument("--inspection-proof", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    qualify(parser.parse_args())
