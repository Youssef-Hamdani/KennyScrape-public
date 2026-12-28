"""Operator web constants and default paths."""

from __future__ import annotations

from pathlib import Path


VEHICLE_CATALOGUE_SORTS = [
    ("newest", "Newest first"),
    ("oldest", "Oldest first"),
    ("opportunities", "Most opportunities"),
    ("commonness", "Common make/model"),
    ("alphabetical", "Make/model A-Z"),
    ("branch", "Branch"),
    ("researched_first", "Researched first"),
    ("researched_last", "Researched last"),
]
ALLOWED_FIELD_NOTE_OUTCOMES = ["unknown", "found", "missing", "damaged", "pulled"]
ALLOWED_MANUAL_CHECK_STATES = ["unknown", "found", "missing", "damaged", "pulled", "not_worth_pull"]

SOURCE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = SOURCE_ROOT / "db" / "base.db"
DEFAULT_SCHEMA_PATH = SOURCE_ROOT / "db" / "schema.sql"

ALLOWED_FEEDBACK_OUTCOMES = [
    "found",
    "missing",
    "damaged",
    "pulled",
    "skipped",
    "not_worth_pull",
    "sold_already",
    "unknown",
]
ALLOWED_FAILURE_TYPES = [
    "none",
    "market_false_positive",
    "part_missing",
    "damaged",
    "vin_locked",
    "too_hard_to_remove",
    "shipping_too_expensive",
    "wrong_part_match",
    "low_real_demand",
    "price_wrong",
    "missing_module",
    "unknown",
]
ALLOWED_OPERATOR_STATUSES = ["open", "planned", "checked", "pulled", "skipped", "closed"]
ALLOWED_TRIP_ITEM_STATUSES = ["planned", "checked", "pulled", "skipped", "closed"]

DATA_TO_COLLECT_CHECKLIST = [
    "Photo OEM labels / stamped numbers",
    "Check for missing tabs / cracks",
    "Verify connector / module completeness",
    "Note if part is missing",
    "Note if trim / year compatibility looks different from comps",
]


__all__ = [name for name in globals() if not name.startswith("__")]
