import pytest

from savings_simulator import simulate_storage_scenario


GIB = 1024 ** 3


def test_simulation_calculates_current_projected_cost_and_net_savings():
    objects = [
        {"key": "archive.zip", "size_bytes": GIB, "storage_class": "STANDARD"},
        {"key": "active.bin", "size_bytes": 2 * GIB, "storage_class": "STANDARD"},
        {"key": "cold.bin", "size_bytes": GIB, "storage_class": "STANDARD_IA"},
    ]
    result = simulate_storage_scenario(
        objects,
        {"archive.zip": "STANDARD_IA"},
        {"STANDARD": 0.023, "STANDARD_IA": 0.0125},
        region="ap-south-1",
    )

    assert result["execution_mode"] == "simulation_only"
    assert result["object_count"] == 3
    assert result["current"]["estimated_monthly_storage_cost_usd"] == 0.0815
    assert result["projected"]["estimated_monthly_storage_cost_usd"] == 0.071
    assert result["comparison"]["estimated_monthly_net_savings_usd"] == 0.0105
    assert result["comparison"]["estimated_annual_net_savings_usd"] == 0.126
    assert result["comparison"]["estimated_savings_percent"] == 12.8834
    assert result["comparison"]["changed_object_count"] == 1
    assert result["current"]["storage_classes"]["STANDARD"]["estimated_monthly_storage_cost_usd"] == 0.069
    assert result["projected"]["storage_classes"]["STANDARD_IA"]["estimated_monthly_storage_cost_usd"] == 0.025
    assert result["changes"][0]["from_storage_class"] == "STANDARD"
    assert result["changes"][0]["to_storage_class"] == "STANDARD_IA"


def test_simulation_reports_cost_increase_as_negative_savings():
    result = simulate_storage_scenario(
        [{"key": "a", "size_bytes": GIB, "storage_class": "STANDARD_IA"}],
        {"a": "STANDARD"},
        {"STANDARD": 0.023, "STANDARD_IA": 0.0125},
    )

    assert result["comparison"]["estimated_monthly_net_savings_usd"] == -0.0105
    assert result["comparison"]["estimated_savings_percent"] == -84.0


def test_simulation_marks_estimates_unavailable_when_rate_is_missing():
    result = simulate_storage_scenario(
        [{"key": "a", "size_bytes": GIB, "storage_class": "STANDARD"}],
        {"a": "STANDARD_IA"},
        {"STANDARD": 0.023},
    )

    assert result["current"]["estimated_monthly_storage_cost_usd"] == 0.023
    assert result["projected"]["estimated_monthly_storage_cost_usd"] is None
    assert result["projected"]["missing_rate_classes"] == ["STANDARD_IA"]
    assert result["comparison"]["estimated_monthly_net_savings_usd"] is None
    assert result["comparison"]["status"] == "missing_storage_class_rates"


def test_simulation_without_transitions_has_zero_savings():
    result = simulate_storage_scenario(
        [{"key": "a", "size_bytes": GIB, "storage_class": "STANDARD"}],
        {},
        {"STANDARD": 0.023},
    )

    assert result["comparison"]["estimated_monthly_net_savings_usd"] == 0.0
    assert result["comparison"]["estimated_savings_percent"] == 0.0
    assert result["comparison"]["changed_object_count"] == 0


@pytest.mark.parametrize(
    ("objects", "transitions", "rates", "message"),
    [
        ("not-a-list", {}, {}, "objects must be a list"),
        ([], [], {}, "transitions must be an object"),
        ([{"key": "a", "size_bytes": -1}], {}, {}, "Invalid size_bytes"),
        ([{"key": "a", "size_bytes": True}], {}, {}, "Invalid size_bytes"),
        ([{"key": "a", "size_bytes": 1}, {"key": "a", "size_bytes": 2}], {}, {}, "Duplicate object key"),
        ([{"key": "a", "size_bytes": 1}], {"missing": "GLACIER"}, {}, "unknown object"),
        ([{"key": "a", "size_bytes": 1}], {"a": ""}, {}, "non-empty string"),
        ([{"key": "a", "size_bytes": 1}], {}, {"STANDARD": -1}, "non-negative"),
    ],
)
def test_simulation_rejects_invalid_inputs(objects, transitions, rates, message):
    with pytest.raises(ValueError, match=message):
        simulate_storage_scenario(objects, transitions, rates)


def test_simulation_rejects_boolean_rates():
    with pytest.raises(ValueError, match="non-negative numbers"):
        simulate_storage_scenario([], {}, {"STANDARD": True})



def test_simulation_rejects_non_finite_rates():
    with pytest.raises(ValueError, match="non-negative numbers"):
        simulate_storage_scenario([], {}, {"STANDARD": float("inf")})
