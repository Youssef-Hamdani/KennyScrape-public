"""RockAuto catalog adapter (MVP): cached, low-rate, opt-in structured requests.

This is CATALOG / PRIOR intelligence only - never market or resale proof. It is
deliberately conservative:
  * cache-first; live network only when allow_network=True (manual opt-in)
  * a single requests.Session with normal headers (no proxies, no browser automation)
  * a sleep between live requests and a hard max_requests_per_run cap
  * every live request is logged
  * no automatic crawling of RockAuto

Endpoints (internal structured API observed by the operator):
  https://www.rockauto.com/catalog/catalogapi.php   (func=navnode_fetch, ...)
  https://www.rockauto.com/catalog/searchapi.php
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import time
from html import unescape as html_unescape
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_DIR = REPO_ROOT / "data" / "cache" / "rockauto"

CATALOG_API_URL = "https://www.rockauto.com/catalog/catalogapi.php"
SEARCH_API_URL = "https://www.rockauto.com/catalog/searchapi.php"

DEFAULT_MARKETS = ["US", "CA", "MX"]
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "en-US,en;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
    "Origin": "https://www.rockauto.com",
    "Referer": "https://www.rockauto.com/",
}

# Aliases for messy/unknown response shapes. Best-effort extraction only.
_PART_NAME_KEYS = ("partname", "part_name", "name", "nodelabel", "label", "groupname")
_BRAND_KEYS = ("manufacturername", "manufacturer", "brand", "mfrname")
_PART_NUMBER_KEYS = ("partnumber", "part_number", "mfrpartnumber", "manufacturerpartnumber")
_PRICE_KEYS = ("price", "newprice", "new_price", "listprice", "yourprice")
_CURRENCY_KEYS = ("currency", "currencycode")
_CATEGORY_KEYS = ("category", "categoryname", "groupname", "carcodeengine")
_FITMENT_KEYS = ("fitment", "fitment_notes", "vehiclefit", "footnotes", "notes", "moreinfo")
_URL_KEYS = ("href", "url", "link", "buyurl")

# Client-side/volatile node fields excluded from the cache key (they don't change
# WHICH node is being requested, only how the browser renders/places it).
_VOLATILE_STATE_KEYS = {
    "groupindex",
    "parentgroupindex",
    "jsdata",
    "href",
    "label",
    "labelset",
    "ok_to_expand_single_child_node",
    "bring_listings_into_view",
    "loaded",
    "expand_after_load",
    "fetching",
    "idepth",
    "tab",
}


class RockAutoCatalogSource:
    def __init__(
        self,
        *,
        allow_network: bool = False,
        cache_dir: str | Path | None = None,
        markets: list[str] | None = None,
        min_delay_seconds: float = 2.0,
        max_delay_seconds: float = 5.0,
        max_requests_per_run: int = 10,
        session=None,
        sleep_fn=None,
        logger=None,
    ) -> None:
        self.allow_network = allow_network
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
        self.markets = list(markets) if markets else list(DEFAULT_MARKETS)
        self.min_delay_seconds = min_delay_seconds
        self.max_delay_seconds = max_delay_seconds
        self.max_requests_per_run = max_requests_per_run
        self._session = session
        self._sleep_fn = sleep_fn
        self._logger = logger or (lambda message: print(message))
        self.live_request_count = 0
        self.last_message: str | None = None
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    # -- session -----------------------------------------------------------
    # Create (once) a requests.Session with normal headers. No network call.
    def bootstrap_session(self):
        if self._session is not None:
            return self._session
        try:
            import requests
        except ModuleNotFoundError as error:
            raise RuntimeError(
                "RockAutoCatalogSource live requests need the optional 'requests' dependency."
            ) from error
        session = requests.Session()
        session.headers.update(DEFAULT_HEADERS)
        # Market-selection cookies (RockAuto gates catalog content on these).
        for code in ("US", "CA", "MX"):
            session.cookies.set(f"mkt_{code}", "true" if code in self.markets else "false")
        for name, value in (("ID", "0"), ("idlist", "0"), ("ck", "1")):
            session.cookies.set(name, value)
        self._session = session
        return session

    # -- cache key ---------------------------------------------------------
    def build_cache_key(
        self,
        *,
        endpoint: str,
        method: str,
        payload: dict,
        year=None,
        make=None,
        model=None,
        part_name=None,
    ) -> str:
        canonical = json.dumps(
            {
                "endpoint": endpoint,
                "method": method.upper(),
                "payload": payload,
                "markets": sorted(self.markets),
                "context": {
                    "year": year,
                    "make": (make or "").lower() or None,
                    "model": (model or "").lower() or None,
                    "part_name": (part_name or "").lower() or None,
                },
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def cache_path(self, cache_key: str) -> Path:
        return self.cache_dir / f"{cache_key}.json"

    # -- fetch -------------------------------------------------------------
    # Cache-first fetch of one catalog node. Live network only on opt-in.
    #
    # Returns the raw response (parsed JSON dict, or text str). On a cache miss
    # with allow_network=False, returns {} and sets self.last_message.
    def fetch_catalog_node(self, payload: dict, cache_key: str) -> dict | str:
        cache_file = self.cache_path(cache_key)
        if cache_file.exists():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            self.last_message = f"cache hit: {cache_file.name}"
            return cached.get("raw", {})

        if not self.allow_network:
            self.last_message = (
                f"cache miss for {cache_key[:12]}... and allow_network=False; "
                "returning empty. Re-run with allow_network=True to fetch once."
            )
            self._logger(f"[rockauto] {self.last_message}")
            return {}

        return self._live_fetch(CATALOG_API_URL, payload, cache_key)

    def _live_fetch(self, endpoint: str, payload: dict, cache_key: str) -> dict | str:
        if self.live_request_count >= self.max_requests_per_run:
            raise RuntimeError(
                f"RockAuto max_requests_per_run ({self.max_requests_per_run}) reached; refusing more."
            )
        session = self.bootstrap_session()
        self._sleep_between_requests()
        self.live_request_count += 1
        func = payload.get("func") if isinstance(payload, dict) else None
        self._logger(
            f"[rockauto] LIVE POST #{self.live_request_count} {endpoint} "
            f"func={func} cache_key={cache_key[:12]}..."
        )
        response = session.post(endpoint, data=payload, timeout=20)
        response.raise_for_status()
        raw = self._parse_raw_response(response)
        self.cache_path(cache_key).write_text(
            json.dumps({"endpoint": endpoint, "payload": payload, "raw": raw}, ensure_ascii=True, indent=2),
            encoding="utf-8",
        )
        self.last_message = f"live fetched and cached: {cache_key[:12]}..."
        return raw

    def _sleep_between_requests(self) -> None:
        if self._sleep_fn is not None:
            self._sleep_fn()
            return
        delay = random.uniform(self.min_delay_seconds, self.max_delay_seconds)
        time.sleep(delay)

    @staticmethod
    def _parse_raw_response(response) -> dict | str:
        try:
            return response.json()
        except (ValueError, json.JSONDecodeError):
            return response.text

    # -- request building (real captured format) ---------------------------
    # jsdata block matching RockAuto's captured payload (markets as objects).
    def build_jsdata(self) -> dict:
        return {
            "markets": [{"c": code, "y": "Y", "i": "Y"} for code in self.markets],
            "mktlist": ",".join(self.markets),
            "showForMarkets": {code: True for code in self.markets},
            "importanceByMarket": {code: "Y" for code in self.markets},
            "Show": 1,
        }

    # Build a navnode 'jsn' state (the node being expanded).
    def build_node_state(
        self,
        *,
        make=None,
        year=None,
        model=None,
        nodetype="make",
        groupindex="",
        parentgroupindex="PNODE__GIP",
        label=None,
        href=None,
    ) -> dict:
        state = {
            "groupindex": str(groupindex),
            "tab": "catalog",
            "idepth": 0,
            "nodetype": nodetype,
            "parentgroupindex": parentgroupindex,
            "jsdata": self.build_jsdata(),
            "label": label or make or (str(year) if year else None) or model or "",
            "href": href or "",
            "labelset": True,
            "ok_to_expand_single_child_node": True,
            "bring_listings_into_view": True,
            "loaded": False,
            "expand_after_load": True,
            "fetching": True,
        }
        if make is not None:
            state["make"] = make
        if year is not None:
            state["year"] = year
        if model is not None:
            state["model"] = model
        return state

    # Full form-encoded POST body for catalogapi.php (real captured shape).
    def build_request_body(self, node_state: dict, *, max_group_index: int = 455) -> dict:
        return {
            "func": "navnode_fetch",
            "payload": json.dumps(
                {"jsn": node_state, "max_group_index": max_group_index}, separators=(",", ":")
            ),
            "api_json_request": 1,
            "sctchecked": 1,
            "scbeenloaded": "true",
            "curCartGroupID": "_sidecart",
        }

    # Fetch one node's children using the real POST format.
    def fetch_node(self, node_state: dict, *, max_group_index: int = 455, cache_key: str | None = None):
        body = self.build_request_body(node_state, max_group_index=max_group_index)
        if cache_key is None:
            cache_key = self.node_cache_key(node_state)
        return self.fetch_catalog_node(body, cache_key)

    # Stable cache key from a node's SEMANTIC identity.
    #
    # Strips only volatile client-side state (group indices, jsdata, href, expand
    # flags) and keeps the distinguishing fields (make/year/model/carcode/category/
    # part/nodetype...) so each distinct logical node caches separately and stably.
    def node_cache_key(self, node_state: dict) -> str:
        identity = {
            key: value
            for key, value in node_state.items()
            if key not in _VOLATILE_STATE_KEYS
        }
        return self.build_cache_key(
            endpoint=CATALOG_API_URL,
            method="POST",
            payload=identity,
            year=node_state.get("year"),
            make=node_state.get("make"),
            model=node_state.get("model"),
        )

    # POST body to expand a parsed nav node (uses the node's live jsn state).
    def build_child_payload(self, node: dict, *, max_group_index: int = 455) -> dict:
        state = node.get("jsn") if isinstance(node, dict) else None
        if not isinstance(state, dict):
            state = self.build_node_state(
                make=node.get("make"), year=node.get("year"),
                model=node.get("model"), nodetype=node.get("node_type") or "make",
                groupindex=node.get("groupindex", ""),
            )
        return self.build_request_body(state, max_group_index=max_group_index)

    # -- traversal / high-level searches ----------------------------------
    # Walk make -> year -> model -> engine(carcode) -> category -> part,
    # returning the deepest reached node's children.
    #
    # Each level is one (cached) live request. The server keys off make/year/model
    # + nodetype, so child nodes' live 'jsn' states are reused to drill down.
    def navigate(
        self,
        make,
        year=None,
        model=None,
        engine=None,
        category=None,
        part=None,
        *,
        make_groupindex: str = "",
        max_group_index: int = 455,
    ) -> list[dict]:
        make_state = self.build_node_state(make=make, nodetype="make", groupindex=make_groupindex)
        rows = self.parse_catalog_response(self.fetch_node(make_state, max_group_index=max_group_index))
        if year is None or not rows:
            return rows  # years

        year_node = next((r for r in rows if str(r.get("year")) == str(year)), None)
        if year_node is None:
            return rows
        rows = self.parse_catalog_response(
            self.fetch_node(year_node["jsn"], max_group_index=max_group_index)
        )
        if model is None or not rows:
            return rows  # models

        model_node = next(
            (r for r in rows if r.get("model") and str(model).lower() in str(r["model"]).lower()),
            None,
        )
        if model_node is None:
            return rows
        rows = self.parse_catalog_response(
            self.fetch_node(model_node["jsn"], max_group_index=max_group_index)
        )
        if engine is None or not rows:
            return rows  # carcodes (engine options)

        carcode_node = next(
            (r for r in rows if r.get("engine") and str(engine).lower() in str(r["engine"]).lower()),
            rows[0] if rows else None,
        )
        if carcode_node is None:
            return rows
        rows = self.parse_catalog_response(
            self.fetch_node(carcode_node["jsn"], max_group_index=max_group_index)
        )
        if category is None or not rows:
            return rows  # part categories (groupname)

        category_node = next(
            (r for r in rows if r.get("category") and str(category).lower() in str(r["category"]).lower()),
            None,
        )
        if category_node is None:
            return rows
        rows = self.parse_catalog_response(
            self.fetch_node(category_node["jsn"], max_group_index=max_group_index)
        )
        if part is None or not rows:
            return rows  # parts in the category (parttype)

        part_node = next(
            (r for r in rows if r.get("part_name") and str(part).lower() in str(r["part_name"]).lower()),
            None,
        )
        if part_node is None:
            return rows
        return self.parse_catalog_response(
            self.fetch_node(part_node["jsn"], max_group_index=max_group_index)
        )  # listings (brand / part number / price) or deeper nodes

    def search_vehicle(self, year, make, model, engine=None) -> list[dict]:
        return self.navigate(make, year=year, model=model)

    def search_part(self, year, make, model, part_name, engine=None) -> list[dict]:
        rows = self.navigate(make, year=year, model=model)
        matched = [
            row for row in rows
            if row.get("part_name") and part_name and part_name.lower() in str(row["part_name"]).lower()
        ]
        return matched or rows

    # -- parser ------------------------------------------------------------
    # Extract catalog fields. Handles RockAuto's nav-node HTML-in-JSON shape,
    # part-listing dicts, and falls back to raw_json when the format is unknown.
    def parse_catalog_response(self, raw) -> list[dict]:
        if raw is None or raw == {} or raw == "":
            return []

        # 0) Deepest level: a part's listings (brand / part number / price / fitment).
        listings_blob = _find_listings_blob(raw)
        if listings_blob is not None:
            part_name = None
            if isinstance(raw, dict) and isinstance(raw.get("jsn"), dict):
                part_name = raw["jsn"].get("parttypedesc")
            listing_rows = _parse_listings_html(listings_blob, part_name, self._default_currency())
            if listing_rows:
                return listing_rows

        # 1) RockAuto navnode_fetch shape: html_fill_sections[...] HTML with jsn nodes.
        html_blobs = _collect_html_blobs(raw)
        nav_nodes = []
        parttype_index: dict[str, dict] = {}
        for blob in html_blobs:
            nav_nodes.extend(_parse_navnode_html(blob))
            parttype_index.update(_extract_parttype_index(blob))
        nav_nodes = [node for node in nav_nodes if _is_meaningful_node(node)]
        if nav_nodes:
            rows = []
            for node in nav_nodes:
                row = self._row_from_node(node)
                # parttype nodes carry only a numeric id; map it to the real part
                # name + catalog URL from the matching href slug in the HTML.
                part_id = str(node.get("parttype") or "")
                if part_id and part_id in parttype_index:
                    info = parttype_index[part_id]
                    row["part_name"] = info.get("part_name") or row["part_name"]
                    row["source_url"] = info.get("source_url")
                    row["label"] = row["part_name"] or row["label"]
                rows.append(row)
            return rows

        # 2) Structured part-listing dicts (deeper nodes / alternate shapes).
        listings = _collect_part_dicts(raw)
        if listings:
            return [self._row_from_item(item) for item in listings]

        # 3) Unknown / messy -> keep raw_json only.
        return [self._empty_row(raw_json=raw)]

    def _row_from_node(self, node: dict) -> dict:
        make = node.get("make")
        year = node.get("year")
        model = node.get("model")
        nodetype = node.get("nodetype")
        groupname = node.get("groupname")
        part_name = node.get("parttype") or node.get("partname") or node.get("part_name")
        label = (
            node.get("label")
            or groupname
            or part_name
            or node.get("engine")
            or make
            or (str(year) if year else None)
            or model
            or nodetype
        )
        return {
            "node_type": nodetype,
            "label": label,
            "make": make,
            "year": year,
            "model": model,
            "carcode": node.get("carcode"),
            "engine": node.get("engine"),
            "category": groupname,
            "part_name": part_name,
            "groupindex": node.get("groupindex"),
            "jsn": node,
            "brand": None,
            "aftermarket_part_number": None,
            "new_price": None,
            "currency": self._default_currency(),
            "fitment_notes": None,
            "source_url": None,
            "raw_json": node,
        }

    def _row_from_item(self, item: dict) -> dict:
        return {
            "category": _first_key(item, _CATEGORY_KEYS),
            "part_name": _first_key(item, _PART_NAME_KEYS),
            "brand": _first_key(item, _BRAND_KEYS),
            "aftermarket_part_number": _first_key(item, _PART_NUMBER_KEYS),
            "new_price": _parse_price(_first_key(item, _PRICE_KEYS)),
            "currency": _first_key(item, _CURRENCY_KEYS) or self._default_currency(),
            "fitment_notes": _first_key(item, _FITMENT_KEYS),
            "source_url": _resolve_url(_first_key(item, _URL_KEYS)),
            "raw_json": item,
        }

    def _empty_row(self, raw_json) -> dict:
        return {
            "category": None,
            "part_name": None,
            "brand": None,
            "aftermarket_part_number": None,
            "new_price": None,
            "currency": self._default_currency(),
            "fitment_notes": None,
            "source_url": None,
            "raw_json": raw_json,
        }

    def _default_currency(self) -> str:
        return "USD" if "US" in self.markets else None


# --- module-level extraction helpers -------------------------------------

_JSN_INPUT_RE = re.compile(r'id="jsn\[[^\]]*\]"\s+value="([^"]*)"')


# Find HTML strings inside a navnode response (html_fill_sections, or raw str).
def _collect_html_blobs(raw) -> list[str]:
    blobs: list[str] = []
    if isinstance(raw, str):
        if "jsn[" in raw:
            blobs.append(raw)
        return blobs
    if isinstance(raw, dict):
        sections = raw.get("html_fill_sections")
        if isinstance(sections, dict):
            for value in sections.values():
                if isinstance(value, str) and "jsn[" in value:
                    blobs.append(value)
        elif isinstance(sections, str) and "jsn[" in sections:
            blobs.append(sections)
    return blobs


_HREF_RE = re.compile(r'href="(/en/catalog/[^"]+)"')


# Map parttype id -> {part_name, source_url} from catalog href slugs.
#
# Hrefs look like /en/catalog/chrysler,2007,sebring,2.4l+l4,1434469,interior,sun+visor,5061
# so the part name is the second-to-last comma segment and the id is the last.
def _extract_parttype_index(html_blob: str) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for href in _HREF_RE.findall(html_blob):
        segments = href.rstrip("/").split(",")
        if len(segments) >= 2 and segments[-1].isdigit():
            part_id = segments[-1]
            name = segments[-2].replace("+", " ").strip()
            index.setdefault(
                part_id,
                {
                    "part_name": name.title() if name else None,
                    "source_url": f"https://www.rockauto.com{href}",
                },
            )
    return index


_SUPPLEMENTAL_RE = re.compile(r'id="listing_data_supplemental\[[^\]]*\]"\s+value="([^"]*)"')
_FOOTNOTE_RE = re.compile(r'listing-footnote-text">(.*?)</span>', re.DOTALL)
_PRICE_RE = re.compile(r'dprice\[[^\]]*\]\[v\]">(.*?)</span>\s*</span>', re.DOTALL)
_MOREINFO_RE = re.compile(r'moreinfo\.php\?pk=(\d+)[^"]*')
_OE_RE = re.compile(r'Replaces these Alternate/\s*OE Part Numbers">([^<]+)<')
_TAG_RE = re.compile(r"<[^>]+>")


# Return the HTML blob if this is a part-listings response, else None.
def _find_listings_blob(raw) -> str | None:
    for blob in _collect_html_blobs_any(raw):
        if "listing-final-partnumber" in blob or 'id="listingcontainer[' in blob:
            return blob
    return None


def _collect_html_blobs_any(raw) -> list[str]:
    if isinstance(raw, str):
        return [raw]
    blobs = []
    if isinstance(raw, dict):
        sections = raw.get("html_fill_sections")
        if isinstance(sections, dict):
            blobs.extend(v for v in sections.values() if isinstance(v, str))
        elif isinstance(sections, str):
            blobs.append(sections)
    return blobs


# Extract one row per listing (brand / part number / price / fitment / OE).
def _parse_listings_html(blob: str, part_name, currency) -> list[dict]:
    rows = []
    blocks = blob.split('<tbody id="listingcontainer[')
    for block in blocks[1:]:
        match = _SUPPLEMENTAL_RE.search(block)
        if not match:
            continue
        try:
            supp = json.loads(html_unescape(match.group(1)))
        except (ValueError, json.JSONDecodeError):
            continue
        part_number = supp.get("partnumber")
        brand = supp.get("catalogname")
        if not (part_number or brand):
            continue

        fitment = _clean_text(_FOOTNOTE_RE.search(block))
        price_text = _clean_text(_PRICE_RE.search(block))
        new_price = _money(price_text)
        oe_match = _OE_RE.search(block)
        oe_numbers = [n.strip() for n in oe_match.group(1).split(",")] if oe_match else []
        pk_match = _MOREINFO_RE.search(block)
        source_url = (
            f"https://www.rockauto.com/en/moreinfo.php?pk={pk_match.group(1)}" if pk_match else None
        )
        part_grade = supp.get("sortgrouptext") or None  # Economy / Standard Replacement / Premium / OEM
        image_url = _extract_image(block)

        rows.append(
            {
                "node_type": "listing",
                "category": None,
                "part_name": part_name,
                "brand": brand,
                "aftermarket_part_number": part_number,
                "oe_part_numbers": oe_numbers,
                "part_grade": part_grade,
                "new_price": new_price,
                "price_text": price_text,
                "currency": currency,
                "fitment_notes": fitment,
                "image_url": image_url,
                "source_url": source_url,
                "raw_json": {
                    "supplemental": supp,
                    "oe_part_numbers": oe_numbers,
                    "price_text": price_text,
                    "part_grade": part_grade,
                    "image_url": image_url,
                },
            }
        )
    return rows


def _extract_image(block: str) -> str | None:
    match = re.search(r'id="jsninlineimg\[[^\]]*\]"\s+value="([^"]*)"', block)
    if match:
        try:
            data = json.loads(html_unescape(match.group(1)))
            slots = data.get("Slots") or []
            if slots:
                image_data = slots[0].get("ImageData") or {}
                path = image_data.get("Full") or image_data.get("Popup") or image_data.get("Thumb")
                if path:
                    path = path.replace("\\/", "/")
                    return path if path.startswith("http") else f"https://www.rockauto.com{path}"
        except (ValueError, json.JSONDecodeError):
            pass
    src = re.search(r'src="(/info/[^"]+)"', block)
    return f"https://www.rockauto.com{src.group(1)}" if src else None


def _clean_text(match) -> str | None:
    if not match:
        return None
    text = _TAG_RE.sub(" ", html_unescape(match.group(1)))
    text = " ".join(text.split())
    return text or None


def _money(text) -> float | None:
    if not text:
        return None
    money = re.search(r"(\d+(?:\.\d{1,2})?)", text.replace(",", ""))
    if money and "$" in text:
        return float(money.group(1))
    return None


# Drop UI-only nodes (e.g. closeoutsbutton) that carry no catalog identity.
def _is_meaningful_node(node: dict) -> bool:
    return any(
        node.get(key)
        for key in ("make", "year", "model", "carcode", "groupname", "parttype", "partname")
    )


# Extract catalog nav-node states from the jsn[...] hidden inputs.
def _parse_navnode_html(html_blob: str) -> list[dict]:
    nodes: list[dict] = []
    for escaped_value in _JSN_INPUT_RE.findall(html_blob):
        try:
            state = json.loads(html_unescape(escaped_value))
        except (ValueError, json.JSONDecodeError):
            continue
        if isinstance(state, dict):
            nodes.append(state)
    return nodes


# Recursively find dicts that look like part listings (price or part number).
def _collect_part_dicts(raw) -> list[dict]:
    found: list[dict] = []

    def looks_like_part(candidate: dict) -> bool:
        keys = {str(k).lower() for k in candidate.keys()}
        return bool(keys & set(_PART_NUMBER_KEYS) or keys & set(_PRICE_KEYS) and keys & set(_BRAND_KEYS))

    def walk(node):
        if isinstance(node, dict):
            if looks_like_part({str(k).lower(): v for k, v in node.items()}):
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(raw)
    return found


def _first_key(item: dict, keys: tuple[str, ...]):
    lowered = {str(k).lower(): v for k, v in item.items()}
    for key in keys:
        value = lowered.get(key)
        if value not in (None, "", []):
            return value
    return None


def _parse_price(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace("$", "").replace(",", "").strip()
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _resolve_url(value) -> str | None:
    if not value:
        return None
    text = str(value)
    if text.startswith("http"):
        return text
    if text.startswith("/"):
        return f"https://www.rockauto.com{text}"
    return text
