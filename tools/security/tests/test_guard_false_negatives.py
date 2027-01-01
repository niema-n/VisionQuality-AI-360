"""Things the guard must block even though they look like placeholders, references or other file kinds."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "check_staged.py"
STRONG = "S7rong-" + "Passw0rd-value"  # built in pieces so this file stays clean for the guard itself


@pytest.fixture
def attempt(tmp_path):
    def git(*args):
        return subprocess.run(["git", "-C", str(tmp_path), *args], capture_output=True, text=True, check=True)

    git("init", "-q")

    def run(name, text):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        git("add", "-f", name)
        result = subprocess.run([sys.executable, "-I", str(SCRIPT)], cwd=tmp_path, capture_output=True, text=True)
        git("reset", "-q")
        return result

    return run


SECRET_VALUES = [
    "Pa$$w0rd-Str0ng1",  # contains a dollar sign
    "S3cr{et}Value99xyz",  # braces
    "abc<def>ghi-JKL123",  # angle brackets
    "xxxxReal-Secret-9aB",  # starts with a run of x
    "none-of-this-is-fake-Ab12Cd34",  # contains none and fake
    "nullable-Secret-Value1",  # contains null
    "sample-S7rong-Pass-w0rd",  # contains sample
    "example.com-S7rong-Pass1",  # contains example, not a placeholder prefix
    "Ab12Cd34Ef56Gh78",
]


@pytest.mark.parametrize("value", SECRET_VALUES)
def test_quoted_secrets_with_placeholder_looking_fragments_are_blocked(attempt, value):
    result = attempt("src/app.py", f"db_password = '{value}'\n")
    assert result.returncode == 1 and "assigned_secret_literal" in result.stderr
    assert value not in result.stderr


@pytest.mark.parametrize(
    "name,line",
    [
        (".env", f"DB_PASSWORD={STRONG}"),
        ("deploy/app.yaml", f"password: {STRONG}"),
        ("deploy/app.yaml", f"  client_secret: {STRONG}"),
        ("deploy/run.sh", f"export API_TOKEN={STRONG}"),
        ("setup.cfg", f"api_key = {STRONG}"),
        (".env.prod", f"SECRET_KEY={STRONG}  # production"),
        ("deploy/app.yaml", "token: Pa$$w0rd-Str0ng1"),
    ],
)
def test_unquoted_assignments_in_configuration_files_are_blocked(attempt, name, line):
    result = attempt(name, line + "\n")
    assert result.returncode == 1, result.stderr
    assert "assigned_secret_unquoted" in result.stderr and STRONG not in result.stderr


def test_unquoted_references_in_source_code_are_not_literals(attempt):
    assert attempt("src/a.py", "password = new_password_value\ntoken = get_token()\n").returncode == 0


@pytest.mark.parametrize(
    "line",
    [
        "DB_PASSWORD=${DB_PASSWORD}",
        "password: <your-password>",
        "TOKEN=$VAULT_TOKEN",
        "password: changeme",
        "API_KEY=%(api_key)s",
        "secret: {{ vault_secret }}",
    ],
)
def test_references_in_configuration_files_pass(attempt, line):
    assert attempt("deploy/app.yaml", line + "\n").returncode == 0


@pytest.mark.parametrize(
    "line,rule",
    [
        (f'{{"password":"{STRONG}"}}', "assigned_secret_literal"),
        (f"DATABASE_URL = 'postgres://app:{STRONG}@db:5432/x'", "url_credentials"),
        ('headers = {"Authorization": "Bearer ' + "abcdefghijklmnopqrstuvwxyz0123456789" + '"}', "bearer_literal"),
        (f"conn = 'mysql://root:{STRONG}@localhost/db'", "url_credentials"),
    ],
)
def test_json_url_and_bearer_credentials_are_blocked(attempt, line, rule):
    result = attempt("src/app.py", line + "\n")
    assert result.returncode == 1 and rule in result.stderr


@pytest.mark.parametrize(
    "line",
    [
        "u = 'postgres://app:${DB_PASSWORD}@db/x'",
        "h = 'Bearer ' + token",
        "u = 'https://example.org/path'",
        "# Authorization: Bearer <token>",
    ],
)
def test_urls_and_bearer_references_without_a_literal_pass(attempt, line):
    assert attempt("src/app.py", line + "\n").returncode == 0


@pytest.mark.parametrize(
    "name",
    [
        "credentials.json",
        "config/secrets.yaml",
        ".pgpass",
        "deploy/prod.tfvars",
        "keys/app.keystore",
        ".npmrc",
        "gcp/service-account-prod.json",
        "secrets.env",
        "infra/terraform.tfstate",
    ],
)
def test_more_credential_file_names_are_blocked(attempt, name):
    result = attempt(name, "x\n")
    assert result.returncode == 1


@pytest.mark.parametrize(
    "name", ["docs/secrets-policy.md", "src/credentials_store.py", "tools/security/check_staged.py"]
)
def test_innocent_names_still_pass(attempt, name):
    assert attempt(name, "x = 1\n").returncode == 0


def test_a_secret_hidden_next_to_an_exempt_key_on_the_same_line_is_still_found(attempt):
    line = f'{{"secret_file": "svc-ms01-workflow", "token_endpoint": "public", "password": "{STRONG}"}}'
    assert attempt("a.json", line + "\n").returncode == 1


def test_a_secret_in_a_comment_trailer_without_the_marker_is_found(attempt):
    assert attempt("src/a.py", f"x = f('{STRONG}')  # api_key = '{STRONG}'\n").returncode == 1


def test_whole_flow_collections_are_names_not_secrets_but_a_bracketed_secret_with_text_is_not_exempt(attempt):
    assert attempt("deploy/c.yaml", "secrets: [db_password, signing_key]\n").returncode == 0
    assert attempt("deploy/c.yaml", f"password: [{STRONG}]x\n").returncode == 1
