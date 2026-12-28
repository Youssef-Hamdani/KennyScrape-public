"""Parsed Kenny part-price row, including optional core charge."""

class PartPrice:
    """Normalize a raw Kenny price row into numeric price fields."""

    def __init__(self, part_name, french_equivalent, price_str, core_price_str=None):
        self.part_name = part_name
        self.french_equivalent = french_equivalent
        self.price_str = price_str
        self.price = self.ParsePrice(price_str)
        self.core_price_str = core_price_str
        self.core_price = self.ParsePrice(core_price_str) if core_price_str else None

    # Extract a float from Kenny currency text.
    def ParsePrice(self, price_str):
        if not price_str:
            return None

        cleaned_price = "".join(character for character in price_str if character.isdigit() or character == ".")
        try:
            return float(cleaned_price)
        except ValueError:
            return None

    # Return the short debug form used in scraper output.
    def __repr__(self):
        return f"PartPrice(part_name='{self.part_name}' price={self.price}, core_price={self.core_price})"
