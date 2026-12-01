from __future__ import annotations

import asyncio
from collections.abc import Callable

from pydantic import Field

from agent.tools.base import BaseDeclarativeTool, BaseToolInvocation, ToolParamsModel, ToolResult
from articraft.lego.runtime import LegoRuntime


class Search(ToolParamsModel):
    query: str = Field(description="Part name, exact ID, or dimensions, such as plate 2x8")
    category: str | None = None
    limit: int = Field(default=10, ge=1, le=25)


class Part(ToolParamsModel):
    part: str = Field(description="Rebrickable part number")
    color: str | int | None = Field(default=None, description="Rebrickable color ID or exact name")


class ColoredPart(Part):
    color: str | int = Field(description="Rebrickable color ID or exact name")


class PartStock(ColoredPart):
    quantity: int = Field(default=1, ge=1)


class LegoInvocation(BaseToolInvocation):
    def __init__(self, params: ToolParamsModel, action: Callable, name: str, has_image: bool):
        super().__init__(params)
        self.action = action
        self.name = name
        self.has_image = has_image

    def get_description(self) -> str:
        return self.name.replace("_", " ")

    async def execute(self) -> ToolResult:
        result = await asyncio.to_thread(self.action, **self.params.model_dump())
        if self.has_image:
            output, image_path = result
            return ToolResult(output=output, image_path=str(image_path))
        return ToolResult(output=result)


class LegoTool(BaseDeclarativeTool):
    def __init__(
        self,
        name: str,
        description: str,
        params: type[ToolParamsModel],
        action: Callable,
        *,
        has_image: bool = False,
    ):
        super().__init__(
            name,
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": params.model_json_schema(),
                },
            },
        )
        self.params = params
        self.action = action
        self.has_image = has_image

    async def build(self, params: dict) -> LegoInvocation:
        return LegoInvocation(
            self.params.model_validate(params), self.action, self.name, self.has_image
        )


def lego_tools(runtime: LegoRuntime) -> list[BaseDeclarativeTool]:
    def part_stock(part: str, color: str | int, quantity: int) -> dict:
        return runtime.stock([{"part": part, "color_id": color, "quantity": quantity}])[0]

    return [
        LegoTool(
            "lego_search",
            "Search the local Rebrickable catalog for parts with Studio connectivity files.",
            Search,
            runtime.search,
        ),
        LegoTool(
            "lego_part",
            "Show a part and its available catalog colors and RGBA values.",
            Part,
            runtime.part,
        ),
        LegoTool(
            "lego_preview_part",
            "See a PNG of the selected exact part and color.",
            ColoredPart,
            runtime.preview,
            has_image=True,
        ),
        LegoTool(
            "lego_prepare_part",
            "Prepare a catalog part as a managed OBJ. Use the returned mesh_name "
            "with mesh_from_input(mesh_name) and the exact returned rgba for its visual material. "
            "The mesh origin is at the bottom, measurements are in metres, and studs face +Z.",
            ColoredPart,
            runtime.prepare,
        ),
        LegoTool(
            "lego_stock",
            "Check live Brick Owl listed units of a proposed part and color from U.S. sellers.",
            PartStock,
            part_stock,
        ),
        LegoTool(
            "lego_bom",
            "Read the BOM of the latest compiled model, derived from prepared meshes.",
            ToolParamsModel,
            lambda: runtime.assembly().bom(),
        ),
        LegoTool(
            "lego_render_assembly",
            "Render the latest compiled LEGO assembly and see the PNG on the next turn. "
            "Call this after the last compile and inspect the image before finishing.",
            ToolParamsModel,
            runtime.render_assembly,
            has_image=True,
        ),
        LegoTool(
            "lego_audit_stock",
            "Check live Brick Owl stock for every line of the latest compiled LEGO model.",
            ToolParamsModel,
            runtime.audit_assembly,
        ),
    ]
