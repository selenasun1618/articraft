from __future__ import annotations

import re
from collections import Counter, defaultdict
from hashlib import sha256
from threading import Lock
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from articraft.lego.errors import LegoError
from articraft.lego.stock import BrickOwl
from viewer.api.schemas import BrickOwlWishlistItem, RecordBrickOwlResponse

_BOID = re.compile(r"[0-9]+-[0-9]+")
_WISHLIST_LOCK = Lock()


class _BomPart(BaseModel):
    part: str
    color_id: Annotated[int, Field(strict=True, ge=0)]
    color: str
    quantity: Annotated[int, Field(strict=True, gt=0)]


class _Bom(BaseModel):
    fingerprint: str = Field(min_length=1)
    pieces: Annotated[int, Field(strict=True, gt=0)]
    parts: list[_BomPart]


def build_brick_owl_wishlist(
    revision_id: str, bom_data: dict[str, Any], stock: Any
) -> RecordBrickOwlResponse:
    bom = _Bom.model_validate(bom_data)
    if sum(part.quantity for part in bom.parts) != bom.pieces:
        raise ValueError("LEGO parts list quantities do not match its piece count")

    result = RecordBrickOwlResponse(
        revision_id=revision_id, fingerprint=bom.fingerprint, pieces=bom.pieces
    )
    if not isinstance(stock, dict) or stock.get("fingerprint") != bom.fingerprint:
        result.unavailable_reason = "Brick Owl mappings are unavailable for this revision."
        return result
    checks = stock.get("checks")
    if not isinstance(checks, list):
        result.unavailable_reason = "Brick Owl mappings are unavailable for this revision."
        return result

    by_part: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for check in checks:
        if (
            isinstance(check, dict)
            and isinstance(check.get("part"), str)
            and type(check.get("color_id")) is int
        ):
            by_part[check["part"], check["color_id"]].append(check)

    counts: Counter[str] = Counter()
    for part in bom.parts:
        matches = by_part[part.part, part.color_id]
        if len(matches) == 1:
            check = matches[0]
            boid = check.get("brick_owl_id")
            required = check.get("required")
            if (
                isinstance(boid, str)
                and _BOID.fullmatch(boid)
                and type(required) is int
                and required == part.quantity
            ):
                counts[boid] += part.quantity
                continue
        result.unavailable_reason = (
            f"Brick Owl mapping is unavailable for {part.part} ({part.color})."
        )
        return result

    result.stock_verified = stock.get("passed") is True
    result.items = [BrickOwlWishlistItem(boid=boid, qty=str(qty)) for boid, qty in counts.items()]
    return result


def open_brick_owl_wishlist(
    client: BrickOwl, record_id: str, title: str, wishlist: RecordBrickOwlResponse
) -> str:
    # Reuse the same private list for retries and repeated clicks on this build.
    build_id = sha256(f"{record_id}:{wishlist.fingerprint}".encode()).hexdigest()[:12]
    name = f"Articraft {title[:42].strip()} [{build_id}]"
    required = {item.boid: int(item.qty) for item in wishlist.items}
    with _WISHLIST_LOCK:
        entry = _find_wishlist(client, name)
        if entry is None:
            _wishlist_request(client, "create_list", method="POST", name=name, public=0)
            entry = _find_wishlist(client, name)
        if entry is None or entry.get("public") is not False:
            raise LegoError("Brick Owl did not return the private Articraft wishlist")

        wishlist_id = entry.get("wishlist_id")
        url = entry.get("url")
        if (
            not isinstance(wishlist_id, str)
            or not wishlist_id.isascii()
            or not wishlist_id.isdigit()
        ):
            raise LegoError("Brick Owl returned an invalid wishlist ID")
        if not isinstance(url, str):
            raise LegoError("Brick Owl did not return a wishlist URL")
        target = urlsplit(url)
        if (
            target.scheme != "https"
            or target.netloc not in {"www.brickowl.com", "brickowl.com"}
            or not target.path.startswith("/wishlist/view/")
        ):
            raise LegoError("Brick Owl returned an invalid wishlist URL")

        lots = _wishlist_lots(client, wishlist_id)
        if lots.keys() - required.keys():
            raise LegoError(
                "The Articraft wishlist contains extra parts. Review the list on Brick Owl."
            )
        for boid in required.keys() - lots.keys():
            part_id, color_id = boid.split("-", 1)
            _wishlist_request(
                client,
                "create_lot",
                method="POST",
                wishlist_id=wishlist_id,
                boid=part_id,
                color_id=color_id,
            )
        if lots.keys() != required.keys():
            lots = _wishlist_lots(client, wishlist_id)
        if lots.keys() != required.keys():
            raise LegoError("Brick Owl did not add every part to the wishlist. Try again.")

        for boid, quantity in required.items():
            lot_id, current_quantity = lots[boid]
            if current_quantity != quantity:
                _wishlist_request(
                    client,
                    "update",
                    method="POST",
                    wishlist_id=wishlist_id,
                    lot_id=lot_id,
                    minimum_quantity=quantity,
                )
        confirmed = _wishlist_lots(client, wishlist_id)
        if {boid: qty for boid, (_, qty) in confirmed.items()} != required:
            raise LegoError("Brick Owl did not save the requested quantities. Try again.")
        return url


def _wishlist_request(client: BrickOwl, path: str, **params: str | int) -> Any:
    return client.request(f"wishlist/{path}", operation="wishlist", **params)


def _wishlist_rows(payload: Any) -> list[dict]:
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise LegoError("Brick Owl returned an unexpected wishlist response")
    return payload


def _find_wishlist(client: BrickOwl, name: str) -> dict | None:
    return next(
        (
            entry
            for entry in _wishlist_rows(_wishlist_request(client, "lists"))
            if entry.get("name") == name
        ),
        None,
    )


def _wishlist_lots(client: BrickOwl, wishlist_id: str) -> dict[str, tuple[str, int]]:
    rows = _wishlist_rows(_wishlist_request(client, "lots", wishlist_id=wishlist_id))
    result = {}
    for row in rows:
        boid = str(row.get("boid", ""))
        lot_id = str(row.get("lot_id", ""))
        quantity = str(row.get("qty") or "0")
        if (
            not _BOID.fullmatch(boid)
            or not lot_id.isdecimal()
            or not quantity.isdecimal()
            or boid in result
        ):
            raise LegoError("Brick Owl returned an invalid wishlist lot")
        result[boid] = (lot_id, int(quantity))
    return result
