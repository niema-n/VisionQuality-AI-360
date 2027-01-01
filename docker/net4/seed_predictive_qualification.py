# ruff: noqa: E501
"""L15ter.G T3 - controlled qualification facts for the eligible B2 path, in the ISOLATED net4 stack only.

Host mode (default):  python docker/net4/seed_predictive_qualification.py --volume vq360q16-ms05_quality [--image IMAGE] [--remove]
  runs this file in a throw-away MS05 container on the named volume. The volume is MANDATORY and must be an isolated
  qualification volume (`vq360q<number>-ms05_quality`) that already exists: the main stack (`vq360-l15*`), the historical
  net4 stack (`vq360-net4-*`) and any other name are refused, and nothing is created implicitly. Container mode is chosen
  automatically when /quality exists.

Two QA products, `qa_l15ter_b2` (flag rate rises over the last days) and `qa_l15ter_b2_calm` (flat), 20 days of
inspections each, every fact reviewed and consistent with the model flag so that no backlog or degradation rule fires.
Facts carry model "qa-controlled-fixture" and ids "qa-l15ter-*". MS01 is never written and the MS01 sync cursor and
last-success marker are not touched. `--remove` deletes exactly these rows.
"""

import argparse
import hashlib
import os
import random
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ISOLATED_VOLUME = re.compile(r"vq360q[0-9]+-ms05_quality")  # the only volumes this tool may ever write
DEFAULT_IMAGE = os.environ.get("VQ360_QA_IMAGE", "vq360-ms05:net13")
PRODUCTS = {"qa_l15ter_b2": (0.10, 0.50), "qa_l15ter_b2_calm": (0.08, 0.08)}  # flag rate (older days, last 5 days)
ID_PREFIX = "qa-l15ter-"


def facts(product, early, late, now):
    rng, rows = random.Random(int(hashlib.sha256(product.encode()).hexdigest()[:8], 16)), []
    for day in range(20):
        recent = day >= 15
        per_day = 40 if day == 19 else 25
        for slot in range(per_day):
            created = now - timedelta(days=19 - day) - timedelta(minutes=rng.randrange(0, 1380 if day < 19 else 1300))
            if day == 19:
                created = now - timedelta(minutes=slot * 30 + 5)  # at least 40 inspections inside the last 24 h
            flagged = rng.random() < (late if recent else early)
            stamp = created.isoformat()
            rows.append({
                "id": f"{ID_PREFIX}{product}-{len(rows):04d}", "product": product, "source": "operational", "created_at": stamp,
                "updated_at": stamp, "revision": 1, "verdict": "defect" if flagged else "normal",
                "defect_type": "qa_fixture" if flagged else None,
                "reviewed_at": (created + timedelta(minutes=30)).isoformat(), "model": "qa-controlled-fixture",
                "model_version": "q" * 64, "registry_version": None, "qualification": "qa_controlled_fixture",
                "decision": "experimental_anomaly" if flagged else "experimental_no_anomaly", "above_threshold": flagged,
                "raw_score": rng.gauss(2.6 if flagged else 1.0, 0.1), "image_threshold": 2.0, "inference_ms": 380 + rng.random() * 40,
                "width": 96, "height": 72, "brightness": rng.gauss(100, 3), "contrast": rng.gauss(20, 1),
                "red": int(rng.gauss(100, 2)), "green": int(rng.gauss(100, 2)), "blue": int(rng.gauss(100, 2)),
            })
    return rows


def container_mode(remove):
    sys.path.insert(0, "/app/src")
    from ms05_quality import store as module  # noqa: PLC0415

    database = module.Store(Path("/quality/quality.db"))
    with database.connect(write=True) as db:
        removed = db.execute("DELETE FROM records WHERE id LIKE ?", (ID_PREFIX + "%",)).rowcount
        if remove:
            print({"removed": removed})
            return 0
        now = datetime.now(UTC)
        rows = [row for product, (early, late) in PRODUCTS.items() for row in facts(product, early, late, now)]
        marks = ",".join("?" * len(module.COLUMNS))
        db.executemany(f"INSERT OR REPLACE INTO records({','.join(module.COLUMNS)}) VALUES ({marks})",
                       [tuple(int(item[c]) if c == "above_threshold" else item[c] for c in module.COLUMNS) for item in rows])
    print({"replaced": removed, "inserted": len(rows), "products": sorted(PRODUCTS)})
    return 0


def check_volume(name):
    """Refuse anything that is not an isolated qualification volume. Returns the name, raises SystemExit otherwise."""
    if not name or not ISOLATED_VOLUME.fullmatch(name):
        raise SystemExit(f"refused: {name!r} is not an isolated qualification volume (expected vq360q<number>-ms05_quality)")
    return name


def volume_exists(name):
    return subprocess.run(["docker", "volume", "inspect", name], capture_output=True, check=False).returncode == 0


def host_mode(volume, image, remove):
    volume = check_volume(volume)
    if not volume_exists(volume):
        raise SystemExit(f"refused: volume {volume!r} does not exist (docker would create an empty one)")
    command = ["docker", "run", "--rm", "--network", "none", "--user", "10015:10015", "-v", f"{volume}:/quality",
               "-v", f"{Path(__file__).resolve().as_posix()}:/seed.py:ro", "--entrypoint", "python", image, "/seed.py",
               *(["--remove"] if remove else [])]
    return subprocess.run(command, check=False).returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description="Seed (or remove) the QA facts of the eligible B2 path in an ISOLATED stack.")
    parser.add_argument("--volume", help="isolated MS05 quality volume, e.g. vq360q16-ms05_quality (mandatory on the host)")
    parser.add_argument("--image", default=DEFAULT_IMAGE)
    parser.add_argument("--remove", action="store_true")
    arguments = parser.parse_args(argv)
    if Path("/quality").is_dir() and Path("/app/src").is_dir():
        return container_mode(arguments.remove)
    if not arguments.volume:
        parser.error("--volume is mandatory")
    return host_mode(arguments.volume, arguments.image, arguments.remove)


if __name__ == "__main__":
    raise SystemExit(main())
