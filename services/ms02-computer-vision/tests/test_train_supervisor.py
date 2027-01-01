"""The supervisor decides restarts from facts (exit code, result file, epochs) and never relaxes a gate."""

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
import train_supervisor as ts  # noqa: E402


def test_epochs_are_read_from_results_csv(tmp_path):
    assert ts.epochs_done(tmp_path / "none.csv") == (0, {})
    csv_file = tmp_path / "results.csv"
    csv_file.write_text("epoch,time,metrics/mAP50(B)\n1,150.0,0.1\n2,300.0,0.2\n", encoding="utf-8")
    done, last = ts.epochs_done(csv_file)
    assert done == 2 and last["metrics/mAP50(B)"] == "0.2"


def test_restart_policy():
    f = ts.next_action
    assert f(2, None, 0, 5, 10, 0).startswith("stop:refused")  # a refusal is never retried
    assert f(0, {"stopped_because": None}, 0, 5, 10, 10) == "done"
    assert f(0, {"stopped_because": "free RAM 1.0 GB under the 2.0 GB floor"}, 0, 5, 10, 3) == "wait_ram"
    assert f(0, {"stopped_because": "time budget spent"}, 0, 5, 10, 3).startswith("stop:time budget")
    assert f(0, {"stopped_because": "process tree 7.0 GB over the 6.0 GB limit"}, 0, 5, 10, 3).startswith("stop:")
    assert f(1, None, 0, 5, 10, 4) == "resume"  # a crash resumes from the checkpoint
    assert f(1, None, 5, 5, 10, 4) == "stop:too many restarts"
    assert f(1, None, 2, 5, 10, 10) == "done"  # all epochs written before the crash


def test_checkpoints_are_copied_once_with_their_digest(tmp_path):
    source = tmp_path / "last.pt"
    source.write_bytes(b"weights-1")
    first = ts.backup(source, tmp_path / "bk", 3)
    assert first["sha256"] == hashlib.sha256(b"weights-1").hexdigest() and (tmp_path / "bk" / first["file"]).is_file()
    assert ts.backup(source, tmp_path / "bk", 3)["file"] == first["file"]
    source.write_bytes(b"weights-2")
    assert ts.backup(source, tmp_path / "bk", 4)["file"] != first["file"]
    assert ts.backup(tmp_path / "missing.pt", tmp_path / "bk", 1) is None
