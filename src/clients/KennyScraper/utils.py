"""Small parsing helpers shared by the Kenny HTML scraper."""

# Return selected element text or None when the element is absent.
def TextOrNone(parent, selector):
    element = parent.select_one(selector)
    return element.get_text(strip=True) if element else None


# Return a selected element attribute or None when the element is absent.
def AttrOrNone(parent, selector, attr) -> str | None:
    element = parent.select_one(selector)
    return str(element.get(attr)) if element else None


# Normalize make/model labels into stable lowercase keys.
def ProcessMakeModel(make_or_model: str | None) -> str | None:
    if make_or_model is None:
        return None

    normalized_value = make_or_model.lower()
    return normalized_value.replace(" ", "_")


# Normalize useful color labels while dropping Kenny placeholder values.
def ProcessColor(color: str | None) -> str | None:
    if color is None:
        return None

    normalized_color = color.lower()
    if "na" in normalized_color or "-" in normalized_color:
        return None

    if "any" in normalized_color:
        return None

    return normalized_color.replace(" ", "_")


# Normalize body-type labels into stable lowercase keys.
def ProcessBodyType(body_type: str | None) -> str | None:
    if body_type is None:
        return None

    normalized_body_type = body_type.lower()
    if "dr." in normalized_body_type:
        normalized_body_type = normalized_body_type.replace("dr.", "door")

    return normalized_body_type.replace(" ", "_")
