# ruff: noqa: E501
"""L15ter.E/F - real-Chrome journey of the experimental "Qualité prédictive" panel on the isolated net4 portal.

TLS: this journey ignores certificate errors (same limitation as the other net4 browser journeys, strict CA trust is
deferred to DEP.3). Passwords come from files and are never printed. No training, no promotion, no deployment.
"""

import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def login(browser, url, user, password_file):
    context = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 1100})
    page = context.new_page()
    page.set_default_timeout(35_000)
    faults = []
    page.on("pageerror", lambda error: faults.append(type(error).__name__))
    page.goto(url)
    page.get_by_label("Identifiant", exact=True).fill(user)
    page.get_by_label("Mot de passe", exact=True).fill(password_file.read_text(encoding="utf-8").strip())
    page.get_by_role("button", name="Se connecter").click()
    expect(page.get_by_role("heading", name="Vue d’ensemble")).to_be_visible(timeout=45_000)
    return context, page, faults


def main(options):
    options.output.mkdir(parents=True, exist_ok=True)
    result = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--ignore-certificate-errors"])
        # 1. quality manager: full panel, simulation strictly labelled, abstention on real data
        context, page, faults = login(browser, options.url, "vq-quality", options.secrets / "vq-quality-password")
        page.get_by_role("link", name="Qualité prédictive", exact=True).click()
        expect(page.get_by_role("heading", name="Qualité prédictive", exact=True)).to_be_visible()
        expect(page.get_by_text("Expérimental · non qualifié").first).to_be_visible()
        expect(page.get_by_text("Aucune alerte automatique").first).to_be_visible()
        notice = page.get_by_test_id("simulation-notice")
        expect(notice).to_be_visible(timeout=45_000)
        expect(notice).to_contain_text("SIMULATION")
        expect(notice).to_contain_text("synthétiques")
        expect(page.get_by_text("NO-GO", exact=False).first).to_be_visible()
        expect(page.get_by_test_id("non-promotion").locator("li").first).to_be_visible()
        assert page.get_by_test_id("non-promotion").locator("li").count() >= 4
        rows = page.locator("table").first.locator("tbody tr")
        # the first table on the page belongs to the comparison; the 7 pre-registered models must all be present
        comparison = page.locator("table").filter(has_text="PR-AUC [IC95]").locator("tbody tr")
        assert comparison.count() == 7, comparison.count()
        expect(page.get_by_text("B2 · taux de drapeaux (référence)")).to_be_visible()
        expect(page.get_by_text("LightGBM ★")).to_be_visible()
        expect(page.get_by_text("Courbe précision-rappel (candidat)")).to_be_visible()
        expect(page.get_by_text("Variables les plus influentes (SHAP)")).to_be_visible()
        expect(page.get_by_text("Suivi MLflow")).to_be_visible()
        expect(page.get_by_text("Promotion", exact=True)).to_be_visible()
        expect(page.get_by_text("Interdite")).to_be_visible()
        # real-data panel: the portal starts on the qualification source, which is not production -> abstention
        detail = page.get_by_test_id("reference-detail")
        expect(detail).to_be_visible(timeout=45_000)
        expect(page.get_by_text("Abstention", exact=True).first).to_be_visible()
        expect(detail).to_contain_text("Source non opérationnelle")
        page.screenshot(path=options.output / "predictive-qualification.png", full_page=True)
        page.get_by_label("Source des inspections").select_option("operational")
        expect(page.get_by_text("Source opérationnelle", exact=True)).to_be_visible(timeout=30_000)
        expect(page.get_by_test_id("reference-detail")).to_contain_text("Historique trop court", timeout=30_000)
        expect(page.get_by_text("Trop peu d’inspections")).to_be_visible()
        page.screenshot(path=options.output / "predictive-operational.png", full_page=True)
        body = page.inner_text("main")
        for forbidden in ("conforme", "prêt à expédier", "qualité garantie", "accepté"):
            assert forbidden not in body.lower().replace("jamais qu’une pièce ou un lot est conforme", ""), forbidden
        # nothing the API serves in English may remain on screen (the interface owns the language)
        english = ("Experimental reference signal", "synthetic validation split only", "Distribution shift of experimental",
                   "The best model does not", "Brier score is not better", "insufficient data", "FINISHED", "local store (host)",
                   "Scientific qualification is NO-GO", "All data are synthetic")
        leaks = [text for text in english if text in page.inner_text("main")]
        assert not leaks, leaks
        # eligible rule-B2 path (QA products live only in the isolated catalogue)
        if options.eligible:
            page.get_by_label("Produit").select_option("qa_l15ter_b2")
            expect(page.get_by_text("Référence non qualifiée", exact=True).first).to_be_visible(timeout=30_000)
            expect(page.get_by_text("Taux de drapeaux au-dessus du seuil de référence")).to_be_visible()
            expect(page.get_by_test_id("reference-detail")).to_contain_text("non qualifiée")
            high_text = page.inner_text("main")
            assert "40" in high_text and "Abstention : données non éligibles" not in high_text
            page.screenshot(path=options.output / "predictive-eligible-high.png", full_page=True)
            page.get_by_label("Produit").select_option("qa_l15ter_b2_calm")
            expect(page.get_by_text("Taux de drapeaux sous le seuil de référence")).to_be_visible(timeout=30_000)
            page.screenshot(path=options.output / "predictive-eligible-calm.png", full_page=True)
            expect(page.get_by_text("Distributions stables").or_(page.get_by_text("Décalage de distribution")).first).to_be_visible(timeout=30_000)
            for forbidden in ("conforme", "prêt à expédier", "qualité garantie"):
                assert forbidden not in page.inner_text("main").lower().replace("jamais qu’une pièce ou un lot est conforme", ""), forbidden
        result["quality_panel"] = {"models": comparison.count(), "faults": faults, "rows_seen": rows.count() > 0, "english_leaks": leaks, "eligible_checked": options.eligible}
        context.close()
        # 2. a role without quality:read must not see the entry nor reach the panel
        context, page, faults = login(browser, options.url, "vq-operator", options.secrets / "vq-operator-password")
        result["operator_sees_entry"] = page.get_by_role("link", name="Qualité prédictive", exact=True).count() > 0
        context.close()
        browser.close()
    result["pass"] = not result["operator_sees_entry"] and not result["quality_panel"]["faults"]
    (options.output / "browser-predictive.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://127.0.0.1:9643/")
    parser.add_argument("--secrets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--eligible", action="store_true", help="also check the eligible B2 path (needs the QA fixtures of the isolated stack)")
    raise SystemExit(main(parser.parse_args()))
