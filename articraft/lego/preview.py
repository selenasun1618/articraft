from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from PIL import Image

from .catalog import PartColor
from .errors import LegoError


def catalog_preview(color: PartColor, cache: Path, output: Path) -> None:
    if not color.image_url:
        raise LegoError(
            f"No catalog image for {color.name}. Supply --ldraw to render a local mesh."
        )
    url = urlsplit(color.image_url)
    if url.scheme != "https" or url.netloc != "cdn.rebrickable.com":
        raise LegoError("The preview URL is outside Rebrickable's image CDN")
    directory = cache / "previews"
    directory.mkdir(parents=True, exist_ok=True)
    image_key = hashlib.sha256(color.image_url.encode()).hexdigest()
    cached = directory / f"{image_key}.png"
    if not cached.is_file():
        request = Request(color.image_url, headers={"User-Agent": "Articraft-LEGO/0.1"})
        try:
            with (
                urlopen(request, timeout=15) as response,
                Image.open(response) as image,
            ):
                image = image.convert("RGBA")
        except OSError:
            raise LegoError(
                f"Could not retrieve the catalog image for {color.name}. Supply --ldraw for a local preview."
            ) from None
        with tempfile.NamedTemporaryFile(dir=directory, suffix=".png", delete=False) as temporary:
            staging = Path(temporary.name)
        try:
            image.save(staging, format="PNG")
            staging.replace(cached)
        finally:
            staging.unlink(missing_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(cached.read_bytes())
