"""Qualify UI approval and rollback using two versions of one isolated QA product."""

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def qualify(options):
    fixture = json.loads(options.studio_proof.read_text(encoding="utf-8"))
    product, release = fixture["product_code"], fixture["release"]
    if not product.startswith("qa_l15_"):
        raise ValueError("Use a dedicated L15 product")
    options.output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--ignore-certificate-errors"])

        def dashboard(username, password, inspect_releases=False):
            page = browser.new_page(ignore_https_errors=True, viewport={"width": 1440, "height": 1000})
            page.set_default_timeout(45_000)
            page.goto(options.url)
            page.get_by_label("Identifiant", exact=True).fill(username)
            page.get_by_label("Mot de passe", exact=True).fill(password.read_text(encoding="utf-8").strip())
            page.get_by_role("button", name="Se connecter").click()
            studio = page.get_by_role("link", name="ML Studio", exact=True)
            if inspect_releases:
                with page.expect_response(lambda response: response.url.endswith("/studio/v1/releases")) as catalogue:
                    studio.click()
                assert catalogue.value.status == 200, catalogue.value.status
                assert release in {entry["version"] for entry in catalogue.value.json()}
            else:
                studio.click()
            return page

        admin = dashboard(options.admin_user, options.admin_password_file, inspect_releases=True)
        admin.locator('select[name="release"]').select_option(value=release)
        admin.get_by_label("Seed", exact=True).fill("43")
        admin.get_by_role("button", name="Démarrer l’entraînement").click()
        expect(admin.get_by_text(f"{product} · Enregistré dans MLflow", exact=True)).to_have_count(2, timeout=240_000)
        reviewer = dashboard(options.reviewer_user, options.reviewer_password_file)
        reviewer.locator("main .page-heading select").select_option(product)

        def choose(page, version):
            select = page.locator("main .detail-grid .form-grid select")
            option = select.locator("option").filter(has_text=re.compile(rf"patchcore v{version} "))
            select.select_option(value=option.get_attribute("value"))

        for version in (1, 2):
            choose(reviewer, version)
            reviewer.get_by_label("Motif", exact=True).fill(f"Approbation QA L15 de la version expérimentale {version}")
            with reviewer.expect_response(lambda response: response.url.endswith("/approvals")) as approval:
                reviewer.get_by_role("button", name="Approuver", exact=True).click()
            assert approval.value.status == 200
        admin.locator("main .page-heading select").select_option(product)
        route = f"/v1/deployments/experimental/{product}"
        for version in (1, 2):
            choose(admin, version)
            admin.get_by_label("Motif", exact=True).fill(f"Déploiement QA L15 version {version}")
            with admin.expect_response(lambda response: response.url.endswith(route)
                                       and response.request.method == "POST") as deploy:
                admin.get_by_role("button", name="Déployer", exact=True).click()
            assert deploy.value.status == 200
            expect(admin.get_by_text(re.compile(rf"Génération {version} ·"))).to_be_visible()
        admin.get_by_label("Motif", exact=True).fill("Retour contrôlé à la première version QA L15")
        with admin.expect_response(lambda response: response.url.endswith(route + "/rollbacks")) as rollback:
            admin.get_by_role("button", name="Rollback", exact=True).click()
        assert rollback.value.status == 200
        expect(admin.get_by_text(re.compile(r"Génération 3 · .*rollback"))).to_be_visible()
        admin.screenshot(path=options.output / "16-rollback-mlflow.png", full_page=True)
        browser.close()
    proof = {"product": product, "status": 200, "generation": 3, "exit": 0}
    (options.output / "rollback-results.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://127.0.0.1:8443/")
    parser.add_argument("--admin-user", default="l11-qa-admin")
    parser.add_argument("--reviewer-user", default="l11-qa-quality")
    parser.add_argument("--admin-password-file", type=Path, required=True)
    parser.add_argument("--reviewer-password-file", type=Path, required=True)
    parser.add_argument("--studio-proof", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    qualify(parser.parse_args())
