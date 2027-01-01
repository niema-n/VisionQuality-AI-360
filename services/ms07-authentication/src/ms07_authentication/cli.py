"""Local operator commands for migrations and controlled identity provisioning."""

import argparse
import getpass
import os
import re
import secrets
import sys
import warnings
from pathlib import Path

from alembic import command
from alembic.util import CommandError
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from ms07_authentication.application.authentication import Authentication, AuthPolicy, normalize_username
from ms07_authentication.configuration.settings import Settings
from ms07_authentication.domain.errors import AuthError
from ms07_authentication.domain.models import SERVICE_SCOPES, Audience
from ms07_authentication.infrastructure.database import Database, migration_config
from ms07_authentication.infrastructure.passwords import ArgonPasswords
from ms07_authentication.infrastructure.signing import SigningKeys


class CliInputError(Exception):
    """Operator input cannot safely be used by the CLI."""


def _write_secret(path: Path, value: bytes) -> None:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, "wb") as file:
        file.write(value)


def _init_secrets(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ("db-password", "db-admin-password"):
        path = directory / name
        if not path.exists():
            _write_secret(path, secrets.token_urlsafe(48).encode("ascii"))
    signing_key = directory / "signing-key.pem"
    if not signing_key.exists():
        private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        _write_secret(signing_key, private.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        ))


def _bootstrap_password() -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        while True:
            try:
                first = getpass.getpass("Initial administrator password: ")
                second = getpass.getpass("Confirm password: ")
            except getpass.GetPassWarning:
                raise CliInputError(
                    "Masked password entry is unavailable. Run bootstrap-admin in an interactive terminal.",
                ) from None
            except (EOFError, OSError):
                raise CliInputError("The terminal closed before password entry completed.") from None
            except UnicodeError:
                raise CliInputError("The terminal sent invalid text. Use a UTF-8 terminal.") from None
            if first != second:
                print("Password confirmation does not match. Enter both values again.", file=sys.stderr)
            elif not 15 <= len(first) <= 128:
                print(
                    "Administrator password must contain 15 to 128 characters. Enter both values again.",
                    file=sys.stderr,
                )
            else:
                return first


def _provision(args: argparse.Namespace) -> None:
    settings = Settings()
    db = Database(settings.database_url())
    try:
        keys = SigningKeys(settings.issuer, settings.signing_key_file)
        auth = Authentication(
            db, ArgonPasswords(), keys,
            AuthPolicy(
                settings.access_ttl_seconds, settings.refresh_ttl_seconds, settings.login_window_seconds,
                settings.login_account_limit, settings.login_peer_limit,
            ),
        )
        try:
            username = normalize_username(args.username)
        except ValueError:
            raise CliInputError("Invalid username. Use 3 to 64 ASCII characters and start with a letter.") from None
        if args.command == "bootstrap-admin":
            auth.bootstrap_admin(username, _bootstrap_password())
            print("Initial administrator created.")
        else:
            secret = args.secret_file.read_text(encoding="utf-8").strip()
            if not 32 <= len(secret) <= 128:
                raise CliInputError("Technical credential requires 32 to 128 characters from a secure generator")
            auth.provision_service(username, secret, Audience(args.audience), args.scope)
            print("Technical identity created.")
    finally:
        db.engine.dispose()


def main() -> int:
    """Run a local admin command without printing credentials."""
    parser = argparse.ArgumentParser(prog="ms07")
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init-secrets")
    init.add_argument("--directory", type=Path, default=Path(".secrets"))
    sub.add_parser("migrate")
    bootstrap = sub.add_parser("bootstrap-admin")
    bootstrap.add_argument("username")
    service = sub.add_parser("provision-service")
    service.add_argument("username")
    service.add_argument("--secret-file", type=Path, required=True)
    service.add_argument("--audience", choices=SERVICE_SCOPES, required=True)
    service.add_argument("--scope", action="append", required=True)
    args = parser.parse_args()
    try:
        if args.command == "init-secrets":
            _init_secrets(args.directory)
            print("MS07 secret files initialized.")
        elif args.command == "migrate":
            command.upgrade(migration_config(), "head")
            print("MS07 database upgraded to head.")
        else:
            _provision(args)
    except (AuthError, CliInputError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except DBAPIError as exc:
        # DBAPI exception text may include SQL, connection details or bound values.
        sqlstate = getattr(exc.orig, "sqlstate", None)
        diagnostic = type(exc.orig).__name__
        if isinstance(sqlstate, str) and re.fullmatch(r"[A-Z0-9]{5}", sqlstate):
            diagnostic += f", SQLSTATE {sqlstate}"
        print(f"MS07 PostgreSQL operation failed ({diagnostic}).", file=sys.stderr)
        return 1
    except (SQLAlchemyError, CommandError) as exc:
        print(f"MS07 database operation failed ({type(exc).__name__}).", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"MS07 could not access a required file ({type(exc).__name__}).", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"MS07 configuration or credential is invalid ({type(exc).__name__}).", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("MS07 command cancelled.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
