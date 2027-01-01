"""Exercise the L15 bis features in Chrome against the deployed QA stack.

Covers session resumption after a reload, account reactivation, password change, role assignment,
server-side assistant cancellation, JPEG import with the configured limits, and the Studio import.
It reads the QA administrator password from --admin-password-file and never prints or saves it.
"""

import argparse
import io
import json
import re
import secrets
import zipfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import expect, sync_playwright


def jpeg(size, quality=90, noise=False):
    data = io.BytesIO()
    if noise:
        image = Image.frombytes("RGB", size, secrets.token_bytes(size[0] * size[1] * 3))
    else:
        image = Image.new("RGB", size, (90, 120, 150))
    image.save(data, "JPEG", quality=quality)
    return data.getvalue()


def dataset_zip(kind):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for group, directory in enumerate(
            ("train/normal", "validation/normal", "evaluation/normal", "evaluation/crack")
        ):
            for index in range(5):
                image = Image.new("RGB", (64, 64))
                pixels = image.load()
                for y in range(64):
                    for x in range(64):
                        base = 125 + (x + 3 * y + group * 7 + index * 11) % 24
                        defect = group == 3 and 29 < x < 35 and y > 15
                        pixels[x, y] = (8, 8, 12) if defect else (base, base + 8, base + 12)
                data = io.BytesIO()
                image.save(data, "JPEG", quality=95)
                archive.writestr(f"{directory}/frame_{index}.{kind}", data.getvalue())
    return output.getvalue()


def png_bytes():
    """A 512 px noise image keeps the vision model busy for several seconds, so the turn can be cancelled mid-flight."""
    data = io.BytesIO()
    Image.frombytes("RGB", (512, 512), secrets.token_bytes(512 * 512 * 3)).save(data, "PNG")
    assert len(data.getvalue()) < 1024**2
    return data.getvalue()


def qualify(options):
    options.output.mkdir(parents=True, exist_ok=True)
    admin_password = options.admin_password_file.read_text(encoding="utf-8").strip()
    results = {}
    user = "l15b-qa-" + secrets.token_hex(3)
    first_password, second_password = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    bottle = jpeg_from_png(options.bottle)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        admin_context = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 1000})
        page = admin_context.new_page()
        page.set_default_timeout(40_000)
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)[:120]))
        refreshes = []
        page.on("request", lambda request: refreshes.append(1) if request.url.endswith("/auth/refresh") else None)

        def shot(name, target=None):
            (target or page).screenshot(path=options.output / f"{name}.png", full_page=True)

        def sign_in(target, username, password):
            target.goto(options.url)
            target.get_by_label("Identifiant", exact=True).fill(username)
            target.get_by_label("Mot de passe", exact=True).fill(password)
            target.get_by_role("button", name="Se connecter").click()
            expect(target.get_by_role("heading", name="Vue d’ensemble")).to_be_visible(timeout=60_000)

        def open_page(target, name):
            target.get_by_role("link", name=name, exact=True).click()
            expect(target.get_by_role("heading", name=name, exact=True)).to_be_visible()

        # T15B.2 - the session survives a reload without a new login.
        sign_in(page, options.admin_user, admin_password)
        stored = page.evaluate("sessionStorage.getItem('vq360.session.v1')")
        assert stored and "eyJ" not in stored and "." not in stored, "an access token must never be persisted"
        before = len(refreshes)
        for _ in (1, 2):
            page.reload()
            expect(page.get_by_role("heading", name="Vue d’ensemble")).to_be_visible(timeout=60_000)
            expect(page.get_by_text("Volumes enregistrés · MS05")).to_be_visible()
            assert page.get_by_role("heading", name="Connexion").count() == 0
        assert len(refreshes) - before >= 14, "each reload must rotate the refresh token of every audience"
        results["session_survives_two_reloads"] = True
        shot("l15b-01-session-reload")
        open_page(page, "Administration")
        sessions = page.get_by_role("heading", name="Sessions MS07")
        expect(sessions).to_be_visible()
        page.get_by_role("button", name="Se déconnecter").click()
        expect(page.get_by_role("heading", name="Connexion", exact=True)).to_be_visible()
        assert page.evaluate("sessionStorage.getItem('vq360.session.v1')") is None
        page.reload()
        expect(page.get_by_role("heading", name="Connexion", exact=True)).to_be_visible()
        results["logout_forgets_session"] = True

        # T15B.5 - create, disable, re-enable and re-use an account; change its role and password.
        sign_in(page, options.admin_user, admin_password)
        open_page(page, "Administration")
        page.get_by_label("Identifiant", exact=True).fill(user)
        page.get_by_label("Mot de passe initial").fill(first_password)
        page.get_by_role("button", name="Créer le compte").click()
        row = page.get_by_role("row", name=re.compile(re.escape(user)))
        expect(row).to_be_visible()
        user_context = browser.new_context(ignore_https_errors=True, viewport={"width": 1440, "height": 1000})
        guest = user_context.new_page()
        guest.set_default_timeout(40_000)
        sign_in(guest, user, first_password)
        guest.close()
        page.once("dialog", lambda dialog: dialog.accept())
        row.get_by_role("button", name="Désactiver").click()
        expect(row.get_by_text("Désactivé")).to_be_visible()
        refused = user_context.new_page()
        refused.goto(options.url)
        refused.get_by_label("Identifiant", exact=True).fill(user)
        refused.get_by_label("Mot de passe", exact=True).fill(first_password)
        refused.get_by_role("button", name="Se connecter").click()
        expect(refused.get_by_role("alert")).to_have_text("Identifiant ou mot de passe incorrect.")
        refused.close()
        shot("l15b-02-compte-desactive")
        row.get_by_role("button", name="Réactiver").click()
        expect(row.get_by_text("Actif")).to_be_visible()
        shot("l15b-03-compte-reactive")
        member = user_context.new_page()
        member.set_default_timeout(40_000)
        sign_in(member, user, first_password)
        results["disabled_account_refused_then_reenabled_signs_in"] = True
        assert member.get_by_role("link", name="Inspection image", exact=True).count() == 0
        row.get_by_label(f"Rôle de {user}").select_option("operator")
        expect(page.get_by_text("Rôle mis à jour.")).to_be_visible()
        member.reload()  # the role change revoked the old session, so the resumed session must be refused
        expect(member.get_by_role("heading", name="Connexion", exact=True)).to_be_visible(timeout=60_000)
        sign_in(member, user, first_password)
        expect(member.get_by_role("link", name="Inspection image", exact=True)).to_be_visible()
        results["role_change_revokes_and_applies"] = True
        open_page(member, "Administration")
        member.get_by_label("Mot de passe actuel").fill(first_password)
        member.get_by_label("Nouveau mot de passe", exact=True).fill(second_password)
        member.get_by_label("Confirmation").fill(second_password)
        member.get_by_role("button", name="Modifier").click()
        expect(member.get_by_role("heading", name="Connexion", exact=True)).to_be_visible(timeout=60_000)
        member.close()
        refused = user_context.new_page()
        refused.goto(options.url)
        refused.get_by_label("Identifiant", exact=True).fill(user)
        refused.get_by_label("Mot de passe", exact=True).fill(first_password)
        refused.get_by_role("button", name="Se connecter").click()
        expect(refused.get_by_role("alert")).to_have_text("Identifiant ou mot de passe incorrect.")
        refused.close()
        member = user_context.new_page()
        member.set_default_timeout(40_000)
        sign_in(member, user, second_password)
        member.close()
        results["password_change_revokes_sessions_and_new_password_works"] = True
        page.once("dialog", lambda dialog: dialog.accept())
        row.get_by_role("button", name="Désactiver").click()
        expect(row.get_by_text("Désactivé")).to_be_visible()  # leave the QA account disabled
        shot("l15b-04-rbac-roles")

        # T15B.4 - cancelling really stops the turn on the server and frees the assistant.
        open_page(page, "Assistant IA")
        page.get_by_label("Titre", exact=True).fill("Annulation L15 bis")
        page.get_by_role("button", name="Nouvelle conversation").click()
        expect(page.get_by_role("heading", name="Annulation L15 bis")).to_be_visible()
        page.get_by_label("Pièce jointe").set_input_files(
            {"name": "frame.png", "mimeType": "image/png", "buffer": png_bytes()}
        )
        page.get_by_label("Question", exact=True).fill("Décris la couleur au centre de cette image.")
        with page.expect_response(
            lambda r: r.url.endswith("/turns") and r.request.method == "POST", timeout=60_000
        ) as turn:
            page.get_by_role("button", name="Envoyer", exact=True).click()
            cancel = page.get_by_role("button", name="Annuler le traitement")
            expect(cancel).to_be_visible()
            page.wait_for_timeout(600)  # let the server register the turn before cancelling it
            with page.expect_response(
                lambda r: r.url.endswith("/turns/current") and r.request.method == "DELETE"
            ) as stop:
                cancel.click()
        assert stop.value.status == 204, stop.value.status
        assert turn.value.status == 409 and turn.value.json() == {"code": "turn_cancelled"}, turn.value.status
        expect(page.get_by_text("Traitement annulé côté serveur")).to_be_visible()
        shot("l15b-05-assistant-annule")
        page.get_by_label("Pièce jointe").set_input_files([])
        page.locator("textarea").fill("Utilise products pour lister le catalogue des produits enregistrés.")
        with page.expect_response(
            lambda r: r.url.endswith("/turns") and r.request.method == "POST", timeout=80_000
        ) as again:
            page.get_by_role("button", name="Envoyer", exact=True).click()
        assert again.value.status == 201, again.value.status
        expect(page.get_by_text("Réponse sourcée", exact=True)).to_be_visible(timeout=80_000)
        assert page.get_by_text("Annulation L15 bis").count() >= 1
        results["assistant_cancel_409_then_next_turn_201"] = True

        # T15B.6 - JPEG inspection and configurable limits.
        open_page(page, "Inspection image")
        page.get_by_label("Image à inspecter").set_input_files(
            {"name": "bottle.jpg", "mimeType": "image/jpeg", "buffer": bottle}
        )
        # The experimental recognizer answers unknown for original MVTec Bottle images, so choose the product.
        page.locator("main.main-content select").first.select_option("bottle")
        with page.expect_response(
            lambda r: r.url.endswith("/ms02/v1/products/bottle/analyses?visuals=true"), timeout=60_000
        ) as analysis:
            page.get_by_role("button", name="Analyser l’image").click()
        assert analysis.value.status == 200 and analysis.value.json()["product"] == "bottle"
        expect(page.get_by_alt_text("Carte thermique calculée par MS02")).to_be_visible(timeout=60_000)
        shot("l15b-06-inspection-jpeg")
        results["jpeg_inspection_analysed_with_heatmap"] = True
        heavy = jpeg((2200, 1900), 92, noise=True)
        assert len(heavy) < 8 * 1024**2, len(heavy)
        page.get_by_label("Image à inspecter").set_input_files(
            {"name": "dense.jpg", "mimeType": "image/jpeg", "buffer": heavy}
        )
        page.get_by_role("button", name="Analyser l’image").click()
        expect(page.get_by_text(re.compile(r"Une fois convertie en PNG, l’image dépasse 8 Mio"))).to_be_visible()
        page.get_by_label("Image à inspecter").set_input_files(
            {"name": "wide.jpg", "mimeType": "image/jpeg", "buffer": jpeg((4200, 16))}
        )
        page.get_by_role("button", name="Analyser l’image").click()
        expect(page.get_by_text(re.compile(r"Dimensions hors limite : 4096 px"))).to_be_visible()
        results["image_limits_explained"] = True

        open_page(page, "Data Studio")
        expect(page.get_by_text(re.compile(r"Archive ZIP jusqu’à 7 Mio, 120 images de 8 Mio"))).to_be_visible()
        product = "qa_l15b_" + secrets.token_hex(3)
        page.get_by_label("Produit de l’archive").fill(product)
        page.get_by_label("Licence", exact=True).fill("synthetic-qa-fixture")
        page.locator('select[name="origin"]').last.select_option("synthetic")
        page.get_by_label("Archive ZIP").set_input_files(
            {"name": "oversize.zip", "mimeType": "application/zip", "buffer": secrets.token_bytes(8 * 1024**2)}
        )
        page.get_by_role("button", name="Importer et valider").click()
        expect(page.get_by_text("L’archive dépasse 7 Mio.")).to_be_visible()
        page.get_by_label("Archive ZIP").set_input_files(
            {"name": "invalid.zip", "mimeType": "application/zip", "buffer": dataset_zip("gif")}
        )
        with page.expect_response(
            lambda r: "/studio/v1/releases?" in r.url and r.request.method == "POST", timeout=150_000
        ) as refused_zip:
            page.get_by_role("button", name="Importer et valider").click()
        assert refused_zip.value.status == 422 and refused_zip.value.json()["detail"] == "unexpected_member"
        expect(page.get_by_text("L’archive contient un fichier inattendu")).to_be_visible()
        page.get_by_label("Archive ZIP").set_input_files(
            {"name": "jpeg-dataset.zip", "mimeType": "application/zip", "buffer": dataset_zip("jpg")}
        )
        with page.expect_response(
            lambda r: "/studio/v1/releases?" in r.url and r.request.method == "POST", timeout=150_000
        ) as upload:
            page.get_by_role("button", name="Importer et valider").click()
        assert upload.value.status == 201, (upload.value.status, upload.value.text()[:200])
        release = upload.value.json()
        assert release["splits"] == {"train": 5, "validation": 5, "evaluation": 10} and release["dvc"].endswith(".dir")
        expect(page.get_by_text("Pandera validé", exact=True)).to_be_visible()
        shot("l15b-07-import-jpeg")
        results["jpeg_dataset_imported_as_png_release"] = {"product": product, "splits": release["splits"]}
        assert not failures, failures
        browser.close()
    results["exit"] = 0
    (options.output / "l15b-results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


def jpeg_from_png(path):
    data = io.BytesIO()
    Image.open(path).convert("RGB").save(data, "JPEG", quality=92)
    return data.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://127.0.0.1:8443/")
    parser.add_argument("--admin-user", default="l11-qa-admin", help="administrator account (isolated stack: vq-admin)")
    parser.add_argument("--admin-password-file", type=Path, required=True)
    parser.add_argument("--bottle", type=Path, required=True, help="a Bottle test image, converted to JPEG")
    parser.add_argument("--output", type=Path, required=True)
    qualify(parser.parse_args())
