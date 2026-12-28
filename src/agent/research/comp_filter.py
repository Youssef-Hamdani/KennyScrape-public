"""LLM relevance filtering of sold-comp titles, applied AFTER one search.

This never calls SoldComps. It removes noisy titles (e.g. "sun visor clip",
"... bracket", "... holder") that do not represent the target part, so scoring
only considers genuine comps. A deterministic heuristic is used as a fallback
when no LLM is available.
"""
from __future__ import annotations

import json
import re


# Sub-component / accessory words that usually mean "not the full part".
ACCESSORY_TOKENS = {
    "clip",
    "clips",
    "bracket",
    "brackets",
    "holder",
    "screw",
    "screws",
    "bolt",
    "bolts",
    "cover",
    "cap",
    "decal",
    "sticker",
    "emblem",
    "repair",
    "kit",
    "hardware",
    "spacer",
    "grommet",
    "pigtail",
    "connector",
    "bezel",
    "trim",
}


# Classify sold-comp titles into accepted/rejected for the target part.
#
# Returns:
#   {accepted_titles, rejected_titles[{title,reason}], accepted_count,
#    rejected_count, filter_notes, confidence}
def filter_sold_comp_titles_with_llm(query: str, target_part: str, vehicle: dict, sold_titles: list[str], llm=None) -> dict:
    titles = [t for t in (sold_titles or []) if t and str(t).strip()]
    if not titles:
        return _result([], [], "No titles to filter.", 1.0)

    resolved_llm = llm if llm is not None else _maybe_default_llm()
    if resolved_llm is not None:
        try:
            return _filter_with_llm(resolved_llm, query, target_part, vehicle, titles)
        except Exception:  # noqa: BLE001 - fall back to heuristic on any LLM error
            pass
    return heuristic_filter_titles(target_part, titles)


def _filter_with_llm(llm, query, target_part, vehicle, titles: list[str]) -> dict:
    system = (
        "You filter eBay SOLD listing titles, keeping only those that are the SAME used "
        "auto part as the target. Return ONLY valid JSON."
    )
    user = json.dumps(
        {
            "query": query,
            "target_part": target_part,
            "vehicle": {
                "year": vehicle.get("year"),
                "make": vehicle.get("make"),
                "model": vehicle.get("model"),
            },
            "titles": titles,
            "instructions": (
                "Accept titles that are the same part (including left/right/assembly, or "
                "'with mirror/light' variants if relevant). Reject sub-components and accessories "
                "(clip, bracket, holder, screw, cover, cap, repair kit, hardware) UNLESS the target "
                "part IS that sub-component. Reject clearly different parts. "
                "Respond as JSON: {\"accepted_titles\":[...], "
                "\"rejected_titles\":[{\"title\":\"...\",\"reason\":\"...\"}], "
                "\"filter_notes\":\"...\", \"confidence\":0.0}"
            ),
        }
    )
    raw = llm.Chat([{"role": "system", "content": system}, {"role": "user", "content": user}])
    parsed = json.loads(raw)

    title_set = set(titles)
    accepted = [t for t in parsed.get("accepted_titles", []) if t in title_set]
    accepted_set = set(accepted)
    rejected = []
    for entry in parsed.get("rejected_titles", []):
        if isinstance(entry, dict) and entry.get("title") in title_set and entry["title"] not in accepted_set:
            rejected.append({"title": entry["title"], "reason": str(entry.get("reason") or "rejected")})
    # Any title the model ignored is treated as rejected (conservative).
    classified = accepted_set | {r["title"] for r in rejected}
    for title in titles:
        if title not in classified:
            rejected.append({"title": title, "reason": "not classified as a match"})
    confidence = _clamp_float(parsed.get("confidence"), default=0.6)
    notes = str(parsed.get("filter_notes") or "LLM filtered sold-comp titles.")
    return _result(accepted, rejected, notes, confidence)


# Deterministic fallback: reject accessory/sub-component titles.
def heuristic_filter_titles(target_part: str, titles: list[str]) -> dict:
    target_tokens = _tokens(target_part)
    main_token = max(target_tokens, key=len) if target_tokens else ""
    accepted: list[str] = []
    rejected: list[dict] = []
    for title in titles:
        lowered = title.lower()
        accessory_hit = next(
            (tok for tok in ACCESSORY_TOKENS if tok in lowered and tok not in target_tokens),
            None,
        )
        if accessory_hit is not None:
            rejected.append({"title": title, "reason": f"sub-component/accessory ('{accessory_hit}')"})
        elif main_token and main_token in lowered:
            accepted.append(title)
        else:
            rejected.append({"title": title, "reason": "no clear part-name match"})
    return _result(accepted, rejected, "Heuristic token filter (no LLM available).", 0.4)


def _maybe_default_llm():
    try:
        from agent.llm.deepseek import DeepSeekLLM

        return DeepSeekLLM()
    except Exception:  # noqa: BLE001 - no key / no requests -> heuristic
        return None


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.split(r"[^a-z0-9]+", (text or "").lower())
        if len(token) >= 3 and token not in {"the", "with", "for", "and", "left", "right"}
    }


def _clamp_float(value, default: float) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


def _result(accepted, rejected, notes, confidence) -> dict:
    return {
        "accepted_titles": list(accepted),
        "rejected_titles": list(rejected),
        "accepted_count": len(accepted),
        "rejected_count": len(rejected),
        "filter_notes": notes,
        "confidence": confidence,
    }
