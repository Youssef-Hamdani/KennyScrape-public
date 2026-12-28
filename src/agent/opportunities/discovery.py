"""Discovery priority layer for cold-start intelligence.

This is intentionally separate from market/scoring confidence:

  * market_score / final_score answers "should I buy this now?"
  * discovery_priority answers "should I inspect this and collect data,
    even if it is not yet proven?"

Discovery surfaces hidden/interior/option-specific parts that the default
relevance map under-rates, so the operator inspects them and collects field
data. It never recommends *buying* unproven bulky/fragile parts; those are
flagged as inspect/data-collection targets only.
"""
from __future__ import annotations

from processing.part_catalog import (
    RELEVANCE_HIGH,
    RELEVANCE_IRRELEVANT,
    RELEVANCE_LOW,
    RELEVANCE_UNKNOWN,
    normalize_part_name,
)


# ---------------------------------------------------------------------------
# Discovery categories (normalized phrase fragments, matched as substrings).
# ---------------------------------------------------------------------------

DISCOVERY_INTERIOR_PARTS = {
    "headliner",
    "steering wheel",
    "sun visor",
    "glove box",
    "cup holder",
    "arm rest",
    "console",
    "dash air vent",
    "dash vent",
    "door trim panel",
    "door panel",
    "door card",
    "floor mat",
    "head rest",
    "window switch",
    "dome light",
    "mirror inside rear view",
    "interior trim",
    "carpet",
    "kick panel",
}

DISCOVERY_OPTION_PARTS = {
    "heated",
    "memory",
    "premium",
    "bose",
    "navigation",
    "climate",
    "adaptive",
    "blind spot",
    "parking",
    "xenon",
    "hid",
    "led",
    "sunroof",
    "panoramic",
    "homelink",
    "cruise",
    "limited",
    "touring",
}

DISCOVERY_HIDDEN_ELECTRONICS = {
    "module body control",
    "module cruise control",
    "module central network control unit",
    "module daytime running light",
    "driver info display",
    "amplifier",
    "dvd screen",
    "rear camera",
    "keyfob",
    "clock spring",
    "switch seat",
    "seat motor",
    "seat track electric",
    "module",
    "screen",
    "display",
}

DISCOVERY_RARE_TRIM_PARTS = {
    "emblem",
    "moulding exterior trim",
    "moulding",
    "spoiler",
    "roof rack",
    "cargo cover",
    "window sun cover",
    "sun shade",
    "shade",
}


# Large/fragile parts: allowed as inspect/data-collection targets, but never
# auto-promoted to a high discovery tier without strong market data.
DISCOVERY_BULKY_FRAGILE_PARTS = {
    "headliner",
    "console",
    "dash assembly",
    "dash pad",
    "door panel",
    "door trim panel",
    "carpet",
    "seat ",
}

# Legal/unavailable markers that must stay irrelevant even if a category matches.
# Note: safety parts (airbags, seat belts) and bulky powertrain/wheels are already
# handled by base_relevance == irrelevant; we avoid generic tokens like "wheel" or
# "airbag" here because they substring-match legitimate interior parts such as
# "Steering Wheel (no airbag)".
DISCOVERY_BLOCK_PHRASES = {
    "not available",
    "catalytic convertor",
}

# Compact / easy-to-carry indicator tokens (lowercase whole tokens).
_COMPACT_TOKENS = {
    "switch",
    "control",
    "module",
    "sensor",
    "camera",
    "screen",
    "display",
    "bezel",
    "button",
    "knob",
    "vent",
    "visor",
    "emblem",
    "keyfob",
    "mirror",
    "holder",
    "actuator",
    "relay",
}

_OPTION_TOKENS = DISCOVERY_OPTION_PARTS

_TIER_NONE = "none"
_TIER_LOW = "low"
_TIER_MEDIUM = "medium"
_TIER_HIGH = "high"

# Surfaced as actual discovery candidates at medium and above.
DISCOVERY_CANDIDATE_MIN_PRIORITY = 0.45
DEFAULT_MAX_DISCOVERY_CANDIDATES_PER_VEHICLE = 10
DEFAULT_MAX_DISCOVERY_PER_CATEGORY = 3


# Score how worth-inspecting a part is, independent of buy confidence.
#
# Returns: {discovery_priority, discovery_tier, discovery_reason, discovery_tags}.
def compute_discovery_priority(vehicle: dict, part: dict, base_relevance: str, context: dict | None = None) -> dict:
    del vehicle, context  # reserved for future make/option-aware tuning
    part_name = part.get("part_name", "") or ""
    normalized = normalize_part_name(part_name)
    if not normalized:
        return _result(0.0, _TIER_NONE, "No part name to evaluate.", [])

    # Keep safety/legal/unavailable/bulky-powertrain parts out of discovery.
    if base_relevance == RELEVANCE_IRRELEVANT or _matches_any(normalized, DISCOVERY_BLOCK_PHRASES):
        return _result(0.0, _TIER_NONE, "Kept irrelevant: safety/legal/unavailable part.", [])

    is_interior = _matches_any(normalized, DISCOVERY_INTERIOR_PARTS)
    is_hidden = _matches_any(normalized, DISCOVERY_HIDDEN_ELECTRONICS)
    is_option = _matches_any(normalized, DISCOVERY_OPTION_PARTS)
    is_rare = _matches_any(normalized, DISCOVERY_RARE_TRIM_PARTS)

    if not (is_interior or is_hidden or is_option or is_rare):
        return _result(0.0, _TIER_NONE, "Not in a discovery category.", [])

    tags: list[str] = []
    base = 0.0
    if is_hidden:
        base = max(base, 0.55)
        tags.append("hidden_electronics")
    if is_interior:
        base = max(base, 0.45)
        tags.append("interior")
    if is_option:
        base = max(base, 0.40)
        tags.append("option_specific")
    if is_rare:
        base = max(base, 0.38)
        tags.append("rare_trim")

    category_count = sum((is_interior, is_hidden, is_option, is_rare))
    base += 0.05 * (category_count - 1)

    total_cost = _to_float(part.get("yard_price")) + _to_float(part.get("core_price"))
    low_cost_signal = max(0.0, 1.0 - (total_cost / 45.0))
    compact_signal = _token_ratio(part_name, _COMPACT_TOKENS)
    option_signal = _token_ratio(part_name, _OPTION_TOKENS)

    boost = (0.15 * low_cost_signal) + (0.12 * compact_signal) + (0.08 * option_signal)
    if low_cost_signal >= 0.55:
        tags.append("low_cost")
    if compact_signal > 0:
        tags.append("compact")

    # Already well-covered by normal market triage -> less discovery need.
    # Under-rated parts -> nudge discovery up.
    relevance_adjust = 0.0
    if base_relevance == RELEVANCE_HIGH:
        relevance_adjust = -0.20
    elif base_relevance in {RELEVANCE_LOW, RELEVANCE_UNKNOWN}:
        relevance_adjust = 0.05

    priority = max(0.0, min(1.0, base + boost + relevance_adjust))

    is_bulky = _matches_any(normalized, DISCOVERY_BULKY_FRAGILE_PARTS)
    if is_bulky:
        tags.append("bulky_fragile")

    tier = _tier_from_priority(priority)
    if is_bulky and tier == _TIER_HIGH:
        # Bulky/fragile parts are inspect/data-collection only without market proof.
        tier = _TIER_MEDIUM

    reason = _build_discovery_reason(part_name, tags, tier, is_bulky)
    return _result(round(priority, 4), tier, reason, tags)


# Pick a curated, capped list of discovery targets for a vehicle.
#
# Sorted compact/easy + cheap + electronic/option first, bulky last.
# No market searches are performed here.
def build_discovery_candidates(
    vehicle_summary: dict,
    *,
    max_total: int = DEFAULT_MAX_DISCOVERY_CANDIDATES_PER_VEHICLE,
    per_category: int = DEFAULT_MAX_DISCOVERY_PER_CATEGORY,
    relevance_resolver=None,
) -> list[dict]:
    from processing.part_catalog import infer_default_relevance

    resolve_relevance = relevance_resolver or infer_default_relevance
    scored: list[dict] = []
    for part in vehicle_summary.get("parts", []):
        base_relevance = resolve_relevance(part.get("part_name"))
        result = compute_discovery_priority(vehicle_summary, part, base_relevance)
        if result["discovery_priority"] < DISCOVERY_CANDIDATE_MIN_PRIORITY:
            continue
        if result["discovery_tier"] not in {_TIER_MEDIUM, _TIER_HIGH}:
            continue
        scored.append(
            {
                "vehicle_part_id": part.get("vehicle_part_id"),
                "part_name": part.get("part_name"),
                "yard_price": part.get("yard_price"),
                "core_price": part.get("core_price"),
                "base_relevance": base_relevance,
                "primary_category": _primary_category(result["discovery_tags"]),
                "is_bulky": "bulky_fragile" in result["discovery_tags"],
                **result,
            }
        )

    scored.sort(key=_discovery_sort_key)

    selected: list[dict] = []
    per_category_count: dict[str, int] = {}
    for candidate in scored:
        if len(selected) >= max_total:
            break
        category = candidate["primary_category"]
        if per_category_count.get(category, 0) >= per_category:
            continue
        per_category_count[category] = per_category_count.get(category, 0) + 1
        selected.append(candidate)
    return selected


def discovery_data_to_collect() -> list[str]:
    return [
        "Photo OEM labels / stamped numbers",
        "Note color / trim code",
        "Check for missing tabs / cracks / damage",
        "Verify connector / module completeness",
        "Note if trim / year / option compatibility looks unusual",
    ]


def discovery_what_to_verify() -> list[str]:
    return [
        "Inspect, don't buy yet",
        "Confirm the part is present and not missing/broken",
        "Collect OEM number / color / trim / condition for future scoring",
    ]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _result(priority: float, tier: str, reason: str, tags: list[str]) -> dict:
    return {
        "discovery_priority": priority,
        "discovery_tier": tier,
        "discovery_reason": reason,
        "discovery_tags": tags,
    }


def _tier_from_priority(priority: float) -> str:
    if priority >= 0.62:
        return _TIER_HIGH
    if priority >= 0.45:
        return _TIER_MEDIUM
    if priority >= 0.30:
        return _TIER_LOW
    return _TIER_NONE


def _primary_category(tags: list[str]) -> str:
    for category in ("hidden_electronics", "interior", "option_specific", "rare_trim"):
        if category in tags:
            return category
    return "other"


# Non-bulky first, then highest priority, then cheapest, then compact first.
def _discovery_sort_key(candidate: dict):
    is_compact = "compact" in candidate["discovery_tags"]
    return (
        1 if candidate["is_bulky"] else 0,
        -candidate["discovery_priority"],
        _to_float(candidate.get("yard_price")),
        0 if is_compact else 1,
    )


def _build_discovery_reason(part_name: str, tags: list[str], tier: str, is_bulky: bool) -> str:
    fragments: list[str] = []
    if "hidden_electronics" in tags:
        fragments.append("hidden electronics candidate")
    elif "interior" in tags:
        fragments.append("hidden/interior candidate")
    elif "rare_trim" in tags:
        fragments.append("rare trim/exterior candidate")
    else:
        fragments.append("discovery candidate")
    if "compact" in tags or "low_cost" in tags:
        fragments.append("compact/low-cost and easy to carry")
    if "option_specific" in tags:
        fragments.append("option/trim-specific part")
    if is_bulky:
        fragments.append("bulky/fragile - inspect and collect data, do not buy without market proof")
    fragments.append("unknown market but worth checking")
    fragments.append("field data will improve future scoring")
    return f"discovery_tier={tier}; " + "; ".join(fragments)


def _matches_any(normalized_part_name: str, phrases: set[str]) -> bool:
    for phrase in phrases:
        normalized_phrase = normalize_part_name(phrase)
        if normalized_phrase and normalized_phrase in normalized_part_name:
            return True
    return False


def _token_ratio(part_name: str, token_set: set[str]) -> float:
    tokens = [
        token.strip().lower()
        for token in part_name.replace("/", " ").replace("-", " ").split()
        if token.strip()
    ]
    if not tokens:
        return 0.0
    match_count = sum(1 for token in tokens if token in token_set)
    return min(match_count / len(tokens), 1.0)


def _to_float(value) -> float:
    if value is None:
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
