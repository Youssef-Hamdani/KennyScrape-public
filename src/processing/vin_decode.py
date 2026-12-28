"""VIN enrichment helpers backed by the NHTSA vPIC API client."""

from clients.KennyScraper.Car import Car
from clients.KennyScraper.utils import ProcessBodyType, ProcessMakeModel
from clients.VinEnrich.vpic import VinDecodeResult, VpicClient
from db.repositories import upsert_vehicle_option


# Decode a car VIN and copy useful trim/platform fields onto the car.
def EnrichCarWithVinDecode(car: Car, *, client: VpicClient | None = None) -> VinDecodeResult | None:
    if not car.more_details.vin:
        return None

    decoder = client or VpicClient()
    decoded_vin = decoder.decode_vin(car.more_details.vin, model_year=car.details.year)
    if not decoded_vin.is_decoded:
        return decoded_vin

    if decoded_vin.make and car.details.brand is None:
        car.details.brand = ProcessMakeModel(decoded_vin.make)
    if decoded_vin.model and car.details.model is None:
        car.details.model = ProcessMakeModel(decoded_vin.model)
    if decoded_vin.model_year is not None and car.details.year is None:
        car.details.year = decoded_vin.model_year

    if decoded_vin.trim:
        car.more_details.trim = decoded_vin.trim.lower()
    if decoded_vin.body_class and car.more_details.body_type is None:
        car.more_details.body_type = ProcessBodyType(decoded_vin.body_class)
    if decoded_vin.drive_type and car.more_details.driveline is None:
        car.more_details.driveline = decoded_vin.drive_type.lower().replace(" ", "_")

    car.more_details.vin_decoder_source = "nhtsa_vpic_decode_v4"
    return decoded_vin


# Store selected decoded VIN attributes as searchable vehicle options.
def PersistVinDecodeOptions(conn, vehicle_id: int, decoded_vin: VinDecodeResult | None) -> None:
    if decoded_vin is None or not decoded_vin.is_decoded:
        return

    option_values = {
        "vin_make": decoded_vin.make,
        "vin_model": decoded_vin.model,
        "vin_trim": decoded_vin.trim,
        "vin_series": decoded_vin.series,
        "vin_body_class": decoded_vin.body_class,
        "vin_drive_type": decoded_vin.drive_type,
        "vin_fuel_type": decoded_vin.fuel_type,
        "vin_engine_displacement_l": (
            str(decoded_vin.engine_displacement_l) if decoded_vin.engine_displacement_l is not None else None
        ),
        "vin_engine_cylinders": (
            str(decoded_vin.engine_cylinders) if decoded_vin.engine_cylinders is not None else None
        ),
        "vin_manufacturer": decoded_vin.manufacturer,
    }

    for option_name, option_value in option_values.items():
        if option_value is None:
            continue

        upsert_vehicle_option(
            conn,
            vehicle_id,
            option_name,
            option_value,
            confidence=0.95,
            source="nhtsa_vpic",
        )
