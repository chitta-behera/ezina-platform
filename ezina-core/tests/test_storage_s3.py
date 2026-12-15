"""The S3 backends get the region from S3_REGION (both buckets); empty leaves it to AWS's own lookup."""
from __future__ import annotations

import sys
import types

from app.config import Settings
from ezina_domain.storage import get_identity_storage, get_storage


def fake_boto3(monkeypatch) -> list[dict]:
    calls: list[dict] = []
    mod = types.ModuleType("boto3")
    mod.client = lambda service, **kw: calls.append({"service": service, **kw}) or object()
    monkeypatch.setitem(sys.modules, "boto3", mod)
    return calls


def s3_settings(**kw) -> Settings:
    return Settings(media_storage_backend="s3", s3_bucket="media", s3_identity_bucket="identity", **kw).media_settings


def test_region_is_passed_to_both_buckets(monkeypatch):
    calls = fake_boto3(monkeypatch)
    s = s3_settings(s3_region="af-south-1")
    media, identity = get_storage(s), get_identity_storage(s)
    assert [c["region_name"] for c in calls] == ["af-south-1", "af-south-1"]
    assert (media.bucket, media.encrypt) == ("media", False)
    assert (identity.bucket, identity.encrypt) == ("identity", True)


def test_empty_region_and_keys_leave_it_to_aws(monkeypatch):
    calls = fake_boto3(monkeypatch)
    get_storage(s3_settings())
    assert calls[0]["region_name"] is None and calls[0]["aws_access_key_id"] is None
    assert calls[0]["endpoint_url"] is None
