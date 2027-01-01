# ruff: noqa: E501, E701, E702
"""L16.F.F - Data Studio import/publication, annotation export and ML Studio promotion/rollback through the portal, in an ISOLATED stack.

  python l16ff_browser.py --url https://127.0.0.1:9744 --spki <base64 pin> --secrets <dir with vq-<role>-password> --out <dir> [--archive <zip>]

Only isolated qualification data is used (synthetic archive, fixture models flagged `fixture`); nothing here trains a model. The browser
trusts one pinned leaf key (--spki), never every certificate. Results are written to <out>/l16ff-browser.json.
"""

import argparse
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from qualification import training_archive  # noqa: E402

RESULT: dict = {}
OUT_FILE: list = []


def record(name, **data):
    RESULT[name] = data
    print(name, json.dumps(data, ensure_ascii=False)[:400], flush=True)
    if OUT_FILE:
        OUT_FILE[0].write_text(json.dumps(RESULT, indent=1, ensure_ascii=False), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--spki", required=True)
    parser.add_argument("--secrets", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ml-only", action="store_true", help="skip the Data Studio and export phases (results of an earlier run are kept)")
    parser.add_argument("--archive", type=Path, required=True, help="where the synthetic archive is written (provenance file next to it)")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    options.archive.write_bytes(training_archive())
    OUT_FILE.append(options.out / "l16ff-browser.json")
    if options.ml_only and OUT_FILE[0].exists():
        RESULT.update(json.loads(OUT_FILE[0].read_text(encoding="utf-8")))

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=[f"--ignore-certificate-errors-spki-list={options.spki}"])

        def session(role):
            context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
            page = context.new_page(); page.set_default_timeout(30000)
            faults = []
            page.on("pageerror", lambda e: faults.append(str(e)[:120]))
            page.goto(options.url + "/", wait_until="load")
            page.get_by_label("Identifiant", exact=True).fill(f"vq-{role}")
            page.get_by_label("Mot de passe", exact=True).fill((options.secrets / f"vq-{role}-password").read_text().strip())
            page.get_by_role("button", name="Se connecter").click(); page.wait_for_selector("nav")
            return context, page, faults

        def open_page(page, name):
            page.locator("nav").get_by_text(name, exact=True).first.click(); page.wait_for_timeout(1200)

        def has_page(page, name):
            return page.locator("nav").get_by_text(name, exact=True).count() > 0

        if not options.ml_only:
            # ---- Data Studio: import (data engineer) --------------------------------------------------------------
            ctx, page, faults = session("data")
            open_page(page, "Data Studio")
            form = page.locator("form").filter(has=page.get_by_label("Archive ZIP"))
            form.get_by_label("Produit de l’archive").fill("qa_l16ff_import")
            form.get_by_label("Licence").fill("CC0-1.0")
            form.get_by_label("Provenance").select_option("synthetic")
            form.get_by_label("Archive ZIP").set_input_files(str(options.archive))
            form.get_by_role("button", name=re.compile("Importer et valider")).click()
            page.get_by_text("Pandera validé").wait_for(timeout=60000)
            version = page.locator("p.notice code").first.inner_text()
            row = page.locator("tr").filter(has_text="qa_l16ff_import").first
            record("import_valid_archive", notice=page.locator("p.notice").first.inner_text()[:80], version_prefix=version, row_text=row.inner_text().replace("\n", " | ")[:200],
                   synthetic_badge=row.get_by_text("Synthétique").count() == 1)
            page.screenshot(path=str(options.out / "ds-import-ok.png"), full_page=True)
            # a file that is not a ZIP is refused with a visible error, and nothing is added
            Path(options.out / "not-a.zip").write_bytes(b"this is not an archive")
            form.get_by_label("Produit de l’archive").fill("qa_l16ff_bad")
            form.get_by_label("Licence").fill("CC0-1.0")
            form.get_by_label("Archive ZIP").set_input_files(str(options.out / "not-a.zip"))
            form.get_by_role("button", name=re.compile("Importer et valider")).click(); page.wait_for_timeout(4000)
            record("import_invalid_archive", error_shown=page.locator(".status.error, [role=alert], .error").count() > 0, text=page.locator(".status.error, [role=alert], .error").first.inner_text()[:160] if page.locator(".status.error, [role=alert], .error").count() else "",
                   bad_row_present=page.locator("tr").filter(has_text="qa_l16ff_bad").count() > 0)
            page.screenshot(path=str(options.out / "ds-import-invalid.png"), full_page=True)
            # publication through the portal (gateway -> MS03 API)
            page.reload(); page.wait_for_timeout(1500); open_page(page, "Data Studio")
            page.locator(".entity-list button").filter(has_text="synthetic").first.click(); page.wait_for_timeout(1500)
            gold = "5a0c219f1b27671370f5073bb6646784ab7197d85f014740ed699686b182077b"
            page.get_by_label("Version Gold qualifiée").fill(gold)
            page.get_by_role("button", name="Publier").click(); page.wait_for_timeout(5000)
            notes = page.locator(".status, .notice, [role=alert], .error").all_inner_texts()
            record("publication_from_portal", dataset="synthetic-disc", gold_prefix=gold[:8], visible_messages=[n[:200] for n in notes if n.strip()][:4])
            page.screenshot(path=str(options.out / "ds-publish.png"), full_page=True)
            record("data_role_faults", faults=faults); ctx.close()

            # ---- visibility of the import form per role -----------------------------------------------------------
            visibility = {}
            for role in ("viewer", "operator", "quality", "ml", "admin"):
                ctx, page, _ = session(role)
                if has_page(page, "Data Studio"):
                    open_page(page, "Data Studio")
                    visibility[role] = {"page": True, "import_form": page.get_by_label("Archive ZIP").count() > 0, "publish_form": page.get_by_label("Version Gold qualifiée").count() > 0}
                else:
                    visibility[role] = {"page": False}
                ctx.close()
            record("data_studio_visibility", **visibility)

            # ---- annotation export (history) ---------------------------------------------------------------------
            export = {}
            for role in ("viewer", "operator", "quality", "ml", "data", "admin"):
                ctx, page, _ = session(role)
                if not has_page(page, "Historique & révisions"):
                    export[role] = {"page": False}; ctx.close(); continue
                open_page(page, "Historique & révisions")
                button = page.get_by_role("button", name="Exporter les annotations")
                entry = {"page": True, "button": button.count() > 0}
                if button.count() and role in ("admin", "quality"):
                    with page.expect_download(timeout=40000) as download:
                        button.click()
                    target = options.out / f"annotations-{role}.json"; download.value.save_as(str(target))
                    text = target.read_text(encoding="utf-8"); data = json.loads(text)
                    entry.update(filename=download.value.suggested_filename, bytes=len(text), top_level=type(data).__name__,
                                 keys=sorted(data)[:8] if isinstance(data, dict) else sorted(data[0])[:12] if data else [], count=len(data.get("annotations", data)) if isinstance(data, dict) else len(data),
                                 has_secret_like=bool(re.search(r"eyJ[A-Za-z0-9_-]{10,}\.|password|secret|Bearer ", text, re.I)))
                export[role] = entry; ctx.close()
            record("annotation_export", **export)

        # ---- ML Studio: approval, promotion and rollback through the UI (fixture product, isolated registry) -----------
        product = "qa_l15_323265"; results = {}

        def product_select(page):
            return page.locator("label.inline-label").filter(has_text="Produit").locator("select")

        def version_select(page):
            return page.locator("label").filter(has=page.locator("select")).filter(has_text=re.compile(r"^Version(?!\s+validée)")).locator("select")

        def controls(page):
            return {"deploy": page.get_by_role("button", name="Déployer").count() > 0, "rollback": page.get_by_role("button", name=re.compile("Retour|Rollback|Restaurer", re.I)).count() > 0,
                    "approve": page.get_by_role("button", name=re.compile("Approuver", re.I)).count() > 0}

        def studio(role):
            ctx, page, _ = session(role)
            if not has_page(page, "ML Studio"):
                return ctx, None
            open_page(page, "ML Studio"); page.wait_for_timeout(1500)
            product_select(page).select_option(value=product); page.wait_for_timeout(1500)
            return ctx, page

        for role in ("viewer", "operator", "data", "ml", "quality", "admin"):
            ctx, page = studio(role)
            results[f"controls_{role}"] = {"page": False} if page is None else {"page": True, **controls(page)}
            ctx.close()
        record("ml_studio_controls", **results)

        def generation(page):
            return (re.search(r"Génération (\d+)", page.locator("body").inner_text()) or [None, None])[1]

        def deployment_line(page):
            text = page.locator("body").inner_text(); i = text.find("Génération")
            return text[i:i + 70].replace("\n", " ") if i >= 0 else ""

        ctx, page = studio("quality")
        offers = version_select(page).locator("option").all_inner_texts()
        version_select(page).select_option(index=1)
        page.get_by_label("Motif").fill("L16.F.F qualification approval attempt")
        page.get_by_role("button", name=re.compile("Approuver", re.I)).click(); page.wait_for_timeout(2500)
        record("ml_studio_quality_approval", versions_offered=offers, generation_after=generation(page), messages=[m[:200] for m in page.locator(".status, .notice, [role=alert], .error").all_inner_texts() if m.strip()][:3])
        page.screenshot(path=str(options.out / "ml-quality-approve.png"), full_page=True); ctx.close()

        ctx, page = studio("admin")
        steps = [("start", generation(page), deployment_line(page))]
        for index, label in ((1, "deploy v1"), (2, "deploy v2")):
            version_select(page).select_option(index=index)
            page.get_by_label("Motif").fill(f"L16.F.F qualification {label}")
            page.get_by_role("button", name="Déployer").click(); page.wait_for_timeout(2500)
            steps.append((label, generation(page), deployment_line(page)))
        page.get_by_label("Motif").fill("L16.F.F qualification rollback")
        page.get_by_role("button", name=re.compile("Retour|Rollback|Restaurer", re.I)).click(); page.wait_for_timeout(2500)
        steps.append(("rollback", generation(page), deployment_line(page)))
        page.screenshot(path=str(options.out / "ml-after-rollback.png"), full_page=True)
        record("ml_studio_ui_flow", product=product, steps=steps); ctx.close()

        # ---- Screw: no controls, NO-GO badge ------------------------------------------------------------------
        ctx, page, _ = session("admin"); open_page(page, "ML Studio")
        product_select(page).select_option(value="screw"); page.wait_for_timeout(1500)
        record("ml_studio_screw", nogo_badge=page.get_by_text("NO-GO scientifique").count() > 0, deploy_button=page.get_by_role("button", name="Déployer").count())
        page.screenshot(path=str(options.out / "ml-screw.png"), full_page=True); ctx.close()
        browser.close()
    (options.out / "l16ff-browser.json").write_text(json.dumps(RESULT, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
