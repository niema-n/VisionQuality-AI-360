# ruff: noqa: E501, E701, E702
"""L16.F.G - publication of the authorised synthetic Gold release from the portal "Publier" button (gateway -> HTTPS publisher).

  python l16fg_browser.py --url https://127.0.0.1:9744 --spki <pin> --secrets <dir> --out <dir> [--strict]

--strict: no pinned key, the certificate must be trusted by the machine (main stack). Roles are tried in a fresh browser context each;
the publication needs `datasets:write`. Nothing is trained and no threshold is read. Results: <out>/l16fg-browser.json.
"""

import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

GOLD = "5a0c219f1b27671370f5073bb6646784ab7197d85f014740ed699686b182077b"
RESULT: dict = {}
DESTINATION: list = []


def record(name, **data):
    RESULT[name] = data
    print(name, json.dumps(data, ensure_ascii=False)[:500], flush=True)
    if DESTINATION:
        DESTINATION[0].write_text(json.dumps(RESULT, indent=1, ensure_ascii=False), encoding="utf-8")


def versions_text(page):
    """Since LOT B the published versions are a lineage timeline plus a "Résultat de la publication" block (no "Versions publiées" panel)."""
    parts = [t.replace("\n", " | ") for t in page.locator(".timeline").all_inner_texts()[:1]]
    parts += [t.replace("\n", " | ")[:300] for t in page.locator("details.explain").all_inner_texts()[-1:]]
    return " || ".join(parts) or "(aucune version ni résultat affiché)"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--spki", default="")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--secrets", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tag", default="isolated")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    DESTINATION.append(options.out / f"l16fg-browser-{options.tag}.json")
    arguments = [] if options.strict else [f"--ignore-certificate-errors-spki-list={options.spki}"]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=arguments)

        def session(role):
            context = browser.new_context(viewport={"width": 1440, "height": 1000})
            page = context.new_page(); page.set_default_timeout(40000)
            page.goto(options.url + "/", wait_until="load")
            page.get_by_label("Identifiant", exact=True).fill(f"vq-{role}")
            page.get_by_label("Mot de passe", exact=True).fill((options.secrets / f"vq-{role}-password").read_text().strip())
            page.get_by_role("button", name="Se connecter").click(); page.wait_for_selector("nav")
            return context, page

        def open_data(page):
            page.locator("nav").get_by_text("Data Studio", exact=True).first.click(); page.wait_for_timeout(1500)
            page.locator(".entity-list button").filter(has_text="synthetic").first.click(); page.wait_for_timeout(1500)

        def publish(page, label):
            responses = []
            page.on("response", lambda r: responses.append((r.request.method, r.status)) if r.request.method == "POST" and "publications" in r.url else None)
            page.get_by_label("Version Gold qualifiée").fill(GOLD)
            page.get_by_role("button", name="Publier").click(); page.wait_for_timeout(9000)
            panel = versions_text(page)
            record(label, http=responses, panel=panel[:700])
            page.screenshot(path=str(options.out / f"publish-{options.tag}-{label}.png"), full_page=True)

        context, page = session("data"); open_data(page)
        publish(page, "first_publication"); publish(page, "second_publication_idempotent")
        page.reload(); page.wait_for_timeout(1500); open_data(page)
        record("versions_after", panel=versions_text(page)[:500]); context.close()

        for role in ("viewer", "operator", "quality", "ml"):
            context, page = session(role)
            has_page = page.locator("nav").get_by_text("Data Studio", exact=True).count() > 0
            form = False
            if has_page:
                page.locator("nav").get_by_text("Data Studio", exact=True).first.click(); page.wait_for_timeout(1500)
                form = page.get_by_label("Version Gold qualifiée").count() > 0
            record(f"role_{role}", data_studio_page=has_page, publish_form=form); context.close()
        browser.close()


if __name__ == "__main__":
    main()
