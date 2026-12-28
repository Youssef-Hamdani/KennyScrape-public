"""HTML scraper for Kenny U-Pull inventory, detail pages, and price lists."""

from datetime import datetime

import requests
from bs4 import BeautifulSoup

from .branch import StrToBranch
from .Car import Car, CarBasicDetails, CarMoreDetails
from .PartPrice import PartPrice
from .utils import AttrOrNone, ProcessBodyType, ProcessColor, ProcessMakeModel, TextOrNone


class Kenny:
    """Stateful scraper that tracks pagination and converts pages into Car data."""

    def __init__(self, useragent=None, pages_to_scrape=-1) -> None:
        self.current_page = 1
        self.last_page = pages_to_scrape
        self.headers = {"User-Agent": useragent if useragent else "Mozilla/5.0"}
        self.cars: list[Car] = []

    # Scrape one inventory page into lightweight Car records.
    def GetPageListings(self, url) -> list[Car]:
        response = requests.get(url, headers=self.headers)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        product_cards = soup.select("div.single-product[data-component='singleProduct']")
        page_links = soup.select("a.page-numbers")
        last_page_link = page_links[-1] if page_links else None
        if last_page_link and self.last_page == -1:
            self.last_page = int(last_page_link.get_text(strip=True))

        catalog_cars = []
        for product_card in product_cards:
            row = None
            date_listed = None

            for info_block in product_card.select(".infos > div"):
                label = TextOrNone(info_block, ".subtitle")
                value = TextOrNone(info_block, ".info")
                if label == "Date listed":
                    date_listed = datetime.strptime(value, "%Y-%m-%d") if value else None
                elif label == "Row":
                    row = value

            year_text = TextOrNone(product_card, ".year")
            listing_url = AttrOrNone(product_card, "a", "href")
            assert listing_url is not None, "Car URL should not be None"

            car = Car(
                details=CarBasicDetails(
                    brand=ProcessMakeModel(TextOrNone(product_card, ".brand")),
                    model=ProcessMakeModel(TextOrNone(product_card, ".model")),
                    year=int(year_text) if year_text and year_text.isdigit() else None,
                    branch=StrToBranch(TextOrNone(product_card, ".branch.info")),
                    date_listed=date_listed,
                    row=row,
                    image_alt=AttrOrNone(product_card, ".img-wrapper img", "alt"),
                    image_url=AttrOrNone(product_card, ".img-wrapper img", "src"),
                    is_new=product_card.select_one(".product-corner-ribbon") is not None,
                ),
                more_details=CarMoreDetails(url=listing_url),
                parts=[],
            )
            catalog_cars.append(car)

        return catalog_cars

    # Fetch a vehicle detail page and fill VIN, photo, and metadata fields.
    def EnrichCarDetails(self, car: Car) -> bool:
        if car.more_details.url is None:
            return False

        response = requests.get(car.more_details.url, headers=self.headers)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        detail_blocks = soup.select("div.col-md-4.col-6")
        vehicle_details = {}
        photos = []

        for detail_block in detail_blocks:
            subtitle = TextOrNone(detail_block, ".subtitle")
            detail_key = subtitle.lower().replace(" ", "_") if subtitle else None
            detail_value = TextOrNone(detail_block, ".detail")
            if detail_value in ["-", "N.A"]:
                detail_value = None
            vehicle_details[detail_key] = detail_value

        photo_slides = soup.select("div.single-slide")
        for photo_slide in photo_slides:
            photo_url = AttrOrNone(photo_slide, "img", "src")
            if photo_url:
                photos.append(photo_url)

        left_column = soup.select_one("div.col-left")
        prices_url = AttrOrNone(left_column, "a.btn-default", "href") if left_column else None
        if prices_url and isinstance(prices_url, str) and len(prices_url.split("#")) > 1:
            prices_url = prices_url.split("#")[0]
        else:
            prices_url = None

        car.more_details.vin = vehicle_details.get("vin")
        car.more_details.engine_size = vehicle_details.get("engine_size")
        car.more_details.driveline = vehicle_details.get("driveline")
        car.more_details.style = vehicle_details.get("style")
        car.more_details.color = ProcessColor(vehicle_details.get("colour"))
        car.more_details.body_type = ProcessBodyType(vehicle_details.get("body_type"))
        car.more_details.stock_number = vehicle_details.get("stock_number")
        car.more_details.photos = photos
        car.more_details.prices_url = prices_url
        return True

    # Fetch a vehicle price-list page and attach available part prices.
    def EnrichCarParts(self, car: Car) -> bool:
        if car.more_details.prices_url is None:
            return False

        response = requests.get(car.more_details.prices_url, headers=self.headers)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        parts_container = soup.select("div.price-list")
        if not parts_container:
            return False

        price_rows = parts_container[0].select("div.single-price.col")
        for price_row in price_rows:
            part_name = TextOrNone(price_row, ".col--name .name.info[lang='en']")
            french_equivalent = TextOrNone(
                price_row,
                ".col--name .name.info.opposite-translate[lang='fr']",
            )
            price_str = TextOrNone(price_row, ".col--price .price.info")
            core_price_str = TextOrNone(price_row, ".col--core .core.info")
            if french_equivalent and french_equivalent.startswith("(") and french_equivalent.endswith(")"):
                french_equivalent = french_equivalent[1:-1]

            part_price = PartPrice(part_name, french_equivalent, price_str, core_price_str)
            car.parts.append(part_price)

        return True

    # Keep a scraped car in memory for manual/debug flows.
    def SaveCar(self, car: Car):
        self.cars.append(car)
