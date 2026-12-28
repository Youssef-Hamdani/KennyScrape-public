"""Build compact field-memory context for opportunity scoring and explanations."""

from agent.tools.tools import (
    get_depletion_signals,
    get_failure_memory,
    get_previous_experiences,
    get_vehicle_parts,
)


# Load a vehicle and build memory context for one candidate part.
def build_memory_context(
    vehicle_id: int,
    vehicle_part_id: int | None = None,
    part_name: str | None = None,
    part_fingerprint: str | None = None,
    include_test_data: bool = False,
) -> dict:
    vehicle_summary = get_vehicle_parts(vehicle_id)
    return build_memory_context_for_candidate(
        vehicle_summary,
        vehicle_part_id=vehicle_part_id,
        part_name=part_name,
        part_fingerprint=part_fingerprint,
        include_test_data=include_test_data,
    )


# Combine feedback, failure, and depletion memory into risk signals.
def build_memory_context_for_candidate(
    vehicle_summary: dict,
    *,
    vehicle_part_id: int | None = None,
    part_name: str | None = None,
    part_fingerprint: str | None = None,
    include_test_data: bool = False,
) -> dict:
    resolved_part_name = _resolve_part_name(vehicle_summary, vehicle_part_id, part_name)
    resolved_part_fingerprint = part_fingerprint or _build_part_fingerprint(
        vehicle_summary,
        part_name=resolved_part_name,
        vehicle_part_id=vehicle_part_id,
        raw_part_name=part_name,
    )

    previous_experiences = get_previous_experiences(
        part_fingerprint=resolved_part_fingerprint,
        vehicle_part_id=vehicle_part_id,
        part_name=resolved_part_name,
        make=vehicle_summary.get("make"),
        model=vehicle_summary.get("model"),
        include_test_data=include_test_data,
        limit=5,
    )
    failure_memory = get_failure_memory(
        part_fingerprint=resolved_part_fingerprint,
        vehicle_part_id=vehicle_part_id,
        part_name=resolved_part_name,
        include_test_data=include_test_data,
        limit=5,
    )
    depletion_signals = get_depletion_signals(
        part_fingerprint=resolved_part_fingerprint,
        part_name=resolved_part_name,
        vehicle_id=vehicle_summary["vehicle_id"],
        include_test_data=include_test_data,
        limit=5,
    )

    experience_summary = _compact_experience_summary(previous_experiences.get("aggregate_summary"))
    failure_summary = _compact_failure_summary(failure_memory.get("aggregate_summary"))
    depletion_summary = _compact_depletion_summary(
        depletion_signals.get("aggregate_summary"),
        depletion_signals.get("matching_depletion_signals", []),
    )
    risk_signals = _build_risk_signals(
        experience_summary=experience_summary,
        failure_summary=failure_summary,
        depletion_summary=depletion_summary,
    )
    memory_risk_level = _classify_memory_risk_level(risk_signals)
    memory_notes = _build_memory_notes(
        experience_summary=experience_summary,
        failure_summary=failure_summary,
        depletion_summary=depletion_summary,
        memory_risk_level=memory_risk_level,
        risk_signals=risk_signals,
    )

    return {
        "experience_summary": experience_summary,
        "failure_summary": failure_summary,
        "depletion_summary": depletion_summary,
        "memory_risk_level": memory_risk_level,
        "memory_notes": memory_notes,
        "risk_signals": risk_signals,
    }


def _resolve_part_name(vehicle_summary: dict, vehicle_part_id: int | None, part_name: str | None) -> str | None:
    normalized_part_name = _normalize_text(part_name)
    if normalized_part_name is not None:
        return normalized_part_name

    if vehicle_part_id is None:
        return None

    for part in vehicle_summary.get("parts", []):
        if part.get("vehicle_part_id") == vehicle_part_id:
            return _normalize_text(part.get("part_name"))
    return None


def _build_part_fingerprint(
    vehicle_summary: dict,
    *,
    part_name: str | None,
    vehicle_part_id: int | None,
    raw_part_name: str | None,
) -> str | None:
    normalized_part_name = _normalize_text(part_name)
    normalized_make = _normalize_text(vehicle_summary.get("make"))
    normalized_model = _normalize_text(vehicle_summary.get("model"))
    normalized_year = _normalize_text(vehicle_summary.get("year"))
    raw_part_name_value = _normalize_text(raw_part_name)
    normalized_part_name_or_raw = normalized_part_name or raw_part_name_value

    candidates = [
        _join_identifier_parts(normalized_year, normalized_make, normalized_model, normalized_part_name),
        _join_identifier_parts(normalized_make, normalized_model, normalized_part_name),
        normalized_part_name,
        f"vp:{vehicle_part_id}" if vehicle_part_id is not None else None,
        f"part:{normalized_part_name_or_raw}" if normalized_part_name_or_raw is not None else None,
    ]
    for candidate in candidates:
        normalized_candidate = _normalize_text(candidate)
        if normalized_candidate is not None:
            return normalized_candidate.lower()
    return None


def _compact_experience_summary(summary: dict | None) -> dict | None:
    if not summary:
        return None
    return {
        "times_checked": int(summary.get("times_checked", 0) or 0),
        "times_found": int(summary.get("times_found", 0) or 0),
        "times_missing": int(summary.get("times_missing", 0) or 0),
        "times_pulled": int(summary.get("times_pulled", 0) or 0),
        "times_damaged": int(summary.get("times_damaged", 0) or 0),
        "avg_pull_difficulty": _to_float_or_none(summary.get("avg_pull_difficulty")),
        "avg_time_to_pull_minutes": _to_float_or_none(summary.get("avg_time_to_pull_minutes")),
        "last_checked_at": summary.get("last_checked_at"),
    }


def _compact_failure_summary(summary: dict | None) -> dict | None:
    if not summary:
        return None
    return {
        "failure_count": int(summary.get("failure_count", 0) or 0),
        "max_severity": int(summary.get("max_severity", 0) or 0),
        "common_failure_types": list(summary.get("common_failure_types", []) or []),
        "latest_failure_at": summary.get("latest_failure_at"),
    }


def _compact_depletion_summary(summary: dict | None, rows: list[dict]) -> dict | None:
    if summary:
        return {
            "depletion_signal": str(summary.get("depletion_signal") or "unknown").lower(),
            "vehicles_checked": int(summary.get("vehicles_checked", 0) or 0),
            "total_found_count": int(summary.get("total_found_count", 0) or 0),
            "total_missing_count": int(summary.get("total_missing_count", 0) or 0),
            "total_damaged_count": int(summary.get("total_damaged_count", 0) or 0),
            "total_pulled_count": int(summary.get("total_pulled_count", 0) or 0),
            "first_checked_at": summary.get("first_checked_at"),
            "last_checked_at": summary.get("last_checked_at"),
        }

    if not rows:
        return None

    signal_rank = {"unknown": 0, "low": 1, "medium": 2, "high": 3}
    best_row = max(
        rows,
        key=lambda row: (
            signal_rank.get(str(row.get("depletion_signal") or "").lower(), 0),
            str(row.get("last_checked_at") or ""),
        ),
    )
    return {
        "depletion_signal": str(best_row.get("depletion_signal") or "unknown").lower(),
        "vehicles_checked": len({row.get("vehicle_id") for row in rows if row.get("vehicle_id") is not None}),
        "total_found_count": sum(int(row.get("found_count") or 0) for row in rows),
        "total_missing_count": sum(int(row.get("missing_count") or 0) for row in rows),
        "total_damaged_count": 0,
        "total_pulled_count": 0,
        "first_checked_at": min((row.get("first_checked_at") for row in rows if row.get("first_checked_at")), default=None),
        "last_checked_at": max((row.get("last_checked_at") for row in rows if row.get("last_checked_at")), default=None),
    }


def _build_risk_signals(
    *,
    experience_summary: dict | None,
    failure_summary: dict | None,
    depletion_summary: dict | None,
) -> dict:
    return {
        "availability_risk": _availability_risk(experience_summary, depletion_summary, failure_summary),
        "removal_risk": _removal_risk(experience_summary, failure_summary),
        "damage_risk": _damage_risk(experience_summary, depletion_summary, failure_summary),
        "market_contradiction_risk": _market_contradiction_risk(failure_summary),
    }


def _classify_memory_risk_level(risk_signals: dict) -> str:
    ranked_signals = [
        _risk_rank(risk_signals.get("availability_risk")),
        _risk_rank(risk_signals.get("removal_risk")),
        _risk_rank(risk_signals.get("damage_risk")),
        _risk_rank(risk_signals.get("market_contradiction_risk")),
    ]
    best_rank = max(ranked_signals, default=0)
    return _risk_label(best_rank)


def _build_memory_notes(
    *,
    experience_summary: dict | None,
    failure_summary: dict | None,
    depletion_summary: dict | None,
    memory_risk_level: str,
    risk_signals: dict,
) -> list[str]:
    notes: list[str] = []

    if experience_summary is None:
        notes.append("No previous field memory found.")
    else:
        notes.append(
            "Past feedback: "
            f"found {experience_summary['times_found']}, "
            f"missing {experience_summary['times_missing']}, "
            f"damaged {experience_summary['times_damaged']} "
            f"across {experience_summary['times_checked']} similar checks."
        )
        avg_pull_difficulty = _to_float_or_none(experience_summary.get("avg_pull_difficulty"))
        if avg_pull_difficulty is not None:
            notes.append(f"Average pull difficulty was {avg_pull_difficulty:.1f}/10.")

    if failure_summary is not None and failure_summary.get("failure_count", 0):
        failure_types = failure_summary.get("common_failure_types", [])
        if failure_types:
            notes.append(f"Failure memory: previous attempts hit {', '.join(failure_types[:2])}.")
        else:
            notes.append("Failure memory exists for this part family.")

    if depletion_summary is not None and depletion_summary.get("depletion_signal") not in {None, "unknown"}:
        notes.append(
            "Depletion signal is "
            f"{depletion_summary['depletion_signal']} "
            f"(found={depletion_summary.get('total_found_count', 0)}, "
            f"missing={depletion_summary.get('total_missing_count', 0)})."
        )

    if memory_risk_level == "high":
        notes.append("Real-world memory suggests elevated yard execution risk.")
    elif memory_risk_level == "medium":
        notes.append("Real-world memory suggests moderate yard execution risk.")
    notes.append(
        "Risk signals: "
        f"availability={risk_signals['availability_risk']}, "
        f"removal={risk_signals['removal_risk']}, "
        f"damage={risk_signals['damage_risk']}, "
        f"market_contradiction={risk_signals['market_contradiction_risk']}."
    )

    return notes[:4]


def _availability_risk(experience_summary: dict | None, depletion_summary: dict | None, failure_summary: dict | None) -> str:
    if depletion_summary is not None:
        depletion_signal = str(depletion_summary.get("depletion_signal") or "unknown").lower()
        if depletion_signal in {"high", "medium"}:
            return depletion_signal
        if depletion_signal == "low":
            return "low"

    if experience_summary is not None:
        found_like = int(experience_summary.get("times_found", 0) or 0) + int(
            experience_summary.get("times_pulled", 0) or 0
        )
        risk_hits = int(experience_summary.get("times_missing", 0) or 0)
        if risk_hits > found_like:
            return "high"
        if risk_hits > 0:
            return "medium"
        if int(experience_summary.get("times_checked", 0) or 0) > 0:
            return "low"

    if failure_summary is not None:
        failure_types = set(failure_summary.get("common_failure_types", []) or [])
        if "part_missing" in failure_types:
            return "high" if int(failure_summary.get("failure_count", 0) or 0) > 1 else "medium"

    return "unknown"


def _removal_risk(experience_summary: dict | None, failure_summary: dict | None) -> str:
    if failure_summary is not None:
        failure_types = set(failure_summary.get("common_failure_types", []) or [])
        if failure_types.intersection({"too_hard_to_remove", "vin_locked"}):
            return "high" if int(failure_summary.get("failure_count", 0) or 0) > 1 else "medium"

    if experience_summary is not None:
        avg_pull_difficulty = _to_float_or_none(experience_summary.get("avg_pull_difficulty")) or 0.0
        if avg_pull_difficulty >= 7.0:
            return "high"
        if avg_pull_difficulty >= 5.0:
            return "medium"
        if int(experience_summary.get("times_pulled", 0) or 0) > 0:
            return "low"

    return "unknown"


def _damage_risk(experience_summary: dict | None, depletion_summary: dict | None, failure_summary: dict | None) -> str:
    if experience_summary is not None:
        damaged_count = int(experience_summary.get("times_damaged", 0) or 0)
        if damaged_count >= 2:
            return "high"
        if damaged_count == 1:
            return "medium"

    if depletion_summary is not None and int(depletion_summary.get("total_damaged_count", 0) or 0) > 0:
        return "medium"

    if failure_summary is not None:
        failure_types = set(failure_summary.get("common_failure_types", []) or [])
        if "missing_module" in failure_types:
            return "high" if int(failure_summary.get("failure_count", 0) or 0) > 1 else "medium"

    if experience_summary is not None and int(experience_summary.get("times_checked", 0) or 0) > 0:
        return "low"
    return "unknown"


def _market_contradiction_risk(failure_summary: dict | None) -> str:
    if failure_summary is None:
        return "unknown"

    failure_types = set(failure_summary.get("common_failure_types", []) or [])
    contradiction_types = {"market_false_positive", "wrong_part_match", "low_real_demand", "price_wrong"}
    contradiction_hits = failure_types.intersection(contradiction_types)
    if contradiction_hits:
        return "high" if int(failure_summary.get("failure_count", 0) or 0) > 1 else "medium"

    if int(failure_summary.get("failure_count", 0) or 0) > 0:
        return "low"
    return "unknown"


def _risk_rank(value) -> int:
    return {"unknown": 0, "low": 1, "medium": 2, "high": 3}.get(str(value or "unknown").lower(), 0)


def _risk_label(rank: int) -> str:
    mapping = {
        3: "high",
        2: "medium",
        1: "low",
    }
    return mapping.get(rank, "unknown")


def _join_identifier_parts(*values) -> str | None:
    normalized_values = [_normalize_text(value) for value in values]
    compact_values = [value for value in normalized_values if value is not None]
    if not compact_values:
        return None
    return "|".join(compact_values)


def _normalize_text(value) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _to_float_or_none(value) -> float | None:
    if value is None:
        return None
    return float(value)
