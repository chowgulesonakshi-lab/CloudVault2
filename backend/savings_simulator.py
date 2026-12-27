"""Read-only what-if cost modelling for S3 storage-class scenarios."""

import math

BYTES_PER_GIB = 1024 ** 3


def _normalize_rates(rates):
    if not isinstance(rates, dict):
        raise ValueError("rates must be an object mapping storage classes to USD/GiB-month")
    normalized = {}
    for storage_class, rate in rates.items():
        if not isinstance(storage_class, str) or not storage_class.strip():
            raise ValueError("Storage class names must be non-empty strings")
        if (
            isinstance(rate, bool)
            or not isinstance(rate, (int, float))
            or not math.isfinite(rate)
            or rate < 0
        ):
            raise ValueError("Storage rates must be non-negative numbers")
        normalized[storage_class.strip().upper()] = float(rate)
    return normalized


def simulate_storage_scenario(objects, transitions, rates, region=None):
    """Compare an inventory snapshot with hypothetical per-object class changes.

    `transitions` maps object keys to proposed storage classes. No AWS calls or
    mutations are performed. Cost estimates cover storage capacity only.
    """
    if not isinstance(objects, list):
        raise ValueError("objects must be a list")
    if not isinstance(transitions, dict):
        raise ValueError("transitions must be an object mapping object keys to storage classes")

    normalized_rates = _normalize_rates(rates)
    inventory = {}
    for item in objects:
        if not isinstance(item, dict):
            raise ValueError("Each object must be an object")
        key = item.get("key")
        if not isinstance(key, str) or not key:
            raise ValueError("Every inventory object must have a non-empty key")
        if key in inventory:
            raise ValueError(f"Duplicate object key: {key}")
        size = item.get("size_bytes", 0)
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise ValueError(f"Invalid size_bytes for object: {key}")
        current_class = item.get("storage_class", "STANDARD")
        if current_class is None:
            current_class = "STANDARD"
        if not isinstance(current_class, str) or not current_class.strip():
            raise ValueError(f"Invalid storage class for object: {key}")
        inventory[key] = {
            "key": key,
            "size_bytes": size,
            "current_storage_class": current_class.strip().upper(),
        }

    normalized_transitions = {}
    for key, target_class in transitions.items():
        if key not in inventory:
            raise ValueError(f"Transition references an unknown object: {key}")
        if not isinstance(target_class, str) or not target_class.strip():
            raise ValueError(f"Target storage class for {key} must be a non-empty string")
        normalized_transitions[key] = target_class.strip().upper()

    current_totals = {}
    projected_totals = {}
    current_cost = 0.0
    projected_cost = 0.0
    missing_current = set()
    missing_projected = set()
    changes = []
    total_bytes = 0

    for key, item in inventory.items():
        size = item["size_bytes"]
        current_class = item["current_storage_class"]
        target_class = normalized_transitions.get(key, current_class)
        total_bytes += size

        for totals, storage_class in (
            (current_totals, current_class),
            (projected_totals, target_class),
        ):
            entry = totals.setdefault(storage_class, {"object_count": 0, "size_bytes": 0})
            entry["object_count"] += 1
            entry["size_bytes"] += size

        current_rate = normalized_rates.get(current_class)
        projected_rate = normalized_rates.get(target_class)
        if current_rate is None:
            missing_current.add(current_class)
        else:
            current_cost += size / BYTES_PER_GIB * current_rate
        if projected_rate is None:
            missing_projected.add(target_class)
        else:
            projected_cost += size / BYTES_PER_GIB * projected_rate

        if current_class != target_class:
            changes.append({
                "key": key,
                "size_bytes": size,
                "from_storage_class": current_class,
                "to_storage_class": target_class,
                "estimated_monthly_cost_before_usd": (
                    round(size / BYTES_PER_GIB * current_rate, 6)
                    if current_rate is not None else None
                ),
                "estimated_monthly_cost_after_usd": (
                    round(size / BYTES_PER_GIB * projected_rate, 6)
                    if projected_rate is not None else None
                ),
            })

    for totals in (current_totals, projected_totals):
        for storage_class, entry in totals.items():
            rate = normalized_rates.get(storage_class)
            entry["estimated_monthly_storage_cost_usd"] = (
                round(entry["size_bytes"] / BYTES_PER_GIB * rate, 6)
                if rate is not None else None
            )

    current_complete = not missing_current
    projected_complete = not missing_projected
    savings_complete = current_complete and projected_complete
    current_value = round(current_cost, 6) if current_complete else None
    projected_value = round(projected_cost, 6) if projected_complete else None
    net_savings = round(current_cost - projected_cost, 6) if savings_complete else None
    savings_percent = (
        round((current_cost - projected_cost) / current_cost * 100, 4)
        if savings_complete and current_cost > 0 else None
    )

    return {
        "region": region,
        "execution_mode": "simulation_only",
        "object_count": len(inventory),
        "total_size_bytes": total_bytes,
        "current": {
            "estimated_monthly_storage_cost_usd": current_value,
            "estimated_annual_storage_cost_usd": (
                round(current_cost * 12, 6) if current_complete else None
            ),
            "cost_estimate_status": "complete" if current_complete else "missing_storage_class_rates",
            "missing_rate_classes": sorted(missing_current),
            "storage_classes": current_totals,
        },
        "projected": {
            "estimated_monthly_storage_cost_usd": projected_value,
            "estimated_annual_storage_cost_usd": (
                round(projected_cost * 12, 6) if projected_complete else None
            ),
            "cost_estimate_status": "complete" if projected_complete else "missing_storage_class_rates",
            "missing_rate_classes": sorted(missing_projected),
            "storage_classes": projected_totals,
        },
        "comparison": {
            "estimated_monthly_net_savings_usd": net_savings,
            "estimated_annual_net_savings_usd": (
                round(net_savings * 12, 6) if net_savings is not None else None
            ),
            "estimated_savings_percent": savings_percent,
            "status": "complete" if savings_complete else "missing_storage_class_rates",
            "changed_object_count": len(changes),
        },
        "changes": changes,
        "assumptions": [
            "This is a what-if simulation; no AWS objects or storage classes are modified.",
            "Only storage-capacity charges are estimated. Requests, retrieval, data transfer, minimum storage duration, minimum billable object sizes, replication, taxes, and other services are excluded.",
            "Rates must match the bucket region and current AWS pricing.",
            "Use access patterns and lifecycle constraints to validate proposed transitions before applying them.",
        ],
    }
