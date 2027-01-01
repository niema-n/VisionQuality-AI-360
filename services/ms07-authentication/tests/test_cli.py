"""Bootstrap input recovery and safe diagnostics for the operator CLI."""

import secrets
import sys
import warnings

import pytest
from sqlalchemy.exc import DBAPIError

from ms07_authentication import cli


def test_bootstrap_reprompts_when_confirmation_differs_or_password_is_short(monkeypatch, capsys):
    valid = secrets.token_urlsafe(24)
    other = secrets.token_urlsafe(24)
    inputs = iter([valid, other, "short", "short", valid, valid])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: next(inputs))
    assert cli._bootstrap_password() == valid
    stderr = capsys.readouterr().err
    assert "Password confirmation does not match" in stderr
    assert "Administrator password must contain 15 to 128 characters" in stderr
    assert valid not in stderr and other not in stderr


def test_bootstrap_aborts_if_input_cannot_be_masked(monkeypatch):
    def warn(_):
        warnings.warn("synthetic terminal diagnostic", cli.getpass.GetPassWarning, stacklevel=2)
        pytest.fail("Fallback input could have been read with echo enabled")

    monkeypatch.setattr(cli.getpass, "getpass", warn)
    with pytest.raises(cli.CliInputError, match="Masked password entry is unavailable"):
        cli._bootstrap_password()


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (EOFError("untrusted diagnostic"), "terminal closed"),
        (OSError("untrusted diagnostic"), "terminal closed"),
        (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "untrusted diagnostic"), "terminal sent invalid text"),
    ],
)
def test_bootstrap_redacts_terminal_exceptions(monkeypatch, failure, message):
    def fail(_):
        raise failure

    monkeypatch.setattr(cli.getpass, "getpass", fail)
    with pytest.raises(cli.CliInputError, match=message) as error:
        cli._bootstrap_password()
    assert "untrusted diagnostic" not in str(error.value)


@pytest.mark.parametrize(
    ("sqlstate", "expected"),
    [
        ("42501", "MS07 PostgreSQL operation failed (DriverFailure, SQLSTATE 42501)."),
        ("not safe to display", "MS07 PostgreSQL operation failed (DriverFailure)."),
    ],
)
def test_cli_reports_database_error_without_sql_or_bound_values(monkeypatch, capsys, sqlstate, expected):
    class DriverFailure(Exception):
        pass

    def fail(_):
        original = DriverFailure("untrusted driver diagnostic")
        original.sqlstate = sqlstate
        raise DBAPIError("SQL statement", {"password_hash": "bound value"}, original)

    monkeypatch.setattr(sys, "argv", ["ms07", "bootstrap-admin", "root-admin"])
    monkeypatch.setattr(cli, "_provision", fail)
    assert cli.main() == 1
    assert capsys.readouterr() == ("", expected + "\n")
