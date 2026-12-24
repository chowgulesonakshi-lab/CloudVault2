from datetime import datetime, timezone

import pytest
from botocore.exceptions import ClientError, NoCredentialsError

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


def test_s3_object_inventory_returns_one_page(client, monkeypatch):
    monkeypatch.setattr(
        cloudvault_app,
        "list_s3_objects",
        lambda **kwargs: {
            "objects": [
                {
                    "key": "reports/january.csv",
                    "size_bytes": 512,
                    "last_modified": "2026-12-01T10:00:00+00:00",
                    "storage_class": "STANDARD",
                }
            ],
            "object_count": 1,
            "page_size_bytes": 512,
            "is_truncated": True,
            "next_continuation_token": "opaque-next-token",
        },
    )

    response = client.get(
        "/api/aws/s3/buckets/example-assets/objects?max_keys=25&prefix=reports/"
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["bucket"] == "example-assets"
    assert payload["object_count"] == 1
    assert payload["page_size_bytes"] == 512
    assert payload["is_truncated"] is True
    assert payload["next_continuation_token"] == "opaque-next-token"


@pytest.mark.parametrize("value", ["abc", "0", "1001"])
def test_s3_object_inventory_rejects_invalid_page_size(client, value):
    response = client.get(
        f"/api/aws/s3/buckets/example-assets/objects?max_keys={value}"
    )

    assert response.status_code == 400


def test_s3_object_inventory_reports_missing_credentials(client, monkeypatch):
    def raise_missing_credentials(**kwargs):
        raise NoCredentialsError()

    monkeypatch.setattr(
        cloudvault_app, "list_s3_objects", raise_missing_credentials
    )

    response = client.get("/api/aws/s3/buckets/example-assets/objects")

    assert response.status_code == 503


def test_s3_object_inventory_reports_access_denied(client, monkeypatch):
    def raise_access_denied(**kwargs):
        raise ClientError(
            {"Error": {"Code": "AccessDenied", "Message": "Denied"}},
            "ListObjectsV2",
        )

    monkeypatch.setattr(
        cloudvault_app, "list_s3_objects", raise_access_denied
    )

    response = client.get("/api/aws/s3/buckets/example-assets/objects")

    assert response.status_code == 403
