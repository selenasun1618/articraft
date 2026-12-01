from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from agent.harness import ArticraftAgent
from agent.providers.codex_cli import _image_paths_from_messages
from agent.tools import build_tool_registry
from articraft.lego.errors import LegoError
from articraft.lego.runtime import LegoRuntime, LegoSettings, digest, write_json


@pytest.fixture
def lego_revision(tmp_path: Path) -> LegoRuntime:
    model_file = tmp_path / "model.py"
    model_file.write_text("# example compiled source\n")
    settings = LegoSettings(
        catalog=tmp_path / "catalog",
        ldraw=tmp_path / "ldraw",
        cache=tmp_path / "cache",
        env_file=tmp_path / ".env",
        studio_parts=tmp_path / "studio_connectivity_parts.csv",
    )
    runtime = LegoRuntime(settings, model_file)
    name = "lego-3001-c4-abcdef12"
    data = b"v 0 0 0\nv 0.008 0 0\nv 0 0.008 0.008\nf 1 2 3\n"
    runtime.inputs.mkdir()
    (runtime.inputs / f"{name}.obj").write_bytes(data)
    write_json(
        runtime.inputs / f"{name}.lego.json",
        {
            "mesh_name": name,
            "mesh_sha256": digest(data),
            "part": "3001",
            "color_id": 4,
            "color": "Red",
            "rgba": [0.8, 0.1, 0.05, 1],
        },
    )
    meshes = tmp_path / "assets" / "meshes"
    meshes.mkdir(parents=True)
    (meshes / f"{name}.obj").write_bytes(data)
    urdf = f"""<robot name="demo">
      <material name="Red"><color rgba="0.8 0.1 0.05 1"/></material>
      <link name="base"><visual><geometry><mesh filename="assets/meshes/{name}.obj"/>
      </geometry><material name="Red"/></visual></link>
    </robot>"""
    runtime.bind_compile(urdf, digest(model_file.read_bytes()))
    return runtime


def test_lego_catalog_filters_by_mesh_ldraw_id_and_reindexes(lego_revision: LegoRuntime):
    settings = lego_revision.settings
    settings.catalog.mkdir()
    files = {
        "part_categories": "id,name\n1,Bricks\n",
        "parts": (
            "part_num,name,part_cat_id,part_material\n"
            "alias,Alias Brick,1,Plastic\n"
            "other,Other Brick,1,Plastic\n"
            "0001a,Unmapped Brick,1,Plastic\n"
        ),
        "colors": "id,name,rgb,is_trans\n4,Red,FF0000,f\n",
        "inventory_parts": "part_num,color_id,img_url\nalias,4,\nother,4,\n0001a,4,\n",
        "elements": "part_num,color_id\n",
        "part_mappings": (
            "part_num,ext_system,ext_id,is_export_id\n"
            "alias,LD,0001A,True\n"
            "alias,BO,123,True\n"
            "other,LD,0001A,False\n"
            "other,LD,0002,True\n"
            "0001a,BL,0001a,True\n"
        ),
        "color_mappings": "id,ext_system,ext_id,is_export_id\n4,BO,5,True\n",
    }
    for name, contents in files.items():
        (settings.catalog / f"{name}.csv").write_text(contents, encoding="utf-8")
    settings.studio_parts.write_text("ldraw_part_no\n0001a\n", encoding="utf-8")

    assert [row["part"] for row in lego_revision.search("brick", None, 10)] == ["alias"]
    assert lego_revision.part("alias", 4)["colors"][0]["name"] == "Red"
    with lego_revision.catalog() as catalog:
        assert catalog.part_id("alias", "LD") == "0001A"
        assert catalog.part_id("alias", "BO") == "123"
    with pytest.raises(LegoError, match="Studio-filtered LEGO catalog"):
        lego_revision.prepare("other", 4)

    settings.studio_parts.write_text("ldraw_part_no\n0002\n", encoding="utf-8")
    assert [row["part"] for row in lego_revision.search("brick", None, 10)] == ["other"]
    with pytest.raises(LegoError, match="Studio-filtered LEGO catalog"):
        lego_revision.part("alias", None)


def test_audit_requires_latest_render_and_rejects_edits(lego_revision: LegoRuntime, monkeypatch):
    with pytest.raises(LegoError, match="lego_render_assembly"):
        lego_revision.audit_assembly(for_completion=True)
    _, image = lego_revision.render_assembly()
    assert image.is_file()
    monkeypatch.setattr(
        lego_revision,
        "stock",
        lambda parts: [{**parts[0], "status": "available", "listed": 5, "capped": False}],
    )
    assert lego_revision.audit_assembly(for_completion=True)["passed"]
    assert (lego_revision.artifacts / "stock.json").is_file()
    lego_revision.model_file.write_text("# edited source\n")
    with pytest.raises(LegoError, match="changed after compile"):
        lego_revision.audit_assembly(for_completion=True)
    lego_revision.invalidate()
    assert not (lego_revision.artifacts / "stock.json").exists()
    assert not (lego_revision.artifacts / "render.png").exists()
    assert image.is_file()


def test_audit_rejects_modified_managed_mesh(lego_revision: LegoRuntime):
    mesh = next((lego_revision.root / "assets" / "meshes").glob("*.obj"))
    mesh.write_bytes(mesh.read_bytes() + b"# substituted geometry\n")
    with pytest.raises(LegoError, match="differs from its prepared LEGO input"):
        lego_revision.assembly()


def test_finish_attempt_blocks_when_brick_owl_cannot_verify(
    lego_revision: LegoRuntime, monkeypatch
):
    lego_revision.render_assembly()
    monkeypatch.setattr(
        lego_revision,
        "stock",
        lambda parts: [{**parts[0], "status": "unverified", "error": "Brick Owl offline"}],
    )
    agent = ArticraftAgent.__new__(ArticraftAgent)
    agent.lego_runtime = lego_revision
    agent._latest_code_is_fresh = lambda: True
    agent.display = SimpleNamespace(end_turn=lambda **kwargs: None)
    agent.trace_writer = None
    agent._build_code_valid_result = AsyncMock()
    conversation = []
    result = asyncio.run(
        agent._handle_finish_attempt(
            conversation, message="done", turn_count=1, tool_call_count=0, usage={}
        )
    )
    assert result is None
    agent._build_code_valid_result.assert_not_awaited()
    assert "Brick Owl offline" in conversation[-1]["content"]


def test_codex_lego_registry_returns_render_attachment(lego_revision: LegoRuntime):
    registry = build_tool_registry("codex-cli", lego_runtime=lego_revision)
    assert "lego_stock" in registry.get_all_tool_names()
    assert "find_examples" not in registry.get_all_tool_names()

    async def render():
        invocation = await registry.build_invocation("lego_render_assembly", {})
        return await invocation.execute()

    result = asyncio.run(render())
    message = {
        "role": "user",
        "content": [{"type": "input_image", "image_path": result.image_path}],
    }
    assert _image_paths_from_messages([message]) == [result.image_path]
    assert Path(result.image_path).name.startswith("assembly-")
