"""Page-scoped S3 storage analysis and configurable cost estimation."""
import json
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone

BYTES_PER_GIB = 1024 ** 3
MIN_STANDARD_IA_OBJECT_BYTES = 128 * 1024
DEFAULT_CANDIDATE_AGE_DAYS = 90


def load_storage_rates():
    """Load optional USD/GiB-month rates from environment JSON.

    Example:
    {"STANDARD": 0.023, "STANDARD_IA": 0.0125}
    Rates are deliberately not hard-coded because S3 prices vary by region
    and can change. Missing rates mean cost is reported as unavailable.
    """
    raw = os.getenv("S3_STORAGE_RATES_USD_PER_GIB_MONTH", "").strip()
    if not raw:
        return {}

    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("S3 storage rates must be a JSON object")

    rates = {}
    for storage_class, rate in parsed.items():
        if not isinstance(storage_class, str) or not storage_class:
            raise ValueError("Storage class names in rates must be non-empty strings")
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or rate < 0:
            raise ValueError("Storage rates must be non-negative numbers")
        rates[storage_class.upper()] = float(rate)
    return rates


def analyze_storage_page(
    objects,
    rates=None,
    region=None,
    candidate_age_days=DEFAULT_CANDIDATE_AGE_DAYS,
    as_of=None,
):
    """Summarize one inventory page; never implies this is a whole-bucket total."""
    if candidate_age_days < 1:
        raise ValueError("candidate_age_days must be at least 1")

    rates = rates or {}
    as_of = as_of or datetime.now(timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)

    class_totals = defaultdict(lambda: {"object_count": 0, "size_bytes": 0})
    estimated_monthly_cost = 0.0
    missing_rate_classes = set()
    cost_complete = True
    recommendations = []

    for item in objects:
        storage_class = (item.get("storage_class") or "STANDARD").upper()
        size_bytes = int(item.get("size_bytes", 0))
        if size_bytes < 0:
            raise ValueError("Object size cannot be negative")

        totals = class_totals[storage_class]
        totals["object_count"] += 1
        totals["size_bytes"] += size_bytes

        rate = rates.get(storage_class)
        if rate is None:
            cost_complete = False
            missing_rate_classes.add(storage_class)
        else:
            estimated_monthly_cost += (size_bytes / BYTES_PER_GIB) * rate

        last_modified = item.get("last_modified")
        if (
            storage_class == "STANDARD"
            and size_bytes >= MIN_STANDARD_IA_OBJECT_BYTES
            and last_modified
        ):
            try:
                modified_at = datetime.fromisoformat(
                    last_modified.replace("Z", "+00:00")
                )
                if modified_at.tzinfo is None:
                    modified_at = modified_at.replace(tzinfo=timezone.utc)
                age_days = (as_of - modified_at).days
            except (TypeError, ValueError):
                continue

            if age_days >= candidate_age_days:
                recommendations.append({
                    "key": item.get("key"),
                    "size_bytes": size_bytes,
                    "age_days": age_days,
                    "current_storage_class": "STANDARD",
                    "suggested_review": "STANDARD_IA",
                    "reason": (
                        f"Object has not been modified for at least "
                        f"{candidate_age_days} days and is larger than 128 KiB."
                    ),
                    "caveat": (
                        "Last-modified age is not an access record. Confirm access "
                        "frequency, retrieval costs, minimum storage duration, and "
                        "minimum billable object size before changing storage class."
                    ),
                })

    total_bytes = sum(value["size_bytes"] for value in class_totals.values())
    total_objects = sum(value["object_count"] for value in class_totals.values())

    return {
        "scope": "inventory_page",
        "region": region,
        "object_count": total_objects,
        "total_size_bytes": total_bytes,
        "storage_classes": dict(class_totals),
        "estimated_monthly_storage_cost_usd": (
            round(estimated_monthly_cost, 6) if cost_complete else None
        ),
        "cost_estimate_status": (
            "complete" if cost_complete else "missing_storage_class_rates"
        ),
        "missing_rate_classes": sorted(missing_rate_classes),
        "pricing_unit": "USD per GiB-month",
        "recommendations": recommendations,
        "recommendation_count": len(recommendations),
        "assumptions": [
            "Analysis covers only the supplied inventory page, not the entire bucket.",
            "Cost estimates include storage capacity only; requests, retrieval, data transfer, minimum-duration charges, replication, taxes, and other services are excluded.",
            "Rates must be configured for the bucket's AWS region and current pricing.",
            "Object last-modified timestamps do not reveal access frequency.",
        ],
    }
