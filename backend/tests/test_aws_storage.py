import pytest
from botocore.exceptions import NoCredentialsError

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


def test_s3_buckets_returns_bucket_metadata(client, monkeypatch):
    monkeypatch.setattr(
        cloudvault_app,
        "list_s3_buckets",
        lambda: [
            {"name": "example-assets", "created_at": "2026-01-01T00:00:00+00:00"}
        ],
    )

    response = client.get("/api/aws/s3/buckets")

    assert response.status_code == 200
    assert response.get_json() == {
        "buckets": [
            {
                "name": "example-assets",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        ],
        "count": 1,
    }


def test_s3_buckets_reports_missing_credentials(client, monkeypatch):
    def raise_missing_credentials():
        raise NoCredentialsError()

    monkeypatch.setattr(
        cloudvault_app, "list_s3_buckets", raise_missing_credentials
    )

    response = client.get("/api/aws/s3/buckets")

    assert response.status_code == 503
    assert response.get_json()["error"] == "AWS credentials are not configured"


def test_s3_buckets_reports_partial_credentials(client, monkeypatch):
    from botocore.exceptions import PartialCredentialsError

    def raise_partial_credentials():
        raise PartialCredentialsError(provider="env", cred_var="AWS_SECRET_ACCESS_KEY")

    monkeypatch.setattr(cloudvault_app, "list_s3_buckets", raise_partial_credentials)
    response = client.get("/api/aws/s3/buckets")
    assert response.status_code == 503
    assert "missing or incomplete" in response.get_json()["error"]


def test_s3_buckets_explains_access_denied(client, monkeypatch):
    from botocore.exceptions import ClientError

    def raise_access_denied():
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "Denied"}}, "ListBuckets")

    monkeypatch.setattr(cloudvault_app, "list_s3_buckets", raise_access_denied)
    response = client.get("/api/aws/s3/buckets")
    assert response.status_code == 403
    assert "s3:ListAllMyBuckets" in response.get_json()["error"]
