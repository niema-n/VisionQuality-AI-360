"""The staged-content guard blocks sensitive paths and secret-shaped lines without ever echoing values."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "check_staged.py"
SPEC = importlib.util.spec_from_file_location("check_staged", SCRIPT)
guard = importlib.util.module_from_spec(SPEC)
sys.modules["check_staged"] = guard
SPEC.loader.exec_module(guard)


@pytest.fixture
def repo(tmp_path):
    def run(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, text=True, check=True)

    run("init", "-q")
    run("config", "user.email", "t@example.invalid")
    run("config", "user.name", "t")

    def commit_attempt(files):
        for name, text in files.items():
            target = tmp_path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        run("add", "-f", *files)
        return subprocess.run([sys.executable, "-I", str(SCRIPT)], cwd=tmp_path, capture_output=True, text=True)

    return commit_attempt


@pytest.mark.parametrize(
    "path",
    [
        "services/x/deploy/.state/stack/secrets/db-password",
        ".secrets/key",
        "svc/service-secrets/a",
        ".venv/lib/x.py",
        "a/.ruff_cache/x",
        "certs/server.pem",
        "certs/ca.key",
        "app/.env",
        "app/.env.local",
        "home/id_ed25519",
        ".netrc",
        "svc-ms01-token",
        "x/db_password",
    ],
)
def test_forbidden_paths_are_blocked(repo, path):
    result = repo({path: "harmless"})
    assert result.returncode == 1 and path in result.stderr and "[" in result.stderr


@pytest.mark.parametrize("path", ["dev/.env.example", "docs/notes.md", "src/passwords.py", "tests/test_secret_scan.py"])
# noqa: E501
def test_ordinary_and_example_files_pass(repo, path):
    assert repo({path: "value = 1\n"}).returncode == 0


FAKE_JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJl"
SECRET_LINES = {
    "private_key_block": "-----BEGIN " + "PRIVATE KEY-----",
    "jwt_like": "t = 'eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJl'",
    "cloud_or_vcs_token": "k = " + "AKIA" + "ABCDEFGHIJKLMNOP",
    "assigned_secret_literal": "db_password = 'S7rong-Passw0rd-value'",
}


@pytest.mark.parametrize("rule,line", SECRET_LINES.items())
def test_secret_shaped_lines_are_blocked_and_values_never_printed(repo, rule, line):
    result = repo({"src/app.py": f"x = 1\n{line}\n"})
    assert result.returncode == 1
    assert f"src/app.py:2  [{rule}]" in result.stderr
    assert line.split("'")[-2] not in result.stderr if "'" in line else True
    assert "Passw0rd" not in result.stderr and "ABCDEFGHIJ" not in result.stderr


@pytest.mark.parametrize(
    "line",
    [
        "password = os.environ['PASSWORD']",
        "token = '${TOKEN}'",
        "secret: 'changeme-in-production'",
        "api_key = '<your-api-key>'",
        "CREATE ROLE ms03 LOGIN PASSWORD :'app_password';",
        '"secret_file": "svc-ms01-workflow",',
        '{"token_endpoint": "authority", "client_id": "svc-ms01"}',
        'GH_AW_SECRET_NAMES: "GH_TOKEN,OTHER_SECRET_NAME_LIST_HERE"',
        'PASSWORD = "MQTT_PASSWORD"',
        '"secret_directory": "services/x/.state/secrets",',
        "password = 'example-password-1'",
        "assert hashed != password",
    ],
)
def test_placeholders_and_non_literals_pass(repo, line):
    assert repo({"src/app.py": line + "\n"}).returncode == 0


def test_inline_marker_and_exact_allowlist_entry_are_the_only_escape_hatches(repo):
    assert repo({"a.py": "db_password = 'S7rong-Passw0rd-value'  # secretscan: allow\n"}).returncode == 0
    allow = {
        ".secretscan-allow": "fixtures/a.json assigned_secret_literal  # fixture for a test\n",
        "fixtures/a.json": '{"password": "S7rong-Passw0rd-value"}\n',
    }
    assert repo(allow).returncode == 0
    assert repo({"fixtures/b.json": '{"password": "S7rong-Passw0rd-value"}\n'}).returncode == 1, (
        "other files stay checked"
    )
    assert (
        repo(
            {
                "fixtures/a.json": '{"password": "S7rong-Passw0rd-value", "x": "' + FAKE_JWT + '"}\n',
                # noqa: E501
            }
        ).returncode
        == 1
    ), "other rules stay active"


@pytest.mark.parametrize(
    "entry",
    [
        "fixtures/*.json assigned_secret_literal  # glob",
        "fixtures/ assigned_secret_literal  # folder",
        "fixtures/a.json *  # wildcard rule",
        "fixtures/a.json assigned_secret_literal",
        "fixtures/a.json local_state  # path rules cannot be waived",
        "fixtures/a.json",
    ],
)
def test_broad_or_unexplained_allowlist_entries_block_the_commit(repo, entry):
    result = repo({".secretscan-allow": entry + "\n", "fixtures/a.json": "{}\n"})
    assert result.returncode == 2 and ".secretscan-allow:1" in result.stderr


def test_a_forbidden_path_cannot_be_allowlisted(repo):
    result = repo({".secretscan-allow": "x/.state/db-password local_state  # no\n", "x/.state/db-password": "v\n"})
    assert result.returncode == 2


def test_the_real_allowlist_is_exact_and_minimal():
    root = Path(__file__).parents[3]
    entries = guard.allowlist(root)
    live = {
        ("tools/security/tests/test_check_staged.py", "jwt_like"),
        ("tools/security/tests/test_check_staged.py", "assigned_secret_literal"),
        ("services/ms01-inspection/tests/test_workflow.py", "assigned_secret_literal"),
        ("services/ms03-data-engineering/tests/test_config.py", "url_credentials"),
    }
    assert live <= set(entries)
    # Every other entry exists only for the inherited Anomalib history: its file must be gone from the tree, and the
    # reason must say so (DEP.3D.B). A live file can never be waived through this door.
    lines = (root / ".secretscan-allow").read_text(encoding="utf-8").splitlines()
    rows = [line for line in lines if line.strip() and not line.startswith("#")]
    reasons = {tuple(line.partition("#")[0].split()): line.partition("#")[2] for line in rows}
    for path, rule in set(entries) - live:
        assert not (root / path).exists(), f"{path} is still in the tree: it must not be waived"
        assert "inherited history" in reasons[(path, rule)]


def test_only_added_lines_are_checked(repo, tmp_path):
    repo({"src/old.py": "db_password = 'S7rong-Passw0rd-value'  # secretscan: allow\n"})
    subprocess.run(["git", "commit", "-qm", "base"], cwd=tmp_path, check=True, capture_output=True)
    assert repo({"src/old.py": "db_password = 'S7rong-Passw0rd-value'  # secretscan: allow\nnew = 1\n"}).returncode == 0


# noqa: E501


def test_the_real_repository_has_no_tracked_sensitive_paths():
    root = Path(__file__).parents[3]
    names = subprocess.run(
        ["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    entries = guard.allowlist(root)
    assert guard.path_findings(names, entries) == []


def test_real_looking_literals_next_to_name_only_keys_still_block_other_keys(repo):
    assert (
        repo({"a.json": '{"secret_file": "svc-ms01-workflow", "client_secret": "S7rong-Passw0rd-value"}\n'}).returncode
        == 1
    )


def test_a_constant_looking_value_is_exempt_but_a_mixed_case_secret_is_not(repo):
    assert repo({"a.py": 'X = {"api_key": "SOME_ENV_VAR_NAME"}\n'}).returncode == 0
    assert repo({"b.py": 'X = {"api_key": "Some_Env_Var_Name1"}\n'}).returncode == 1
