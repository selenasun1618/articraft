from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import trimesh

from .errors import LegoError
from .render import Visual


@dataclass(frozen=True)
class Assembly:
    fingerprint: str
    links: list[dict]
    visuals: list[Visual]

    def bom(self) -> list[dict]:
        counts = Counter((link["part"], link["color_id"], link["color"]) for link in self.links)
        return [
            {"part": part, "color_id": color_id, "color": color, "quantity": quantity}
            for (part, color_id, color), quantity in sorted(counts.items())
        ]


def vector(text: str, count: int) -> tuple[float, ...]:
    values = tuple(float(value) for value in text.split())
    if len(values) != count or not all(math.isfinite(value) for value in values):
        raise LegoError("Compiled LEGO geometry contains an invalid transform or color")
    return values


def transform(origin: ET.Element | None) -> np.ndarray:
    matrix = np.eye(4)
    if origin is not None:
        matrix[:3, 3] = vector(origin.get("xyz", "0 0 0"), 3)
        roll, pitch, yaw = vector(origin.get("rpy", "0 0 0"), 3)
        matrix[:3, :3] = trimesh.transformations.euler_matrix(roll, pitch, yaw)[:3, :3]
    return matrix


def link_poses(robot: ET.Element) -> dict[str, np.ndarray]:
    pending = {
        joint.find("child").get("link"): (
            joint.find("parent").get("link"),
            transform(joint.find("origin")),
        )
        for joint in robot.findall("joint")
    }
    roots = {link.attrib["name"] for link in robot.findall("link")} - pending.keys()
    if len(roots) != 1:
        raise LegoError("Compiled LEGO assembly must have one root link")
    poses = {next(iter(roots)): np.eye(4)}
    while pending:
        ready = [child for child, (parent, _) in pending.items() if parent in poses]
        if not ready:
            raise LegoError("Compiled LEGO assembly has a disconnected joint tree")
        for child in ready:
            parent, pose = pending.pop(child)
            poses[child] = poses[parent] @ pose
    return poses


def read_compiled_assembly(model_file: Path, urdf_xml: str, source_sha: str) -> Assembly:
    # This reader only receives the harness compiler's output for the bound model.py.
    from .runtime import INPUT_NAME, digest

    if digest(model_file.read_bytes()) != source_sha:
        raise LegoError("model.py changed after compile. Call compile_model again.")
    root = model_file.parent.resolve()
    robot = ET.fromstring(urdf_xml)
    poses = link_poses(robot)
    materials = {node.get("name"): node.find("color") for node in robot.findall("material")}
    links = []
    visuals = []
    geometries = {}
    for link in robot.findall("link"):
        link_name = link.attrib["name"]
        render_nodes = link.findall("visual")
        if len(render_nodes) != 1:
            raise LegoError(f"Link {link_name} needs one visual for one physical LEGO piece")
        visual = render_nodes[0]
        mesh = visual.find("geometry/mesh")
        if mesh is None or vector(mesh.get("scale", "1 1 1"), 3) != (1, 1, 1):
            raise LegoError(f"Link {link_name} must use an unscaled prepared LEGO mesh")
        mesh_path = (root / mesh.get("filename", "")).resolve()
        if not mesh_path.is_relative_to(root / "assets" / "meshes") or mesh_path.suffix != ".obj":
            raise LegoError(f"Link {link_name} must use a managed OBJ from lego_prepare_part")
        logical_name = mesh_path.stem.split("--", 1)[0]
        if not INPUT_NAME.fullmatch(logical_name):
            raise LegoError(
                f"Link {link_name} uses an unrecognized LEGO mesh. Use mesh_from_input."
            )
        if mesh_path not in geometries:
            provenance = root / "inputs" / f"{logical_name}.lego.json"
            original_mesh = root / "inputs" / f"{logical_name}.obj"
            if not provenance.is_file() or not original_mesh.is_file() or not mesh_path.is_file():
                raise LegoError(f"Link {link_name} is missing its prepared LEGO mesh provenance")
            record = json.loads(provenance.read_text())
            mesh_hash = digest(mesh_path.read_bytes())
            if (
                record.get("mesh_name") != logical_name
                or record.get("mesh_sha256") != mesh_hash
                or digest(original_mesh.read_bytes()) != mesh_hash
            ):
                raise LegoError(f"Link {link_name} mesh differs from its prepared LEGO input")
            shape = trimesh.load_mesh(mesh_path, process=False)
            geometries[mesh_path] = record, np.asarray(shape.triangles, dtype=float)
        record, triangles = geometries[mesh_path]
        material = visual.find("material")
        color = material.find("color") if material is not None else None
        if color is None and material is not None:
            color = materials.get(material.get("name"))
        if color is None or not np.allclose(
            vector(color.get("rgba", ""), 4), record["rgba"], rtol=0, atol=1e-5
        ):
            raise LegoError(
                f"Link {link_name} must use the catalog RGBA returned by lego_prepare_part"
            )
        pose = poses[link_name] @ transform(visual.find("origin"))
        points = triangles @ pose[:3, :3].T + pose[:3, 3]
        if not len(points) or not np.isfinite(points).all():
            raise LegoError(f"Link {link_name} contains invalid mesh geometry")
        visuals.append(Visual(points, tuple(record["rgba"][:3])))
        links.append(
            {
                "link": link_name,
                "part": record["part"],
                "color_id": record["color_id"],
                "color": record["color"],
                "rgba": record["rgba"],
                "mesh_name": logical_name,
                "mesh_sha256": record["mesh_sha256"],
            }
        )
    if not links:
        raise LegoError("Compiled model contains no LEGO pieces")
    signed_data = json.dumps([source_sha, digest(urdf_xml.encode()), links], sort_keys=True)
    return Assembly(digest(signed_data.encode()), links, visuals)
