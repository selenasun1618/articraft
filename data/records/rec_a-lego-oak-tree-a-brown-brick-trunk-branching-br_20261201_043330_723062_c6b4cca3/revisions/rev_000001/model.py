from __future__ import annotations

from math import cos, pi, sin

from sdk import (
    ArticulatedObject,
    ArticulationType,
    Box,
    Cylinder,
    MeshGeometry,
    MotionLimits,
    MotionProperties,
    Origin,
    TestContext,
    TestReport,
    mesh_from_geometry,
)


# LEGO system dimensions, in metres.
PITCH = 0.008
BRICK = 0.0096
PLATE = 0.0032
STUD_RADIUS = 0.0024
STUD_HEIGHT = 0.0018


def _stud_grid(
    part,
    prefix: str,
    nx: int,
    ny: int,
    center: tuple[float, float, float],
    top_z: float,
    material: str,
    *,
    keep=None,
) -> None:
    """Add an exact 8 mm stud grid over an exposed LEGO top surface."""
    cx, cy, _ = center
    for ix in range(nx):
        x = cx + (ix - (nx - 1) / 2.0) * PITCH
        for iy in range(ny):
            y = cy + (iy - (ny - 1) / 2.0) * PITCH
            if keep is not None and not keep(x, y):
                continue
            part.visual(
                Cylinder(radius=STUD_RADIUS, length=STUD_HEIGHT),
                origin=Origin(xyz=(x, y, top_z + STUD_HEIGHT / 2.0)),
                material=material,
                name=f"{prefix}_stud_{ix}_{iy}",
            )


def _brick_body(
    part,
    name: str,
    nx: int,
    ny: int,
    height: float,
    center: tuple[float, float, float],
    material: str,
    *,
    studs: bool = False,
    stud_keep=None,
) -> None:
    """Add a rectangular LEGO brick or plate body, optionally with exposed studs."""
    part.visual(
        Box((nx * PITCH, ny * PITCH, height)),
        origin=Origin(xyz=center),
        material=material,
        name=name,
    )
    if studs:
        _stud_grid(
            part,
            name,
            nx,
            ny,
            center,
            center[2] + height / 2.0,
            material,
            keep=stud_keep,
        )


def _wedge_geometry(dx: float, dy: float, dz: float) -> MeshGeometry:
    """Triangular-prism LEGO slope, with its high end at local x=0."""
    g = MeshGeometry()
    points = (
        (0.0, -dy / 2.0, 0.0),
        (dx, -dy / 2.0, 0.0),
        (0.0, -dy / 2.0, dz),
        (0.0, dy / 2.0, 0.0),
        (dx, dy / 2.0, 0.0),
        (0.0, dy / 2.0, dz),
    )
    ids = [g.add_vertex(*p) for p in points]
    for face in (
        (0, 1, 2),
        (3, 5, 4),
        (0, 3, 4),
        (0, 4, 1),
        (0, 2, 5),
        (0, 5, 3),
        (1, 4, 5),
        (1, 5, 2),
    ):
        g.add_face(ids[face[0]], ids[face[1]], ids[face[2]])
    return g


def _add_branch(
    model: ArticulatedObject,
    trunk,
    index: int,
    angle: float,
    joint_z: float,
    slope_mesh,
) -> None:
    """Create one radial limb and its attached leaf-brick canopy."""
    branch = model.part(f"branch_{index}")

    # A sideways 2-stud round brick is the visible LEGO hinge barrel.
    branch.visual(
        Cylinder(radius=PITCH, length=2 * PITCH),
        origin=Origin(rpy=(pi / 2.0, 0.0, 0.0)),
        material="reddish_brown",
        name="hinge_round",
    )

    # The limb is deliberately stepped one brick at a time, like a real build.
    branch.visual(
        Box((4 * PITCH, 2 * PITCH, BRICK)),
        origin=Origin(xyz=(3 * PITCH, 0.0, 0.0)),
        material="reddish_brown",
        name="limb_inner",
    )
    branch.visual(
        Box((4 * PITCH, 2 * PITCH, BRICK)),
        origin=Origin(xyz=(7 * PITCH, 0.0, BRICK / 2.0)),
        material="dark_brown",
        name="limb_outer",
    )
    branch.visual(
        slope_mesh,
        origin=Origin(xyz=(9 * PITCH, 0.0, 0.0)),
        material="reddish_brown",
        name="limb_slope",
    )

    # A broad 8x6 green plate ties the foliage into one buildable assembly.
    _brick_body(
        branch,
        "leaf_plate",
        8,
        6,
        PLATE,
        (8 * PITCH, 0.0, BRICK + PLATE / 2.0),
        "bright_green",
    )

    green_a = "bright_green" if index % 2 == 0 else "dark_green"
    green_b = "yellow_green" if index % 2 == 0 else "bright_green"
    _brick_body(
        branch,
        "leaf_brick_inner",
        4,
        4,
        BRICK,
        (6 * PITCH, 0.0, BRICK + PLATE + BRICK / 2.0),
        green_a,
        studs=True,
    )
    _brick_body(
        branch,
        "leaf_brick_outer",
        4,
        4,
        BRICK,
        (10 * PITCH, 0.0, BRICK + PLATE + BRICK / 2.0),
        green_b,
        studs=True,
    )

    # The two exposed rows of the underlying plate retain their own studs.
    plate_top = BRICK + PLATE
    for ix in range(8):
        x = (4.5 + ix) * PITCH
        for row, y in enumerate((-2.5 * PITCH, 2.5 * PITCH)):
            branch.visual(
                Cylinder(radius=STUD_RADIUS, length=STUD_HEIGHT),
                origin=Origin(xyz=(x, y, plate_top + STUD_HEIGHT / 2.0)),
                material="bright_green",
                name=f"leaf_plate_stud_{ix}_{row}",
            )

    model.articulation(
        f"trunk_to_branch_{index}",
        ArticulationType.REVOLUTE,
        parent=trunk,
        child=branch,
        origin=Origin(
            xyz=(3 * PITCH * cos(angle), 3 * PITCH * sin(angle), joint_z),
            rpy=(0.0, 0.0, angle),
        ),
        # In every rotated branch frame, positive motion lifts the radial tip.
        axis=(0.0, -1.0, 0.0),
        motion_limits=MotionLimits(
            effort=2.0,
            velocity=1.4,
            lower=-0.20,
            upper=0.20,
        ),
        motion_properties=MotionProperties(damping=0.08, friction=0.03),
    )


def build_object_model() -> ArticulatedObject:
    model = ArticulatedObject(
        name="lego_oak_tree",
        meta={
            "description": "Buildable LEGO-style oak tree on a studded baseplate",
            "stud_pitch_m": PITCH,
        },
    )

    model.material("base_green", rgba=(0.08, 0.52, 0.16, 1.0))
    model.material("reddish_brown", rgba=(0.46, 0.20, 0.08, 1.0))
    model.material("dark_brown", rgba=(0.24, 0.10, 0.045, 1.0))
    model.material("bright_green", rgba=(0.12, 0.66, 0.20, 1.0))
    model.material("dark_green", rgba=(0.02, 0.34, 0.12, 1.0))
    model.material("yellow_green", rgba=(0.48, 0.76, 0.10, 1.0))

    trunk = model.part("trunk")

    # 16x16 baseplate. The studless central 6x6 footprint is occupied by the
    # tree's root plate; every remaining exposed top location carries a stud.
    _brick_body(
        trunk,
        "baseplate",
        16,
        16,
        PLATE,
        (0.0, 0.0, PLATE / 2.0),
        "base_green",
        studs=True,
        stud_keep=lambda x, y: not (
            abs(x) < 3 * PITCH and abs(y) < 3 * PITCH
        ),
    )

    _brick_body(
        trunk,
        "root_plate",
        6,
        6,
        PLATE,
        (0.0, 0.0, PLATE + PLATE / 2.0),
        "reddish_brown",
        studs=True,
        stud_keep=lambda x, y: abs(x) > 2 * PITCH or abs(y) > 2 * PITCH,
    )

    # Six full 4x4 bricks create the stout lower trunk.
    lower_base = 2 * PLATE
    for layer in range(6):
        material = "reddish_brown" if layer % 3 else "dark_brown"
        _brick_body(
            trunk,
            f"lower_trunk_{layer}",
            4,
            4,
            BRICK,
            (0.0, 0.0, lower_base + (layer + 0.5) * BRICK),
            material,
            studs=layer == 5,
            stud_keep=(
                (lambda x, y: abs(x) > PITCH or abs(y) > PITCH)
                if layer == 5
                else None
            ),
        )

    # The upper trunk narrows to 2x2 modules. One 2x2 round brick breaks up
    # the silhouette while keeping the build strictly on the LEGO grid.
    upper_base = lower_base + 6 * BRICK
    for layer in range(14):
        z = upper_base + (layer + 0.5) * BRICK
        material = "dark_brown" if layer in (2, 7, 11) else "reddish_brown"
        if layer == 5:
            trunk.visual(
                Cylinder(radius=PITCH, length=BRICK),
                origin=Origin(xyz=(0.0, 0.0, z)),
                material=material,
                name="upper_round_brick",
            )
        else:
            _brick_body(
                trunk,
                f"upper_trunk_{layer}",
                2,
                2,
                BRICK,
                (0.0, 0.0, z),
                material,
            )

    branch_angles = (0.0, pi, pi / 2.0, -pi / 2.0)
    branch_heights = (0.132, 0.1512, 0.1704, 0.1848)

    # Each radial mount is a separate brown side brick tied to the 2x2 trunk.
    # Its outer face is tangent to the child round brick, forming a clean hinge.
    for index, (angle, joint_z) in enumerate(zip(branch_angles, branch_heights)):
        trunk.visual(
            Box((PITCH, 2 * PITCH, BRICK)),
            origin=Origin(
                xyz=(
                    1.5 * PITCH * cos(angle),
                    1.5 * PITCH * sin(angle),
                    joint_z,
                ),
                rpy=(0.0, 0.0, angle),
            ),
            material="dark_brown",
            name=f"branch_mount_{index}",
        )

    trunk_top = upper_base + 14 * BRICK

    # Central 10x10 leaf plate and plus-shaped crown lock directly onto the
    # trunk. Corner studs remain visible around the crown bricks.
    _brick_body(
        trunk,
        "crown_plate",
        10,
        10,
        PLATE,
        (0.0, 0.0, trunk_top + PLATE / 2.0),
        "dark_green",
        studs=True,
        stud_keep=lambda x, y: abs(x) > 2 * PITCH and abs(y) > 2 * PITCH,
    )
    crown_z = trunk_top + PLATE + BRICK / 2.0
    crown_specs = (
        ("crown_center", 4, 4, (0.0, 0.0), "bright_green"),
        ("crown_east", 3, 4, (3.5 * PITCH, 0.0), "yellow_green"),
        ("crown_west", 3, 4, (-3.5 * PITCH, 0.0), "dark_green"),
        ("crown_north", 4, 3, (0.0, 3.5 * PITCH), "bright_green"),
        ("crown_south", 4, 3, (0.0, -3.5 * PITCH), "yellow_green"),
    )
    for name, nx, ny, (x, y), material in crown_specs:
        _brick_body(
            trunk,
            name,
            nx,
            ny,
            BRICK,
            (x, y, crown_z),
            material,
            studs=True,
        )

    slope_mesh = mesh_from_geometry(
        _wedge_geometry(3 * PITCH, 2 * PITCH, BRICK),
        "lego_branch_slope",
    )
    for index, (angle, joint_z) in enumerate(zip(branch_angles, branch_heights)):
        _add_branch(model, trunk, index, angle, joint_z, slope_mesh)

    return model


def run_tests() -> TestReport:
    ctx = TestContext(object_model)
    trunk = object_model.get_part("trunk")

    ctx.check(
        "four independently articulated main branches",
        len(object_model.parts) == 5
        and len(object_model.articulations) == 4
        and all(
            joint.articulation_type == ArticulationType.REVOLUTE
            for joint in object_model.articulations
        ),
        details=(
            f"parts={len(object_model.parts)}, "
            f"joints={len(object_model.articulations)}"
        ),
    )

    trunk_bounds = ctx.part_world_aabb(trunk)
    ctx.check(
        "baseplate follows sixteen-stud LEGO pitch",
        trunk_bounds is not None
        and abs((trunk_bounds[1][0] - trunk_bounds[0][0]) - 16 * PITCH) < 1e-7
        and abs((trunk_bounds[1][1] - trunk_bounds[0][1]) - 16 * PITCH) < 1e-7,
        details=f"trunk/base bounds={trunk_bounds}",
    )

    for index in range(4):
        branch = object_model.get_part(f"branch_{index}")
        joint = object_model.get_articulation(f"trunk_to_branch_{index}")

        ctx.expect_contact(
            branch,
            trunk,
            elem_a="hinge_round",
            elem_b=f"branch_mount_{index}",
            contact_tol=2e-6,
            name=f"branch {index} round brick seats on trunk mount",
        )
        ctx.expect_contact(
            branch,
            branch,
            elem_a="limb_outer",
            elem_b="leaf_plate",
            contact_tol=1e-7,
            name=f"branch {index} leaf plate is supported by limb",
        )

        limits = joint.motion_limits
        ctx.check(
            f"branch {index} has realistic sway limits",
            limits is not None
            and limits.lower is not None
            and limits.upper is not None
            and abs(limits.lower + 0.20) < 1e-9
            and abs(limits.upper - 0.20) < 1e-9,
            details=f"limits={limits}",
        )

        rest = ctx.part_element_world_aabb(branch, elem="leaf_plate")
        with ctx.pose({joint: 0.20}):
            raised = ctx.part_element_world_aabb(branch, elem="leaf_plate")
        rest_z = None if rest is None else (rest[0][2] + rest[1][2]) / 2.0
        raised_z = (
            None if raised is None else (raised[0][2] + raised[1][2]) / 2.0
        )
        ctx.check(
            f"branch {index} positive sway lifts foliage",
            rest_z is not None
            and raised_z is not None
            and raised_z > rest_z + 0.005,
            details=f"rest_z={rest_z}, raised_z={raised_z}",
        )

    return ctx.report()


object_model = build_object_model()
