"""Block commits that stage secrets, local state or generated environments. Reports paths and rules, never values.

Checks the staged change only (added lines and file names), so it stays fast and never rescans history:
  * forbidden paths: .state/, .secrets/, secrets/ folders, virtualenvs, caches, node_modules, key and certificate
    private material, .env files (except examples), credential files, password/secret files;
  * added lines: private key blocks, JWT-shaped strings, cloud and VCS tokens, and password/secret/token assigned to a
    literal. Placeholders and interpolations are ignored.
Escape hatches that stay reviewable: a trailing `secretscan: allow` comment on a line, or an exact entry in
`.secretscan-allow` (`<exact file> <content rule>  # reason`; no globs, no wildcard rule, path rules cannot be waived).
Do not use `git commit --no-verify`.

  check_staged.py              check the staged change (pre-commit)
  check_staged.py --tracked    audit every tracked file by name only
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

FORBIDDEN_PATHS = {
    "local_state": r"(^|/)\.state/",
    "secrets_folder": r"(^|/)(\.secrets?|service-secrets|secrets)/",
    "virtualenv": r"(^|/)(\.venv|venv)/",
    "tool_cache": r"(^|/)(\.ruff_cache|\.mypy_cache|\.pytest_cache|__pycache__|node_modules)/",
    "key_material": r"\.(pem|key|p12|pfx|jks|kdbx|p8|keystore|truststore)$",
    "env_file": r"(^|/)\.env(\.(?!example$|template$|sample$)[^/]*)?$",
    "ssh_key": r"(^|/)id_(rsa|ed25519|ecdsa|dsa)(\.pub)?$",
    "credential_file": r"(^|/)(\.netrc|\.git-credentials|\.pgpass|\.npmrc|\.pypirc|\.htpasswd|\.dockercfg)$"
    r"|(^|/)(credentials?|secrets?)\.(json|ya?ml|toml|ini|txt|env|xml)$"
    r"|(^|/)service[-_]?account[^/]*\.json$|\.tfvars$|(^|/)terraform\.tfstate",
    "secret_named_file": r"(^|/)[^/]*[-_.](password|secret|token)s?$",
}
VALUE = r"""["']?(?P<space>\s*)(?P<sep>[:=])\s*"""
KEY = r"(?P<key>[\w.-]*(?:password|passwd|secret|api[_-]?key|token)[\w.-]*)"
CONTENT_RULES = {
    "private_key_block": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "jwt_like": r"eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}",
    "cloud_or_vcs_token": r"(AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
    r"|xox[abp]-[A-Za-z0-9-]{10,}"
    r"|hf_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9]{32,})",
    "assigned_secret_literal": r"(?i)\b" + KEY + VALUE + r"""["'](?P<value>[^"'\s]{8,})["']""",
    "assigned_secret_unquoted": r"(?im)^\s*(?:export\s+|set\s+|ENV\s+)?" + KEY + r"\s*(?P<sep>[:=])\s*"
    r"(?P<value>[^\s\"'#]{8,})\s*(?:#.*)?$",
    "url_credentials": r"\b[a-z][a-z0-9+.-]*://[^/\s:@\"']+:(?P<value>[^/\s@\"']{6,})@",
    "bearer_literal": r"(?i)\bBearer\s+(?P<value>[A-Za-z0-9._~+/=-]{24,})",
}
KEYED_RULES = {"assigned_secret_literal", "assigned_secret_unquoted"}
VALUED_RULES = KEYED_RULES | {"url_credentials", "bearer_literal"}
PLACEHOLDER_FULL = re.compile(
    r"<[^<>]+>|\$\{[^}]*\}|\$[A-Za-z_]\w*|\{\{[^}]*\}\}|%\(\w+\)s|%s|\*{3,}|x{4,}|\.{3,}|"
    r"(?:changeme|change-me|change_me|placeholder|dummy|redacted|replace-me|todo|none|null|example)",
    re.I,
)
PLACEHOLDER_PREFIX = re.compile(
    r"(?i)(your|my|example|changeme|change-me|placeholder|dummy|redacted|replace|insert)[-_]"
)
CODE_LIKE = re.compile(r"^[\w.]+\(.*\)$|^[\w.]+\[.*\]$|^\[.*\]$|^\{.*\}$|^\$|^\{\{|^%\(")
INLINE_ALLOW = "secretscan: allow"
ALLOW_FILE = ".secretscan-allow"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True
    ).stdout


class AllowlistError(ValueError):
    """An exception entry is too broad or unexplained."""


def allowlist(root: Path) -> list[tuple[str, str]]:
    """Exact `path rule  # reason` lines for content rules only: no globs, no wildcards, no path rules."""
    path = root / ALLOW_FILE
    entries = []
    if path.is_file():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            body, _, reason = line.partition("#")
            parts = body.split()
            if not parts:
                continue
            where = f"{ALLOW_FILE}:{number}"
            if len(parts) != 2 or not reason.strip():
                raise AllowlistError(f"{where}: expected `<exact path> <rule>  # reason`")
            if any(char in parts[0] for char in "*?[]") or parts[0].endswith("/"):
                raise AllowlistError(f"{where}: the path must be one exact file, not a pattern or folder")
            if parts[1] not in CONTENT_RULES:
                raise AllowlistError(
                    f"{where}: rule must be one of {sorted(CONTENT_RULES)}; path rules cannot be waived"
                )
            entries.append((parts[0], parts[1]))
    return entries


def allowed(path: str, rule: str, entries: list[tuple[str, str]]) -> bool:
    return (path, rule) in entries


def path_findings(paths: list[str], entries: list[tuple[str, str]]) -> list[tuple[str, int, str]]:
    found = []
    for path in paths:
        for rule, pattern in FORBIDDEN_PATHS.items():
            if re.search(pattern, path) and not allowed(path, rule, entries):
                found.append((path, 0, rule))
    return found


def added_lines(diff: str):
    """Yield (path, line number, text) for every added line of a zero-context unified diff."""
    path, number = None, 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            number = int(match.group(1)) - 1 if match else 0
        elif path and line.startswith("+") and not line.startswith("+++"):
            number += 1
            yield path, number, line[1:]


NAME_ONLY_KEY = re.compile(r"(?i)(file|files|dir|directory|path|name|names|id|url|header|format|algorithm|endpoint)$")
CONSTANT_NAME = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")


CONFIG_SUFFIXES = (
    ".env",
    ".yaml",
    ".yml",
    ".ini",
    ".cfg",
    ".conf",
    ".toml",
    ".properties",
    ".sh",
    ".bash",
    ".txt",
    ".md",
)
CONFIG_NAMES = ("Dockerfile", ".env")


def config_like(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return name.endswith(CONFIG_SUFFIXES) or name in CONFIG_NAMES or name.startswith((".env", "Dockerfile"))


def is_placeholder(value: str) -> bool:
    """True only when the WHOLE value is a placeholder or reference, never because it merely contains a word."""
    return bool(PLACEHOLDER_FULL.fullmatch(value) or PLACEHOLDER_PREFIX.match(value) or CODE_LIKE.match(value))


def is_secret_literal(match: re.Match, rule: str) -> bool:
    """False for placeholders, keys that name a secret, constant-style names and psql `PASSWORD :'variable'`."""
    value = match.groupdict().get("value") or ""
    if is_placeholder(value):
        return False
    if rule in KEYED_RULES:
        key = match.group("key")
        if NAME_ONLY_KEY.search(key) or CONSTANT_NAME.fullmatch(value):
            return False
        space = match.groupdict().get("space")
        if space and match.group("sep") == ":" and match.group(0).rstrip().endswith(":'" + value + "'"):
            return False
    return True


def content_findings(diff: str, entries: list[tuple[str, str]]) -> list[tuple[str, int, str]]:
    found = []
    for path, number, text in added_lines(diff):
        if INLINE_ALLOW in text:
            continue
        for rule, pattern in CONTENT_RULES.items():
            if rule == "assigned_secret_unquoted" and not config_like(path):
                continue  # in source code `password = some_variable` is a reference, not a literal
            matches = list(re.finditer(pattern, text))
            if rule in VALUED_RULES:
                matches = [m for m in matches if is_secret_literal(m, rule)]
            if matches and not allowed(path, rule, entries):
                found.append((path, number, rule))
    return found


def main(argv: list[str]) -> int:
    root = Path(git("rev-parse", "--show-toplevel").strip())
    try:
        entries = allowlist(root)
    except AllowlistError as error:
        print(f"Commit blocked: {error}", file=sys.stderr)
        return 2
    if "--tracked" in argv:
        findings = path_findings(git("ls-files").splitlines(), entries)
    else:
        names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines()
        findings = path_findings(names, entries)
        findings += content_findings(git("diff", "--cached", "-U0", "--no-color", "--diff-filter=ACMR"), entries)
    if not findings:
        return 0
    print("Commit blocked: sensitive content staged (values are never printed).", file=sys.stderr)
    for path, line, rule in sorted(set(findings)):
        print(f"  {path}{':' + str(line) if line else ''}  [{rule}]", file=sys.stderr)
    print(
        "Unstage with `git restore --staged <path>`. If a match is a verified false positive, add a trailing "
        f"`{INLINE_ALLOW}` comment or an exact entry to {ALLOW_FILE}; never bypass with --no-verify.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
