import pytest

import app as cloudvault_app
from app import db


def _inventory(scan_complete=True):
    return {
        "objects": [
            {
                "key": "archive/report.zip",
                "size_bytes": 1024 * 1024,
                "last_modified": "2025-01-01T00:00:00+00:00",
                "storage_class": "STANDARD",
            }
        ],
        "object_count": 1,
        "total_size_bytes": 1024 * 1024,
        "pages_scanned": 1,
        "scan_complete": scan_complete,
        "limit_reached": not scan_complete,
    }


@pytest.fixture
def client():
    cloudvault_app.app.config["TESTING"] = True
    with cloudvault_app.app.app_context():
        db.create_all()
        yield cloudvault_app.app.test_client()
        db.session.remove()
        db.drop_all()


def test_inventory_savings_simulation_builds_scenario_from_s3_scan(client, monkeypatch):
    monkeypatch.setattr(
        cloudvault_app,
        "scan_s3_bucket_objects",
        lambda **kwargs: _inventory(),
    )
    monkeypatch.setattr(
        cloudvault_app,
        "load_storage_rates",
        lambda: {"STANDARD": 0.023, "STANDARD_IA": 0.0125},
    )

    response = client.get(
        "/api/aws/s3/buckets/demo/savings-simulation?max_objects=2000&prefix=archive/"
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["bucket"] == "demo"
    assert payload["inventory"]["scan_complete"] is True
    assert payload["analysis"]["scope"] == "bounded_bucket_scan"
    assert payload["inventory"]["prefix"] == "archive/"
    assert payload["analysis"]["recommendation_count"] == 1
    assert payload["simulation"]["object_count"] == 1
    assert payload["simulation"]["comparison"]["changed_object_count"] == 1
    assert payload["review"]["proposed_transition_count"] == 1
    assert payload["review"]["execution_mode"] == "manual_review_only"


def test_inventory_savings_simulation_discloses_partial_scan(client, monkeypatch):
    monkeypatch.setattr(
        cloudvault_app,
        "scan_s3_bucket_objects",
        lambda **kwargs: _inventory(scan_complete=False),
    )
    monkeypatch.setattr(cloudvault_app, "load_storage_rates", lambda: {})

    response = client.get(
        "/api/aws/s3/buckets/demo/savings-simulation"
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["inventory"]["scan_complete"] is False
    assert payload["analysis"]["scope"] == "partial_bucket_scan"
    assert payload["inventory"]["limit_reached"] is True
    assert "scanned subset" in payload["review"]["warning"]
    assert payload["simulation"]["execution_mode"] == "simulation_only"


def test_inventory_savings_simulation_rejects_invalid_scan_limit(client):
    response = client.get(
        "/api/aws/s3/buckets/demo/savings-simulation?max_objects=10001"
    )

    assert response.status_code == 400
    assert "max_objects" in response.get_json()["error"]
