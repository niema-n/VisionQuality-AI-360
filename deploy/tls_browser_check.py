"""Chrome journeys WITHOUT ignoring certificate errors (the local CA must be trusted by the Windows user store).

  python deploy/tls_browser_check.py <portal-url> <state-dir>

Fails fast with the certificate error if the CA is not trusted. Reads passwords from <state-dir>/secrets, never prints
them. Requires the optional `browser` group (playwright) and an installed Google Chrome."""

import json
import sys
from pathlib import Path

from playwright.sync_api import Error, expect, sync_playwright

url, state = sys.argv[1], Path(sys.argv[2])
result = {}
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome")  # no --ignore-certificate-errors, no ignore_https_errors
    for user in ("operator", "admin"):
        page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
        try:
            page.goto(url)
        except Error as error:
            result[user] = {"ok": False, "error": str(error).splitlines()[0][:160]}
            continue
        expect(page.get_by_role("heading", name="Connexion", exact=True)).to_be_visible()
        page.get_by_label("Identifiant", exact=True).fill(f"vq-{user}")
        page.get_by_label("Mot de passe", exact=True).fill(
            (state / "secrets" / f"vq-{user}-password").read_text().strip()
        )
        page.get_by_role("button", name="Se connecter").click()
        expect(page.get_by_role("heading", name="Vue d’ensemble")).to_be_visible(timeout=60000)
        links = page.get_by_role("navigation").first.get_by_role("link").all()
        result[user] = {"ok": True, "screens": [a.inner_text().strip() for a in links]}
    browser.close()
print(json.dumps(result, ensure_ascii=False, indent=1))
sys.exit(0 if all(v["ok"] for v in result.values()) else 1)
