"""Read-only inspection and explainable analysis of S3 lifecycle policies."""


def _filter_scope(rule_filter):
    """Return a safe, JSON-serializable description of a lifecycle filter."""
    if not rule_filter:
        return {"scope": "all_objects", "details": {}}
    if "Prefix" in rule_filter:
        return {"scope": "prefix", "details": {"prefix": rule_filter["Prefix"]}}
    if "Tag" in rule_filter:
        return {"scope": "tag", "details": {"tag": rule_filter["Tag"]}}
    if "ObjectSizeGreaterThan" in rule_filter or "ObjectSizeLessThan" in rule_filter:
        return {
            "scope": "object_size",
            "details": {
                key: rule_filter[key]
                for key in ("ObjectSizeGreaterThan", "ObjectSizeLessThan")
                if key in rule_filter
            },
        }
    if "And" in rule_filter:
        return {"scope": "combined", "details": rule_filter["And"]}
    return {"scope": "unknown", "details": rule_filter}


def _rule_actions(rule):
    actions = []
    for transition in rule.get("Transitions", []):
        actions.append({
            "type": "current_version_transition",
            "storage_class": transition.get("StorageClass"),
            "days": transition.get("Days"),
            "date": transition.get("Date").isoformat() if transition.get("Date") else None,
        })
    for transition in rule.get("NoncurrentVersionTransitions", []):
        actions.append({
            "type": "noncurrent_version_transition",
            "storage_class": transition.get("StorageClass"),
            "noncurrent_days": transition.get("NoncurrentDays"),
        })
    expiration = rule.get("Expiration")
    if expiration:
        actions.append({
            "type": "current_version_expiration",
            "days": expiration.get("Days"),
            "date": expiration.get("Date").isoformat() if expiration.get("Date") else None,
            "expired_object_delete_marker": expiration.get("ExpiredObjectDeleteMarker", False),
        })
    noncurrent_expiration = rule.get("NoncurrentVersionExpiration")
    if noncurrent_expiration:
        actions.append({
            "type": "noncurrent_version_expiration",
            "noncurrent_days": noncurrent_expiration.get("NoncurrentDays"),
        })
    if rule.get("AbortIncompleteMultipartUpload"):
        actions.append({
            "type": "abort_incomplete_multipart_upload",
            "days_after_initiation": rule["AbortIncompleteMultipartUpload"].get(
                "DaysAfterInitiation"
            ),
        })
    return actions


def analyze_lifecycle_configuration(configuration):
    """Summarize existing lifecycle rules and flag review opportunities.

    This analysis is advisory only. It does not infer object access frequency,
    retention requirements, or business-critical data and never changes S3.
    """
    if not isinstance(configuration, dict):
        raise ValueError("lifecycle configuration must be an object")

    rules = configuration.get("Rules", [])
    if not isinstance(rules, list):
        raise ValueError("lifecycle Rules must be a list")

    analyzed_rules = []
    recommendations = []
    enabled_count = 0
    disabled_count = 0
    action_count = 0

    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ValueError("Each lifecycle rule must be an object")
        rule_id = rule.get("ID") or f"rule-{index + 1}"
        status = rule.get("Status", "Unknown")
        actions = _rule_actions(rule)
        scope = _filter_scope(rule.get("Filter") or ({"Prefix": rule["Prefix"]} if "Prefix" in rule else None))

        if status == "Enabled":
            enabled_count += 1
        elif status == "Disabled":
            disabled_count += 1

        action_count += len(actions)
        rule_recommendations = []

        if status == "Disabled":
            rule_recommendations.append({
                "code": "disabled_rule",
                "severity": "info",
                "message": "This lifecycle rule is disabled and currently has no effect.",
                "suggestion": "Confirm whether the rule is intentionally disabled or should be re-enabled.",
            })
        if not actions:
            rule_recommendations.append({
                "code": "rule_without_actions",
                "severity": "warning",
                "message": "This rule has no lifecycle actions configured.",
                "suggestion": "Add a transition, expiration, or incomplete-multipart-upload cleanup action, or remove the unused rule.",
            })
        if scope["scope"] == "all_objects":
            rule_recommendations.append({
                "code": "bucket_wide_scope",
                "severity": "info",
                "message": "This rule applies to all objects in the bucket.",
                "suggestion": "Verify that bucket-wide coverage matches the intended retention and data-classification policy.",
            })

        current_transitions = [
            action for action in actions
            if action["type"] == "current_version_transition"
        ]
        if current_transitions and not any(
            action["type"] == "current_version_expiration" for action in actions
        ):
            rule_recommendations.append({
                "code": "transition_without_expiration",
                "severity": "info",
                "message": "The rule transitions current objects but does not expire them.",
                "suggestion": "If the data has a defined retention period, evaluate whether an expiration action is also required. Do not add expiration without confirming retention requirements.",
            })

        analyzed_rules.append({
            "id": rule_id,
            "status": status,
            "filter": scope,
            "actions": actions,
            "action_count": len(actions),
            "recommendations": rule_recommendations,
        })
        for recommendation in rule_recommendations:
            recommendations.append({"rule_id": rule_id, **recommendation})

    if not rules:
        recommendations.append({
            "rule_id": None,
            "code": "no_lifecycle_configuration",
            "severity": "warning",
            "message": "The bucket has no lifecycle rules configured.",
            "suggestion": "Review data retention, access patterns, recovery needs, and storage costs before designing lifecycle policies.",
        })

    return {
        "configuration_exists": bool(rules),
        "rule_count": len(rules),
        "enabled_rule_count": enabled_count,
        "disabled_rule_count": disabled_count,
        "action_count": action_count,
        "rules": analyzed_rules,
        "recommendations": recommendations,
        "recommendation_count": len(recommendations),
        "execution_mode": "read_only_analysis",
        "assumptions": [
            "Lifecycle rules are inspected as configured; this analysis does not evaluate every object's eligibility.",
            "Object last-modified timestamps do not reveal access frequency.",
            "Retention, legal hold, recovery, and compliance requirements must be confirmed before changing lifecycle policies.",
            "No lifecycle configuration or S3 object is modified.",
        ],
    }
