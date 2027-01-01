import io
import json

import pytest

import app as cloudvault_app


def _response(payload):
    return io.BytesIO(json.dumps(payload).encode("utf-8"))


def _offer():
    return {
        "publicationDate": "2026-12-31T00:00:00Z",
        "products": {
            "standard-mumbai": {
                "productFamily": "Storage",
                "attributes": {
                    "location": "Asia Pacific (Mumbai)",
                    "locationType": "AWS Region",
                    "volumeType": "Standard",
                    "usagetype": "APS1-TimedStorage-ByteHrs",
                },
            },
            "ia-mumbai": {
                "productFamily": "Storage",
                "attributes": {
                    "location": "Asia Pacific (Mumbai)",
                    "locationType": "AWS Region",
                    "volumeType": "Standard - Infrequent Access",
                    "usagetype": "APS1-TimedStorage-ByteHrs",
                },
            },
        },
        "terms": {
            "OnDemand": {
                "standard-mumbai": {
                    "standard-term": {
                        "priceDimensions": {
                            "standard-dimension": {
                                "unit": "GB-Mo",
                                "beginRange": "0",
                                "pricePerUnit": {"USD": "0.023"},
                            }
                        }
                    }
                },
                "ia-mumbai": {
                    "ia-term": {
                        "priceDimensions": {
                            "ia-dimension": {
                                "unit": "GB-Mo",
                                "beginRange": "0",
                                "pricePerUnit": {"USD": "0.0125"},
                            }
                        }
                    }
                },
            }
        },
    }


@pytest.fixture(autouse=True)
def clear_price_cache():
    cloudvault_app._S3_PRICE_CACHE.clear()
    yield
    cloudvault_app._S3_PRICE_CACHE.clear()


def test_fetch_s3_storage_rates_reads_region_offer_and_converts_decimal_gb_to_gib(monkeypatch):
    calls = []
    region_index = {
        "regions": {
            "ap-south-1": {
                "currentVersionUrl": "/offers/v1.0/aws/AmazonS3/2026-12-31/ap-south-1/index.json"
            }
        }
    }
    responses = [_response(region_index), _response(_offer())]

    def fake_urlopen(url, timeout):
        calls.append((url, timeout))
        return responses.pop(0)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    result = cloudvault_app.fetch_s3_storage_rates(
        "ap-south-1", ["STANDARD", "STANDARD_IA"]
    )

    assert result["region"] == "ap-south-1"
    assert result["location"] == "Asia Pacific (Mumbai)"
    assert result["unit"] == "GiB-month"
    assert result["rates"]["STANDARD"] == pytest.approx(0.023 * (1024 ** 3) / 1_000_000_000)
    assert result["rates"]["STANDARD_IA"] == pytest.approx(0.0125 * (1024 ** 3) / 1_000_000_000)
    assert result["missing_storage_classes"] == []
    assert result["published_at"] == "2026-12-31T00:00:00Z"
    assert len(calls) == 2


def test_fetch_s3_storage_rates_reports_unmatched_classes(monkeypatch):
    responses = [
        _response({"regions": {"ap-south-1": {"currentVersionUrl": "/regional.json"}}}),
        _response(_offer()),
    ]

    def fake_urlopen(url, timeout):
        return responses.pop(0)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    result = cloudvault_app.fetch_s3_storage_rates(
        "ap-south-1", ["STANDARD", "DEEP_ARCHIVE"]
    )

    assert "STANDARD" in result["rates"]
    assert result["missing_storage_classes"] == ["DEEP_ARCHIVE"]


def test_fetch_s3_storage_rates_uses_cache_until_forced_refresh(monkeypatch):
    calls = []
    responses = [
        _response({"regions": {"ap-south-1": {"currentVersionUrl": "/regional.json"}}}),
        _response(_offer()),
        _response({"regions": {"ap-south-1": {"currentVersionUrl": "/regional.json"}}}),
        _response(_offer()),
    ]

    def fake_urlopen(url, timeout):
        calls.append(url)
        return responses.pop(0)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    first = cloudvault_app.fetch_s3_storage_rates("ap-south-1", ["STANDARD"])
    cached = cloudvault_app.fetch_s3_storage_rates("ap-south-1", ["STANDARD"])
    refreshed = cloudvault_app.fetch_s3_storage_rates(
        "ap-south-1", ["STANDARD"], force_refresh=True
    )

    assert first["cache_status"] == "refreshed"
    assert cached["cache_status"] == "cached"
    assert refreshed["cache_status"] == "refreshed"
    assert len(calls) == 4


def test_fetch_s3_storage_rates_rejects_unknown_region(monkeypatch):
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda url, timeout: _response({"regions": {}}),
    )

    with pytest.raises(ValueError, match="does not publish"):
        cloudvault_app.fetch_s3_storage_rates("not-a-region", ["STANDARD"])


def test_pricing_endpoint_validates_required_parameters(client):
    response = client.get("/api/pricing/s3")

    assert response.status_code == 400
    assert response.get_json()["error"] == "region and at least one storage class are required"


def test_pricing_endpoint_returns_rates_and_cache_metadata(client, monkeypatch):
    expected = {
        "region": "ap-south-1",
        "currency": "USD",
        "unit": "GiB-month",
        "rates": {"STANDARD": 0.0247},
        "missing_storage_classes": [],
        "cache_status": "refreshed",
    }
    monkeypatch.setattr(
        cloudvault_app,
        "fetch_s3_storage_rates",
        lambda region, classes, force_refresh=False: expected,
    )

    response = client.get(
        "/api/pricing/s3",
        query_string={"region": "ap-south-1", "classes": "STANDARD"},
    )

    assert response.status_code == 200
    assert response.get_json() == expected


def test_pricing_endpoint_maps_upstream_failure_to_502(client, monkeypatch):
    from urllib.error import URLError

    monkeypatch.setattr(
        cloudvault_app,
        "fetch_s3_storage_rates",
        lambda *args, **kwargs: (_ for _ in ()).throw(URLError("offline")),
    )

    response = client.get(
        "/api/pricing/s3",
        query_string={"region": "ap-south-1", "classes": "STANDARD"},
    )

    assert response.status_code == 502
    assert "Could not retrieve AWS's current S3 price list" in response.get_json()["error"]
