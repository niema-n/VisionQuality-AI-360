"""Run the catalogue-backed Bronze, Pandera and Silver pipeline."""

import argparse
import json
import sys
from pathlib import Path
from time import perf_counter

from ms03_data_engineering.application.pipeline import run_pipeline
from ms03_data_engineering.application.pipeline_quality import PipelineRejected
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.domain.errors import DomainError
from ms03_data_engineering.infrastructure.catalog import load_catalog


def main(argv: list[str] | None = None) -> int:
    """Report publication or failure as JSON with a stable exit status."""
    parser = argparse.ArgumentParser(prog="ms03-pipeline", description=__doc__)
    parser.add_argument("dataset_id")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    started = perf_counter()
    try:
        settings = Settings()
        result = run_pipeline(args.dataset_id, load_catalog(settings.config_dir, settings.catalog_file), settings, args.output)
    except PipelineRejected as exc:
        print(json.dumps({"dataset_id": args.dataset_id, **exc.report()}), file=sys.stderr)
        return 1
    except (DomainError, OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"decision": "ERROR", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps({**result, "elapsed_seconds": round(perf_counter() - started, 3)}))
    return 0
