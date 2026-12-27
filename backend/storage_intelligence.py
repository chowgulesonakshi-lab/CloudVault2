"""Page-scoped S3 storage analysis and explainable optimization candidates."""
import json
import os
from collections import defaultdict
from datetime import datetime, timezone

BYTES_PER_GIB = 1024 ** 3
MIN_STANDARD_IA_OBJECT_BYTES = 128 * 1024
DEFAULT_CANDIDATE_AGE_DAYS = 90
TARGET_STORAGE_CLASS = "STANDARD_IA"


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


def _candidate_savings(size_bytes, rates):
    """Return gross capacity-only savings for STANDARD -> STANDARD_IA."""
    current_rate = rates.get("STANDARD")
    target_rate = rates.get(TARGET_STORAGE_CLASS)
    if current_rate is None or target_rate is None:
        return None, "missing_storage_class_rates"
    if target_rate >= current_rate:
        return 0.0, "target_class_not_cheaper"

    monthly = (size_bytes / BYTES_PER_GIB) * (current_rate - target_rate)
    return round(monthly, 6), "estimated"


def analyze_storage_page(
    objects,
    rates=None,
    region=None,
    candidate_age_days=DEFAULT_CANDIDATE_AGE_DAYS,
    as_of=None,
):
    """Summarize supplied inventory and produce explainable review candidates.

    Recommendations are read-only review candidates, not automatic transitions.
    Last-modified age is not access history, so access frequency and retrieval
    economics must be checked before applying a storage-class change.
    """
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
    candidate_savings_total = 0.0
    candidates_with_estimates = 0
    candidate_bytes = 0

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
            storage_class != "STANDARD"
            or size_bytes < MIN_STANDARD_IA_OBJECT_BYTES
            or not last_modified
        ):
            continue

        try:
            modified_at = datetime.fromisoformat(
                last_modified.replace("Z", "+00:00")
            )
            if modified_at.tzinfo is None:
                modified_at = modified_at.replace(tzinfo=timezone.utc)
            age_days = (as_of - modified_at).days
        except (TypeError, ValueError):
            continue

        if age_days < candidate_age_days:
            continue

        monthly_savings, savings_status = _candidate_savings(size_bytes, rates)
        if savings_status == "target_class_not_cheaper":
            continue

        candidate = {
            "key": item.get("key"),
            "size_bytes": size_bytes,
            "age_days": age_days,
            "current_storage_class": "STANDARD",
            "suggested_review": TARGET_STORAGE_CLASS,
            "recommendation_type": "storage_class_transition_review",
            "reason": (
                f"Object has not been modified for at least {candidate_age_days} "
                f"days and is larger than 128 KiB."
            ),
            "estimated_monthly_savings_usd": monthly_savings,
            "estimated_annual_savings_usd": (
                round(monthly_savings * 12, 6)
                if monthly_savings is not None else None
            ),
            "savings_status": savings_status,
            "caveat": (
                "Last-modified age is not an access record. Confirm access "
                "frequency, retrieval costs, minimum 30-day storage duration, "
                "and minimum billable object size before changing storage class. "
                "Savings are gross storage-capacity estimates only."
            ),
        }
        recommendations.append(candidate)
        candidate_bytes += size_bytes
        if monthly_savings is not None:
            candidates_with_estimates += 1
            candidate_savings_total += monthly_savings

    total_bytes = sum(value["size_bytes"] for value in class_totals.values())
    total_objects = sum(value["object_count"] for value in class_totals.values())
    savings_complete = candidates_with_estimates == len(recommendations)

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
        "optimization_summary": {
            "candidate_count": len(recommendations),
            "candidate_size_bytes": candidate_bytes,
            "candidates_with_savings_estimates": candidates_with_estimates,
            "candidates_without_savings_estimates": (
                len(recommendations) - candidates_with_estimates
            ),
            "estimated_monthly_savings_usd": (
                round(candidate_savings_total, 6) if savings_complete else None
            ),
            "estimated_annual_savings_usd": (
                round(candidate_savings_total * 12, 6) if savings_complete else None
            ),
            "savings_estimate_status": (
                "complete" if savings_complete else "missing_candidate_rates"
            ),
            "target_storage_class": TARGET_STORAGE_CLASS,
            "execution_mode": "manual_review_only",
        },
        "assumptions": [
            "Analysis covers only the supplied inventory page, not the entire bucket.",
            "Cost estimates include storage capacity only; requests, retrieval, data transfer, minimum-duration charges, replication, taxes, and other services are excluded.",
            "Rates must be configured for the bucket's AWS region and current pricing.",
            "Object last-modified timestamps do not reveal access frequency.",
            "Recommendations are review candidates; no AWS objects or storage classes are modified.",
        ],
    }
