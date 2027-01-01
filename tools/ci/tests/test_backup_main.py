"""The main-stack backup must never act on a stray option, an unsafe target or a failure without recovering."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[3] / "docker/migration/backup_main.py"


@pytest.fixture
def module(monkeypatch):
    spec = importlib.util.spec_from_file_location("backup_main_under_test", SOURCE)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append([str(part) for part in command])
        text = "true\n" if kwargs.get("text") and command[:2] == ["docker", "inspect"] else ""
        if kwargs.get("text") and command[:3] == ["docker", "ps", "--format"]:
            text = "vq360-l15c-ms03-api-1\nunrelated-project-1\n"
        return subprocess.CompletedProcess(command, 0, stdout=text, stderr="")

    monkeypatch.setattr(loaded, "run", fake_run)
    loaded.calls = calls
    return loaded


def stopped(module) -> bool:
    return any(call[:2] == ["docker", "stop"] for call in module.calls)


def test_help_has_no_effect(module, capsys):
    with pytest.raises(SystemExit) as raised:
        module.main(["--help"])
    assert raised.value.code == 0 and module.calls == []
    assert "--dry-run" in capsys.readouterr().out


def test_unknown_option_is_rejected_before_any_docker_call(module):
    with pytest.raises(SystemExit) as raised:
        module.main(["--halp"])
    assert raised.value.code == 2 and module.calls == []


def test_target_inside_the_worktree_is_refused(module):
    assert module.main([str(module.REPO / "evidence" / "backup-x")]) == 2
    assert not stopped(module)


def test_existing_target_and_bad_name_are_refused(module, tmp_path):
    assert module.main([str(tmp_path)]) == 2
    assert module.main([str(tmp_path / "-x")]) == 2
    assert not stopped(module)


def test_missing_prerequisite_blocks_the_backup(module, tmp_path, monkeypatch):
    def failing(command, **kwargs):
        module.calls.append(list(map(str, command)))
        return subprocess.CompletedProcess(command, 1 if command[:2] == ["docker", "info"] else 0, stdout="", stderr="")

    monkeypatch.setattr(module, "run", failing)
    assert module.main([str(tmp_path / "backup-ok-name")]) == 2
    assert not stopped(module)


def test_dry_run_changes_nothing(module, tmp_path):
    target = tmp_path / "backup-dry"
    assert module.main(["--dry-run", str(target)]) == 0
    assert not target.exists() and not stopped(module)


def test_failure_after_stop_recovers_the_stack(module, tmp_path, monkeypatch):
    recovered = []

    def failing_backup(target, state):
        state["stopped"] = ["vq360-l15c-ms03-api-1"]
        return 1

    monkeypatch.setattr(module, "backup", failing_backup)
    monkeypatch.setattr(module, "recover", lambda names: recovered.append(names) or 0)
    assert module.main([str(tmp_path / "backup-fails")]) == 1
    assert recovered == [["vq360-l15c-ms03-api-1"]]


def test_exception_after_stop_recovers_then_propagates(module, tmp_path, monkeypatch):
    recovered = []

    def exploding(target, state):
        state["stopped"] = ["a"]
        raise RuntimeError("boom")

    monkeypatch.setattr(module, "backup", exploding)
    monkeypatch.setattr(module, "recover", lambda names: recovered.append(names) or 0)
    with pytest.raises(RuntimeError):
        module.main([str(tmp_path / "backup-explodes")])
    assert recovered == [["a"]]


@pytest.mark.parametrize(("flag", "expected"), [([], 0), (["--restart"], 1)])
def test_success_restarts_only_when_asked(module, tmp_path, monkeypatch, flag, expected):
    recovered = []

    def good(target, state):
        state["stopped"] = ["a"]
        return 0

    monkeypatch.setattr(module, "backup", good)
    monkeypatch.setattr(module, "recover", lambda names: recovered.append(names) or 0)
    assert module.main([*flag, str(tmp_path / "backup-good-name")]) == 0
    assert len(recovered) == expected
