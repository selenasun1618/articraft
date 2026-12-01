from __future__ import annotations

import re
import zipfile
from functools import cache, cached_property
from pathlib import Path, PurePosixPath

import numpy as np

from .errors import LegoError

METRES_PER_LDRAW_UNIT = 0.0004


def normals(triangles):
    return np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])


def check_triangles(triangles, source: str):
    if triangles.ndim != 3 or triangles.shape[1:] != (3, 3) or not np.isfinite(triangles).all():
        raise LegoError(f"Invalid triangle geometry in {source}")
    areas = np.linalg.norm(normals(triangles), axis=1)
    triangles = triangles[areas > 0]
    if not len(triangles):
        raise LegoError(f"No usable triangles in {source}")
    return triangles


def obj_bytes(triangles: np.ndarray) -> bytes:
    vertices, indices = np.unique(
        np.round(triangles.reshape(-1, 3), 10), axis=0, return_inverse=True
    )
    lines = ["# LDraw.org geometry adapted by Articraft, Z-up metres"]
    lines.extend(f"v {x:.10g} {y:.10g} {z:.10g}" for x, y, z in vertices)
    lines.extend(f"f {a} {b} {c}" for a, b, c in indices.reshape(-1, 3) + 1)
    return ("\n".join(lines) + "\n").encode("ascii")


class LDrawLibrary:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.archive = None
        self.sources = {}

    def __enter__(self):
        if self.path.is_file():
            try:
                self.archive = zipfile.ZipFile(self.path)
            except zipfile.BadZipFile:
                raise LegoError(f"Invalid LDraw ZIP archive: {self.path}") from None
        elif self.path.is_dir():
            if not (self.path / "parts").is_dir() and (self.path / "ldraw" / "parts").is_dir():
                self.path = self.path / "ldraw"
        else:
            raise LegoError(f"LDraw library not found: {self.path}")
        return self

    def __exit__(self, *exception):
        if self.archive is not None:
            self.archive.close()

    @cached_property
    def members(self):
        members = {}
        if self.archive is not None:
            for name in self.archive.namelist():
                normalized = name.lower().removeprefix("ldraw/")
                if normalized.endswith(".dat"):
                    members[normalized] = name
        return members

    def read(self, name: str) -> str | None:
        if self.archive is not None:
            entry = self.members.get(name)
            return self.archive.read(entry).decode("utf-8-sig", errors="replace") if entry else None
        path = (self.path / name).resolve()
        if path.is_relative_to(self.path) and path.is_file():
            return path.read_text(encoding="utf-8-sig", errors="replace")
        return None

    def part(self, part_id: str):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", part_id):
            raise LegoError(f"Unsupported LDraw part identifier {part_id!r}")

        @cache
        def geometry(name: str):
            content = self.read(name)
            if content is None:
                raise LegoError(f"LDraw file {name} is missing in {self.path}")
            author = re.search(r"^0 Author:\s*(.+)$", content, re.MULTILINE)
            license_line = re.search(r"^0 !LICENSE\s+(.+)$", content, re.MULTILINE)
            self.sources[name] = (
                author[1].strip() if author else "LDraw.org contributors",
                license_line[1].strip() if license_line else "See the LDraw.org library terms",
            )
            result = []
            clockwise = invert_next = False
            for line_no, line in enumerate(content.splitlines(), start=1):
                fields = line.split()
                if not fields:
                    continue
                try:
                    match fields:
                        case ["0", "BFC", "INVERTNEXT"]:
                            invert_next = True
                        case ["0", "BFC", *options]:
                            if "CW" in options or "CCW" in options:
                                clockwise = "CW" in options
                        case ["1", _color, *coordinates, reference] if len(coordinates) == 12:
                            values = np.array(coordinates, dtype=float)
                            position, rotation = values[:3], values[3:].reshape(3, 3)
                            reference = reference.replace("\\", "/").lower()
                            path = PurePosixPath(reference)
                            if path.is_absolute() or ".." in path.parts:
                                raise LegoError(f"Invalid LDraw reference {reference!r} in {name}")
                            roots = (
                                PurePosixPath(name).parent,
                                PurePosixPath("parts"),
                                PurePosixPath("p"),
                            )
                            for root in dict.fromkeys(roots):
                                candidate = str(root / path)
                                if self.read(candidate) is not None:
                                    break
                            else:
                                raise LegoError(f"Missing LDraw reference {reference!r} in {name}")
                            child = geometry(candidate) @ rotation.T + position
                            if invert_next != (np.linalg.det(rotation) < 0):
                                child = child[:, ::-1, :]
                            result.append(child)
                            invert_next = False
                        case [kind, _color, *coordinates] if kind in {"3", "4"}:
                            points = np.array(coordinates, dtype=float).reshape(int(kind), 3)
                            faces = (
                                points[[[0, 1, 2]]]
                                if kind == "3"
                                else points[[[0, 1, 2], [0, 2, 3]]]
                            )
                            result.append(faces[:, ::-1, :] if clockwise else faces)
                        case [kind, *_] if kind in {"1", "3", "4"}:
                            raise ValueError
                except ValueError:
                    raise LegoError(
                        f"Malformed LDraw geometry in {name} at line {line_no}"
                    ) from None
            return np.concatenate(result) if result else np.empty((0, 3, 3))

        try:
            triangles = geometry(f"parts/{part_id.lower()}.dat")
        except RecursionError:
            raise LegoError(
                f"Cyclic or excessively nested LDraw references for {part_id}"
            ) from None
        triangles = check_triangles(triangles, part_id)
        # Convert the right-handed LDraw Y-down coordinates to URDF Z-up metres.
        triangles = triangles[:, :, [0, 2, 1]] * [1, 1, -1] * METRES_PER_LDRAW_UNIT
        triangles[:, :, 2] -= triangles[:, :, 2].min()
        return triangles
