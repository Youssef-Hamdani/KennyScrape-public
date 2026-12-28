"""Scoring rules for triage, market opportunity ranking, and memory penalties."""

from statistics import mean


SCORING_WEIGHTS = {
    "triage": {
        "keyword_signal": 0.25,
        "history_sales_signal": 0.15,
        "history_profit_signal": 0.15,
        "history_pull_signal": 0.10,
        "cost_signal": 0.10,
        "cache_signal": 0.15,
        "platform_inheritance_signal": 0.10,
    },
    "exploration": {
        "low_cost_signal": 0.22,
        "compact_signal": 0.18,
        "variant_signal": 0.18,
        "novelty_signal": 0.14,
        "no_history_signal": 0.12,
        "option_signal": 0.08,
        "make_signal": 0.04,
        "forum_signal": 0.04,
    },
    "opportunity": {
        "triage_score": 0.28,
        "market_signal": 0.25,
        "profit_signal": 0.27,
        "history_signal": 0.10,
        "liquidity_signal": 0.10,
    },
    "vehicle_priority": {
        "best_candidate_signal": 0.45,
        "average_candidate_signal": 0.30,
        "density_signal": 0.15,
        "reuse_signal": 0.10,
    },
    "thresholds": {
        "prefilter_part_limit": 25,
        "exploration_prefilter_limit": 20,
        "candidate_part_limit": 8,
        "market_research_part_limit": 8,
        "exploit_candidate_limit": 3,
        "explore_candidate_limit": 5,
        "top_results_limit": 5,
        "selected_market_comp_limit": 6,
        "llm_context_part_limit": 10,
        "llm_market_context_title_limit": 5,
        "llm_priority_adjustment_limit": 0.12,
        "llm_candidate_boost": 0.05,
        "llm_extra_candidate_boost": 0.02,
        "llm_market_confidence_penalty_adjustment_limit": 0.20,
        "clear_negative_profit_threshold": -20.0,
        "clear_profit_buffer": 20.0,
        "estimated_market_friction": 20.0,
        "explore_target_cost": 45.0,
        "min_explore_candidate_score": 0.24,
        "explore_score_scale": 0.78,
        "target_profit": 150.0,
        "target_cost": 120.0,
        "target_history_profit": 100.0,
        "target_market_sales": 5.0,
        "target_history_sales": 3.0,
        "target_history_pulls": 3.0,
        "vehicle_research_threshold": 0.28,
        "min_candidate_score": 0.12,
    },
}


PART_KEYWORD_WEIGHTS = {
    "alternator": 1.00,
    "starter": 0.90,
    "headlight": 0.85,
    "tail light": 0.80,
    "mirror": 0.75,
    "radio": 0.75,
    "screen": 0.75,
    "module": 0.85,
    "control": 0.65,
    "compressor": 0.85,
    "ac clutch": 0.80,
    "caliper": 0.70,
    "spindle": 0.65,
    "hub": 0.65,
    "wheel": 0.60,
    "seat": 0.65,
    "lamp": 0.65,
    "cluster": 0.80,
    "camera": 0.75,
    "sensor": 0.60,
}


HARD_EXCLUDED_PART_TOKENS = {
    "tire",
    "tires",
    "winter",
    "fluid",
    "fluids",
    "battery",
    "batteries",
    "wiper",
    "wipers",
    "blade",
    "blades",
    "hardware",
    "bolt",
    "bolts",
    "nut",
    "nuts",
    "clip",
    "clips",
    "fastener",
    "fasteners",
    "oil",
    "washer",
    "coolant",
    "antifreeze",
    "filter",
    "filters",
    "pad",
    "pads",
    "rotor",
    "rotors",
    "drum",
    "muffler",
    "exhaust",
    "tailpipe",
    "pipe",
    "liner",
    "splash",
    "mud",
    "flap",
}


HARD_EXCLUDED_PART_PHRASES = {
    "winter tire",
    "washer fluid",
    "body panel",
    "quarter panel",
    "rocker panel",
    "roof panel",
    "floor pan",
    "inner fender",
    "outer panel",
}


LOW_PRIORITY_PART_TOKENS = {
    "door",
    "doors",
    "bumper",
    "hood",
    "fender",
    "seat",
    "seats",
    "glass",
    "window",
    "windshield",
    "wheel",
    "wheels",
    "rim",
    "rims",
    "gate",
    "tailgate",
    "hatch",
}


EXPLOIT_PART_TOKENS = {
    "alternator",
    "starter",
    "headlight",
    "tail",
    "mirror",
    "radio",
    "screen",
    "cluster",
    "camera",
    "module",
    "compressor",
}


EXPLORE_COMPACT_TOKENS = {
    "switch",
    "control",
    "console",
    "cluster",
    "bezel",
    "module",
    "sensor",
    "camera",
    "screen",
    "display",
    "panel",
    "button",
    "knob",
    "clockspring",
    "solenoid",
    "actuator",
    "latch",
    "lock",
    "valve",
    "selector",
}


EXPLORE_OPTION_TOKENS = {
    "heated",
    "memory",
    "premium",
    "limited",
    "sport",
    "touring",
    "bose",
    "navigation",
    "nav",
    "climate",
    "digital",
    "auto",
    "adaptive",
    "blind",
    "park",
    "parking",
    "xenon",
    "hid",
    "led",
    "sunroof",
    "pano",
    "homelink",
    "cruise",
}


FORUM_DEMAND_TOKENS = {
    "switch",
    "module",
    "cluster",
    "screen",
    "display",
    "sensor",
    "control",
    "camera",
    "clockspring",
    "solenoid",
    "actuator",
    "lock",
    "latch",
    "selector",
}


EXPLORATION_FRIENDLY_MAKES = {
    "acura",
    "audi",
    "bmw",
    "genesis",
    "hyundai",
    "infiniti",
    "kia",
    "lexus",
    "mazda",
    "mercedes",
    "mercedes-benz",
    "mini",
    "mitsubishi",
    "nissan",
    "porsche",
    "subaru",
    "toyota",
    "volkswagen",
    "volvo",
}


LOW_PRIORITY_EXCEPTION_MAKES = {
    "acura",
    "audi",
    "bmw",
    "infiniti",
    "lexus",
    "mercedes",
    "mercedes-benz",
    "mini",
    "porsche",
    "volvo",
}


# Cheap first-pass score used before deeper history/memory lookups.
def score_triage_prefilter(part: dict) -> float:
    total_cost = float(part["yard_price"]) + float(part["core_price"] or 0.0)
    keyword_signal = _part_keyword_signal(part["part_name"])
    cost_signal = max(
        0.0,
        1.0 - _ratio(total_cost, SCORING_WEIGHTS["thresholds"]["target_cost"]),
    )
    return round((keyword_signal * 0.8) + (cost_signal * 0.2), 4)


# Route a part into exploit, explore, low-priority, or excluded lanes.
def classify_triage_filter_bucket(part: dict, vehicle_summary: dict) -> dict:
    normalized_part_name = part["part_name"].strip().lower()
    tokens = _normalized_part_tokens(part["part_name"])
    low_cost_signal = max(
        0.0,
        1.0 - _ratio(
            float(part["yard_price"]) + float(part["core_price"] or 0.0),
            SCORING_WEIGHTS["thresholds"]["explore_target_cost"],
        ),
    )
    make_signal = _make_exploration_signal(vehicle_summary["make"])
    option_signal = _option_specific_signal(part["part_name"])
    compact_signal = _token_match_ratio(part["part_name"], EXPLORE_COMPACT_TOKENS)
    forum_signal = _token_match_ratio(part["part_name"], FORUM_DEMAND_TOKENS)
    low_priority_exception_signal = (
        option_signal >= 0.45
        or vehicle_summary["make"].strip().lower() in LOW_PRIORITY_EXCEPTION_MAKES
        or compact_signal >= 0.45
    )

    if (
        any(token in HARD_EXCLUDED_PART_TOKENS for token in tokens)
        or any(phrase in normalized_part_name for phrase in HARD_EXCLUDED_PART_PHRASES)
    ):
        return {"bucket": "hard_excluded", "special_signal": low_priority_exception_signal}

    if any(token in LOW_PRIORITY_PART_TOKENS for token in tokens) and not low_priority_exception_signal:
        return {"bucket": "low_priority", "special_signal": low_priority_exception_signal}

    if _part_keyword_signal(part["part_name"]) >= 0.75 or _token_match_ratio(part["part_name"], EXPLOIT_PART_TOKENS) > 0:
        return {"bucket": "exploit", "special_signal": low_priority_exception_signal}

    if (
        (
            compact_signal >= 0.35
            or option_signal >= 0.30
            or forum_signal >= 0.35
        )
        and (
            low_cost_signal >= 0.40
            or make_signal >= 1.0
            or low_priority_exception_signal
        )
    ):
        return {"bucket": "explore", "special_signal": low_priority_exception_signal}

    return {"bucket": "neutral", "special_signal": low_priority_exception_signal}


# Cheap first-pass score for low-cost or underexplored discovery parts.
def score_triage_explore_prefilter(part: dict, vehicle_summary: dict) -> float:
    total_cost = float(part["yard_price"]) + float(part["core_price"] or 0.0)
    low_cost_signal = max(
        0.0,
        1.0 - _ratio(total_cost, SCORING_WEIGHTS["thresholds"]["explore_target_cost"]),
    )
    compact_signal = _token_match_ratio(part["part_name"], EXPLORE_COMPACT_TOKENS)
    option_signal = _option_specific_signal(part["part_name"])
    novelty_signal = max(0.0, 1.0 - _part_keyword_signal(part["part_name"]))
    make_signal = _make_exploration_signal(vehicle_summary["make"])
    return round(
        (low_cost_signal * 0.35)
        + (compact_signal * 0.25)
        + (option_signal * 0.20)
        + (novelty_signal * 0.15)
        + (make_signal * 0.05),
        4,
    )


# Score a known-market candidate using keywords, history, cost, and cache.
def score_triage_candidate(part: dict, history: dict, source_signals: dict) -> dict:
    total_cost = float(part["yard_price"]) + float(part["core_price"] or 0.0)
    keyword_signal = _part_keyword_signal(part["part_name"])
    history_sales_signal = _ratio(
        history["times_sold"],
        SCORING_WEIGHTS["thresholds"]["target_history_sales"],
    )
    history_profit_signal = _ratio(
        history["average_profit"],
        SCORING_WEIGHTS["thresholds"]["target_history_profit"],
    )
    history_pull_signal = _ratio(
        history["times_pulled"],
        SCORING_WEIGHTS["thresholds"]["target_history_pulls"],
    )
    cost_signal = max(
        0.0,
        1.0 - _ratio(total_cost, SCORING_WEIGHTS["thresholds"]["target_cost"]),
    )
    cache_signal = source_signals.get("cache_signal", 0.0)
    platform_inheritance_signal = source_signals.get("platform_inheritance_signal", 0.0)

    weights = SCORING_WEIGHTS["triage"]
    triage_score = (
        keyword_signal * weights["keyword_signal"]
        + history_sales_signal * weights["history_sales_signal"]
        + history_profit_signal * weights["history_profit_signal"]
        + history_pull_signal * weights["history_pull_signal"]
        + cost_signal * weights["cost_signal"]
        + cache_signal * weights["cache_signal"]
        + platform_inheritance_signal * weights["platform_inheritance_signal"]
    )
    source = _pick_candidate_source(
        history=history,
        cache_signal=cache_signal,
        platform_inheritance_signal=platform_inheritance_signal,
    )

    return {
        "score": round(triage_score, 4),
        "source": source,
        "components": {
            "keyword_signal": round(keyword_signal, 4),
            "history_sales_signal": round(history_sales_signal, 4),
            "history_profit_signal": round(history_profit_signal, 4),
            "history_pull_signal": round(history_pull_signal, 4),
            "cost_signal": round(cost_signal, 4),
            "cache_signal": round(cache_signal, 4),
            "platform_inheritance_signal": round(platform_inheritance_signal, 4),
        },
    }


# Score a speculative candidate where low cost and novelty matter.
def score_triage_exploration(part: dict, history: dict, vehicle_summary: dict) -> dict:
    total_cost = float(part["yard_price"]) + float(part["core_price"] or 0.0)
    keyword_signal = _part_keyword_signal(part["part_name"])
    low_cost_signal = max(
        0.0,
        1.0 - _ratio(total_cost, SCORING_WEIGHTS["thresholds"]["explore_target_cost"]),
    )
    compact_signal = _token_match_ratio(part["part_name"], EXPLORE_COMPACT_TOKENS)
    variant_signal = max(
        compact_signal,
        _option_specific_signal(part["part_name"]),
    )
    novelty_signal = max(0.0, 1.0 - keyword_signal)
    no_history_signal = 1.0 if history["times_seen"] == 0 and history["times_sold"] == 0 else 0.0
    option_signal = _option_specific_signal(part["part_name"])
    make_signal = _make_exploration_signal(vehicle_summary["make"])
    forum_signal = _token_match_ratio(part["part_name"], FORUM_DEMAND_TOKENS)

    weights = SCORING_WEIGHTS["exploration"]
    exploration_score = (
        low_cost_signal * weights["low_cost_signal"]
        + compact_signal * weights["compact_signal"]
        + variant_signal * weights["variant_signal"]
        + novelty_signal * weights["novelty_signal"]
        + no_history_signal * weights["no_history_signal"]
        + option_signal * weights["option_signal"]
        + make_signal * weights["make_signal"]
        + forum_signal * weights["forum_signal"]
    )

    return {
        "score": round(exploration_score, 4),
        "components": {
            "low_cost_signal": round(low_cost_signal, 4),
            "compact_signal": round(compact_signal, 4),
            "variant_signal": round(variant_signal, 4),
            "novelty_signal": round(novelty_signal, 4),
            "no_history_signal": round(no_history_signal, 4),
            "option_signal": round(option_signal, 4),
            "make_signal": round(make_signal, 4),
            "forum_signal": round(forum_signal, 4),
        },
    }


# Scale candidate score differently for exploit and explore lanes.
def build_lane_candidate_score(triage_score: float, exploration_score: float, candidate_strategy: str) -> float:
    if candidate_strategy == "explore":
        explore_score_scale = SCORING_WEIGHTS["thresholds"]["explore_score_scale"]
        return round(
            min(1.0, max(triage_score, (exploration_score * explore_score_scale) + (triage_score * 0.25))),
            4,
        )
    return round(triage_score, 4)


# Combine triage, market, profit, liquidity, and memory into final rank.
def score_market_opportunity(
    part: dict,
    history: dict,
    market_summary: dict,
    triage_score: float,
    memory_context: dict | None = None,
) -> dict:
    total_cost = float(part["yard_price"]) + float(part["core_price"] or 0.0)
    estimated_resale = _pick_estimated_resale(market_summary)
    estimated_net_profit = estimated_resale - total_cost
    market_signal = _ratio(
        market_summary["sold_count"],
        SCORING_WEIGHTS["thresholds"]["target_market_sales"],
    )
    profit_signal = _ratio(
        max(estimated_net_profit, 0.0),
        SCORING_WEIGHTS["thresholds"]["target_profit"],
    )
    history_signal = max(
        _ratio(history["times_sold"], SCORING_WEIGHTS["thresholds"]["target_history_sales"]),
        _ratio(history["average_profit"], SCORING_WEIGHTS["thresholds"]["target_history_profit"]),
    )
    liquidity_signal = float(market_summary.get("market_liquidity_signal", 0.0) or 0.0)

    weights = SCORING_WEIGHTS["opportunity"]
    final_score = (
        triage_score * weights["triage_score"]
        + market_signal * weights["market_signal"]
        + profit_signal * weights["profit_signal"]
        + history_signal * weights["history_signal"]
        + liquidity_signal * weights["liquidity_signal"]
    )
    confidence_penalty = float(market_summary.get("confidence_penalty", 0.0) or 0.0)
    evidence_status_multiplier = _evidence_status_multiplier(
        market_summary.get("evidence_status"),
    )
    final_score = final_score * evidence_status_multiplier
    final_score = max(0.0, final_score * (1.0 - confidence_penalty))

    memory_confidence_penalty = _memory_confidence_penalty(memory_context)
    memory_urgency_penalty = _memory_urgency_penalty(memory_context)
    market_memory_contradiction = detect_market_memory_contradictions(market_summary, memory_context)
    contradiction_confidence_penalty = _contradiction_confidence_penalty(market_memory_contradiction)

    confidence = min(
        1.0,
        (market_signal * 0.45)
        + (liquidity_signal * 0.25)
        + (history_signal * 0.2)
        + (triage_score * 0.10),
    )
    confidence = confidence * evidence_status_multiplier
    confidence = max(0.0, confidence * (1.0 - confidence_penalty))
    confidence = max(0.0, confidence * (1.0 - memory_confidence_penalty))
    confidence = max(0.0, confidence * (1.0 - contradiction_confidence_penalty))
    urgency_score = min(1.0, (final_score * 0.7) + (market_signal * 0.3))
    urgency_score = max(0.0, urgency_score * (1.0 - memory_urgency_penalty))

    return {
        "score": round(final_score, 4),
        "estimated_resale": round(estimated_resale, 2),
        "estimated_net_profit": round(estimated_net_profit, 2),
        "confidence": round(confidence, 4),
        "urgency_score": round(urgency_score, 4),
        "market_memory_contradiction": market_memory_contradiction,
        "components": {
            "triage_score": round(triage_score, 4),
            "market_signal": round(market_signal, 4),
            "profit_signal": round(profit_signal, 4),
            "history_signal": round(history_signal, 4),
            "liquidity_signal": round(liquidity_signal, 4),
            "confidence_penalty": round(confidence_penalty, 4),
            "evidence_status_multiplier": round(evidence_status_multiplier, 4),
            "memory_risk_level": _memory_risk_level(memory_context),
            "memory_confidence_penalty": round(memory_confidence_penalty, 4),
            "memory_urgency_penalty": round(memory_urgency_penalty, 4),
            "contradiction_confidence_penalty": round(contradiction_confidence_penalty, 4),
            "contradiction_severity": int(market_memory_contradiction["severity"]),
        },
    }


# Decide whether a vehicle has enough part density to research.
def score_vehicle_priority(candidate_parts: list[dict]) -> dict:
    if not candidate_parts:
        return {
            "priority_score": 0.0,
            "components": {
                "best_candidate_signal": 0.0,
                "average_candidate_signal": 0.0,
                "density_signal": 0.0,
                "reuse_signal": 0.0,
            },
        }

    best_candidate_signal = candidate_parts[0]["candidate_score"]
    average_candidate_signal = mean(
        candidate_part["candidate_score"]
        for candidate_part in candidate_parts
    )
    density_signal = min(
        len(candidate_parts) / SCORING_WEIGHTS["thresholds"]["market_research_part_limit"],
        1.0,
    )
    reuse_count = sum(
        1
        for candidate_part in candidate_parts
        if candidate_part["source"] != "heuristic"
    )
    reuse_signal = min(reuse_count / max(len(candidate_parts), 1), 1.0)

    weights = SCORING_WEIGHTS["vehicle_priority"]
    priority_score = (
        best_candidate_signal * weights["best_candidate_signal"]
        + average_candidate_signal * weights["average_candidate_signal"]
        + density_signal * weights["density_signal"]
        + reuse_signal * weights["reuse_signal"]
    )

    return {
        "priority_score": round(priority_score, 4),
        "components": {
            "best_candidate_signal": round(best_candidate_signal, 4),
            "average_candidate_signal": round(average_candidate_signal, 4),
            "density_signal": round(density_signal, 4),
            "reuse_signal": round(reuse_signal, 4),
        },
    }


# Build a compact reason string that survives persistence and UI display.
def build_triage_candidate_reason(
    part: dict,
    history: dict,
    triage_result: dict,
    exploration_result: dict,
    candidate_strategy: str,
    candidate_score: float,
) -> str:
    components = triage_result["components"]
    exploration_components = exploration_result["components"]
    if candidate_strategy == "explore":
        return (
            f"candidate_score={candidate_score:.2f}; "
            f"strategy=explore; "
            f"source={triage_result['source']}; "
            f"explore={exploration_result['score']:.2f}; "
            f"keyword={components['keyword_signal']:.2f}; "
            f"novelty={exploration_components['novelty_signal']:.2f}; "
            f"low_cost={exploration_components['low_cost_signal']:.2f}; "
            f"compact={exploration_components['compact_signal']:.2f}; "
            f"variant={exploration_components['variant_signal']:.2f}; "
            f"option={exploration_components['option_signal']:.2f}; "
            f"forum={exploration_components['forum_signal']:.2f}; "
            f"sales={history['times_sold']}; "
            f"yard_cost={(float(part['yard_price']) + float(part['core_price'] or 0.0)):.2f}"
        )
    return (
        f"candidate_score={candidate_score:.2f}; "
        f"strategy=exploit; "
        f"source={triage_result['source']}; "
        f"keyword={components['keyword_signal']:.2f}; "
        f"sales={history['times_sold']}; "
        f"pulls={history['times_pulled']}; "
        f"avg_profit={history['average_profit']:.2f}; "
        f"cache={components['cache_signal']:.2f}; "
        f"platform={components['platform_inheritance_signal']:.2f}; "
        f"explore={exploration_result['score']:.2f}; "
        f"yard_cost={(float(part['yard_price']) + float(part['core_price'] or 0.0)):.2f}"
    )


# Explain why the vehicle did or did not clear triage.
def build_vehicle_priority_reasons(vehicle_summary: dict, candidate_parts: list[dict], priority_result: dict) -> list[str]:
    reasons = [
        (
            f"Vehicle priority score={priority_result['priority_score']:.2f} "
            f"for {vehicle_summary['year']} {vehicle_summary['make']} {vehicle_summary['model']}."
        )
    ]

    if candidate_parts:
        reasons.append(
            f"Opportunity density check found {len(candidate_parts)} candidate parts after triage prefilter."
        )
        reasons.append(
            f"Top candidate is {candidate_parts[0]['part_name']} with score {candidate_parts[0]['candidate_score']:.2f}."
        )
        exploit_count = sum(1 for candidate_part in candidate_parts if candidate_part.get("candidate_strategy") == "exploit")
        explore_count = sum(1 for candidate_part in candidate_parts if candidate_part.get("candidate_strategy") == "explore")
        reasons.append(
            f"Reserved lane mix kept {exploit_count} exploit candidate(s) and {explore_count} explore candidate(s)."
        )
        non_heuristic_count = sum(
            1
            for candidate_part in candidate_parts
            if candidate_part["source"] != "heuristic"
        )
        if non_heuristic_count > 0:
            reasons.append(
                f"Known profitable parts reuse / inheritance contributed to {non_heuristic_count} candidate parts."
            )
        else:
            reasons.append("No cache or history reuse was found, so triage fell back to heuristic candidates.")
        if len(candidate_parts) >= SCORING_WEIGHTS["thresholds"]["market_research_part_limit"]:
            reasons.append("Research budget gate applied: candidate parts capped with reserved exploit/explore slots.")
    else:
        reasons.append("No candidate parts cleared the deterministic triage threshold.")

    return reasons


# Build the final operator-facing reason for a saved opportunity.
def build_opportunity_reason(
    candidate_reason: str,
    market_summary: dict,
    opportunity_result: dict,
    memory_context: dict | None = None,
) -> str:
    memory_note = _first_memory_note(memory_context)
    contradiction_note = _first_contradiction_note(opportunity_result.get("market_memory_contradiction"))
    return (
        f"{candidate_reason}; "
        f"memory_note={memory_note}; "
        f"contradiction_note={contradiction_note}; "
        f"market_sold_count={market_summary['sold_count']}; "
        f"liquidity={market_summary.get('market_liquidity_signal', 0.0):.2f}; "
        f"liquidity_note={_first_liquidity_note(market_summary)}; "
        f"median={market_summary['median_sold_price']:.2f}; "
        f"estimated_resale={opportunity_result['estimated_resale']:.2f}; "
        f"estimated_net_profit={opportunity_result['estimated_net_profit']:.2f}; "
        f"final_score={opportunity_result['score']:.2f}"
    )


# Flag cases where strong sold comps conflict with field experience.
def detect_market_memory_contradictions(market_result: dict, memory_context: dict | None) -> dict:
    default_result = {
        "has_contradiction": False,
        "contradiction_type": "none",
        "severity": 1,
        "notes": [],
    }
    if not memory_context:
        return default_result

    if not _is_strong_market_result(market_result):
        return default_result

    risk_signals = memory_context.get("risk_signals", {}) or {}
    memory_risk_level = str(memory_context.get("memory_risk_level") or "unknown").lower()
    experience_summary = memory_context.get("experience_summary") or {}
    failure_summary = memory_context.get("failure_summary") or {}
    depletion_summary = memory_context.get("depletion_summary") or {}

    availability_risk = str(risk_signals.get("availability_risk") or "unknown").lower()
    market_contradiction_risk = str(risk_signals.get("market_contradiction_risk") or "unknown").lower()
    failure_count = int(failure_summary.get("failure_count", 0) or 0)
    missing_and_damaged = int(experience_summary.get("times_missing", 0) or 0) + int(
        experience_summary.get("times_damaged", 0) or 0
    )
    found_like = int(experience_summary.get("times_found", 0) or 0) + int(
        experience_summary.get("times_pulled", 0) or 0
    )

    contradiction_type = "none"
    severity = 1
    notes: list[str] = []

    if availability_risk == "high" or str(depletion_summary.get("depletion_signal") or "").lower() == "high":
        contradiction_type = "market_good_but_depletion_high"
        severity = 8
        notes.append(
            "Market data looks strong, but field memory suggests similar parts disappear quickly or are often unavailable."
        )
    elif failure_count >= 2 or market_contradiction_risk == "high":
        contradiction_type = "market_good_but_failure_repeated"
        severity = 9 if market_contradiction_risk == "high" else 8
        failure_types = failure_summary.get("common_failure_types", []) or []
        if failure_types:
            notes.append(
                "Market data is strong, but previous field attempts repeatedly failed: "
                + ", ".join(failure_types[:2])
                + "."
            )
        else:
            notes.append("Market data is strong, but previous field attempts repeatedly failed.")
    elif missing_and_damaged > found_like and missing_and_damaged > 0:
        contradiction_type = "market_good_but_field_bad"
        severity = 7
        notes.append(
            "Market data is strong, but previous field checks found similar parts missing or damaged more often than successful pulls."
        )
    elif memory_risk_level == "high":
        contradiction_type = "unknown"
        severity = 7
        notes.append("Market data is strong, but real-world memory suggests high execution risk.")

    if contradiction_type == "none":
        return default_result

    if experience_summary:
        notes.append(
            f"Field summary: found={int(experience_summary.get('times_found', 0) or 0)}, "
            f"missing={int(experience_summary.get('times_missing', 0) or 0)}, "
            f"damaged={int(experience_summary.get('times_damaged', 0) or 0)}."
        )
    if depletion_summary and depletion_summary.get("depletion_signal"):
        notes.append(
            f"Depletion signal={str(depletion_summary.get('depletion_signal')).lower()} "
            f"across {int(depletion_summary.get('vehicles_checked', 0) or 0)} vehicle(s)."
        )

    return {
        "has_contradiction": True,
        "contradiction_type": contradiction_type,
        "severity": severity,
        "notes": notes[:3],
    }


def _part_keyword_signal(part_name: str) -> float:
    normalized_part_name = part_name.lower()
    best_signal = 0.0
    for keyword, signal in PART_KEYWORD_WEIGHTS.items():
        if keyword in normalized_part_name:
            best_signal = max(best_signal, signal)
    return best_signal


def _token_match_ratio(part_name: str, token_set: set[str]) -> float:
    tokens = _normalized_part_tokens(part_name)
    if not tokens:
        return 0.0
    match_count = sum(1 for token in tokens if token in token_set)
    return min(match_count / len(tokens), 1.0)


def _option_specific_signal(part_name: str) -> float:
    tokens = _normalized_part_tokens(part_name)
    if not tokens:
        return 0.0
    if "/" in part_name:
        return max(0.5, _token_match_ratio(part_name, EXPLORE_OPTION_TOKENS))
    return _token_match_ratio(part_name, EXPLORE_OPTION_TOKENS)


def _make_exploration_signal(make: str) -> float:
    return 1.0 if make.strip().lower() in EXPLORATION_FRIENDLY_MAKES else 0.35


def _normalized_part_tokens(part_name: str) -> list[str]:
    return [
        token.strip().lower()
        for token in part_name.replace("/", " ").replace("-", " ").split()
        if token.strip()
    ]


def _pick_estimated_resale(market_summary: dict) -> float:
    if market_summary["median_sold_price"] > 0:
        return float(market_summary["median_sold_price"])
    if market_summary["average_sold_price"] > 0:
        return float(market_summary["average_sold_price"])
    if market_summary["max_sold_price"] > 0:
        return float(market_summary["max_sold_price"])
    return 0.0


def _is_strong_market_result(market_result: dict) -> bool:
    evidence_status = str(market_result.get("evidence_status") or "").lower()
    sold_count = int(
        market_result.get("filtered_sold_count", market_result.get("sold_count", 0)) or 0
    )
    median_sold_price = float(market_result.get("median_sold_price", 0.0) or 0.0)
    liquidity_signal = float(market_result.get("market_liquidity_signal", 0.0) or 0.0)
    confidence_penalty = float(market_result.get("confidence_penalty", 0.0) or 0.0)
    estimated_net_after_friction = float(market_result.get("estimated_net_after_friction", 0.0) or 0.0)

    strong_evidence_status = evidence_status in {"confirmed", "promising_experiment", "weak_real_market_data"}
    if strong_evidence_status and sold_count >= 3 and median_sold_price > 0 and confidence_penalty <= 0.35:
        return True
    if sold_count >= 5 and liquidity_signal >= 0.55 and confidence_penalty <= 0.35:
        return True
    if sold_count >= 3 and estimated_net_after_friction >= SCORING_WEIGHTS["thresholds"]["clear_profit_buffer"]:
        return True
    return False


def _memory_risk_level(memory_context: dict | None) -> str:
    if not memory_context:
        return "unknown"
    return str(memory_context.get("memory_risk_level") or "unknown").lower()


def _memory_confidence_penalty(memory_context: dict | None) -> float:
    risk_level = _memory_risk_level(memory_context)
    if risk_level == "high":
        return 0.22
    if risk_level == "medium":
        return 0.10
    if risk_level == "unknown":
        return 0.03
    return 0.0


def _contradiction_confidence_penalty(contradiction: dict | None) -> float:
    if not contradiction or not contradiction.get("has_contradiction"):
        return 0.0
    severity = int(contradiction.get("severity", 1) or 1)
    if severity >= 9:
        return 0.25
    if severity >= 8:
        return 0.18
    if severity >= 7:
        return 0.12
    return 0.0


def _memory_urgency_penalty(memory_context: dict | None) -> float:
    risk_level = _memory_risk_level(memory_context)
    if risk_level == "high":
        return 0.25
    if risk_level == "medium":
        return 0.12
    if risk_level == "unknown":
        return 0.04
    return 0.0


def _first_memory_note(memory_context: dict | None) -> str:
    if not memory_context:
        return "No previous field memory found."
    memory_notes = memory_context.get("memory_notes", [])
    if not memory_notes:
        return "No previous field memory found."
    return str(memory_notes[0])


def _first_contradiction_note(contradiction: dict | None) -> str:
    if not contradiction or not contradiction.get("has_contradiction"):
        return "No market-memory contradiction detected."
    notes = contradiction.get("notes", [])
    if not notes:
        return "Market-memory contradiction detected."
    return str(notes[0])


def _pick_candidate_source(history: dict, cache_signal: float, platform_inheritance_signal: float) -> str:
    if cache_signal > 0:
        return "cache"
    if history["times_sold"] > 0 or history["times_pulled"] > 0 or history["average_profit"] > 0:
        return "history"
    if platform_inheritance_signal > 0:
        return "platform_inheritance"
    return "heuristic"


def _evidence_status_multiplier(evidence_status: str | None) -> float:
    multiplier_map = {
        "confirmed": 1.0,
        "promising_experiment": 0.82,
        "weak_experiment": 0.65,
        "no_data_but_plausible": 0.55,
        "blocked_mismatch": 0.0,
        "prepared_only": 0.0,
        "failed": 0.0,
    }
    return multiplier_map.get(evidence_status, 0.75)


def _ratio(value: float, target: float) -> float:
    if target <= 0:
        return 0.0
    if value <= 0:
        return 0.0
    return min(float(value) / float(target), 1.0)


def _first_liquidity_note(market_summary: dict) -> str:
    liquidity_notes = market_summary.get("liquidity_notes", [])
    if isinstance(liquidity_notes, list) and liquidity_notes:
        return str(liquidity_notes[0]).replace(";", ",")
    return "no_liquidity_note"
