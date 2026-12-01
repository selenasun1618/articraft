from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from dotenv import dotenv_values

from .catalog import PartColor, open_catalog
from .compiled import read_compiled_assembly
from .errors import LegoError
from .meshes import LDrawLibrary, obj_bytes
from .preview import catalog_preview
from .render import Visual, render_png
from .stock import BrickOwl, check_stock

INPUT_NAME = re.compile(r"lego-[a-z0-9-]+-c\d+-[0-9a-f]{8}")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staging = Path(stream.name)
        stream.write(payload)
    try:
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def write_json(path: Path, data: object) -> None:
    write_atomic(path, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode())


def copy_lego_inputs(source: Path, destination: Path) -> None:
    if not source.is_dir():
        return
    for metadata in source.glob("*.lego.json"):
        name = metadata.name.removesuffix(".lego.json")
        mesh = source / f"{name}.obj"
        if INPUT_NAME.fullmatch(name) and mesh.is_file():
            destination.mkdir(parents=True, exist_ok=True)
            shutil.copy2(mesh, destination / mesh.name)
            shutil.copy2(metadata, destination / metadata.name)


def rgba(color: PartColor) -> tuple[float, ...]:
    rgb = tuple(channel / 255 for channel in bytes.fromhex(color.rgb))
    if len(rgb) != 3:
        raise LegoError(f"Invalid catalog color {color.name}")
    return (*rgb, 0.6 if color.transparent else 1.0)


@dataclass(frozen=True)
class LegoSettings:
    catalog: Path
    ldraw: Path
    cache: Path
    env_file: Path
    studio_parts: Path

    @classmethod
    def from_root(cls, root: Path, data_root: Path) -> LegoSettings:
        env_file = root / ".env"
        settings = dotenv_values(env_file, interpolate=False)

        def configured_path(key: str, default: Path) -> Path:
            value = os.environ.get(key) or settings.get(key)
            return (root / Path(value).expanduser()).resolve() if value else default

        return cls(
            catalog=configured_path(
                "ARTICRAFT_LEGO_CATALOG_DIR", data_root / "lego" / "rebrickable_catalog"
            ),
            ldraw=configured_path(
                "ARTICRAFT_LEGO_LDRAW_LIBRARY", data_root / "lego" / "ldraw-complete.zip"
            ),
            cache=data_root / "cache" / "lego",
            env_file=env_file,
            studio_parts=data_root / "lego" / "studio_connectivity_parts.csv",
        )


class LegoRuntime:
    def __init__(self, settings: LegoSettings, model_file: Path):
        self.settings = settings
        self.model_file = model_file
        self.root = model_file.parent
        self.inputs = self.root / "inputs"
        self.artifacts = self.root / "lego"
        self.compiled_xml: str | None = None
        self.source_sha: str | None = None
        self.rendered_fingerprint: str | None = None
        self.last_blocker: str | None = None

    def bind_compile(self, urdf_xml: str, source_sha: str) -> None:
        self.compiled_xml = urdf_xml
        self.source_sha = source_sha

    def invalidate(self) -> None:
        self.compiled_xml = self.source_sha = self.rendered_fingerprint = self.last_blocker = None
        for name in ("bom.json", "stock.json", "render.png"):
            (self.artifacts / name).unlink(missing_ok=True)

    def assembly(self):
        if self.compiled_xml is None or self.source_sha is None:
            raise LegoError("Call compile_model before inspecting the LEGO assembly")
        try:
            return read_compiled_assembly(self.model_file, self.compiled_xml, self.source_sha)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise LegoError(f"Unable to read compiled LEGO assembly: {error}") from error

    def render_assembly(self) -> tuple[dict, Path]:
        assembly = self.assembly()
        # A prior image remains readable by Codex after it edits the current model.
        image = self.artifacts / "previews" / f"assembly-{assembly.fingerprint}.png"
        if not image.exists():
            render_png(assembly.visuals, image, 1000)
        write_atomic(self.artifacts / "render.png", image.read_bytes())
        self.rendered_fingerprint = assembly.fingerprint
        return {"image": "lego/render.png", "parts": assembly.bom()}, image

    def audit_assembly(self, *, for_completion: bool = False) -> dict:
        assembly = self.assembly()
        if for_completion and assembly.fingerprint != self.rendered_fingerprint:
            raise LegoError(
                "Call lego_render_assembly on the latest compiled revision and inspect it"
            )
        bom = assembly.bom()
        write_json(
            self.artifacts / "bom.json",
            {
                "fingerprint": assembly.fingerprint,
                "source_sha256": self.source_sha,
                "pieces": len(assembly.links),
                "parts": bom,
                "links": assembly.links,
            },
        )
        try:
            checks = self.stock(bom)
        except LegoError as error:
            checks = [{**row, "status": "unverified", "error": str(error)} for row in bom]
        passed = len(checks) == len(bom) and all(row["status"] == "available" for row in checks)
        report = {"fingerprint": assembly.fingerprint, "passed": passed, "checks": checks}
        write_json(self.artifacts / "stock.json", report)
        return report

    def catalog(self):
        return open_catalog(self.settings.catalog, self.settings.cache, self.settings.studio_parts)

    def search(self, query: str, category: str | None, limit: int) -> list[dict]:
        with self.catalog() as catalog:
            return catalog.search(query, category, limit)

    def part(self, part: str, color: str | int | None) -> dict:
        with self.catalog() as catalog:
            info = catalog.part(part)
            number = info["part"]
            colors = catalog.colors(number) if color is None else [catalog.color(number, color)]
            info["colors"] = [{"id": row.id, "name": row.name, "rgba": rgba(row)} for row in colors]
            info["url"] = f"https://rebrickable.com/parts/{number}/"
            return info

    def preview(self, part: str, color: str | int) -> tuple[dict, Path]:
        with self.catalog() as catalog:
            number = catalog.part(part)["part"]
            selected = catalog.color(number, color)
            name = digest(f"{number}:{selected.id}".encode())[:16]
            image = self.artifacts / "previews" / f"{name}.png"
            if not image.exists():
                try:
                    catalog_preview(selected, catalog.cache, image)
                except LegoError:
                    mapping = catalog.part_id(number, "LD")
                    with LDrawLibrary(self.settings.ldraw) as library:
                        mesh = library.part(mapping)
                    render_png([Visual(mesh, rgba(selected)[:3])], image, 480)
        return {"part": number, "color": selected.name, "image": f"lego/previews/{name}.png"}, image

    def prepare(self, part: str, color: str | int) -> dict:
        with self.catalog() as catalog:
            info = catalog.part(part)
            number = info["part"]
            selected = catalog.color(number, color)
            ldraw = catalog.part_id(number, "LD")
        slug = re.sub(r"[^a-z0-9]+", "-", number.lower()).strip("-")
        name = f"lego-{slug}-c{selected.id}-{digest(number.encode())[:8]}"
        if not INPUT_NAME.fullmatch(name):
            raise LegoError(f"Cannot generate a mesh name for {number}")
        with LDrawLibrary(self.settings.ldraw) as library:
            mesh = library.part(ldraw)
        payload = obj_bytes(mesh)
        metadata = {
            "mesh_name": name,
            "mesh_sha256": digest(payload),
            "part": number,
            "part_name": info["name"],
            "color": selected.name,
            "color_id": selected.id,
            "rgba": rgba(selected),
            "ldraw_id": ldraw,
            "dimensions_m": (mesh.max(axis=(0, 1)) - mesh.min(axis=(0, 1))).tolist(),
            "source": "https://library.ldraw.org/updates",
            "ldraw_files": library.sources,
        }
        write_atomic(self.inputs / f"{name}.obj", payload)
        write_json(self.inputs / f"{name}.lego.json", metadata)
        return {key: value for key, value in metadata.items() if key != "ldraw_files"}

    def stock(self, parts: list[dict]) -> list[dict]:
        client = BrickOwl(self.settings.env_file)
        with self.catalog() as catalog:
            return [
                asdict(check_stock(catalog, client, row["part"], row["color_id"], row["quantity"]))
                for row in parts
            ]
