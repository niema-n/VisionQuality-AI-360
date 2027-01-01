"""Generate the catalogue-backed scientific split and Gold release."""

import argparse
import json
import sys
from pathlib import Path
from time import perf_counter

from ms03_data_engineering.application.gold import run_gold
from ms03_data_engineering.application.pipeline_quality import PipelineRejected
from ms03_data_engineering.application.scientific_splits import ScientificConflict, SplitConfig
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.domain.errors import DomainError
from ms03_data_engineering.infrastructure.catalog import load_catalog


def main(argv: list[str] | None = None) -> int:
    """Publish Gold or return structured qualification failures."""
    parser = argparse.ArgumentParser(prog="ms03-gold", description=__doc__)
    parser.add_argument("dataset_id")
    parser.add_argument("--silver-root", required=True, type=Path)
    parser.add_argument("--silver-version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seed", default=42, type=int)
    parser.add_argument("--validation-percent", default=20, type=int)
    args = parser.parse_args(argv)
    started = perf_counter()
    try:
        settings = Settings()
        result = run_gold(
            args.dataset_id, load_catalog(settings.config_dir, settings.catalog_file), settings,
            args.silver_root, args.silver_version, args.output, SplitConfig(args.seed, args.validation_percent),
        )
    except ScientificConflict as exc:
        print(json.dumps({"decision": "FAIL", "error": str(exc), "leakage": exc.report}), file=sys.stderr)
        return 1
    except PipelineRejected as exc:
        print(json.dumps(exc.report()), file=sys.stderr)
        return 1
    except (DomainError, OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({"decision": "ERROR", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps({**result, "elapsed_seconds": round(perf_counter() - started, 3)}))
    return 0
