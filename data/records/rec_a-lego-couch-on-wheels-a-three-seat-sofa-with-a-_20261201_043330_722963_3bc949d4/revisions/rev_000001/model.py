from __future__ import annotations

import math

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


# Genuine LEGO system dimensions, expressed in metres.
PITCH = 0.008
BRICK = 0.0096
PLATE = 0.0032
STUD_D = 0.0048
STUD_H = 0.0018


def _wedge_prism(width: float, depth: float, height: float) -> MeshGeometry:
    """A closed LEGO slope: low at -Y and a full-brick high edge at +Y."""
    x0, x1 = -width / 2.0, width / 2.0
    y0, y1 = -depth / 2.0, depth / 2.0
    z0, z1 = -height / 2.0, height / 2.0
    # The low edge still has a plate-thick nose, as on a molded slope brick.
    zn = z0 + PLATE
    vertices = [
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, zn), (x1, y0, zn), (x1, y1, z1), (x0, y1, z1),
    ]
    faces = [
        (0, 2, 1), (0, 3, 2),       # bottom
        (4, 5, 6), (4, 6, 7),       # sloping top
        (0, 1, 5), (0, 5, 4),       # low end
        (3, 7, 6), (3, 6, 2),       # high end
        (0, 4, 7), (0, 7, 3),       # side
        (1, 2, 6), (1, 6, 5),       # side
    ]
    return MeshGeometry(vertices=vertices, faces=faces)


def build_object_model() -> ArticulatedObject:
    model = ArticulatedObject(
        name="lego_three_seat_caster_sofa",
        meta={
            "stud_pitch_m": PITCH,
            "brick_height_m": BRICK,
            "plate_height_m": PLATE,
            "construction": "LEGO-style modular brick and plate assembly",
        },
    )

    red = model.material("lego_red", rgba=(0.86, 0.025, 0.035, 1.0))
    dark_red = model.material("lego_dark_red", rgba=(0.48, 0.02, 0.025, 1.0))
    blue = model.material("lego_blue", rgba=(0.02, 0.22, 0.72, 1.0))
    yellow = model.material("lego_yellow", rgba=(1.0, 0.72, 0.02, 1.0))
    green = model.material("lego_green", rgba=(0.02, 0.55, 0.18, 1.0))
    orange = model.material("lego_orange", rgba=(1.0, 0.30, 0.015, 1.0))
    light_gray = model.material("lego_light_gray", rgba=(0.66, 0.68, 0.70, 1.0))
    dark_gray = model.material("lego_dark_gray", rgba=(0.18, 0.20, 0.22, 1.0))
    black = model.material("lego_black", rgba=(0.018, 0.022, 0.025, 1.0))

    sofa = model.part("sofa")
    serial = 0

    def add_piece(
        part,
        name: str,
        nx: int,
        ny: int,
        height: float,
        xyz: tuple[float, float, float],
        material,
        *,
        studs: bool = True,
    ):
        """Add one rectangular LEGO brick/plate and its correctly pitched studs."""
        nonlocal serial
        serial += 1
        piece_name = f"{name}_{serial}"
        part.visual(
            Box((nx * PITCH, ny * PITCH, height)),
            origin=Origin(xyz=xyz),
            material=material,
            name=piece_name,
        )
        if studs:
            z = xyz[2] + height / 2.0 + STUD_H / 2.0
            for ix in range(nx):
                sx = xyz[0] + (ix - (nx - 1) / 2.0) * PITCH
                for iy in range(ny):
                    sy = xyz[1] + (iy - (ny - 1) / 2.0) * PITCH
                    part.visual(
                        Cylinder(radius=STUD_D / 2.0, length=STUD_H),
                        origin=Origin(xyz=(sx, sy, z)),
                        material=material,
                        name=f"{piece_name}_stud_{ix}_{iy}",
                    )
        return piece_name

    # Four large under-plates form a visibly tiled, rigid 32 x 14-stud chassis.
    for ix, x in enumerate((-8 * PITCH, 8 * PITCH)):
        for iy, y in enumerate((-3.5 * PITCH, 3.5 * PITCH)):
            add_piece(
                sofa, f"underplate_{ix}_{iy}", 16, 7, PLATE,
                (x, y, 0.052 + PLATE / 2.0),
                dark_red if (ix + iy) % 2 else red,
                studs=False,
            )

    # One-brick-high perimeter rails. Their front studs remain intentionally
    # visible, while rear studs are covered by the back-support deck.
    for i, x in enumerate((-12 * PITCH, -4 * PITCH, 4 * PITCH, 12 * PITCH)):
        add_piece(
            sofa, f"front_rail_{i}", 8, 2, BRICK,
            (x, -6 * PITCH, 0.0552 + BRICK / 2.0), red, studs=True,
        )
        add_piece(
            sofa, f"rear_rail_{i}", 8, 2, BRICK,
            (x, 6 * PITCH, 0.0552 + BRICK / 2.0), dark_red, studs=False,
        )

    # Hidden modular seating, arm, and back decks. These cover every rail and
    # make the sofa a buildable stack rather than a single monolithic block.
    add_piece(sofa, "seat_deck_0", 12, 8, PLATE,
              (-6 * PITCH, -PITCH, 0.0648 + PLATE / 2.0), red, studs=False)
    add_piece(sofa, "seat_deck_1", 12, 8, PLATE,
              (6 * PITCH, -PITCH, 0.0648 + PLATE / 2.0), red, studs=False)
    add_piece(sofa, "back_deck_0", 12, 4, PLATE,
              (-6 * PITCH, 5 * PITCH, 0.0648 + PLATE / 2.0), dark_red, studs=False)
    add_piece(sofa, "back_deck_1", 12, 4, PLATE,
              (6 * PITCH, 5 * PITCH, 0.0648 + PLATE / 2.0), dark_red, studs=False)
    add_piece(sofa, "arm_deck_0", 4, 12, PLATE,
              (-14 * PITCH, PITCH, 0.0648 + PLATE / 2.0), red, studs=False)
    add_piece(sofa, "arm_deck_1", 4, 12, PLATE,
              (14 * PITCH, PITCH, 0.0648 + PLATE / 2.0), red, studs=False)

    # Three separate eight-stud cushions. Each has a central studded brick and
    # molded front/rear slope bricks, so the seats look padded but remain LEGO.
    slope_mesh = mesh_from_geometry(
        _wedge_prism(8 * PITCH, 2 * PITCH, BRICK), "seat_cushion_slope"
    )
    cushion_materials = (blue, yellow, green)
    for i, (x, mat) in enumerate(zip((-8 * PITCH, 0.0, 8 * PITCH), cushion_materials)):
        sofa.visual(
            slope_mesh,
            origin=Origin(xyz=(x, -4 * PITCH, 0.0712 + BRICK / 2.0)),
            material=mat,
            name=f"seat_{i}_front_slope",
        )
        add_piece(
            sofa, f"seat_{i}_center", 8, 4, BRICK,
            (x, -PITCH, 0.0712 + BRICK / 2.0), mat, studs=True,
        )
        sofa.visual(
            slope_mesh,
            origin=Origin(
                xyz=(x, 2 * PITCH, 0.0712 + BRICK / 2.0),
                rpy=(0.0, 0.0, math.pi),
            ),
            material=mat,
            name=f"seat_{i}_rear_slope",
        )

    # Arms are three brick courses plus a studded cap plate. Splitting every
    # course into front and rear bricks leaves realistic LEGO bond lines.
    for side, x in enumerate((-14 * PITCH, 14 * PITCH)):
        for row in range(3):
            z = 0.068 + row * BRICK + BRICK / 2.0
            add_piece(sofa, f"arm_{side}_{row}_front", 4, 6, BRICK,
                      (x, -2 * PITCH, z), yellow if row != 1 else orange, studs=False)
            add_piece(sofa, f"arm_{side}_{row}_rear", 4, 6, BRICK,
                      (x, 4 * PITCH, z), yellow if row != 1 else orange, studs=False)
        add_piece(sofa, f"arm_{side}_cap", 4, 12, PLATE,
                  (x, PITCH, 0.0968 + PLATE / 2.0), yellow, studs=True)

    # Rear wall: three eight-stud panels, six interlocked brick courses, and a
    # continuous studded top cap. Colors echo the three seat positions.
    for row in range(6):
        z = 0.068 + row * BRICK + BRICK / 2.0
        for i, x in enumerate((-8 * PITCH, 0.0, 8 * PITCH)):
            mat = (red, dark_red)[(row + i) % 2]
            add_piece(sofa, f"back_wall_{row}_{i}", 8, 2, BRICK,
                      (x, 6 * PITCH, z), mat, studs=False)
    for i, x in enumerate((-8 * PITCH, 0.0, 8 * PITCH)):
        add_piece(sofa, f"back_top_{i}", 8, 2, PLATE,
                  (x, 6 * PITCH, 0.1256 + PLATE / 2.0), red, studs=True)

    # Three upright back cushions bridge the seat rear edge to the structural
    # wall. Their colored, studded caps keep every exposed horizontal top LEGO-like.
    for i, (x, mat) in enumerate(zip((-8 * PITCH, 0.0, 8 * PITCH), cushion_materials)):
        for row in range(4):
            add_piece(sofa, f"back_cushion_{i}_{row}", 8, 2, BRICK,
                      (x, 4 * PITCH, 0.0808 + row * BRICK + BRICK / 2.0),
                      mat, studs=False)
        add_piece(sofa, f"back_cushion_{i}_cap", 8, 2, PLATE,
                  (x, 4 * PITCH, 0.1192 + PLATE / 2.0), mat, studs=True)

    # Four independent swivel casters. The swivel frame sits at the underside
    # of the chassis; each child uses its joint frame as the center of rotation.
    caster_xy = (
        (-13 * PITCH, -5 * PITCH),
        (13 * PITCH, -5 * PITCH),
        (-13 * PITCH, 5 * PITCH),
        (13 * PITCH, 5 * PITCH),
    )
    for i, (x, y) in enumerate(caster_xy):
        caster = model.part(f"caster_{i}")
        caster.visual(
            Cylinder(radius=PITCH, length=PLATE),
            origin=Origin(xyz=(0.0, 0.0, -PLATE / 2.0)),
            material=light_gray,
            name="swivel_plate",
        )
        caster.visual(
            Cylinder(radius=PITCH / 2.0, length=0.0076),
            # Exactly bridges the underside of the round swivel plate to the
            # top of the fork cross-plate.
            origin=Origin(xyz=(0.0, 0.0, -0.0070)),
            material=dark_gray,
            name="round_stem",
        )
        caster.visual(
            Box((4 * PITCH, PITCH, PLATE)),
            origin=Origin(xyz=(0.0, 0.0, -0.0124)),
            material=light_gray,
            name="fork_cross_plate",
        )
        # Inner fork faces meet the 1.8 mm-high round hub bosses exactly,
        # creating a supported axle interface without tire penetration.
        for side, px in enumerate((-0.0094, 0.0094)):
            caster.visual(
                Box((PLATE, PITCH, 0.028)),
                origin=Origin(xyz=(px, 0.0, -0.0276)),
                material=light_gray,
                name=f"fork_leg_{side}",
            )

        swivel = model.articulation(
            f"swivel_{i}",
            ArticulationType.REVOLUTE,
            parent=sofa,
            child=caster,
            origin=Origin(xyz=(x, y, 0.052)),
            axis=(0.0, 0.0, 1.0),
            motion_limits=MotionLimits(
                effort=0.8, velocity=8.0, lower=-math.pi, upper=math.pi
            ),
            motion_properties=MotionProperties(damping=0.01, friction=0.01),
        )
        swivel.meta["function"] = "vertical caster swivel"

        wheel = model.part(f"wheel_{i}")
        wheel.visual(
            Cylinder(radius=0.015, length=0.012),
            origin=Origin(rpy=(0.0, math.pi / 2.0, 0.0)),
            material=black,
            name="round_wheel",
        )
        # Round LEGO plate bosses on both wheel faces.
        for side, px in enumerate((-0.0069, 0.0069)):
            wheel.visual(
                Cylinder(radius=0.0052, length=STUD_H),
                origin=Origin(
                    xyz=(px, 0.0, 0.0),
                    rpy=(0.0, math.pi / 2.0, 0.0),
                ),
                material=yellow,
                name=f"hub_cap_{side}",
            )
        axle = model.articulation(
            f"axle_{i}",
            ArticulationType.CONTINUOUS,
            parent=caster,
            child=wheel,
            origin=Origin(xyz=(0.0, 0.0, -0.037)),
            axis=(1.0, 0.0, 0.0),
            motion_limits=MotionLimits(effort=0.5, velocity=25.0),
            motion_properties=MotionProperties(damping=0.005, friction=0.004),
        )
        axle.meta["function"] = "free-spinning wheel axle"

    return model


def run_tests() -> TestReport:
    ctx = TestContext(object_model)
    sofa = object_model.get_part("sofa")

    ctx.check(
        "three colored seat cushions are modeled",
        all(
            any(v.name == f"seat_{i}_center_{12 + i}" or v.name.startswith(f"seat_{i}_center_")
                for v in sofa.visuals)
            for i in range(3)
        ),
        details="Expected one studded central brick for each of three seats.",
    )
    ctx.check(
        "four casters and four wheels",
        all(object_model.get_part(f"caster_{i}") and object_model.get_part(f"wheel_{i}")
            for i in range(4)),
    )

    for i in range(4):
        caster = object_model.get_part(f"caster_{i}")
        wheel = object_model.get_part(f"wheel_{i}")
        swivel = object_model.get_articulation(f"swivel_{i}")
        axle = object_model.get_articulation(f"axle_{i}")
        ctx.check(
            f"caster {i} has vertical bounded swivel",
            swivel.articulation_type == ArticulationType.REVOLUTE
            and tuple(swivel.axis) == (0.0, 0.0, 1.0)
            and swivel.motion_limits is not None
            and swivel.motion_limits.lower == -math.pi
            and swivel.motion_limits.upper == math.pi,
        )
        ctx.check(
            f"wheel {i} has continuous axle",
            axle.articulation_type == ArticulationType.CONTINUOUS
            and tuple(axle.axis) == (1.0, 0.0, 0.0),
        )
        ctx.expect_contact(
            caster, sofa, elem_a="swivel_plate", contact_tol=1e-6,
            name=f"caster {i} swivel plate seats against chassis",
        )
        ctx.expect_gap(
            sofa, wheel, axis="z", min_gap=0.020, max_gap=0.024,
            name=f"wheel {i} clears the sofa chassis",
        )

    # A quarter turn must visibly swap the long/short plan dimensions of every
    # caster fork, proving that all four vertical swivel joints really act.
    rest_dims = {}
    for i in range(4):
        bb = ctx.part_world_aabb(object_model.get_part(f"caster_{i}"))
        rest_dims[i] = None if bb is None else (bb[1][0] - bb[0][0], bb[1][1] - bb[0][1])
    with ctx.pose({f"swivel_{i}": math.pi / 2.0 for i in range(4)}):
        for i in range(4):
            bb = ctx.part_world_aabb(object_model.get_part(f"caster_{i}"))
            turned = None if bb is None else (bb[1][0] - bb[0][0], bb[1][1] - bb[0][1])
            rest = rest_dims[i]
            ctx.check(
                f"caster {i} turns through quarter revolution",
                rest is not None
                and turned is not None
                and abs(rest[0] - turned[1]) < 1e-5
                and abs(rest[1] - turned[0]) < 1e-5,
                details=f"rest={rest}, turned={turned}",
            )

    return ctx.report()


object_model = build_object_model()
