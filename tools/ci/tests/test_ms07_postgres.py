"""The CI verdict on the MS07 PostgreSQL suite: a skip is a failure, never a pass."""

import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("ms07_postgres", Path(__file__).parents[1] / "ms07_postgres.py")
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_green_run_is_accepted():
    ok, _ = module.verdict("....\n======================= 37 passed in 33.27s =======================\n")
    assert ok


def test_any_skip_is_refused():
    ok, reason = module.verdict("======= 30 passed, 7 skipped in 4.10s =======")
    assert not ok and "skipped" in reason


def test_failures_and_errors_are_refused():
    assert not module.verdict("======= 1 failed, 36 passed in 30.00s =======")[0]
    assert not module.verdict("======= 36 passed, 1 error in 30.00s =======")[0]


def test_too_few_tests_are_refused():
    ok, reason = module.verdict("======= 3 passed in 1.00s =======")
    assert not ok and "expected at least" in reason


def test_missing_summary_is_refused():
    assert not module.verdict("Traceback (most recent call last): boom")[0]


def test_fixtures_fail_instead_of_skipping_when_postgres_is_required():
    text = (Path(__file__).parents[3] / "services/ms07-authentication/tests/conftest.py").read_text(encoding="utf-8")
    assert 'MS07_REQUIRE_POSTGRES") == "1"' in text and "pytest.fail" in text.split("MS07_REQUIRE_POSTGRES", 1)[1][:260]
