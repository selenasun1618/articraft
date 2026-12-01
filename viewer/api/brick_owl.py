from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Annotated, Any

from pydantic import BaseModel, Field

from viewer.api.schemas import BrickOwlWishlistItem, RecordBrickOwlResponse

_BOID = re.compile(r"[0-9]+-[0-9]+")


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
