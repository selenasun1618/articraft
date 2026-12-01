from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .errors import LegoError
from .meshes import normals


@dataclass(frozen=True)
class Visual:
    triangles: np.ndarray
    color: tuple[float, float, float]


def unit(vector):
    return np.asarray(vector, dtype=float) / np.linalg.norm(vector)


def triangle_depth(canvas, depth, owners, triangle, color, owner):
    x0, y0 = np.maximum(np.floor(triangle[:, :2].min(axis=0)).astype(int), 0)
    x1, y1 = np.minimum(np.ceil(triangle[:, :2].max(axis=0)).astype(int), canvas.shape[0] - 1)
    if x0 > x1 or y0 > y1:
        return
    a, b, c = triangle
    ab, ac = b - a, c - a
    area = ab[0] * ac[1] - ab[1] * ac[0]
    if abs(area) < 1e-10:
        return
    y, x = np.ogrid[y0 : y1 + 1, x0 : x1 + 1]
    dx, dy = x + 0.5 - a[0], y + 0.5 - a[1]
    u = (dx * ac[1] - dy * ac[0]) / area
    v = (ab[0] * dy - ab[1] * dx) / area
    inside = (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9)
    z = a[2] + u * ab[2] + v * ac[2]
    depth_view = depth[y0 : y1 + 1, x0 : x1 + 1]
    visible = inside & (z > depth_view)
    depth_view[visible] = z[visible]
    canvas[y0 : y1 + 1, x0 : x1 + 1][visible] = color
    owners[y0 : y1 + 1, x0 : x1 + 1][visible] = owner


def shade_part_seams(canvas, owners) -> None:
    # Adjacent LDraw parts can share an exactly flush surface. Mark their visible seam.
    left, right = owners[:, :-1], owners[:, 1:]
    above, below = owners[:-1, :], owners[1:, :]
    horizontal = (left != right) & (left >= 0) & (right >= 0)
    vertical = (above != below) & (above >= 0) & (below >= 0)
    seams = np.zeros(owners.shape, dtype=bool)
    seams[:, :-1] |= horizontal
    seams[:, 1:] |= horizontal
    seams[:-1, :] |= vertical
    seams[1:, :] |= vertical
    canvas[seams] = np.rint(canvas[seams] * 0.73).astype(np.uint8)


def render_png(visuals: list[Visual], output: Path, size: int) -> None:
    if not visuals:
        raise LegoError("There is no visual geometry to render")
    triangles = np.concatenate([visual.triangles for visual in visuals])
    face_counts = [len(visual.triangles) for visual in visuals]
    colors = np.repeat([visual.color for visual in visuals], face_counts, axis=0)
    mesh_indices = np.repeat(np.arange(len(visuals)), face_counts)
    camera = unit([1, -1, 1])
    right = unit(np.cross([0, 0, 1], camera))
    up = np.cross(camera, right)
    orientation = np.column_stack((right, -up, camera))
    projected = triangles @ orientation

    screen_min = projected[:, :, :2].min(axis=(0, 1))
    screen_max = projected[:, :, :2].max(axis=(0, 1))
    extent = max(screen_max - screen_min)
    if not np.isfinite(extent) or extent <= 0:
        raise LegoError("The model has no finite projected extent")
    pixels = size * 2
    scale = pixels * 0.82 / extent
    offset = pixels / 2 - (screen_max + screen_min) / 2 * scale
    projected[:, :, :2] = projected[:, :, :2] * scale + offset

    key = unit([-0.6, -1.3, 2.4])
    floor = triangles[:, :, 2].min()
    shadow_triangles = triangles - (triangles[:, :, 2:3] - floor) * key / key[2]
    shadow_points = (shadow_triangles @ orientation[:, :2]) * scale + offset
    mask = Image.new("L", (pixels, pixels))
    draw = ImageDraw.Draw(mask)
    for triangle in shadow_points:
        draw.polygon([tuple(point) for point in triangle], fill=68)
    mask = mask.filter(ImageFilter.GaussianBlur(pixels * 0.012))
    background = Image.new("RGB", (pixels, pixels), (243, 245, 249))
    shadow = Image.new("RGB", (pixels, pixels), (104, 119, 145))
    canvas = np.array(Image.composite(shadow, background, mask))
    depth = np.full((pixels, pixels), -np.inf)
    owners = np.full((pixels, pixels), -1, dtype=np.int32)

    face_normals = normals(triangles)
    lengths = np.linalg.norm(face_normals, axis=1)
    active = lengths > 0
    face_normals[active] /= lengths[active, None]
    face_normals[face_normals @ camera < 0] *= -1
    diffuse = 0.53 + 0.53 * np.maximum(0, face_normals @ key)
    diffuse += 0.13 * np.maximum(0, face_normals @ unit([1, 0.4, 0.6]))
    highlight = 0.10 * np.maximum(0, face_normals @ unit(key + camera)) ** 18
    shaded = np.rint(np.clip(colors * diffuse[:, None] + highlight[:, None], 0, 1) * 255).astype(
        np.uint8
    )
    for triangle, color, owner in zip(
        projected[active], shaded[active], mesh_indices[active], strict=True
    ):
        triangle_depth(canvas, depth, owners, triangle, color, owner)
    shade_part_seams(canvas, owners)

    output.parent.mkdir(parents=True, exist_ok=True)
    image = Image.fromarray(canvas).resize((size, size), Image.Resampling.LANCZOS)
    image.save(output, format="PNG")
