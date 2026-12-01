from __future__ import annotations

from math import cos, pi, sin, sqrt

from sdk import (
    ArticulatedObject,
    ArticulationType,
    MeshGeometry,
    MotionLimits,
    MotionProperties,
    Origin,
    TestContext,
    TestReport,
    mesh_from_geometry,
)


def _normalize(v: tuple[float, float, float]) -> tuple[float, float, float]:
    length = sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / length, v[1] / length, v[2] / length)


def _cross(
    a: tuple[float, float, float], b: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _add_tapered_limb(
    geom: MeshGeometry,
    points: list[tuple[float, float, float]],
    radii: list[float],
    *,
    segments: int = 16,
    start_vertex: int | None = None,
) -> list[list[int]]:
    """Add one softly bent, tapered limb and return its ring indices."""
    rings: list[list[int]] = []
    first_regular = 0
    if start_vertex is not None:
        rings.append([start_vertex] * segments)
        first_regular = 1

    for i in range(first_regular, len(points)):
        if i == 0:
            tangent = _normalize(
                (
                    points[1][0] - points[0][0],
                    points[1][1] - points[0][1],
                    points[1][2] - points[0][2],
                )
            )
        elif i == len(points) - 1:
            tangent = _normalize(
                (
                    points[i][0] - points[i - 1][0],
                    points[i][1] - points[i - 1][1],
                    points[i][2] - points[i - 1][2],
                )
            )
        else:
            tangent = _normalize(
                (
                    points[i + 1][0] - points[i - 1][0],
                    points[i + 1][1] - points[i - 1][1],
                    points[i + 1][2] - points[i - 1][2],
                )
            )

        reference = (0.0, 0.0, 1.0)
        if abs(tangent[2]) > 0.93:
            reference = (0.0, 1.0, 0.0)
        side = _normalize(_cross(reference, tangent))
        up = _normalize(_cross(tangent, side))
        ring: list[int] = []
        for j in range(segments):
            a = 2.0 * pi * j / segments
            # Oak limbs are not lathe-smooth; this makes shallow bark lobes.
            rr = radii[i] * (1.0 + 0.045 * sin(5.0 * a + 0.8 * i))
            ring.append(
                geom.add_vertex(
                    points[i][0] + rr * (cos(a) * side[0] + sin(a) * up[0]),
                    points[i][1] + rr * (cos(a) * side[1] + sin(a) * up[1]),
                    points[i][2] + rr * (cos(a) * side[2] + sin(a) * up[2]),
                )
            )
        rings.append(ring)

    for i in range(len(rings) - 1):
        for j in range(segments):
            nj = (j + 1) % segments
            a, b = rings[i][j], rings[i][nj]
            c, d = rings[i + 1][nj], rings[i + 1][j]
            if a == b:
                geom.add_face(a, c, d)
            else:
                geom.add_face(a, b, c)
                geom.add_face(a, c, d)

    if start_vertex is None:
        center = geom.add_vertex(*points[0])
        for j in range(segments):
            geom.add_face(center, rings[0][(j + 1) % segments], rings[0][j])
    tip = geom.add_vertex(*points[-1])
    for j in range(segments):
        geom.add_face(rings[-1][j], rings[-1][(j + 1) % segments], tip)
    return rings


def _build_trunk() -> MeshGeometry:
    """A single connected, irregular loft with an integrated root flare."""
    geom = MeshGeometry()
    sections = [
        (0.00, 1.62, 1.00),
        (0.28, 1.42, 0.96),
        (0.72, 1.12, 0.92),
        (1.35, 0.94, 0.88),
        (2.35, 0.86, 0.82),
        (3.55, 0.81, 0.78),
        (4.70, 0.77, 0.74),
        (5.75, 0.73, 0.70),
        (6.75, 0.68, 0.66),
        (7.65, 0.60, 0.61),
        (8.55, 0.42, 0.48),
    ]
    segments = 32
    rings: list[list[int]] = []
    for i, (z, rx, ry) in enumerate(sections):
        cx = 0.10 * sin(0.72 * z) + 0.035 * sin(2.1 * z)
        cy = 0.07 * sin(0.53 * z + 0.7)
        ring: list[int] = []
        for j in range(segments):
            a = 2.0 * pi * j / segments
            # Strong radial fluting at ground level becomes finer bark higher up.
            flare = (0.20 * (1.0 - min(z / 1.45, 1.0))) * max(
                sin(7.0 * a + 0.3), -0.35
            )
            bark = 1.0 + 0.075 * sin(5.0 * a + 0.45 * i) + 0.035 * sin(
                11.0 * a - 0.25 * i
            )
            ring.append(
                geom.add_vertex(
                    cx + rx * (bark + flare) * cos(a),
                    cy + ry * (bark + flare) * sin(a),
                    z,
                )
            )
        rings.append(ring)

    for i in range(len(rings) - 1):
        for j in range(segments):
            nj = (j + 1) % segments
            geom.add_face(rings[i][j], rings[i][nj], rings[i + 1][nj])
            geom.add_face(rings[i][j], rings[i + 1][nj], rings[i + 1][j])
    bottom = geom.add_vertex(0.0, 0.0, 0.0)
    top = geom.add_vertex(0.0, 0.0, sections[-1][0])
    for j in range(segments):
        geom.add_face(bottom, rings[0][j], rings[0][(j + 1) % segments])
        geom.add_face(top, rings[-1][(j + 1) % segments], rings[-1][j])
    return geom


def _build_branch(variant: int) -> MeshGeometry:
    geom = MeshGeometry()
    side = 0.11 * sin(variant * 1.7)
    rise = 0.12 * cos(variant * 1.3)
    main_points = [
        (-0.18, 0.00, -0.03),
        (0.62, side, 0.31),
        (1.48, -0.10 - side, 0.73),
        (2.45, 0.13 + side, 1.11 + rise),
        (3.46, -0.08, 1.48 + rise),
        (4.52, 0.10 - side, 1.78 + rise),
        (5.18, 0.02, 1.91 + rise),
    ]
    main_radii = [0.42, 0.39, 0.34, 0.28, 0.21, 0.14, 0.080]
    rings = _add_tapered_limb(geom, main_points, main_radii, segments=18)

    # Two topologically connected secondary limbs disappear naturally into leaves.
    fork_a = rings[3][4]
    a0 = geom.vertices[fork_a]
    _add_tapered_limb(
        geom,
        [
            a0,
            (2.92, 0.78, 1.58 + rise),
            (3.66, 1.24, 1.98 + rise),
            (4.23, 1.52, 2.19 + rise),
        ],
        [0.01, 0.19, 0.12, 0.055],
        segments=12,
        start_vertex=fork_a,
    )
    fork_b = rings[4][13]
    b0 = geom.vertices[fork_b]
    _add_tapered_limb(
        geom,
        [
            b0,
            (3.83, -0.64, 1.85 + rise),
            (4.42, -1.08, 2.15 + rise),
            (4.78, -1.28, 2.31 + rise),
        ],
        [0.01, 0.15, 0.095, 0.048],
        segments=12,
        start_vertex=fork_b,
    )
    return geom


def _build_foliage(
    center: tuple[float, float, float],
    radii: tuple[float, float, float],
    seed: float,
) -> MeshGeometry:
    """One connected, deeply undulating crown mass rather than smooth spheres."""
    geom = MeshGeometry()
    nlon, nlat = 30, 14
    rings: list[list[int]] = []
    for ilat in range(1, nlat):
        phi = -pi / 2.0 + pi * ilat / nlat
        cp, sp = cos(phi), sin(phi)
        ring: list[int] = []
        for ilon in range(nlon):
            theta = 2.0 * pi * ilon / nlon
            lump = (
                1.0
                + 0.105 * sin(3.0 * theta + seed) * cos(2.0 * phi)
                + 0.065 * cos(5.0 * theta - 1.7 * phi + seed * 0.4)
                + 0.040 * sin(8.0 * theta + 3.0 * phi)
            )
            ring.append(
                geom.add_vertex(
                    center[0] + radii[0] * lump * cp * cos(theta),
                    center[1] + radii[1] * lump * cp * sin(theta),
                    center[2] + radii[2] * lump * sp,
                )
            )
        rings.append(ring)

    bottom = geom.add_vertex(center[0], center[1], center[2] - radii[2] * 0.94)
    top = geom.add_vertex(center[0], center[1], center[2] + radii[2] * 0.97)
    for j in range(nlon):
        nj = (j + 1) % nlon
        geom.add_face(bottom, rings[0][nj], rings[0][j])
        for i in range(len(rings) - 1):
            geom.add_face(rings[i][j], rings[i][nj], rings[i + 1][nj])
            geom.add_face(rings[i][j], rings[i + 1][nj], rings[i + 1][j])
        geom.add_face(rings[-1][j], rings[-1][nj], top)
    return geom


def build_object_model() -> ArticulatedObject:
    model = ArticulatedObject(name="mature_oak_tree")
    model.material("oak_bark", rgba=(0.24, 0.14, 0.075, 1.0))
    model.material("oak_bark_light", rgba=(0.31, 0.19, 0.095, 1.0))
    model.material("leaf_deep", rgba=(0.105, 0.29, 0.075, 1.0))
    model.material("leaf_mid", rgba=(0.16, 0.39, 0.095, 1.0))
    model.material("leaf_sunlit", rgba=(0.25, 0.47, 0.11, 1.0))

    trunk = model.part("trunk")
    trunk.visual(
        mesh_from_geometry(_build_trunk(), "gnarled_trunk"),
        material="oak_bark",
        name="trunk_wood",
    )
    # The compact upper crown fills the center without swallowing the branch lobes.
    trunk.visual(
        mesh_from_geometry(
            _build_foliage((0.04, 0.0, 10.18), (1.82, 1.72, 1.72), 2.4),
            "upper_crown",
        ),
        material="leaf_deep",
        name="upper_crown",
    )

    # Whorled at different elevations, as on a mature oak, so the heavy collars
    # and secondary limbs do not unrealistically pass through one another.
    joint_heights = (4.55, 5.25, 5.95, 6.65, 7.35, 8.05)
    for i, z in enumerate(joint_heights):
        azimuth = i * pi / 3.0 + 0.10
        # The center follows the trunk's gentle bend; radius is just inside bark.
        cx = 0.10 * sin(0.72 * z) + 0.035 * sin(2.1 * z)
        cy = 0.07 * sin(0.53 * z + 0.7)
        joint_radius = 0.77 - 0.070 * (z - 4.55)
        x = cx + joint_radius * cos(azimuth)
        y = cy + joint_radius * sin(azimuth)

        branch = model.part(f"branch_{i}")
        branch.visual(
            mesh_from_geometry(_build_branch(i), f"branch_{i}_wood"),
            material="oak_bark_light" if i % 2 else "oak_bark",
            name="branch_wood",
        )
        branch.visual(
            mesh_from_geometry(
                _build_foliage(
                    (4.34, 0.02, 2.15 + 0.10 * sin(i * 1.2)),
                    (2.72, 1.68, 1.43 + 0.08 * cos(i)),
                    0.8 + 1.37 * i,
                ),
                f"branch_{i}_foliage",
            ),
            material=("leaf_mid", "leaf_sunlit", "leaf_deep")[i % 3],
            name="foliage",
        )
        model.articulation(
            f"trunk_to_branch_{i}",
            ArticulationType.REVOLUTE,
            parent=trunk,
            child=branch,
            origin=Origin(xyz=(x, y, z), rpy=(0.0, 0.0, azimuth)),
            # A local tangential axis gives a restrained vertical wind sway.
            axis=(0.0, 1.0, 0.0),
            motion_limits=MotionLimits(
                lower=-0.105, upper=0.105, effort=1800.0, velocity=0.28
            ),
            motion_properties=MotionProperties(damping=85.0, friction=18.0),
        )
    return model


def run_tests() -> TestReport:
    ctx = TestContext(object_model)
    trunk = object_model.get_part("trunk")
    branches = [object_model.get_part(f"branch_{i}") for i in range(6)]
    joints = [
        object_model.get_articulation(f"trunk_to_branch_{i}") for i in range(6)
    ]

    ctx.check(
        "six independently swaying main branches",
        len(joints) == 6
        and all(j.articulation_type == ArticulationType.REVOLUTE for j in joints),
        details="Every main limb should have its own revolute attachment.",
    )

    trunk_box = ctx.part_world_aabb(trunk)
    ctx.check(
        "mature tree height",
        trunk_box is not None and trunk_box[1][2] - trunk_box[0][2] > 11.5,
        details=f"trunk/crown bounds={trunk_box}",
    )

    # Natural limbs grow continuously into the trunk.  Their short buried root
    # sections intentionally intersect only the bark mesh at the joint collar.
    for i, (branch, joint) in enumerate(zip(branches, joints)):
        ctx.allow_overlap(
            trunk,
            branch,
            elem_a="trunk_wood",
            elem_b="branch_wood",
            reason="The main limb base is naturally grown into the trunk collar.",
        )
        ctx.expect_contact(
            trunk,
            branch,
            elem_a="trunk_wood",
            elem_b="branch_wood",
            contact_tol=0.002,
            name=f"branch {i} is seated in trunk",
        )
        if i == 5:
            ctx.allow_overlap(
                trunk,
                branch,
                elem_a="upper_crown",
                elem_b="branch_wood",
                reason=(
                    "The highest woody limb passes through the dense central "
                    "leaf mass before emerging into its own canopy lobe."
                ),
            )
            ctx.expect_contact(
                trunk,
                branch,
                elem_a="upper_crown",
                elem_b="branch_wood",
                name="highest limb emerges through central foliage",
            )

        rest_box = ctx.part_world_aabb(branch)
        with ctx.pose({joint: 0.09}):
            swayed_box = ctx.part_world_aabb(branch)
        ctx.check(
            f"branch {i} visibly sways",
            rest_box is not None
            and swayed_box is not None
            and abs(swayed_box[1][2] - rest_box[1][2]) > 0.10,
            details=f"rest={rest_box}, swayed={swayed_box}",
        )

    overall_min_x = min(ctx.part_world_aabb(p)[0][0] for p in branches)
    overall_max_x = max(ctx.part_world_aabb(p)[1][0] for p in branches)
    overall_min_y = min(ctx.part_world_aabb(p)[0][1] for p in branches)
    overall_max_y = max(ctx.part_world_aabb(p)[1][1] for p in branches)
    ctx.check(
        "broad oak canopy spread",
        overall_max_x - overall_min_x > 13.0
        and overall_max_y - overall_min_y > 13.0,
        details=(
            f"spread x={overall_max_x - overall_min_x:.3f}, "
            f"y={overall_max_y - overall_min_y:.3f}"
        ),
    )

    return ctx.report()


object_model = build_object_model()
