"""Dataclasses that carry Kenny vehicle listings through enrichment and ingest."""

from dataclasses import dataclass, field
from datetime import datetime

from .branch import Branch
from .PartPrice import PartPrice


@dataclass
class CarBasicDetails:
    """Fields available from the inventory listing card."""

    brand: str | None
    model: str | None
    year: int | None
    branch: Branch | None
    date_listed: datetime | None
    row: str | None
    image_alt: str | None
    image_url: str | None
    is_new: bool


@dataclass
class CarMoreDetails:
    """Fields scraped from the vehicle detail page or VIN enrichment."""

    url: str
    vin: str | None = None
    prices_url: str | None = None
    engine_size: str | None = None
    driveline: str | None = None
    style: str | None = None
    color: str | None = None
    body_type: str | None = None
    stock_number: str | None = None
    photos: list[str] | None = None
    trim: str | None = None
    generation: str | None = None
    platform: str | None = None
    vin_decoder_source: str | None = None


@dataclass(repr=False)
class Car:
    """Complete vehicle payload passed between scraper, pipeline, and database."""

    details: CarBasicDetails
    more_details: CarMoreDetails
    parts: list[PartPrice] = field(default_factory=list)

    # Return a compact debug representation that avoids dumping every part.
    def __repr__(self):
        return (
            "CarBasicDetails (\n"
            f"    brand='{self.details.brand}',\n"
            f"    model='{self.details.model}',\n"
            f"    year='{self.details.year}',\n"
            f"    branch={self.details.branch},\n"
            f"    date_listed={self.details.date_listed},\n"
            f"    row='{self.details.row}',\n"
            f"    image_alt='{self.details.image_alt}',\n"
            f"    image_url='{self.details.image_url}',\n"
            f"    is_new={self.details.is_new})\n\n"
            "CarMoreDetails(\n"
            f"    url='{self.more_details.url}',\n"
            f"    vin='{self.more_details.vin}',\n"
            f"    prices_url='{self.more_details.prices_url}'\n"
            f"    engine_size='{self.more_details.engine_size}',\n"
            f"    driveline='{self.more_details.driveline}',\n"
            f"    style='{self.more_details.style}',\n"
            f"    color='{self.more_details.color}',\n"
            f"    body_type='{self.more_details.body_type}',\n"
            f"    stock_number='{self.more_details.stock_number}',\n"
            f"    photos={self.more_details.photos},\n"
            f"    trim='{self.more_details.trim}',\n"
            f"    generation='{self.more_details.generation}',\n"
            f"    platform='{self.more_details.platform}',\n"
            f"    vin_decoder_source='{self.more_details.vin_decoder_source}')\n\n"
            "partslist=[\n"
            f"{len(self.parts)} parts found"
            + "-" * 40
        )
