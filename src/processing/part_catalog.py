"""Part categorization rules derived from the current Kenny price catalog in parts.md."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path


RELEVANCE_JACKPOT = "jackpot"
RELEVANCE_HIGH = "high"
RELEVANCE_MEDIUM = "medium"
RELEVANCE_LOW = "low"
RELEVANCE_IRRELEVANT = "irrelevant"
RELEVANCE_UNKNOWN = "unknown"

RELEVANCE_LEVELS = (
    RELEVANCE_JACKPOT,
    RELEVANCE_HIGH,
    RELEVANCE_MEDIUM,
    RELEVANCE_LOW,
    RELEVANCE_IRRELEVANT,
    RELEVANCE_UNKNOWN,
)


PART_CATEGORY_NAMES = [
    "Engine",
    "Fuel & Air Intake",
    "Cooling",
    "HVAC & Climate Control",
    "Exhaust & Emissions",
    "Transmission & Clutch",
    "Driveline & Axles",
    "Suspension & Steering",
    "Brakes",
    "Electrical, Charging & Starting",
    "Electronics & Instruments",
    "Lighting",
    "Wipers, Washers & Visibility",
    "Body & Exterior",
    "Doors, Glass & Mirrors",
    "Interior Trim & Comfort",
    "Seats & Safety",
    "Wheels & Tires",
    "Towing & Truck Accessories",
    "Hardware & Miscellaneous",
]


EXACT_CATEGORY_OVERRIDES = {
    "air bag for suspension": "Suspension & Steering",
    "air compressor for suspension": "Suspension & Steering",
    "air suspension tanks": "Suspension & Steering",
    "air bag not available in quebec": "Seats & Safety",
    "air pump tire": "Wheels & Tires",
    "air or vacuum pump engine": "Engine",
    "clock spring": "Seats & Safety",
    "emergency brake handle": "Brakes",
    "fuel pump electric": "Fuel & Air Intake",
    "fuel pump mechanical": "Fuel & Air Intake",
    "sensor mass airflow": "Fuel & Air Intake",
    "shock hatch hood trunk amortisseur hayon capot coffre": "Body & Exterior",
    "thermostat": "Cooling",
    "water pump": "Cooling",
    "horn": "Electrical, Charging & Starting",
    "keyfob": "Electronics & Instruments",
    "hybrid power inverter": "Electrical, Charging & Starting",
    "hub": "Wheels & Tires",
    "hub cap": "Wheels & Tires",
    "hub locking type 4x4": "Driveline & Axles",
    "jack hydraulic": "Wheels & Tires",
    "jack scissor": "Wheels & Tires",
    "head rest": "Interior Trim & Comfort",
    "license plate frame": "Body & Exterior",
    "ladder": "Towing & Truck Accessories",
    "push bar": "Towing & Truck Accessories",
    "prop rod": "Body & Exterior",
    "quarter panel": "Body & Exterior",
    "quarter panel extension": "Body & Exterior",
    "side skirt plastic": "Body & Exterior",
    "t top panel": "Body & Exterior",
    "table trunk": "Interior Trim & Comfort",
    "weatherstrip per foot": "Doors, Glass & Mirrors",
    "mount motor": "Engine",
    "oil pan aluminum": "Engine",
    "oil pan steel": "Engine",
    "oil filter housing": "Engine",
    "purge valve": "Exhaust & Emissions",
    "belt fan": "Engine",
    "belt serpentine": "Engine",
    "frame full bare": "Body & Exterior",
    "idle speed motor or valve": "Fuel & Air Intake",
    "louvers": "Body & Exterior",
    "lug nut": "Wheels & Tires",
    "lug wrench": "Wheels & Tires",
    "parklight lens": "Lighting",
}


EXACT_POSITION_OVERRIDES = {
    "alternator": "engine-bay",
    "starter": "engine-bay",
    "air cleaner housing": "engine-bay",
    "air cleaner top": "engine-bay",
    "cluster assembly analog combines d": "driver-dash",
    "cluster assembly digital combines d": "driver-dash",
    "driver info display ecran information de conducteur": "driver-dash",
    "radio am fm cassette": "center-dash",
    "radio cd bluetooth mp3": "center-dash",
    "radio full screen dvd navigation": "center-dash",
    "keyfob": "interior",
    "rear camera": "rear",
    "tail light type led": "rear",
    "third brake light": "rear",
    "headlight": "front",
    "fog light": "front",
    "door handle inside": "door-interior",
    "door handle outside": "door-exterior",
    "window switch multiple": "driver-door",
    "window switch single": "door-interior",
    "windshield wiper motor": "cowl",
    "windshield wiper linkage assembly": "cowl",
    "windshield wiper arm": "cowl",
    "windshield wiper blades": "cowl",
    "floor mat front": "front-interior",
    "floor mat rear": "rear-interior",
    "sun visor": "roof-interior",
    "console center console with lid": "center-console",
    "arm rest": "interior",
    "ash tray": "center-dash",
    "steering wheel no airbag": "driver-area",
    "switch ignition": "driver-column",
    "turn signal lever double": "driver-column",
    "turn signal lever single": "driver-column",
    "module engine control ecm": "engine-bay",
    "module body control bcm": "driver-dash",
    "module transmission control tcm": "engine-bay",
    "module brake abs controller": "engine-bay",
}


POSITION_RULES = [
    ("front-left", ("front left", "left front")),
    ("front-right", ("front right", "right front")),
    ("rear-left", ("rear left", "left rear")),
    ("rear-right", ("rear right", "right rear")),
    ("driver-door", ("window switch",)),
    ("door-interior", ("door handle inside", "door trim panel", "door sill plate")),
    ("door-exterior", ("door handle outside", "mirror outside door", "door panel exterior")),
    ("center-dash", ("radio", "heater control panel", "ash tray", "cigarette lighter", "cup holder")),
    ("driver-dash", ("cluster", "driver info display", "speedometer", "tachometer", "gauge", "clock")),
    ("driver-column", ("turn signal lever", "switch ignition", "switch headlight wiper cruise", "switch dimmer")),
    ("center-console", ("console", "emergency brake handle", "transmission floor shifter")),
    ("front", ("headlight", "fog light", "grille", "radiator support", "front camera", "parklight", "horn")),
    ("rear", ("tail light", "third brake light", "rear camera", "tailgate", "trunk lid", "license plate frame")),
    ("trunk", ("trunk carpet", "cargo cover", "trunk spare tire", "table trunk", "spare tire cover")),
    ("roof-interior", ("sun visor", "dome light", "headliner", "overhead")),
    ("cowl", ("windshield wiper", "windshield cowl", "vent panel")),
    ("engine-bay", (
        "engine ",
        "alternator",
        "starter",
        "air cleaner",
        "mass airflow",
        "throttle body",
        "radiator",
        "cooling fan",
        "fan shroud",
        "thermostat",
        "water pump",
        "belt ",
        "pulley",
        "fuel injector",
        "coil ignition",
        "distributor",
        "battery",
        "fuse box underhood",
        "module engine control",
        "module transmission control",
        "abs controller",
        "air door actuator",
    )),
    ("underbody-center", ("drive shaft", "driveshaft", "exhaust pipe", "exhaust resonator", "catalytic")),
    ("underbody-rear", ("exhaust muffler", "fuel tank", "trailer hitch", "rear end")),
    ("underbody-front", ("control arm", "cross member", "rack and pinion", "steering box", "sway bar")),
    ("wheel-area", ("brake rotor", "brake caliper", "brake drum", "wheel cylinder", "spindle", "hub", "axle cv")),
]


# Rule order matters. More specific families come first, fallback goes last.
CATEGORY_RULES = [
    (
        "Wheels & Tires",
        (
            "all season tire",
            "winter tire",
            "wheel ",
            "wheel aluminum",
            "wheel steel",
            "tire ",
            " tire ",
            "center cap wheel",
            "beauty ring",
            "spare tire",
            "air pump tire",
            "wheel spacer",
        ),
    ),
    (
        "Brakes",
        (
            "brake ",
            " emergency brake",
            "brake",
        ),
    ),
    (
        "Wipers, Washers & Visibility",
        (
            "windshield wiper",
            "wiper ",
            "washer bottle",
            "washer fluid",
            "washer nozzle",
            "windshield washer",
            "windshield cowl",
            "vent panel",
        ),
    ),
    (
        "Lighting",
        (
            "headlight",
            "tail light",
            "fog light",
            "turn signal",
            "third brake light",
            "driving light",
            "dome light",
            "sidelight",
            "bulb ",
            " lamp ",
            " light ",
        ),
    ),
    (
        "Seats & Safety",
        (
            "seat ",
            " seat ",
            "seatbelt",
            "seat belt",
            "air bag",
            "airbag",
            "clock spring",
        ),
    ),
    (
        "Suspension & Steering",
        (
            "control arm",
            "ball joint",
            "strut",
            "shock absorber",
            "sway bar",
            "spring ",
            "torsion bar",
            "tie rod",
            "trailing arm",
            "drag link",
            "pitman arm",
            "steering ",
            "spindle",
            "air suspension",
            "air compressor",
            "air bag",
            "cross member chassis",
            "frame sub",
            "k frame",
            "rack and pinion",
            "idle arm",
            "link kit",
        ),
    ),
    (
        "Driveline & Axles",
        (
            "axle",
            "drive shaft",
            " differential",
            "rear end",
            "transfer case",
            "yoke",
            "cv type",
            "cv stub",
            "carrier bearing",
            "central differential",
            "driveshaft",
        ),
    ),
    (
        "Transmission & Clutch",
        (
            "transmission",
            "clutch",
            "flywheel",
            "torque converter",
            "bell housing",
            "pressure plate",
        ),
    ),
    (
        "HVAC & Climate Control",
        (
            "a c ",
            " ac ",
            "heater",
            "blower motor",
            "air door actuator",
            "condenser",
            "evaporator",
            "dryer",
            "hvac",
        ),
    ),
    (
        "Cooling",
        (
            "radiator",
            "coolant",
            "antifreeze",
            "intercooler",
            "overflow bottle",
            "cooling fan",
            "fan shroud",
            "thermostat housing",
            "water pump",
            "thermostat",
        ),
    ),
    (
        "Fuel & Air Intake",
        (
            "fuel ",
            "fuel",
            "air cleaner",
            "cold air intake",
            "intake",
            "mass airflow",
            "air flow meter",
            "injector",
            "sending unit",
            "carburetor throttle",
            "filter air",
            "diesel injection pump",
            "throttle body",
        ),
    ),
    (
        "Exhaust & Emissions",
        (
            "exhaust",
            "catalytic",
            "muffler",
            "resonator",
            "egr",
            "evaporative canister",
            "smog",
            "pollution",
            "pcv",
            "purge valve",
        ),
    ),
    (
        "Electrical, Charging & Starting",
        (
            "alternator",
            "starter",
            "battery",
            "fuse",
            "relay",
            "electrical connector",
            "wire harness",
            " wire ",
            "booster cable",
            " solenoid ",
            "ignition coil",
            "coil ignition",
            "horn",
            "glow plug",
            "power inverter",
        ),
    ),
    (
        "Electronics & Instruments",
        (
            "module",
            "sensor",
            "switch",
            "radio",
            "amplifier",
            "antenna",
            "screen",
            "display",
            "cluster",
            "driver info",
            "speedometer",
            "tachometer",
            "clock",
            "speaker",
            "subwoofer",
            "camera",
            "navigation",
            "computer",
            "blue tooth",
            "backup alarm",
            "remote starter",
            "gauge",
            "ignition",
            "keyfob",
        ),
    ),
    (
        "Doors, Glass & Mirrors",
        (
            "door ",
            "window ",
            "mirror",
            "glass",
            "windshield rubber",
            "sunroof glass",
        ),
    ),
    (
        "Body & Exterior",
        (
            "bumper",
            "fender",
            "hood",
            "grille",
            "radiator support",
            "spoiler",
            "roof ",
            "rocker panel",
            "running board",
            "tailgate",
            "trunk lid",
            "truck box",
            "truck cab",
            "truck cap",
            "tonneau",
            "box liner",
            "emblem",
            "valance",
            "deflector",
            "sunroof",
            "cargo cover",
            "under hood",
            "fender extension",
            "fender inner liner",
            "fender inner skirt",
            "header panel",
            "quarter panel",
            "moulding",
            "mud flap",
            "mask",
            "louver",
            "hard top",
            "convertible top",
            "t top panel",
            "side skirt",
            "prop rod",
        ),
    ),
    (
        "Interior Trim & Comfort",
        (
            "arm rest",
            "ash tray",
            "carpet",
            "console",
            "dash",
            "cup holder",
            "floor mat",
            "sun visor",
            "cigarette lighter",
            "cargo net",
            "cluster cover",
            "trunk carpet",
            "headliner",
            "head rest",
            "kick panel",
            "table trunk",
        ),
    ),
    (
        "Towing & Truck Accessories",
        (
            "trailer ",
            "tow hook",
            "back rack",
            "roll bar",
            "roof rack",
            "tool box truck",
            "tool boxes truck",
            "hitch",
            "draw bar",
            "ladder",
            "push bar",
        ),
    ),
    (
        "Engine",
        (
            "camshaft",
            "crankshaft",
            "cylinder head",
            "engine ",
            "engine block",
            "engine cover",
            "engine cradle",
            "engine damper shock",
            "distributor",
            "carburetor",
            "oil pan",
            "oil filter housing",
            "piston and rod",
            "timing chain",
            "timing gear",
            "timing gear cover",
            "turbocharger",
            "supercharger",
            "vacuum pump",
            "vacuum hose",
            "vacuum line",
            "valve cover",
            "harmonic balancer",
            "pulley",
            "motor mount",
            "mount motor",
        ),
    ),
    (
        "Hardware & Miscellaneous",
        (
            "belt ",
            "bolts",
            "bracket",
            "u bolt",
            "cap ",
            "plastic ",
            "lug nut",
            "lug wrench",
            "cable ",
        ),
    ),
]


# Map a Kenny part name to a seeded part_categories.name value.
def infer_part_category_name(part_name: str | None) -> str:
    normalized = normalize_part_name(part_name)
    if not normalized:
        return "Hardware & Miscellaneous"

    exact_match = EXACT_CATEGORY_OVERRIDES.get(normalized.strip())
    if exact_match is not None:
        return exact_match

    for category_name, phrases in CATEGORY_RULES:
        if any(_contains_phrase(normalized, phrase) for phrase in phrases):
            return category_name

    return "Hardware & Miscellaneous"


def infer_default_position_hint(part_name: str | None) -> str:
    normalized = normalize_part_name(part_name)
    if not normalized:
        return "unknown"

    exact_match = EXACT_POSITION_OVERRIDES.get(normalized.strip())
    if exact_match is not None:
        return exact_match

    if _contains_phrase(normalized, "front left") or _contains_phrase(normalized, "left front"):
        return "front-left"
    if _contains_phrase(normalized, "front right") or _contains_phrase(normalized, "right front"):
        return "front-right"
    if _contains_phrase(normalized, "rear left") or _contains_phrase(normalized, "left rear"):
        return "rear-left"
    if _contains_phrase(normalized, "rear right") or _contains_phrase(normalized, "right rear"):
        return "rear-right"

    for position_name, phrases in POSITION_RULES:
        if any(_contains_phrase(normalized, phrase) for phrase in phrases):
            return position_name

    # Only use generic directional words as a fallback when the part name itself is explicit.
    if _contains_phrase(normalized, "driver"):
        return "driver-area"
    if _contains_phrase(normalized, "passenger"):
        return "passenger-area"
    if _contains_phrase(normalized, "front"):
        return "front"
    if _contains_phrase(normalized, "rear"):
        return "rear"
    if _contains_phrase(normalized, "left"):
        return "left"
    if _contains_phrase(normalized, "right"):
        return "right"
    if _contains_phrase(normalized, "inside") or _contains_phrase(normalized, "interior"):
        return "interior"
    if _contains_phrase(normalized, "outside") or _contains_phrase(normalized, "exterior"):
        return "exterior"
    if _contains_phrase(normalized, "center") or _contains_phrase(normalized, "centre"):
        return "center"

    return "unknown"


def infer_default_relevance(part_name: str | None) -> str:
    normalized = normalize_part_name(part_name)
    if not normalized:
        return RELEVANCE_UNKNOWN

    if any(
        _contains_phrase(normalized, phrase)
        for phrase in (
            "module engine control",
            "module body control",
            "module transmission control",
            "module brake abs controller",
            " ecm ",
            " tcm ",
            " bcm ",
            "abs controller",
            "radio full screen",
            "navigation",
            "driver info display",
            " screen ",
            " display ",
            "cluster assembly analog",
            "cluster assembly digital",
            " cluster ",
            "keyfob",
            "rear camera",
            "heater control panel with radio",
            "heater control panel digital",
            "window switch multiple",
        )
    ):
        return RELEVANCE_HIGH

    if _contains_phrase(normalized, "module"):
        return RELEVANCE_HIGH

    if any(
        _contains_phrase(normalized, phrase)
        for phrase in (
            "alternator",
            "starter",
            "fuel pump electric",
            "sensor mass airflow",
            "fog light",
            "headlight",
            "tail light",
            "third brake light",
            "mirror outside door",
            "window motor",
            "windshield wiper motor",
            "turn signal lever",
            "switch ignition",
            "module cruise control",
            "module central network control unit",
            "module daytime running light",
            "remote starter kit",
            "rear camera",
            "radio ",
            "navigation",
        )
    ):
        return RELEVANCE_HIGH

    if any(
        _contains_phrase(normalized, phrase)
        for phrase in (
            "door handle inside",
            "door handle outside",
            "emblem",
            "console",
            "glove box",
            "sun visor",
            "arm rest",
            "ash tray",
            "floor mat",
            "head rest",
            "heater control panel manual",
            "sensor parking",
            "sensor rain",
            "switch headlight",
            "switch dimmer",
            "switch seat",
            "switch neutral safety",
            "switch ",
            "sensor ",
            "tail light circuit board",
            "bulb",
            "air door actuator",
            "fuel pump mechanical",
            "driver info display",
        )
    ):
        return RELEVANCE_MEDIUM

    if any(
        _contains_phrase(normalized, phrase)
        for phrase in (
            "bumper cover",
            "carpet",
            "dash assembly",
            "header panel",
            "brake caliper",
            "brake backing plate",
            "brake drum",
            "brake dust covers",
            "brake line",
            "brake master cylinder",
            "brake pad",
            "brake power",
            "brake proportioning valve",
            "brake rotor",
            "brake spring",
            "brake wheel cylinder",
            "wiper arm",
            "wiper blades",
            "wiper linkage",
            "steering wheel",
            "bumper bracket",
            "trim",
            "grille",
            "plastic",
        )
    ):
        return RELEVANCE_LOW

    if any(
        _contains_phrase(normalized, phrase)
        for phrase in (
            "not available",
            "engine ",
            "transmission",
            "transfer case",
            "frame",
            "truck cab",
            "truck box",
            "door assembly",
            "seat ",
            "glass",
            "wheel ",
            "wheel aluminum",
            "wheel steel",
            "tire ",
            "hood",
            "roof",
            "fuel tank",
            "axle",
            "differential",
            "cross member",
            "control arm",
            "rack and pinion",
            "power steering gearbox",
            "battery",
            "antifreeze",
            "washer fluid",
            "per foot",
            "wire harness per foot",
            "wire per foot",
            "hose",
            "vacuum line",
            "vacuum hose",
            "air bag not available in quebec",
            "catalytic convertor",
        )
    ):
        return RELEVANCE_IRRELEVANT

    category_name = infer_part_category_name(part_name)
    if category_name in {
        "Engine",
        "Transmission & Clutch",
        "Driveline & Axles",
        "Wheels & Tires",
        "Exhaust & Emissions",
        "Towing & Truck Accessories",
    }:
        return RELEVANCE_IRRELEVANT
    if category_name in {"Body & Exterior", "Brakes", "Cooling", "Hardware & Miscellaneous"}:
        return RELEVANCE_LOW
    if category_name in {"Electronics & Instruments", "Electrical, Charging & Starting", "Lighting"}:
        return RELEVANCE_MEDIUM
    if category_name in {"Fuel & Air Intake", "HVAC & Climate Control", "Doors, Glass & Mirrors"}:
        return RELEVANCE_MEDIUM

    active_parts, commented_parts = _load_parts_md_selection()
    stripped = normalized.strip()
    if stripped in active_parts:
        return RELEVANCE_MEDIUM
    if stripped in commented_parts:
        return RELEVANCE_LOW

    return RELEVANCE_UNKNOWN


def infer_default_ignore_reason(part_name: str | None) -> str | None:
    if infer_default_relevance(part_name) != RELEVANCE_IRRELEVANT:
        return None

    normalized = normalize_part_name(part_name)
    if any(
        _contains_phrase(normalized, phrase)
        for phrase in ("not available", "air bag not available in quebec", "catalytic convertor")
    ):
        return "Unavailable or restricted part."
    if any(
        _contains_phrase(normalized, phrase)
        for phrase in ("engine ", "transmission", "transfer case", "differential", "axle")
    ):
        return "Heavy powertrain assembly with poor yard-flipping practicality."
    if any(
        _contains_phrase(normalized, phrase)
        for phrase in ("door assembly", "hood", "roof", "truck cab", "truck box", "frame", "seat ")
    ):
        return "Bulky structural or body assembly that is hard to remove, carry, and ship."
    if any(
        _contains_phrase(normalized, phrase)
        for phrase in ("wheel ", "tire ", "glass", "fuel tank", "battery")
    ):
        return "Bulky, messy, hazardous, or low-priority by default."
    if _contains_phrase(normalized, "per foot") or _contains_phrase(normalized, "hose"):
        return "Low-value consumable or cut-to-length part."
    return "Default hidden part due to size, labor, condition risk, or low resale practicality."


def normalize_part_name(part_name: str | None) -> str:
    if part_name is None:
        return ""

    normalized = part_name.lower()
    normalized = normalized.replace("a/c", "ac")
    normalized = normalized.replace("&", " and ")
    normalized = normalized.replace("/", " ")
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return f" {normalized} " if normalized else ""


def _contains_phrase(normalized_part_name: str, phrase: str) -> bool:
    normalized_phrase = normalize_part_name(phrase)
    if not normalized_phrase:
        return False
    return normalized_phrase in normalized_part_name


@lru_cache(maxsize=1)
def _load_parts_md_selection() -> tuple[frozenset[str], frozenset[str]]:
    parts_file = Path(__file__).resolve().parents[2] / "parts.md"
    if not parts_file.exists():
        return frozenset(), frozenset()

    active_parts: set[str] = set()
    commented_parts: set[str] = set()
    pattern = re.compile(r"PartPrice\(part_name='([^']+)'")

    for line in parts_file.read_text(encoding="utf-8", errors="replace").splitlines():
        match = pattern.search(line)
        if match is None:
            continue

        normalized_name = normalize_part_name(match.group(1)).strip()
        if not normalized_name:
            continue

        if line.lstrip().startswith("<!--"):
            commented_parts.add(normalized_name)
        else:
            active_parts.add(normalized_name)

    return frozenset(active_parts), frozenset(commented_parts)
