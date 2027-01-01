"""Generate local L05 credentials without printing or replacing values."""

import os
import secrets
from pathlib import Path

directory = Path(__file__).resolve().parents[1] / ".secrets" / "l05"
directory.mkdir(mode=0o700, parents=True, exist_ok=True)
for name in ("db-password", "db-admin-password", "minio-admin-user", "minio-admin-password",
             "minio-app-user", "minio-app-password"):
    try:
        fd = os.open(directory / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        continue
    with os.fdopen(fd, "w", encoding="ascii") as file:
        file.write(secrets.token_hex(24))
