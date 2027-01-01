"""Content-addressed S3 storage with conditional writes and independent readback."""

import base64
import hashlib
from contextlib import closing
from pathlib import Path
from typing import BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from ms03_data_engineering.configuration.settings import Settings

BUCKET = "ms03-publications"
CHUNK_SIZE = 1024 * 1024


class ObjectIntegrityError(ValueError):
    """An object differs from its immutable byte identity."""


class ObjectStore:
    """Use only the private publication bucket and content-addressed keys."""

    def __init__(self, settings: Settings) -> None:
        self.client = boto3.client(
            "s3", endpoint_url=settings.s3_endpoint, region_name="us-east-1",
            aws_access_key_id=settings.s3_user_file.read_text().strip(),
            aws_secret_access_key=settings.s3_password_file.read_text().strip(),
            config=Config(
                connect_timeout=3, read_timeout=15, retries={"total_max_attempts": 1},
                s3={"addressing_style": "path"}, response_checksum_validation="when_required",
                request_checksum_calculation="when_required",
            ),
        )

    @staticmethod
    def _key(digest: str) -> str:
        return f"sha256/{digest[:2]}/{digest}"

    def read(self, digest: str, size: int, destination: BinaryIO | None = None) -> None:
        """Check SHA-256 and length of the actual remotely stored bytes."""
        response = self.client.get_object(Bucket=BUCKET, Key=self._key(digest))
        sha = hashlib.sha256()
        total = 0
        with closing(response["Body"]) as body:
            if response["ContentLength"] != size:
                raise ObjectIntegrityError("Stored object length mismatch")
            for chunk in body.iter_chunks(CHUNK_SIZE):
                total += len(chunk)
                sha.update(chunk)
                if destination is not None:
                    destination.write(chunk)
        if total != size or sha.hexdigest() != digest:
            raise ObjectIntegrityError("Stored object SHA-256 mismatch")

    def ensure(self, path: Path, digest: str, size: int) -> bool:
        """Return true only when a conditional upload created the verified object."""
        try:
            self.read(digest, size)
            return False
        except ClientError as exc:
            # Without ListBucket, a missing key can be returned as 403.
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] not in {403, 404}:
                raise

        created = True
        try:
            with path.open("rb") as body:
                self.client.put_object(
                    Bucket=BUCKET, Key=self._key(digest), Body=body, ContentLength=size, IfNoneMatch="*",
                    ChecksumSHA256=base64.b64encode(bytes.fromhex(digest)).decode("ascii"),
                )
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] not in {409, 412}:
                raise
            created = False
        self.read(digest, size)
        return created
