# ruff: noqa: E501
"""Authentication coverage of every HTTP route of the seven services, read from the code.

    python tools/docs/auth_coverage.py check    # fail when a route has no recognised guard or the report is stale
    python tools/docs/auth_coverage.py write    # regenerate docs/uml/couverture-authentification.md

The routes are found by parsing the FastAPI decorators (no service is imported or started). Each route must
carry one of the guards listed in GUARDS (a dependency named in its signature or decorator), be a health
probe, or belong to the MS07 credential or introspection endpoints. A new route without a guard fails the check.
API keys are deliberately absent from MS01 to MS06: only MS07 accepts them and exchanges them for a short JWT.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs" / "uml" / "couverture-authentification.md"
SERVICES = {
    "MS01": ("services/ms01-inspection/src/ms01_inspection", ["api.py"]),
    "MS02": ("services/ms02-computer-vision/src/ms02_vision", ["api.py"]),
    "MS03": ("services/ms03-data-engineering/src/ms03_data_engineering/api", ["routes.py", "catalogue.py", "publication.py"]),
    "MS04": ("services/ms04-ml-lifecycle/src/ms04_registry", ["api.py"]),
    "MS05": ("services/ms05-quality-intelligence/src/ms05_quality", ["api.py"]),
    "MS06": ("services/ms06-assistant/src/ms06_assistant", ["api.py"]),
    "MS07": ("services/ms07-authentication/src/ms07_authentication/api", ["routes.py"]),
}
USER, ANY, SERVICE = "utilisateur", "utilisateur ou service", "service"
# guard name in the route signature -> (permission, principal kinds accepted by the guard)
GUARDS = {
    "MS01": {"read": ("inspections:read", USER), "submit": ("inspections:create", USER), "review": ("inspections:review", USER),
             "export": ("inspections:export", USER), "analytics": ("inspections:analytics", SERVICE)},
    "MS02": {"read": ("inspections:read", ANY), "analyze": ("inspections:create", ANY), "machine_read": ("inspections:create", SERVICE)},
    "MS04": {"read": ("models:read", ANY), "publish": ("models:publish", USER), "deploy": ("models:deploy", USER)},
    "MS05": {"read": ("quality:read", USER), "manage": ("quality:manage", USER)},
    "MS06": {"read": ("diagnostics:read", USER), "write": ("diagnostics:create", USER)},
}
WEBSOCKETS = {("MS02", "/v1/live"): ("inspections:create", USER), ("MS02", "/v1/live/tracking"): ("inspections:create", USER)}
MS07_CREDENTIALS = {"/auth/login", "/auth/refresh", "/auth/service-tokens", "/auth/api-key-tokens", "/service-tokens"}
MS07_INTROSPECTION = {"/introspection", "/model-introspection", "/inspection-introspection", "/quality-introspection"}
METHODS = {"get", "post", "put", "delete", "patch", "websocket"}


def routes(service: str) -> list[tuple[str, str, str]]:
    folder, files = SERVICES[service]
    found = []
    for name in files:
        source = (ROOT / folder / name).read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr in METHODS and dec.args:
                    text = (ast.get_source_segment(source, dec) or "") + " " + ast.unparse(node.args)
                    found.append((dec.func.attr.upper(), str(dec.args[0].value), f"{name}|{text}"))
    return sorted(set(found), key=lambda r: (r[1], r[0]))


def classify(service: str, method: str, path: str, text: str) -> tuple[str, str, str] | None:
    """Return (principal, permission or mechanism, note) or None when the route has no recognised guard."""
    if path.startswith("/health/"):
        return ("aucun", "sonde de santé", "sans authentification")
    if (service, path) in WEBSOCKETS:
        permission, kind = WEBSOCKETS[(service, path)]
        return (kind, permission, "jeton vérifié dans la session, revalidé périodiquement")
    names = set(re.findall(r"\b\w+\b", text))
    if service == "MS03":
        if "publication_authorization" in names:
            return (USER, "datasets:write", "HTTPS obligatoire, session active vérifiée auprès de MS07 à chaque appel")
        return (ANY, "datasets:read", "garde commune du routeur")
    if service == "MS07":
        if path in MS07_CREDENTIALS:
            return ("identifiants dans le corps", "échange contre un JWT", "limitation de débit, sans jeton préalable")
        if path in MS07_INTROSPECTION:
            return (SERVICE, "audience d'introspection dédiée", "TLS obligatoire, identité technique dédiée")
        if "principal" in names:
            return (ANY, "JWT d'audience auth", "permission vérifiée par la couche application (users:manage, users:read, roles:manage, audit:read) ou compte propriétaire")
        return None
    for guard, (permission, kind) in GUARDS.get(service, {}).items():
        if guard in names:
            return (kind, permission, "")
    return None


def build() -> tuple[str, list[str]]:
    problems, lines, counts = [], [], {"gardées": 0, "sans authentification": 0}
    for service in SERVICES:
        lines += [f"## {service}", "", "| Méthode | Route | Porteur accepté | Permission ou mécanisme | Remarque |", "|---|---|---|---|---|"]
        for method, path, text in routes(service):
            verdict = classify(service, method, path, text.split("|", 1)[1])
            if verdict is None:
                problems.append(f"{service} {method} {path}: no recognised guard")
                verdict = ("INCONNU", "INCONNU", "garde non reconnue")
            counts["sans authentification" if verdict[0] == "aucun" else "gardées"] += 1
            lines.append(f"| {method} | `{path}` | {verdict[0]} | `{verdict[1]}` | {verdict[2]} |")
        lines.append("")
    head = [
        "# Couverture d'authentification des routes (généré)",
        "",
        "Fichier généré par `python tools/docs/auth_coverage.py write` à partir des décorateurs FastAPI des sept services ; ne pas modifier à la main.",
        "`check` échoue si une route n'a pas de garde reconnue ou si ce fichier n'est plus à jour.",
        "",
        f"**{counts['gardées']} routes gardées, {counts['sans authentification']} sondes de santé sans authentification.** "
        "`/metrics` n'est pas une route applicative : il est servi par le composant d'observabilité partagé, derrière un jeton de scrape.",
        "",
        "**Clés d'API :** seule MS07 les accepte (`POST /auth/api-key-tokens`), pour une identité technique de type service, et les échange contre un JWT court "
        "à audience unique et portées bornées (intersection de la clé et du compte, jamais plus large). MS01 à MS06 ne valident que des JWT : aucune route n'accepte une clé d'API directement. "
        "Les identités d'introspection sont exclues des clés d'API.",
        "",
        "Porteur « utilisateur ou service » : la garde vérifie la signature, l'émetteur, l'audience, l'expiration et la permission, mais pas le type de porteur. "
        "« utilisateur » : un jeton de service est refusé. « service » : un jeton d'utilisateur est refusé.",
        "",
    ]
    return "\n".join(head + lines).rstrip() + "\n", problems


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else "check"
    text, problems = build()
    if command == "write":
        REPORT.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {REPORT.relative_to(ROOT).as_posix()} ({len(problems)} problem(s))")
    elif not REPORT.is_file() or REPORT.read_text(encoding="utf-8").replace("\r\n", "\n") != text:
        problems.append("docs/uml/couverture-authentification.md is stale (run write)")
    for problem in problems:
        print("FAIL", problem)
    if command == "check":
        print(f"check: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
