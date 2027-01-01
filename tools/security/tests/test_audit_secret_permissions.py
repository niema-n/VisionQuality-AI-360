import importlib.util
import os
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("audit", Path(__file__).parents[1] / "audit_secret_permissions.py")
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX modes")


@posix_only
def test_a_0644_secret_below_an_open_root_is_exposed_and_below_a_closed_root_is_contained(tmp_path):
    root = tmp_path / "state"
    (root / "secrets").mkdir(parents=True)
    secret = root / "secrets" / "svc-ms05-analytics"
    secret.write_text("x")
    secret.chmod(0o644)
    root.chmod(0o755)
    assert [r["status"] for r in audit.posix(root)] == ["EXPOSED"]
    root.chmod(0o700)
    assert [r["status"] for r in audit.posix(root)] == ["contained"]
    assert audit.main([str(root)]) == 0


@posix_only
def test_a_private_secret_is_not_reported(tmp_path):
    root = tmp_path / "state"
    root.mkdir()
    private = root / "signing-key.pem"
    private.write_text("x")
    private.chmod(0o600)
    root.chmod(0o755)
    assert audit.posix(root) == []


@posix_only
def test_values_are_never_printed(tmp_path, capsys):
    root = tmp_path / "state"
    root.mkdir()
    (root / "vq-admin-password").write_text("TOPSECRETVALUE")
    (root / "vq-admin-password").chmod(0o644)
    root.chmod(0o755)
    audit.main([str(root), "--json"])
    assert "TOPSECRETVALUE" not in capsys.readouterr().out
