from datetime import datetime, timezone

import pytest

import app as cloudvault_app
from app import db


@pytest.fixture
def client():
    cloudvault_app.app.config["TESTING"] = True
    with cloudvault_app.app.app_context():
        db.create_all()
        yield cloudvault_app.app.test_client()
        db.session.remove()
        db.drop_all()


def test_scan_s3_bucket_objects_aggregates_multiple_pages():
    from aws_storage import scan_s3_bucket_objects

    class FakeS3:
        def __init__(self):
            self.calls = []

        def list_objects_v2(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                return {
                    "Contents": [
                        {"Key": "a.txt", "Size": 10, "LastModified": datetime(2026, 1, 1, tzinfo=timezone.utc)}
                    ],
                    "IsTruncated": True,
                    "NextContinuationToken": "page-2",
                }
            return {
                "Contents": [
                    {"Key": "b.txt", "Size": 20, "LastModified": datetime(2026, 1, 2, tzinfo=timezone.utc)}
                ],
                "IsTruncated": False,
            }

    fake = FakeS3()
    result = scan_s3_bucket_objects("demo", max_objects=10, prefix="logs/", client=fake)

    assert result["object_count"] == 2
    assert result["total_size_bytes"] == 30
    assert result["pages_scanned"] == 2
    assert result["scan_complete"] is True
    assert result["limit_reached"] is False
    assert fake.calls[1]["ContinuationToken"] == "page-2"
    assert fake.calls[0]["Prefix"] == "logs/"


def test_scan_s3_bucket_objects_marks_limit_as_partial():
    from aws_storage import scan_s3_bucket_objects

    class FakeS3:
        def list_objects_v2(self, **kwargs):
            return {
                "Contents": [
                    {"Key": "a.txt", "Size": 10, "LastModified": datetime(2026, 1, 1, tzinfo=timezone.utc)}
                ],
                "IsTruncated": True,
                "NextContinuationToken": "next",
            }

    result = scan_s3_bucket_objects("demo", max_objects=1, client=FakeS3())

    assert result["scan_complete"] is False
    assert result["limit_reached"] is True
    assert result["object_count"] == 1


@pytest.mark.parametrize("limit", [0, 10001])
def test_scan_s3_bucket_objects_rejects_unsafe_limits(limit):
    from aws_storage import scan_s3_bucket_objects

    with pytest.raises(ValueError):
        scan_s3_bucket_objects("demo", max_objects=limit, client=object())


def test_full_storage_analysis_endpoint_reports_partial_scan(client, monkeypatch):
    monkeypatch.setattr(
        cloudvault_app,
        "scan_s3_bucket_objects",
        lambda **kwargs: {
            "objects": [],
            "object_count": 0,
            "total_size_bytes": 0,
            "pages_scanned": 2,
            "scan_complete": False,
            "limit_reached": True,
        },
    )
    monkeypatch.setattr(cloudvault_app, "load_storage_rates", lambda: {})

    response = client.get(
        "/api/aws/s3/buckets/demo/full-storage-analysis?max_objects=2500"
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["inventory"]["scan_complete"] is False
    assert payload["inventory"]["limit_reached"] is True
    assert payload["inventory"]["pages_scanned"] == 2
    assert payload["analysis"]["scope"] == "partial_bucket_scan"


def test_full_storage_analysis_rejects_invalid_scan_limit(client):
    response = client.get(
        "/api/aws/s3/buckets/demo/full-storage-analysis?max_objects=10001"
    )

    assert response.status_code == 400
