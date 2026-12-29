from datetime import datetime, timezone

import pytest

from lifecycle_intelligence import analyze_lifecycle_configuration


def test_empty_configuration_recommends_lifecycle_review():
    result = analyze_lifecycle_configuration({"Rules": []})

    assert result["configuration_exists"] is False
    assert result["rule_count"] == 0
    assert result["recommendations"][0]["code"] == "no_lifecycle_configuration"
    assert result["execution_mode"] == "read_only_analysis"


def test_analyzes_enabled_rule_filter_and_actions():
    result = analyze_lifecycle_configuration({
        "Rules": [{
            "ID": "archive-reports",
            "Status": "Enabled",
            "Filter": {"Prefix": "reports/"},
            "Transitions": [
                {"Days": 60, "StorageClass": "STANDARD_IA"},
                {"Days": 180, "StorageClass": "GLACIER"},
            ],
            "Expiration": {"Days": 730},
            "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7},
        }]
    })

    rule = result["rules"][0]
    assert result["enabled_rule_count"] == 1
    assert result["action_count"] == 4
    assert rule["id"] == "archive-reports"
    assert rule["filter"]["scope"] == "prefix"
    assert rule["filter"]["details"]["prefix"] == "reports/"
    assert [action["storage_class"] for action in rule["actions"][:2]] == [
        "STANDARD_IA", "GLACIER"
    ]
    assert rule["actions"][2]["type"] == "current_version_expiration"
    assert rule["actions"][3]["type"] == "abort_incomplete_multipart_upload"


def test_flags_disabled_and_actionless_bucket_wide_rule():
    result = analyze_lifecycle_configuration({
        "Rules": [{
            "ID": "paused",
            "Status": "Disabled",
        }]
    })

    codes = {item["code"] for item in result["recommendations"]}
    assert result["disabled_rule_count"] == 1
    assert {"disabled_rule", "rule_without_actions", "bucket_wide_scope"} <= codes


def test_transition_without_expiration_is_advisory_only():
    result = analyze_lifecycle_configuration({
        "Rules": [{
            "ID": "archive",
            "Status": "Enabled",
            "Filter": {"And": {"Prefix": "logs/", "Tags": [{"Key": "tier", "Value": "cold"}]}},
            "Transitions": [{"Days": 90, "StorageClass": "GLACIER"}],
        }]
    })

    rule = result["rules"][0]
    assert rule["filter"]["scope"] == "combined"
    assert any(
        item["code"] == "transition_without_expiration"
        for item in rule["recommendations"]
    )
    assert result["execution_mode"] == "read_only_analysis"


def test_rejects_invalid_configuration_shape():
    with pytest.raises(ValueError):
        analyze_lifecycle_configuration({"Rules": "not-a-list"})

    with pytest.raises(ValueError):
        analyze_lifecycle_configuration({"Rules": [None]})
