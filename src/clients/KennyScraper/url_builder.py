"""Builder for Kenny inventory search URLs and scrape-run config snapshots."""

from enum import Enum
from urllib.parse import urlencode


class NumberOfItems(Enum):
    ITEMS14 = 14
    ITEMS28 = 28
    ITEMS42 = 42


class SortBy(Enum):
    NEW_ARRIVALS = "date"
    MAKE = "brand"
    MODEL = "model"
    NEWEST = "year-newest"
    OLDEST = "year-oldest"


class URLBuilder:
    """Mutable helper for applying inventory filters before building a URL."""

    def __init__(self, base_url: str, path: str, page: int = 0) -> None:
        self.base_url = base_url
        self.path = path
        self.number_of_branches = 0
        self.params = {}
        self.page = page

    def SetNumberOfItems(self, num_items: NumberOfItems) -> None:
        self.params["nb_items"] = num_items.value

    def SetSortBy(self, sort_by: SortBy) -> None:
        self.params["sort"] = sort_by.value

    def SetBrand(self, brand: str) -> None:
        self.params["brand"] = brand.lower()

    def SetModel(self, model: str) -> None:
        self.params["model"] = model.lower()

    def SetYear(self, year: int) -> None:
        self.params["model_year"] = year

    def AddBranch(self, branch_id: int) -> None:
        self.params[f"branch[{self.number_of_branches}]"] = branch_id
        self.number_of_branches += 1

    # Render the current filter state as a Kenny inventory URL.
    def BuildUrl(self) -> str:
        full_path = f"{self.path}page/{self.page}"
        return f"{self.base_url}{full_path}?{urlencode(self.params)}"

    # Expose the URL state for scrape-run audit records.
    def ToDict(self) -> dict:
        url_builder_state = {
            "base_url": self.base_url,
            "nb_items": self.params.get("nb_items"),
            "sort": self.params.get("sort"),
            "branches": [self.params[key] for key in self.params if key.startswith("branch[")],
            "make": self.params.get("brand"),
            "model": self.params.get("model"),
            "year": self.params.get("model_year"),
            "page": self.page,
        }
        return url_builder_state
