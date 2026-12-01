from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from dotenv import dotenv_values

from .catalog import Catalog
from .errors import LegoError

API_URL = "https://api.brickowl.com/v1"
LOT_LIMIT = 300
NEW = {"new", "news", "newc", "newi"}
USED = {"used", "usedc", "usedi", "usedn", "usedg", "useda"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class StockResult:
    part: str
    color_id: int | str
    required: int
    status: str
    checked_at: str
    color: str | None = None
    brick_owl_id: str | None = None
    new: int | None = None
    used: int | None = None
    listed: int | None = None
    lots: int | None = None
    sellers: int | None = None
    capped: bool | None = None
    error: str | None = None
    source: str = "Brick Owl"
    store_country: str = "US"
    shipping_country: str = "US"


class BrickOwl:
    def __init__(self, env_file: Path):
        self._key = os.environ.get("BRICKOWL_API_KEY")
        if not self._key:
            self._key = dotenv_values(env_file, interpolate=False).get("BRICKOWL_API_KEY")
        if not self._key:
            raise LegoError(f"Set BRICKOWL_API_KEY in the environment or in {env_file}")
        self._opener = build_opener(NoRedirect())

    def request(
        self, path: str, *, method: str = "GET", operation: str, **params: str | int
    ) -> Any:
        fields = urlencode({"key": self._key, **params})
        url = f"{API_URL}/{path}"
        request = Request(
            f"{url}?{fields}" if method == "GET" else url,
            data=fields.encode() if method == "POST" else None,
            headers={"Accept": "application/json", "User-Agent": "Articraft-LEGO/0.1"},
            method=method,
        )
        try:
            with self._opener.open(request, timeout=20) as response:
                body = response.read()
                if not body:
                    return None
                payload = json.loads(body)
        except HTTPError as error:
            error.close()
            if error.code in (401, 403):
                raise LegoError(
                    f"Brick Owl rejected the key or its {operation} permission"
                ) from None
            raise LegoError(f"Brick Owl {operation} request returned HTTP {error.code}") from None
        except (ValueError, OSError):
            raise LegoError(
                f"Brick Owl {operation} request failed or returned unreadable JSON"
            ) from None
        if isinstance(payload, dict) and "error" in payload:
            raise LegoError(f"Brick Owl rejected the {operation} request")
        return payload

    def lots(self, boid: str) -> list[dict]:
        payload = self.request(
            "catalog/availability",
            operation="availability",
            boid=boid,
            country="US",
            store_country="US",
            limit=LOT_LIMIT,
        )
        if isinstance(payload, dict):
            payload = list(payload.values())
        if not isinstance(payload, list) or any(not isinstance(lot, dict) for lot in payload):
            raise LegoError("Brick Owl returned an unexpected availability response")
        return payload


def check_stock(
    catalog: Catalog, brick_owl: BrickOwl, part: str, color: int | str, required: int
) -> StockResult:
    number, color_name, color_id, boid = part, None, color, None
    try:
        number = catalog.part(part)["part"]
        resolved_color = catalog.color(number, color)
        color_name, color_id = resolved_color.name, resolved_color.id
        part_mapping = catalog.part_id(number, "BO")
        color_mapping = catalog.color_id(color_id, "BO")
        if not re.fullmatch(r"\d+", part_mapping) or not re.fullmatch(r"\d+", color_mapping):
            raise LegoError("Expected numeric Brick Owl part and color mappings")
        boid = f"{part_mapping}-{color_mapping}"
        lots = brick_owl.lots(boid)
        seen = set()
        sellers = set()
        new = used = 0
        for lot in lots:
            try:
                if lot["boid"] != boid or lot["country"] != "US":
                    raise LegoError(
                        "Brick Owl returned a lot outside the requested part, color, or seller country"
                    )
                condition = lot["con"]
                lot_id = str(lot["lot_id"])
                seller_id = str(lot["store_id"])
                quantity = int(str(lot["qty"]))
                if (
                    not isinstance(condition, str)
                    or quantity < 0
                    or not lot_id.isdecimal()
                    or not seller_id.isdecimal()
                ):
                    raise ValueError
            except (KeyError, ValueError, TypeError):
                raise LegoError(
                    "Brick Owl returned an invalid lot identifier or quantity"
                ) from None
            if lot_id in seen:
                continue
            seen.add(lot_id)
            if condition in NEW:
                new += quantity
            elif condition in USED:
                used += quantity
            elif condition == "other":
                continue
            else:
                raise LegoError("Brick Owl returned an unknown lot condition")
            sellers.add(seller_id)
        total = new + used
        capped = len(lots) >= LOT_LIMIT
        status = "available" if total >= required else "unverified" if capped else "insufficient"
        return StockResult(
            number,
            color_id,
            required,
            status,
            datetime.now(UTC).isoformat(timespec="seconds"),
            color=color_name,
            brick_owl_id=boid,
            new=new,
            used=used,
            listed=total,
            lots=len(seen),
            sellers=len(sellers),
            capped=capped,
        )
    except LegoError as error:
        return StockResult(
            number,
            color_id,
            required,
            "unverified",
            datetime.now(UTC).isoformat(timespec="seconds"),
            color=color_name,
            brick_owl_id=boid,
            error=str(error),
        )
