"""Small client for NHTSA vPIC VIN decode endpoints."""

from dataclasses import dataclass

import requests


VPIC_API_BASE_URL = "https://vpic.nhtsa.dot.gov/api/vehicles"
_EMPTY_VALUES = {"", "0", "null", "not applicable", "none"}


@dataclass(frozen=True)
class VinDecodeResult:
    """Normalized vehicle identity fields returned from a vPIC VIN decode."""

    vin: str
    model_year: int | None
    make: str | None
    model: str | None
    trim: str | None
    series: str | None
    body_class: str | None
    engine_displacement_l: float | None
    engine_cylinders: int | None
    drive_type: str | None
    fuel_type: str | None
    manufacturer: str | None
    error_code: str | None
    error_text: str | None
    raw_payload: dict

    # Return whether vPIC provided enough fields to be useful.
    @property
    def is_decoded(self) -> bool:
        return any(
            value is not None
            for value in (
                self.make,
                self.model,
                self.trim,
                self.body_class,
                self.drive_type,
                self.fuel_type,
            )
        )


class VpicClient:
    """HTTP wrapper around vPIC with a test-injectable requests session."""

    def __init__(
        self,
        session: requests.Session | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.session = session or requests.Session()
        self.timeout_seconds = timeout_seconds

    # Fetch and normalize a VIN decode result from vPIC.
    def decode_vin(
        self,
        vin: str,
        model_year: int | None = None,
        extended: bool = True,
    ) -> VinDecodeResult:
        normalized_vin = vin.strip().upper()
        endpoint = "DecodeVinValuesExtended" if extended else "DecodeVinValues"
        params = {"format": "json"}
        if model_year is not None:
            params["modelyear"] = str(model_year)

        response = self.session.get(
            f"{VPIC_API_BASE_URL}/{endpoint}/{normalized_vin}",
            params=params,
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        results = payload.get("Results") or []
        decoded = results[0] if results else {}

        return VinDecodeResult(
            vin=normalized_vin,
            model_year=_parse_int(decoded.get("ModelYear")),
            make=_clean_value(decoded.get("Make")),
            model=_clean_value(decoded.get("Model")),
            trim=_first_non_empty(
                decoded.get("Trim"),
                decoded.get("Series"),
                decoded.get("Series2"),
            ),
            series=_first_non_empty(
                decoded.get("Series"),
                decoded.get("Series2"),
            ),
            body_class=_clean_value(decoded.get("BodyClass")),
            engine_displacement_l=_parse_float(decoded.get("DisplacementL")),
            engine_cylinders=_parse_int(decoded.get("EngineCylinders")),
            drive_type=_clean_value(decoded.get("DriveType")),
            fuel_type=_clean_value(decoded.get("FuelTypePrimary")),
            manufacturer=_clean_value(decoded.get("Manufacturer")),
            error_code=_clean_value(decoded.get("ErrorCode")),
            error_text=_clean_value(decoded.get("ErrorText")),
            raw_payload=decoded,
        )


# Treat vPIC empty sentinels as missing data.
def _clean_value(value: object) -> str | None:
    if value is None:
        return None

    normalized = str(value).strip()
    if normalized.lower() in _EMPTY_VALUES:
        return None
    return normalized


# Parse integer-like vPIC fields without raising on bad values.
def _parse_int(value: object) -> int | None:
    cleaned = _clean_value(value)
    if cleaned is None:
        return None
    try:
        return int(float(cleaned))
    except ValueError:
        return None


# Parse float-like vPIC fields without raising on bad values.
def _parse_float(value: object) -> float | None:
    cleaned = _clean_value(value)
    if cleaned is None:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


# Pick the first usable value from related vPIC fields.
def _first_non_empty(*values: object) -> str | None:
    for value in values:
        cleaned = _clean_value(value)
        if cleaned is not None:
            return cleaned
    return None
