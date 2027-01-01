"""``ms03-audit <dataset_id>``: run the audit of a catalogued dataset into ``MS03_REPORTS_ROOT/<dataset_id>``.

Only catalogue identifiers are accepted (no arbitrary path). Exit code: 0 PASS, 1 FAIL, 2 usage/config error.
"""

from __future__ import annotations

import argparse
import sys

from ms03_data_engineering.application.audit_runner import run_catalogued_audit
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.domain.errors import DomainError
from ms03_data_engineering.infrastructure.catalog import load_catalog


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ms03-audit", description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset_id")
    args = parser.parse_args(argv)
    try:
        settings = Settings()
        run = run_catalogued_audit(args.dataset_id, load_catalog(settings.config_dir, settings.catalog_file), settings)
    except (DomainError, ValueError) as exc:
        print(f"error: {getattr(exc, 'message', exc)}", file=sys.stderr)
        return 2
    s = run.summary
    print(f"{run.decision}: dataset={run.dataset_id} images={s['n_images']} valid={s['n_images_valid']} "
          f"masks={s['n_masks']} masks_valid={s['n_masks_valid']} errors={s['n_issues_error']} "
          f"warnings={s['n_issues_warning']} demo_training_checked={run.demo_training_checked} "
          f"demo_status={s.get('demo_training_status')}")
    return 0 if run.decision == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
