"""Decide whether a sold title names the target model and the target part.

Matching works on whole words, so "200" is not found inside "2009". Neighbouring
words can be joined, so "F-150" and "F150" are the same, and so are "Tail Light"
and "Taillight".
"""

import re
import unicodedata


MAKE_ALIASES = {
    "chevrolet": ("chevy",),
    "mercedesbenz": ("mercedes", "benz"),
    "volkswagen": ("vw",),
}

# Model names that are also ordinary words in part titles, so the make must appear too.
ORDINARY_WORD_MODELS = {
    "accent", "charger", "cube", "echo", "edge", "element", "fit", "focus",
    "matrix", "pilot", "van", "wave",
}

# Body styles the yard adds to a model name but sellers usually leave out.
BODY_STYLE_WORDS = {"coupe", "hatchback", "pickup", "sedan", "wagon"}

# BMW 328 is sold as 328i or 328xi, Chrysler 300 as 300C.
NUMERIC_MODEL_SUFFIXES = {"i", "xi", "d", "ci", "c", "s"}

# "200 amp" is a measurement, not a Chrysler 200.
MEASUREMENT_WORDS = {"a", "amp", "amps", "cc", "hp", "k", "km", "miles", "mm", "v", "volt", "w", "watt", "watts"}

# Words in yard part names that describe a variant or the shelf, not the part.
VARIANT_WORDS = {
    "and", "assembly", "for", "in", "no", "of", "on", "or", "the", "to", "with", "without",
    "front", "inside", "left", "lower", "outside", "rear", "right", "upper",
    "analog", "digital", "double", "dual", "each", "electric", "full", "large", "manual",
    "mechanical", "miscellaneous", "multiple", "single", "small", "type", "unit",
    "aluminum", "led", "plastic", "steel", "xenon", "inch", "under", "over", "used",
}

_MAX_JOINED_WORDS = 4


def title_names_make(make: str, title: str | None) -> bool:
    return _find_make(make, _words(title)) is not None


def title_names_model(make: str, model: str, title: str | None) -> bool:
    title_words = _words(title)
    model_words = _words(model)
    while len(model_words) > 1 and model_words[-1] in BODY_STYLE_WORDS:
        model_words.pop()
    model_key = "".join(model_words)
    if not model_key:
        return False

    make_end = _find_make(make, title_words)
    if model_key == "fit" or len(model_key) == 1:
        # Too common on its own: it must directly follow the make, as in "Mazda 3".
        make_keys = _make_keys(make)
        return any(
            _joined(title_words, start, length) in {key + model_key for key in make_keys}
            for start, length in _spans(title_words)
        )
    if (model_key.isdigit() or model_key in ORDINARY_WORD_MODELS) and make_end is None:
        return False

    accepted_keys = {model_key}
    if model_key.isdigit():
        accepted_keys.update(model_key + suffix for suffix in NUMERIC_MODEL_SUFFIXES)
    for start, length in _spans(title_words):
        if _joined(title_words, start, length) not in accepted_keys:
            continue
        next_word = title_words[start + length] if start + length < len(title_words) else ""
        if model_key.isdigit() and next_word in MEASUREMENT_WORDS:
            continue
        return True
    return False


def part_match_ratio(part_name: str, title: str | None) -> float:
    """Share of the part's words found in the title. 1.0 when its acronym is there."""
    title_words = [_singular(word) for word in _part_words(title)]
    title_keys = {_joined(title_words, start, length) for start, length in _spans(title_words)}

    acronyms = {found.lower() for found in re.findall(r"\(([A-Z]{3,4})\)", part_name or "")}
    if acronyms & title_keys:
        return 1.0

    part_words = _required_part_words(part_name)
    if not part_words:
        return 0.0
    found = [word in title_keys for word in part_words]
    for index in range(len(part_words) - 1):
        if part_words[index] + part_words[index + 1] in title_keys:
            found[index] = found[index + 1] = True
    return sum(found) / len(found)


def title_names_part(part_name: str, title: str | None) -> bool:
    """Every word is needed for short names. Long names may miss one."""
    word_count = len(_required_part_words(part_name))
    if word_count >= 4:
        return part_match_ratio(part_name, title) >= (word_count - 1) / word_count
    return part_match_ratio(part_name, title) == 1.0


# Reduce "Radio - CD, Bluetooth, MP3" to radio, "Switch - Headlight" to switch + headlight.
def _required_part_words(part_name: str | None) -> list[str]:
    text = re.sub(r"\([^)]*\)", " ", part_name or "")
    text = re.split(r"\s/\s", text)[0]  # the rest repeats the name or translates it
    head, separator, detail = text.partition(" - ")
    if separator and "," in detail:
        text = head  # a list of features, not part of the name
    words = [
        _singular(word)
        for word in _part_words(text)
        if word not in VARIANT_WORDS and not word.isdigit()
    ]
    return list(dict.fromkeys(words))


def _part_words(text: str | None) -> list[str]:
    lowered = re.sub(r"\ba/c\b", "ac", (text or "").lower())
    lowered = re.sub(r"lamp(s?)\b", r"light\1", lowered)
    return _words(lowered)


def _words(text: str | None) -> list[str]:
    # Split accents off their letters, so "Citroën" reads as "citroen".
    plain = unicodedata.normalize("NFKD", str(text or "")).lower()
    plain = "".join(character for character in plain if not unicodedata.combining(character))
    return [word for word in re.findall(r"[a-z0-9]+", plain) if word != "and"]


def _singular(word: str) -> str:
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _make_keys(make: str) -> set[str]:
    key = "".join(_words(make))
    return {key, *MAKE_ALIASES.get(key, ())} if key else set()


# Return the word position just after the make, or None when it is missing.
def _find_make(make: str, title_words: list[str]) -> int | None:
    make_keys = _make_keys(make)
    for start, length in _spans(title_words):
        joined = _joined(title_words, start, length)
        if joined in make_keys:
            return start + length
        # "Mazda3" written as one word still names the make.
        if length == 1 and any(joined.startswith(key) and joined[len(key):].isdigit() for key in make_keys):
            return start + length
    return None


def _spans(words: list[str]):
    for start in range(len(words)):
        for length in range(1, min(_MAX_JOINED_WORDS, len(words) - start) + 1):
            yield start, length


def _joined(words: list[str], start: int, length: int) -> str:
    return "".join(words[start:start + length])
