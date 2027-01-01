"""Real-Chrome journeys of the isolated net4 portal (adapted from tests/qualification.py; assistant journey omitted).

Passwords come from a file and are never printed. Screens are saved under --output. No training is started."""
# ruff: noqa: E501

import argparse
import io
import json
import re
import struct
import zipfile
import zlib
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def training_archive():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        directories = ("train/normal", "validation/normal", "evaluation/normal", "evaluation/crack")
        for group, directory in enumerate(directories):
            for index in range(5):
                lines = []
                for y in range(64):
                    row = [0]
                    for x in range(64):
                        base = 125 + (x + 3 * y + group * 7 + index * 11) % 24
                        defect = group == 3 and 29 < x < 35 and y > 15
                        row.extend((8, 8, 12) if defect else (base, base + 8, base + 12))
                    lines.append(bytes(row))
                png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 64, 64, 8, 2, 0, 0, 0))
                png += chunk(b"IDAT", zlib.compress(b"".join(lines))) + chunk(b"IEND", b"")
                archive.writestr(f"{directory}/sample_{index}.png", png)
    return output.getvalue()


def qualify(options):
    options.output.mkdir(parents=True, exist_ok=True)
    status = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--ignore-certificate-errors"])
        context = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        page.set_default_timeout(35_000)
        faults = []
        page.on("pageerror", lambda error: faults.append(type(error).__name__))

        def trace(response):
            if response.request.method == "POST" and "/ms01/v1/inspections" in response.url:
                try:
                    print(
                        "POST",
                        response.url.split("127.0.0.1:")[-1][:90],
                        response.status,
                        response.text()[:160],
                        flush=True,
                    )
                except Exception as error:  # noqa: BLE001
                    print("POST", response.status, type(error).__name__, flush=True)

        page.on("response", trace)

        def open_page(name):
            page.get_by_role("link", name=name, exact=True).click()
            expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()

        def capture(name):
            page.screenshot(path=options.output / f"{name}.png", full_page=True)
            status[name] = True
            (options.output / "browser-results.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
            print(name, "PASS", flush=True)

        page.goto(options.url)
        expect(page.get_by_role("heading", name="Connexion", exact=True)).to_be_visible()
        capture("01-connexion")
        page.get_by_label("Identifiant", exact=True).fill(options.username)
        page.get_by_label("Mot de passe", exact=True).fill(options.password_file.read_text(encoding="utf-8").strip())
        if "quality" in options.skip:  # roles without an MS05 token (operator) do not load the KPI panel
            page.get_by_role("button", name="Se connecter").click()
            expect(page.get_by_role("heading", name="Vue d’ensemble")).to_be_visible(timeout=45_000)
        else:
            with page.expect_response(lambda response: "/ms05/v1/kpis?" in response.url, timeout=60_000) as kpis:
                page.get_by_role("button", name="Se connecter").click()
            assert kpis.value.status == 200
            expect(page.get_by_role("heading", name="Vue d’ensemble")).to_be_visible(timeout=45_000)
            expect(page.get_by_text("Volumes enregistrés · MS05")).to_be_visible()
            expect(page.get_by_text("Activité des inspections", exact=True)).to_be_visible()
        capture("02-dashboard")
        # MS01 runs with qualification mode disabled (default): the portal defaults to the qualification source
        page.get_by_label("Source des inspections").select_option("operational")

        if "catalogue" not in options.skip:
            open_page("Catalogue produits")
            expect(page.get_by_text("Ceramic Cap", exact=True)).to_be_visible()
            code = options.resume_product or ""
            if (options.create_product or options.train) and not code:
                code = f"qa_l15_{uuid4().hex[:8]}"
                page.get_by_role("button", name="Ajouter un produit").click()
                page.get_by_label("Code", exact=True).fill(code)
                page.get_by_label("Nom", exact=True).fill("Produit QA L15")
                with page.expect_response(
                    lambda response: response.url.endswith("/ms04/v1/products") and response.request.method == "POST"
                ) as registration:
                    page.get_by_role("button", name="Enregistrer", exact=True).click()
                assert registration.value.status == 201
                expect(page.get_by_text(code, exact=True)).to_be_visible()
                status["product_code"] = code
            capture("03-catalogue")

        if "studios" not in options.skip:
            open_page("Data Studio")
            expect(page.get_by_text(re.compile(r"MVTec.*Bottle", re.I)).first).to_be_visible()
            with page.expect_response(
                lambda response: re.search(r"/datasets/[^/]+/quality$", response.url)
            ) as assessment:
                page.get_by_role("button", name="Qualité", exact=True).click()
            assert assessment.value.status == 200
            if options.train and options.resume_release:
                validated = {"version": options.resume_release}
                status["product_code"] = code
                status["release"] = options.resume_release
            elif options.train:
                page.get_by_label("Produit de l’archive").fill(code)
                page.get_by_label("Licence", exact=True).fill("synthetic-qa-fixture")
                page.locator('select[name="origin"]').last.select_option("synthetic")
                page.get_by_label("Archive ZIP").set_input_files(
                    {
                        "name": "qualification-l15.zip",
                        "mimeType": "application/zip",
                        "buffer": training_archive(),
                    }
                )
                with page.expect_response(
                    lambda response: "/studio/v1/releases?" in response.url and response.request.method == "POST",
                    timeout=150_000,
                ) as upload:
                    page.get_by_role("button", name="Importer et valider").click()
                assert upload.value.status == 201, (upload.value.status, upload.value.json())
                validated = upload.value.json()
                assert validated["splits"] == {"train": 5, "validation": 5, "evaluation": 10}
                assert validated["dvc"].endswith(".dir")
                status["release"] = validated["version"]
                expect(page.get_by_text("Pandera validé", exact=True)).to_be_visible()
            capture("04-data-studio")

            open_page("ML Studio")
            page.get_by_role("button", name=re.compile("patchcore", re.I)).first.click()
            expect(page.get_by_role("heading", name=re.compile("vq360.*patchcore", re.I))).to_be_visible()
            if options.train:
                page.locator('select[name="release"]').select_option(validated["version"])
                page.get_by_role("button", name="Démarrer l’entraînement").click()
                registered = page.get_by_text(f"{code} · Enregistré dans MLflow", exact=True)
                expect(registered).to_be_visible(timeout=240_000)
                registered.click()
                expect(page.get_by_text(re.compile(rf"vq360-{code}-patchcore v1 training run"))).to_be_visible()
            capture("05-ml-registry")
            if options.only_studios:
                status["exit"] = 0
                (options.output / "browser-results.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
                return

        open_page("Inspection image")
        page.get_by_label("Image à inspecter").set_input_files(options.unknown)
        page.get_by_role("button", name="Analyser l’image").click()
        expect(page.get_by_text("unknown", exact=True)).to_be_visible()
        capture("06-image-unknown")
        page.get_by_label("Image à inspecter").set_input_files(options.frame)
        page.get_by_role("button", name="Analyser l’image").click()
        page.wait_for_timeout(1500)
        if page.get_by_text("Produit inconnu. Indiquez le produit pour poursuivre.").count():
            # recognition did not name a product for this perturbed copy: the operator chooses it, as the page asks
            selector = page.locator("label", has_text="Produit").locator("select")
            if selector.count():
                selector.first.select_option("bottle")
            else:  # roles without an MS04 token get a free-text product field
                page.get_by_placeholder("Automatique si vide").fill("bottle")
            page.get_by_role("button", name="Analyser l’image").click()
        expect(page.get_by_alt_text("Carte thermique calculée par MS02")).to_be_visible(timeout=50_000)
        expect(page.get_by_alt_text("Masque expérimental calculé par MS02")).to_be_visible()
        capture("07-image-heatmap-masque")
        if "persist" not in options.skip:
            with page.expect_response(
                lambda response: "/ms01/v1/inspections?" in response.url and response.request.method == "POST",
                timeout=60_000,
            ) as ingestion:
                page.get_by_role("button", name="Enregistrer dans l’historique").click()
            if (
                ingestion.value.status == 503
            ):  # the session-authority call has a 3 s timeout; retry once on a loaded host
                page.wait_for_timeout(4000)
                with page.expect_response(
                    lambda response: "/ms01/v1/inspections?" in response.url and response.request.method == "POST",
                    timeout=60_000,
                ) as ingestion:
                    page.get_by_role("button", name="Enregistrer dans l’historique").click()
                status["ingestion_retried"] = True
            assert ingestion.value.status in {200, 201}, ingestion.value.status
            expect(page.get_by_role("button", name="Inspection enregistrée")).to_be_visible(timeout=50_000)
            status["inspection"] = page.locator(".notice code").inner_text()

            open_page("Historique & révisions")
            page.get_by_role("button", name=re.compile("bottle")).first.click()
            expect(page.get_by_alt_text("Image archivée MS01")).to_be_visible()
            if page.get_by_role("button", name=re.compile("^Active Learning")).count():  # needs inspections:review
                page.get_by_role("button", name=re.compile("^Active Learning")).click()
                expect(page.get_by_role("heading", name="Cas à examiner")).to_be_visible()
            capture("08-historique-active-learning")

        if "quality" not in options.skip:
            open_page("Quality Intelligence")
            check = page.get_by_label("Utiliser la série simulée MS05")
            with page.expect_response(
                lambda response: "/v1/forecasts?" in response.url and "simulate=true" in response.url, timeout=45_000
            ) as forecast:
                check.check()
            assert forecast.value.status == 200
            expect(page.get_by_text("Simulation explicite", exact=True)).to_be_visible()
            expect(page.get_by_text(re.compile("^validation$", re.I))).to_be_visible(timeout=30_000)
            capture("09-quality-simulation")

        open_page("Inspection en direct")
        assert options.video, "The WebSocket scenario requires a locally encoded WebM clip."
        page.locator("video").evaluate("element => { element.loop = true; }")
        page.get_by_label("Vidéo locale", exact=True).set_input_files(options.video)
        expect(page.get_by_text("Connecté", exact=True)).to_be_visible()
        # a frame is either scored (product recognised by the colour prototypes of the MS04 catalogue) or abstained as unknown
        expect(
            page.get_by_text("Score expérimental", exact=True).or_(page.get_by_text("Produit inconnu"))
        ).to_be_visible(timeout=50_000)
        capture("10-websocket-video")
        frames = page.get_by_text("Images traitées", exact=True).locator("..").locator("strong")
        before = int(frames.inner_text())
        page.wait_for_timeout(4000)
        assert int(frames.inner_text()) > before, "the live stream must keep processing frames"
        page.get_by_role("button", name="Arrêter", exact=True).click()
        if options.with_assistant:  # MS06 with the local Ollama model (real tool calling against MS04)
            open_page("Assistant IA")
            page.get_by_label("Titre", exact=True).fill("Qualification portail")
            page.get_by_role("button", name="Nouvelle conversation").click()
            expect(page.get_by_role("heading", name="Qualification portail")).to_be_visible()
            page.get_by_label("Question", exact=True).fill(
                "Utilise products pour lister le catalogue des produits enregistrés."
            )
            with page.expect_response(
                lambda response: response.url.endswith("/turns") and response.request.method == "POST", timeout=150_000
            ) as turn:
                page.get_by_role("button", name="Envoyer", exact=True).click()
            assert turn.value.status == 201
            result = turn.value.json()
            assert result["status"] == "evidence", result.get("limitations")
            expect(page.get_by_text("Réponse sourcée", exact=True)).to_be_visible(timeout=80_000)
            expect(page.get_by_text(re.compile(r"MS04 · products"))).to_be_visible()
            capture("11-assistant-citations")

        if "admin" not in options.skip:
            open_page("Administration")
            expect(page.get_by_role("heading", name="Sessions MS07")).to_be_visible()
            expect(page.get_by_role("heading", name="Utilisateurs", exact=True)).to_be_visible()
            capture("12-administration")
        page.set_viewport_size({"width": 412, "height": 900})
        page.get_by_role("button", name="Ouvrir la navigation").click()
        open_page("Vue d’ensemble")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        capture("13-dashboard-mobile")
        assert not faults, faults
        browser.close()
    status["exit"] = 0
    (options.output / "browser-results.json").write_text(json.dumps(status, indent=2), encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="https://127.0.0.1:9643/")
    p.add_argument("--username", default="vq-admin")
    p.add_argument("--password-file", type=Path, required=True)
    p.add_argument("--frame", type=Path, required=True)
    p.add_argument("--unknown", type=Path, required=True)
    p.add_argument("--video", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--create-product", action="store_true")
    p.add_argument("--train", action="store_true")
    p.add_argument("--only-studios", action="store_true")
    p.add_argument("--with-assistant", action="store_true")
    p.add_argument(
        "--skip", nargs="*", default=[], help="sections to skip: studios persist quality admin (role-dependent menus)"
    )
    p.add_argument("--resume-product")
    p.add_argument("--resume-release")
    qualify(p.parse_args())
