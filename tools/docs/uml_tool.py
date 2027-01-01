# ruff: noqa: E501
"""Mermaid sources of docs/uml: render SVG and PNG exports, sync the chapter, check consistency.

    python tools/docs/uml_tool.py check
    python tools/docs/uml_tool.py sync
    python tools/docs/uml_tool.py render --mermaid-js PATH/dist/mermaid.min.js [--only category/name]

Single source of truth: docs/uml/<category>/<name>.mmd. The blocks embedded in
docs/technical/09-uml-et-modelisation.md sit between ``<!-- uml:<category>/<name> -->`` markers and are
rewritten by ``sync``; ``check`` fails when they drift. Exports live in docs/uml/exports/{svg,png}/<category>/
and ``exports/manifest.json`` records the SHA-256 of each source they were rendered from, so a stale export
is detected. Rendering needs a local Chrome and the pinned mermaid bundle (see docs/uml/README.md); nothing
is downloaded and no container is started.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UML = ROOT / "docs" / "uml"
CHAPTER = ROOT / "docs" / "technical" / "09-uml-et-modelisation.md"
INDEX = UML / "README.md"
EXPORTS = UML / "exports"
MANIFEST = EXPORTS / "manifest.json"
SCALE = 2
CHROME_DEFAULT = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
MARK = re.compile(r"<!-- uml:([\w/.-]+) -->\n```mermaid\n(.*?)```\n<!-- /uml -->", re.S)

CONFIG = {
    "startOnLoad": False, "theme": "neutral", "securityLevel": "strict", "htmlLabels": False,
    "fontFamily": "Arial, Helvetica, sans-serif",
    "themeVariables": {"noteBkgColor": "#fff8e1", "noteTextColor": "#1f2a30", "noteBorderColor": "#b26a00"},
    "flowchart": {"htmlLabels": False, "useMaxWidth": False, "curve": "basis", "nodeSpacing": 40, "rankSpacing": 50,
                  "wrappingWidth": 320, "subGraphTitleMargin": {"top": 6, "bottom": 24}},
    "sequence": {"useMaxWidth": False, "wrap": False, "messageMargin": 40},
    "er": {"useMaxWidth": False}, "class": {"useMaxWidth": False, "htmlLabels": False},
    "state": {"useMaxWidth": False},
}
PAGE = """<!doctype html><meta charset="utf-8"><pre id="out"></pre>
<script src="%(js)s"></script>
<script>
const CONFIG=%(config)s, DIAGRAMS=%(diagrams)s;
(async()=>{mermaid.initialize(CONFIG);const out={};let i=0;
for(const [name,code] of Object.entries(DIAGRAMS)){
  try{const r=await mermaid.render('d'+(i++),code);out[name]={svg:r.svg};}
  catch(e){out[name]={error:String(e&&e.message||e)};}}
document.getElementById('out').textContent=JSON.stringify(out);})();
</script>"""


def sources() -> dict[str, Path]:
    return {p.relative_to(UML).with_suffix("").as_posix(): p for p in sorted(UML.glob("*/*.mmd"))}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def sync() -> int:
    text = read(CHAPTER)
    known = sources()
    changed = 0

    def swap(match: re.Match) -> str:
        nonlocal changed
        name = match.group(1)
        if name not in known:
            raise SystemExit(f"sync: no source for marker {name}")
        code = read(known[name])
        if code != match.group(2):
            changed += 1
        return f"<!-- uml:{name} -->\n```mermaid\n{code}```\n<!-- /uml -->"

    new = MARK.sub(swap, text)
    if new != text:
        CHAPTER.write_text(new, encoding="utf-8", newline="\n")
    print(f"sync: {len(MARK.findall(new))} embedded diagrams, {changed} rewritten")
    return 0


def render(mermaid_js: Path, only: str | None) -> int:
    chrome = os.environ.get("VQ360_CHROME", CHROME_DEFAULT)
    if not Path(chrome).is_file() or not mermaid_js.is_file():
        print(f"render: Chrome ({chrome}) or mermaid bundle ({mermaid_js}) not found", file=sys.stderr)
        return 2
    known = {k: v for k, v in sources().items() if only in (None, k)}
    if not known:
        print("render: nothing selected", file=sys.stderr)
        return 2
    version = "unknown"
    package = mermaid_js.parent.parent / "package.json"
    if package.is_file():
        version = json.loads(package.read_text(encoding="utf-8")).get("version", version)
    with tempfile.TemporaryDirectory(prefix="vq360-uml-") as tmp:
        work = Path(tmp)
        profile = work / "profile"
        page = work / "render.html"
        page.write_text(PAGE % {"js": mermaid_js.resolve().as_uri(), "config": json.dumps(CONFIG),
                                "diagrams": json.dumps({k: read(v) for k, v in known.items()})}, encoding="utf-8")
        flags = ["--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={profile}"]
        dom = subprocess.run([chrome, *flags, "--virtual-time-budget=120000", "--dump-dom", page.as_uri()],
                             capture_output=True, text=True, encoding="utf-8", timeout=300, check=False).stdout
        found = re.search(r'<pre id="out">(.*?)</pre>', dom, re.S)
        if not found or not found.group(1).strip():
            print("render: the page produced no output", file=sys.stderr)
            return 1
        results = json.loads(html.unescape(found.group(1)))
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {"diagrams": {}}
        failed = 0
        for name, item in results.items():
            if "error" in item:
                failed += 1
                print(f"FAIL {name}: {item['error'][:200]}")
                continue
            svg, width, height = finalize(item["svg"])
            target = EXPORTS / "svg" / f"{name}.svg"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(svg, encoding="utf-8", newline="\n")
            png = EXPORTS / "png" / f"{name}.png"
            png.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([chrome, *flags, "--hide-scrollbars", f"--force-device-scale-factor={SCALE}",
                            f"--window-size={width},{height}", f"--screenshot={png}", target.as_uri()],
                           capture_output=True, timeout=120, check=False)
            ok = png.is_file() and png.stat().st_size > 0
            failed += 0 if ok else 1
            manifest["diagrams"][name] = {"source_sha256": sha(read(known[name]).encode()), "svg_sha256": sha(svg.encode()),
                                           "width": width, "height": height}
            print(f"{'ok  ' if ok else 'FAIL'} {name} {width}x{height}")
        manifest.update({"mermaid": version, "scale": SCALE})
        MANIFEST.write_text(json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return 1 if failed else 0


def finalize(svg: str) -> tuple[str, int, int]:
    """Make the SVG standalone: explicit size, white background, XML-safe entities."""
    svg = svg.replace("&nbsp;", "&#160;").replace("<br>", "<br/>")
    match = re.search(r'viewBox="([-\d.]+) ([-\d.]+) ([\d.]+) ([\d.]+)"', svg)
    if not match:
        raise SystemExit("render: SVG without viewBox")
    x, y, w, h = (float(v) for v in match.groups())
    width, height = int(w + 0.999), int(h + 0.999)
    head = re.match(r"<svg\b[^>]*>", svg).group(0)
    fixed = re.sub(r'\s(width|height)="[^"]*"', "", head)
    fixed = re.sub(r'style="[^"]*"', "", fixed)
    fixed = fixed.replace("<svg", f'<svg width="{width}" height="{height}"', 1)
    background = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#ffffff"/>'
    svg = fixed + background + svg[len(head):]
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + svg + "\n", width, height


def check() -> int:
    problems: list[str] = []
    known = sources()
    text = read(CHAPTER)
    embedded = {m.group(1): m.group(2) for m in MARK.finditer(text)}
    for name, code in embedded.items():
        if name not in known:
            problems.append(f"chapter marker without source: {name}")
        elif read(known[name]) != code:
            problems.append(f"chapter block drifted from its source (run sync): {name}")
    index = read(INDEX) if INDEX.is_file() else ""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {"diagrams": {}}
    for name, path in known.items():
        if name not in embedded:
            problems.append(f"source not embedded in the chapter: {name}")
        if f"`{name}`" not in index:
            problems.append(f"source missing from docs/uml/README.md: {name}")
        code = read(path)
        if "classDef" in code and "class " not in code.replace("classDef", "").replace("classDiagram", ""):
            problems.append(f"classDef without any class assignment: {name}")
        entry = manifest["diagrams"].get(name)
        svg, png = EXPORTS / "svg" / f"{name}.svg", EXPORTS / "png" / f"{name}.png"
        if entry is None or not svg.is_file() or not png.is_file():
            problems.append(f"export missing: {name}")
            continue
        if entry["source_sha256"] != sha(code.encode()):
            problems.append(f"export stale (source changed after render): {name}")
        body = svg.read_text(encoding="utf-8")
        if sha(body.encode()) != entry["svg_sha256"]:
            problems.append(f"svg modified after render: {name}")
        if "foreignObject" in body:
            problems.append(f"svg uses foreignObject, unreadable in PowerPoint: {name}")
        try:
            ET.fromstring(body.encode("utf-8"))
        except ET.ParseError as error:
            problems.append(f"svg is not valid XML ({error}): {name}")
    for orphan in (*EXPORTS.glob("svg/*/*.svg"), *EXPORTS.glob("png/*/*.png")):
        if orphan.relative_to(EXPORTS).parts[1:] and f"{orphan.parent.name}/{orphan.stem}" not in known:
            problems.append(f"export without source: {orphan.relative_to(UML).as_posix()}")
    for link in re.findall(r"\]\(([^)#]+\.(?:md|mmd|svg|png))\)", index):
        if not (INDEX.parent / link).resolve().is_file():
            problems.append(f"broken link in docs/uml/README.md: {link}")
    for problem in problems:
        print("FAIL", problem)
    print(f"check: {len(known)} sources, {len(embedded)} embedded, {len(problems)} problem(s)")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sub.add_parser("sync")
    rendering = sub.add_parser("render")
    rendering.add_argument("--mermaid-js", default=os.environ.get("VQ360_MERMAID_JS", ""))
    rendering.add_argument("--only")
    args = parser.parse_args()
    if args.command == "check":
        return check()
    if args.command == "sync":
        return sync()
    return render(Path(args.mermaid_js), args.only)


if __name__ == "__main__":
    raise SystemExit(main())
