"""Unit checks for conditional object creation and readback validation."""

import hashlib
import io
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from ms03_data_engineering.infrastructure.object_store import ObjectIntegrityError, ObjectStore


def s3_error(status):
    return ClientError({"ResponseMetadata": {"HTTPStatusCode": status}, "Error": {"Code": str(status)}}, "Object")


def response(data):
    return {"ContentLength": len(data), "Body": StreamingBody(io.BytesIO(data), len(data))}


@pytest.fixture
def store():
    store = ObjectStore.__new__(ObjectStore)
    store.client = Mock()
    return store


@pytest.mark.parametrize(("collision", "created"), [(False, True), (True, False)])
def test_conditional_put_checks_readback(store, tmp_path, collision, created):
    data = b"synthetic artifact"
    path = tmp_path / "artifact"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    store.client.get_object.side_effect = [s3_error(404), response(data)]
    if collision:
        store.client.put_object.side_effect = s3_error(412)
    assert store.ensure(path, digest, len(data)) is created
    assert store.client.put_object.call_args.kwargs["IfNoneMatch"] == "*"
    assert store.client.put_object.call_args.kwargs["ChecksumSHA256"]
    assert store.client.get_object.call_count == 2


def test_existing_object_is_never_replaced_on_corruption(store, tmp_path):
    digest = hashlib.sha256(b"good").hexdigest()
    store.client.get_object.return_value = response(b"bad!")
    with pytest.raises(ObjectIntegrityError, match="SHA-256"):
        store.ensure(tmp_path / "unused", digest, 4)
    store.client.put_object.assert_not_called()
