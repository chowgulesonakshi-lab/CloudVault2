import pytest

import app as cloudvault_app
from app import app, db


@pytest.fixture
def client():
    app.config["TESTING"] = True

    with app.app_context():
        db.create_all()

        yield app.test_client()

        db.session.remove()
        db.drop_all()


def test_health(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.get_json()["status"] == "UP"


def test_get_documents(client):
    response = client.get("/api/documents")

    assert response.status_code == 200
    assert response.get_json() == []


def test_savings_simulation_endpoint_returns_read_only_comparison(client, monkeypatch):
    monkeypatch.setattr(
        cloudvault_app,
        "load_storage_rates",
        lambda: {"STANDARD": 0.023, "STANDARD_IA": 0.0125},
    )
    response = client.post(
        "/api/savings/simulate",
        json={
            "objects": [
                {"key": "archive.zip", "size_bytes": 1024 ** 3, "storage_class": "STANDARD"}
            ],
            "transitions": {"archive.zip": "STANDARD_IA"},
        },
    )

    assert response.status_code == 200
    payload = response.get_json()["simulation"]
    assert payload["execution_mode"] == "simulation_only"
    assert payload["comparison"]["estimated_monthly_net_savings_usd"] == 0.0105


def test_savings_simulation_endpoint_rejects_invalid_payload(client):
    response = client.post("/api/savings/simulate", json={"objects": []})

    assert response.status_code == 400
    assert "objects and transitions are required" in response.get_json()["error"]


def test_savings_simulation_endpoint_rejects_invalid_rates(client, monkeypatch):
    monkeypatch.setattr(
        cloudvault_app,
        "load_storage_rates",
        lambda: (_ for _ in ()).throw(ValueError("invalid rates")),
    )
    response = client.post(
        "/api/savings/simulate",
        json={"objects": [], "transitions": {}},
    )

    assert response.status_code == 400
    assert response.get_json()["error"] == "invalid rates"



def test_savings_simulation_endpoint_accepts_explicit_rate_assumptions(client):
    response = client.post(
        "/api/savings/simulate",
        json={
            "objects": [
                {"key": "archive.zip", "size_bytes": 1024 ** 3, "storage_class": "STANDARD"}
            ],
            "transitions": {"archive.zip": "STANDARD_IA"},
            "rates": {"STANDARD": 0.023, "STANDARD_IA": 0.0125},
        },
    )

    assert response.status_code == 200
    simulation = response.get_json()["simulation"]
    assert simulation["current"]["estimated_monthly_storage_cost_usd"] == 0.023
    assert simulation["projected"]["estimated_monthly_storage_cost_usd"] == 0.0125
    assert simulation["comparison"]["estimated_monthly_net_savings_usd"] == 0.0105
