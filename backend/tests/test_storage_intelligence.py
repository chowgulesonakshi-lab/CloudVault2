from datetime import datetime, timedelta, timezone

import pytest

import app as cloudvault_app
from app import db
from storage_intelligence import analyze_storage_page, load_storage_rates


@pytest.fixture
def client():
    cloudvault_app.app.config["TESTING"] = True
    with cloudvault_app.app.app_context():
        db.create_all()
        yield cloudvault_app.app.test_client()
        db.session.remove()
        db.drop_all()


def test_analysis_aggregates_storage_classes_and_estimates_cost():
    objects = [
        {"key": "a.bin", "size_bytes": 1024 ** 3, "storage_class": "STANDARD"},
        {"key": "b.bin", "size_bytes": 2 * 1024 ** 3, "storage_class": "STANDARD_IA"},
        {"key": "c.bin", "size_bytes": 512, "storage_class": "STANDARD"},
    ]

    result = analyze_storage_page(
        objects,
        rates={"STANDARD": 0.02, "STANDARD_IA": 0.01},
        region="ap-south-1",
    )

    assert result["object_count"] == 3
    assert result["total_size_bytes"] == (3 * 1024 ** 3) + 512
    assert result["storage_classes"]["STANDARD"]["object_count"] == 2
    assert result["storage_classes"]["STANDARD_IA"]["size_bytes"] == 2 * 1024 ** 3
    assert result["estimated_monthly_storage_cost_usd"] == 0.04
    assert result["cost_estimate_status"] == "complete"
    assert result["scope"] == "inventory_page"


def test_analysis_marks_cost_unavailable_when_rate_is_missing():
    result = analyze_storage_page([
        {"key": "a.bin", "size_bytes": 1024, "storage_class": "GLACIER"}
    ], rates={"STANDARD": 0.02})

    assert result["estimated_monthly_storage_cost_usd"] is None
    assert result["cost_estimate_status"] == "missing_storage_class_rates"
    assert result["missing_rate_classes"] == ["GLACIER"]


def test_analysis_flags_old_large_standard_object_for_review_only():
    now = datetime(2026, 12, 24, tzinfo=timezone.utc)
    old = (now - timedelta(days=120)).isoformat()
    result = analyze_storage_page(
        [{
            "key": "archive/report.zip",
            "size_bytes": 1024 * 1024,
            "storage_class": "STANDARD",
            "last_modified": old,
        }],
        rates={"STANDARD": 0.02},
        candidate_age_days=90,
        as_of=now,
    )

    assert result["recommendation_count"] == 1
    recommendation = result["recommendations"][0]
    assert recommendation["suggested_review"] == "STANDARD_IA"
    assert "access frequency" in recommendation["caveat"]


def test_analysis_does_not_recommend_small_or_recent_objects():
    now = datetime(2026, 12, 24, tzinfo=timezone.utc)
    recent = (now - timedelta(days=5)).isoformat()
    result = analyze_storage_page([
        {"key": "small.txt", "size_bytes": 1024, "storage_class": "STANDARD", "last_modified": recent},
        {"key": "recent.bin", "size_bytes": 1024 * 1024, "storage_class": "STANDARD", "last_modified": recent},
    ], rates={"STANDARD": 0.02}, as_of=now)

    assert result["recommendation_count"] == 0


def test_load_storage_rates_requires_non_negative_numeric_values(monkeypatch):
    monkeypatch.setenv("S3_STORAGE_RATES_USD_PER_GIB_MONTH", '{"STANDARD": 0.023}')
    assert load_storage_rates() == {"STANDARD": 0.023}

    monkeypatch.setenv("S3_STORAGE_RATES_USD_PER_GIB_MONTH", '{"STANDARD": -1}')
    with pytest.raises(ValueError):
        load_storage_rates()


def test_storage_analysis_endpoint_returns_page_scope(client, monkeypatch):
    monkeypatch.setattr(
        cloudvault_app,
        "list_s3_objects",
        lambda **kwargs: {
            "objects": [
                {"key": "a.bin", "size_bytes": 1024, "storage_class": "STANDARD"}
            ],
            "is_truncated": True,
            "next_continuation_token": "next-page",
        },
    )
    monkeypatch.setattr(
        cloudvault_app, "load_storage_rates", lambda: {"STANDARD": 0.02}
    )

    response = client.get(
        "/api/aws/s3/buckets/demo/storage-analysis?max_keys=20"
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["analysis"]["scope"] == "inventory_page"
    assert payload["analysis"]["object_count"] == 1
    assert payload["inventory"]["is_truncated"] is True
    assert payload["inventory"]["next_continuation_token"] == "next-page"


def test_storage_analysis_rejects_invalid_age_threshold(client):
    response = client.get(
        "/api/aws/s3/buckets/demo/storage-analysis?candidate_age_days=0"
    )
    assert response.status_code == 400
