from __future__ import annotations

import math

import cadquery as cq

from sdk import (
    ArticulatedObject,
    ArticulationType,
    Box,
    Cylinder,
    Material,
    MotionLimits,
    Origin,
    TestContext,
    TestReport,
    mesh_from_cadquery,
)


# LEGO system dimensions, in metres.
PITCH = 0.008
BRICK_H = 0.0096
PLATE_H = 0.0032
STUD_D = 0.0048
STUD_H = 0.0018
CLEARANCE = 0.0002


def _brick_size(studs: int) -> float:
    return studs * PITCH - CLEARANCE


def _add_top_studs(part, name: str, nx: int, ny: int, center, height: float, material) -> None:
    """Add a conventional stud grid to the exposed top of a brick or plate."""
    cx, cy, cz = center
    for ix in range(nx):
        for iy in range(ny):
            x = cx + (ix - (nx - 1) / 2.0) * PITCH
            y = cy + (iy - (ny - 1) / 2.0) * PITCH
            part.visual(
                Cylinder(radius=STUD_D / 2.0, length=STUD_H),
                origin=Origin(xyz=(x, y, cz + height / 2.0 + STUD_H / 2.0)),
                material=material,
                name=f"{name}_stud_{ix}_{iy}",
            )


def _add_block(
    part,
    name: str,
    nx: int,
    ny: int,
    height: float,
    center,
    material,
    *,
    studs: bool = False,
):
    """Add one rectangular LEGO brick/plate with an optional exposed stud grid."""
    part.visual(
        Box((_brick_size(nx), _brick_size(ny), height)),
        origin=Origin(xyz=center),
        material=material,
        name=name,
    )
    if studs:
        _add_top_studs(part, name, nx, ny, center, height, material)


def _add_round_brick(part, name: str, center, height: float, material, *, stud: bool = False) -> None:
    """Add a 1x1 round LEGO brick or plate."""
    part.visual(
        Cylinder(radius=_brick_size(1) / 2.0, length=height),
        origin=Origin(xyz=center),
        material=material,
        name=name,
    )
    if stud:
        cx, cy, cz = center
        part.visual(
            Cylinder(radius=STUD_D / 2.0, length=STUD_H),
            origin=Origin(xyz=(cx, cy, cz + height / 2.0 + STUD_H / 2.0)),
            material=material,
            name=f"{name}_stud",
        )


def _wedge(length: float, width: float, height: float):
    """A LEGO-like straight slope, high at +X and tapered toward -X."""
    return (
        cq.Workplane("XZ")
        .moveTo(-length / 2.0, -height / 2.0)
        .lineTo(length / 2.0, -height / 2.0)
        .lineTo(length / 2.0, height / 2.0)
        .close()
        .extrude(width / 2.0, both=True)
    )


def build_object_model() -> ArticulatedObject:
    model = ArticulatedObject(
        name="lego_flamingo",
        meta={
            "description": "A buildable bright-pink LEGO flamingo balanced on one leg.",
            "system": "8 mm LEGO stud pitch",
        },
    )

    pink = Material("bright_pink_plastic", rgba=(0.96, 0.18, 0.48, 1.0))
    light_pink = Material("light_pink_plastic", rgba=(1.0, 0.42, 0.63, 1.0))
    coral = Material("coral_plastic", rgba=(1.0, 0.32, 0.32, 1.0))
    orange = Material("orange_plastic", rgba=(1.0, 0.42, 0.03, 1.0))
    black = Material("black_plastic", rgba=(0.015, 0.018, 0.022, 1.0))
    yellow = Material("yellow_plastic", rgba=(1.0, 0.78, 0.03, 1.0))
    green = Material("green_base_plastic", rgba=(0.10, 0.55, 0.20, 1.0))

    # Root scaffold: the display plate, weight-bearing leg, raised leg, and
    # layered body are one connected build.  The second leg deliberately ends
    # above the base to make the one-legged stance unmistakable.
    body = model.part("body")
    _add_block(body, "base_plate", 8, 6, PLATE_H, (0.0, 0.0, PLATE_H / 2.0), green)
    for ix in range(8):
        for iy in range(6):
            # Leave the two-by-two clutch area beneath the pink foot clear.
            if ix in (4, 5) and iy in (2, 3):
                continue
            x = (ix - 3.5) * PITCH
            y = (iy - 2.5) * PITCH
            body.visual(
                Cylinder(radius=STUD_D / 2.0, length=STUD_H),
                origin=Origin(xyz=(x, y, PLATE_H + STUD_H / 2.0)),
                material=green,
                name=f"base_stud_{ix}_{iy}",
            )

    _add_block(body, "support_foot", 2, 1, PLATE_H, (0.008, 0.0, 0.0048), pink)
    body.visual(
        Cylinder(radius=STUD_D / 2.0, length=STUD_H),
        origin=Origin(xyz=(0.004, 0.0, 0.0064 + STUD_H / 2.0)),
        material=pink,
        name="foot_exposed_stud",
    )

    leg_bottom = 0.0064
    for i in range(13):
        _add_round_brick(
            body,
            f"support_leg_round_{i}",
            (0.012, 0.0, leg_bottom + BRICK_H * (i + 0.5)),
            BRICK_H,
            pink if i % 3 else light_pink,
        )

    # Brick-built body, broadest in the middle and tapered by a rear slope.
    _add_block(body, "body_lower_brick", 4, 2, BRICK_H, (0.004, 0.0, 0.1360), pink)
    _add_block(body, "body_middle_brick", 6, 3, BRICK_H, (0.0, 0.0, 0.1456), pink)
    _add_block(body, "body_upper_brick", 5, 3, BRICK_H, (0.0, 0.0, 0.1552), light_pink)
    _add_block(body, "body_top_plate", 4, 2, PLATE_H, (0.008, 0.0, 0.1616), pink)
    # Visible top studs around the neck socket.
    for ix, x in enumerate((-0.004, 0.004)):
        for iy, y in enumerate((-0.004, 0.004)):
            body.visual(
                Cylinder(radius=STUD_D / 2.0, length=STUD_H),
                origin=Origin(xyz=(x, y, 0.1632 + STUD_H / 2.0)),
                material=pink,
                name=f"body_top_stud_{ix}_{iy}",
            )

    tail_shape = _wedge(0.024, _brick_size(2), 0.012)
    body.visual(
        mesh_from_cadquery(tail_shape, "tail_slope"),
        origin=Origin(xyz=(-0.0359, 0.0, 0.1550)),
        material=coral,
        name="tail_slope",
    )

    # The lifted leg is assembled from round bricks and two angled round
    # connector bricks.  It remains visibly clear of the green base.
    for i, z in enumerate((0.1264, 0.1168, 0.1072)):
        _add_round_brick(body, f"raised_leg_upper_{i}", (-0.012, 0.0, z), BRICK_H, pink)
    diag_len = 0.012
    for i, (x, z) in enumerate(((-0.0162, 0.0982), (-0.0244, 0.0900))):
        body.visual(
            Cylinder(radius=_brick_size(1) / 2.0, length=diag_len),
            origin=Origin(xyz=(x, 0.0, z), rpy=(0.0, math.pi / 4.0, 0.0)),
            material=pink,
            name=f"raised_leg_bend_{i}",
        )
    _add_block(body, "raised_foot_plate", 2, 1, PLATE_H, (-0.031, 0.0, 0.0848), pink, studs=True)

    # The full stepped neck and head live in the neck link so the body socket
    # can bend the complete S-shaped assembly.
    neck = model.part("neck")
    _add_block(neck, "neck_socket_plate", 2, 2, PLATE_H, (0.0, 0.0, PLATE_H / 2.0), pink)
    neck_x = (0.0, 0.0, 0.006, 0.012, 0.018, 0.018, 0.012, 0.006, 0.006)
    for i, x in enumerate(neck_x):
        _add_block(
            neck,
            f"neck_brick_{i}",
            1,
            2,
            BRICK_H,
            (x, 0.0, PLATE_H + BRICK_H * (i + 0.5)),
            pink if i % 3 else light_pink,
        )

    head_z = PLATE_H + BRICK_H * len(neck_x) + BRICK_H / 2.0
    _add_block(neck, "head_brick", 3, 2, BRICK_H, (0.014, 0.0, head_z), pink, studs=True)

    # Round side plates form expressive yellow-and-black eyes.
    head_half_y = _brick_size(2) / 2.0
    for side, suffix in ((1.0, "a"), (-1.0, "b")):
        eye_rot = -math.pi / 2.0 if side > 0 else math.pi / 2.0
        neck.visual(
            Cylinder(radius=STUD_D / 2.0, length=STUD_H),
            origin=Origin(
                xyz=(0.018, side * (head_half_y + STUD_H / 2.0), head_z + 0.0004),
                rpy=(eye_rot, 0.0, 0.0),
            ),
            material=yellow,
            name=f"eye_disc_{suffix}",
        )
        neck.visual(
            Cylinder(radius=0.00125, length=0.0010),
            origin=Origin(
                xyz=(0.018, side * (head_half_y + STUD_H + 0.0005), head_z + 0.0004),
                rpy=(eye_rot, 0.0, 0.0),
            ),
            material=black,
            name=f"eye_pupil_{suffix}",
        )

    beak_main = _wedge(0.024, _brick_size(2), 0.010)
    neck.visual(
        mesh_from_cadquery(beak_main, "beak_orange_slope"),
        origin=Origin(xyz=(0.0379, 0.0, head_z - 0.001), rpy=(0.0, 0.0, math.pi)),
        material=orange,
        name="beak_orange_slope",
    )
    beak_tip = _wedge(0.012, _brick_size(2), 0.012)
    neck.visual(
        mesh_from_cadquery(beak_tip, "beak_black_slope"),
        origin=Origin(xyz=(0.0559, 0.0, head_z - 0.006), rpy=(0.0, 0.0, math.pi)),
        material=black,
        name="beak_black_slope",
    )
    neck.visual(
        Box((0.003, 0.006, 0.004)),
        origin=Origin(xyz=(0.0502, 0.0, head_z - 0.004)),
        material=black,
        name="beak_hook_connector",
    )

    neck_joint = model.articulation(
        "neck_hinge",
        ArticulationType.REVOLUTE,
        parent=body,
        child=neck,
        origin=Origin(xyz=(0.016, 0.0, 0.1632)),
        axis=(0.0, 1.0, 0.0),
        motion_limits=MotionLimits(effort=2.0, velocity=2.0, lower=-0.35, upper=0.55),
        meta={"function": "positive motion bends the neck and head forward"},
    )

    # Mirrored side-mounted LEGO plate wings.  Their studs face outward and
    # the round hinge bricks sit directly against the body-side brick faces.
    for index, side in enumerate((1.0, -1.0)):
        wing = model.part(f"wing_{index}")
        wing.visual(
            Cylinder(radius=PLATE_H, length=_brick_size(2)),
            origin=Origin(xyz=(-0.004, 0.0, 0.0), rpy=(0.0, math.pi / 2.0, 0.0)),
            material=coral,
            name="hinge_round_brick",
        )
        wing.visual(
            Box((_brick_size(4), PLATE_H, _brick_size(2))),
            origin=Origin(xyz=(-0.004, side * PLATE_H / 2.0, -0.0080)),
            material=light_pink,
            name="wing_panel",
        )
        wing.visual(
            Box((_brick_size(3), PLATE_H, _brick_size(1))),
            origin=Origin(xyz=(-0.008, side * PLATE_H / 2.0, -0.0198)),
            material=pink,
            name="wing_lower_plate",
        )
        wing.visual(
            Box((_brick_size(2), PLATE_H, 0.0064)),
            origin=Origin(xyz=(-0.016, side * PLATE_H / 2.0, -0.0269)),
            material=coral,
            name="wing_feather_plate",
        )
        stud_rot = -math.pi / 2.0 if side > 0 else math.pi / 2.0
        for ix in range(4):
            for iz in range(2):
                wing.visual(
                    Cylinder(radius=STUD_D / 2.0, length=STUD_H),
                    origin=Origin(
                        xyz=(
                            -0.004 + (ix - 1.5) * PITCH,
                            side * (PLATE_H + STUD_H / 2.0),
                            -0.008 + (iz - 0.5) * PITCH,
                        ),
                        rpy=(stud_rot, 0.0, 0.0),
                    ),
                    material=light_pink,
                    name=f"wing_stud_{ix}_{iz}",
                )

        model.articulation(
            f"wing_hinge_{index}",
            ArticulationType.REVOLUTE,
            parent=body,
            child=wing,
            origin=Origin(xyz=(-0.004, side * 0.0151, 0.1540)),
            axis=(side, 0.0, 0.0),
            motion_limits=MotionLimits(effort=1.0, velocity=2.5, lower=0.0, upper=1.05),
            meta={"function": "positive motion raises and opens the wing"},
        )

    return model


def run_tests() -> TestReport:
    ctx = TestContext(object_model)

    body = object_model.get_part("body")
    neck = object_model.get_part("neck")
    wing_0 = object_model.get_part("wing_0")
    wing_1 = object_model.get_part("wing_1")
    neck_hinge = object_model.get_articulation("neck_hinge")
    wing_hinge_0 = object_model.get_articulation("wing_hinge_0")
    wing_hinge_1 = object_model.get_articulation("wing_hinge_1")

    ctx.check(
        "LEGO system dimensions",
        PITCH == 0.008
        and BRICK_H == 0.0096
        and PLATE_H == 0.0032
        and STUD_D == 0.0048
        and STUD_H == 0.0018,
        details="The model must preserve the requested LEGO pitch, layer heights, and stud size.",
    )
    ctx.check(
        "primary hinges are revolute",
        neck_hinge.articulation_type == ArticulationType.REVOLUTE
        and wing_hinge_0.articulation_type == ArticulationType.REVOLUTE
        and wing_hinge_1.articulation_type == ArticulationType.REVOLUTE,
        details="The neck and both wings must be separately hinged.",
    )

    # Exact seating checks prove that each articulated subassembly is carried by
    # the brick-built body rather than visually floating beside it.
    ctx.expect_contact(neck, body, contact_tol=0.00025, name="neck socket seats on body")
    ctx.expect_contact(wing_0, body, contact_tol=0.00025, name="wing 0 hinge meets body")
    ctx.expect_contact(wing_1, body, contact_tol=0.00025, name="wing 1 hinge meets body")

    def box_center(aabb):
        lo, hi = aabb
        return tuple((lo[i] + hi[i]) / 2.0 for i in range(3))

    closed_head = box_center(ctx.part_element_world_aabb(neck, elem="head_brick"))
    with ctx.pose({neck_hinge: 0.50}):
        bent_head = box_center(ctx.part_element_world_aabb(neck, elem="head_brick"))
    ctx.check(
        "neck bends head forward",
        bent_head[0] > closed_head[0] + 0.025,
        details=f"rest_head={closed_head}, bent_head={bent_head}",
    )

    closed_wing_0 = box_center(ctx.part_element_world_aabb(wing_0, elem="wing_panel"))
    closed_wing_1 = box_center(ctx.part_element_world_aabb(wing_1, elem="wing_panel"))
    with ctx.pose({wing_hinge_0: 0.90, wing_hinge_1: 0.90}):
        open_wing_0 = box_center(ctx.part_element_world_aabb(wing_0, elem="wing_panel"))
        open_wing_1 = box_center(ctx.part_element_world_aabb(wing_1, elem="wing_panel"))
    ctx.check(
        "wings open outward and upward",
        open_wing_0[1] > closed_wing_0[1] + 0.004
        and open_wing_1[1] < closed_wing_1[1] - 0.004
        and open_wing_0[2] > closed_wing_0[2] + 0.003
        and open_wing_1[2] > closed_wing_1[2] + 0.003,
        details=(
            f"closed=({closed_wing_0}, {closed_wing_1}), "
            f"open=({open_wing_0}, {open_wing_1})"
        ),
    )

    raised_foot = ctx.part_element_world_aabb(body, elem="raised_foot_plate")
    support_foot = ctx.part_element_world_aabb(body, elem="support_foot")
    ctx.check(
        "one leg is visibly raised",
        raised_foot[0][2] > support_foot[1][2] + 0.060,
        details=f"support_foot={support_foot}, raised_foot={raised_foot}",
    )

    return ctx.report()


object_model = build_object_model()
