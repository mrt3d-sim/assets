"""Parts that must look real from near by with few triangles, for ratangga.py and props.py (glTF frame, metres).

Every corner of a face has a normal of its own. A strip of faces between two flat ones, each of its edges with the normal of the
flat face beside it, shows as a round edge, and the round edge has no point more than the sharp one. `Drawing` is a plan in the
two coordinates of a surface (outline, holes, paint, seams); it is cut into triangles along its lines and laid on that surface,
plane or curved, whose own normals it keeps.
"""

import math
from collections.abc import Callable, Iterable, Sequence

import bpy
from mathutils.geometry import delaunay_2d_cdt

import compat
from common import link, to_blender

V2 = tuple[float, float]
V3 = tuple[float, float, float]
Corner = tuple[V3, V3]  # place, normal
Edge = tuple[V2, V2]  # point of an outline, its normal
Surface = Callable[[float, float], Corner]


def add(a: V3, b: V3, k: float = 1.0) -> V3:
    return (a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2])


def unit(v: Sequence[float]) -> tuple[float, ...]:
    length = math.sqrt(sum(c * c for c in v))
    return tuple(c / length for c in v) if length > 1e-12 else tuple(v)


def cross(a: V3, b: V3) -> V3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


class Solid:
    """Faces with a normal at each corner and a tag each: the token of a material, or a colour in a mesh of one material."""

    def __init__(self) -> None:
        self.faces: list[tuple[list[Corner], str]] = []

    def face(self, corners: Iterable[Corner], tag: str) -> None:
        """Its front is where its normals point; corners on one place fall together, and what has no area left goes."""
        out: list[Corner] = []
        for p, n in corners:
            if not out or math.dist(p, out[-1][0]) > 1e-6:
                out.append((p, n))
        while len(out) > 1 and math.dist(out[0][0], out[-1][0]) <= 1e-6:
            out.pop()
        if len(out) < 3:
            return
        area = (0.0, 0.0, 0.0)
        for (a, _), (b, _) in zip(out[1:], out[2:]):
            area = add(area, cross(add(a, out[0][0], -1), add(b, out[0][0], -1)))
        if math.hypot(*area) < 1e-10:
            return
        front = sum(sum(x * y for x, y in zip(area, n)) for _, n in out) >= 0
        self.faces.append((out if front else out[::-1], tag))

    def only(self, tag: str) -> "Solid":
        """The faces with this tag, for a mesh of their own."""
        out = Solid()
        out.faces = [face for face in self.faces if face[1] == tag]
        return out

    def strip(self, a: Sequence[Corner], b: Sequence[Corner], tag: str, closed: bool = False) -> None:
        """Faces between two rows of the same number of corners."""
        n = len(a)
        for i in range(n if closed else n - 1):
            j = (i + 1) % n
            self.face((a[i], a[j], b[j], b[i]), tag)

    def extend(self, other: "Solid", move: V3 = (0.0, 0.0, 0.0), turn: Callable[[V3], V3] | None = None) -> None:
        """`turn` may mirror: the front of every face follows its normals."""
        spin = turn or (lambda v: v)
        for corners, tag in other.faces:
            self.face([(add(spin(p), move), spin(n)) for p, n in corners], tag)


def tint_by_mesh(mat: bpy.types.Material) -> bpy.types.Material:
    """Colour and opacity of the material times the `Color` attribute of the mesh (exported as COLOR_0): white leaves it as it is.
    Not in compat.py, which is a source of the shell: a newer one starts a bake."""
    nodes, links, sockets = mat.node_tree.nodes, mat.node_tree.links, compat.principled_bsdf(mat).inputs
    mix, colour = nodes.new("ShaderNodeMix"), nodes.new("ShaderNodeVertexColor")
    mix.data_type, mix.blend_type, colour.layer_name = "RGBA", "MULTIPLY", "Color"
    a, b = (s for s in mix.inputs if s.type == "RGBA")
    mix.inputs[0].default_value, a.default_value = 1.0, sockets["Base Color"].default_value
    links.new(colour.outputs["Color"], b)
    links.new(next(s for s in mix.outputs if s.type == "RGBA"), sockets["Base Color"])
    if sockets["Alpha"].default_value < 1:
        thin = nodes.new("ShaderNodeMath")
        thin.operation, thin.inputs[1].default_value = "MULTIPLY", sockets["Alpha"].default_value
        links.new(colour.outputs["Alpha"], thin.inputs[0])
        links.new(thin.outputs[0], sockets["Alpha"])
    return mat


def add_solid(name: str, solid: Solid, mats: dict[str, bpy.types.Material], parent: bpy.types.Object, colours: dict[str, tuple[float, ...]] | None = None) -> bpy.types.Object:
    """One mesh: a primitive for each material, in the order of `mats`; the extras name the first two, as in common.add_mesh_object. With
    `colours` (and opacity, if it has one) it has COLOR_0 by tag, and a tag without a material of its own takes the first one, or that before its `|`."""
    points: dict[V3, int] = {}
    faces, slots, normals = [], [], []
    first = next(iter(mats))
    owner = {tag: tag if tag in mats or not colours else tag.split("|")[0] if "|" in tag else first for _, tag in solid.faces}
    used = set(owner.values())
    tokens = [token for token in mats if token in used]
    for corners, tag in solid.faces:
        faces.append(tuple(points.setdefault(to_blender(p), len(points)) for p, _ in corners))
        slots.append(tokens.index(owner[tag]))
        normals.extend(to_blender(unit(n)) for _, n in corners)  # type: ignore[arg-type]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(list(points), [], faces)
    if len(mesh.polygons) != len(faces):
        raise RuntimeError(f"{name}: {len(faces) - len(mesh.polygons)} faces lost")
    for token in tokens:
        mesh.materials.append(mats[token])
    mesh.polygons.foreach_set("material_index", slots)
    if colours:
        layer = mesh.color_attributes.new(name="Color", type="FLOAT_COLOR", domain="CORNER")
        layer.data.foreach_set("color", [c for corners, tag in solid.faces for _ in corners for c in (*colours.get(tag, (1.0, 1.0, 1.0)), 1.0)[:4]])
    mesh.shade_smooth()
    mesh.normals_split_custom_set(normals)
    mesh.update()
    obj = link(bpy.data.objects.new(name, mesh), parent)
    for key, token in zip(("materialToken", "decalToken"), tokens):
        obj[key] = mats[token].name
    return obj


# ---------- outlines ----------


def rounded(points: Sequence[V2], radius: float | Sequence[float], n: int | Sequence[int] = 1, closed: bool = True) -> list[Edge]:
    """The polygon (or open line) `points`, counter-clockwise, with round corners of `n` steps each. Every corner gives n + 1 points
    whose normals turn from the edge before it to the edge after it, so an edge between two of them is flat."""
    count = len(points)
    radii = [radius] * count if isinstance(radius, (int, float)) else list(radius)
    steps = [n] * count if isinstance(n, int) else list(n)
    way = [unit((points[(i + 1) % count][0] - p[0], points[(i + 1) % count][1] - p[1])) for i, p in enumerate(points)]
    out: list[Edge] = []
    for i, p in enumerate(points):
        d0, d1 = way[i - 1], way[i]
        if not closed and i in (0, count - 1):
            d = d1 if i == 0 else d0
            out.append((p, (d[1], -d[0])))
            continue
        turn = math.atan2(d0[0] * d1[1] - d0[1] * d1[0], d0[0] * d1[0] + d0[1] * d1[1])
        if abs(turn) < 1e-9:
            continue
        cut = radii[i] * math.tan(abs(turn) / 2)
        side = 1 if turn > 0 else -1
        a0 = math.atan2(-d0[0], d0[1])
        centre = (p[0] - cut * d0[0] - side * radii[i] * d0[1], p[1] - cut * d0[1] + side * radii[i] * d0[0])
        for k in range(steps[i] + 1):
            a = a0 + turn * k / steps[i]
            normal = (math.cos(a), math.sin(a))
            out.append(((centre[0] + side * radii[i] * normal[0], centre[1] + side * radii[i] * normal[1]), normal))
    return out


def corners(points: Sequence[V2]) -> list[Edge]:
    """The counter-clockwise polygon with sharp corners: every edge lies between two points of its own, with its normal."""
    out: list[Edge] = []
    for a, b in zip(points, [*points[1:], points[0]]):
        d = unit((b[0] - a[0], b[1] - a[1]))
        out.extend(((a, (d[1], -d[0])), (b, (d[1], -d[0]))))
    return out


def rect(u0: float, u1: float, v0: float, v1: float) -> list[V2]:
    return [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]


def circle(u: float, v: float, r: float, n: int) -> list[Edge]:
    """Round all the way: one normal at each point, no flat between."""
    turns = [2 * math.pi * k / n for k in range(n)]
    return [((u + r * math.cos(a), v + r * math.sin(a)), (math.cos(a), math.sin(a))) for a in turns]


def places(edges: Sequence[Edge]) -> list[V2]:
    """The points of an outline alone, each once."""
    out: list[V2] = []
    for p, _ in edges:
        if not out or math.dist(p, out[-1]) > 1e-6:
            out.append(p)
    return out[:-1] if len(out) > 1 and math.dist(out[0], out[-1]) <= 1e-6 else out


def smooth(points: Sequence[V2], n: int) -> list[V2]:
    """A soft curve through all the points, n steps from each to the next (Catmull-Rom)."""
    line = [points[0], *points, points[-1]]
    out: list[V2] = []
    for a, b, c, e in zip(line, line[1:], line[2:], line[3:]):
        for k in range(n):
            t = k / n
            out.append(tuple(b[i] + t / 2 * (c[i] - a[i] + t * (2 * a[i] - 5 * b[i] + 4 * c[i] - e[i] + t * (3 * (b[i] - c[i]) + e[i] - a[i]))) for i in (0, 1)))  # type: ignore[arg-type]
    return [*out, points[-1]]


def left_turning(points: Sequence[V2]) -> list[V2]:
    """The polygon counter-clockwise, as `rounded`, `shrink` and `rim` need it."""
    area = sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(points, [*points[1:], points[0]]))
    return list(points) if area > 0 else list(reversed(points))


def shrink(points: Sequence[V2], by: float) -> list[V2]:
    """A counter-clockwise polygon with every edge moved inwards."""
    n = len(points)
    out = []
    for i, p in enumerate(points):
        a, b = points[i - 1], points[(i + 1) % n]
        d0, d1 = unit((p[0] - a[0], p[1] - a[1])), unit((b[0] - p[0], b[1] - p[1]))
        k = by / max(1 + d0[0] * d1[0] + d0[1] * d1[1], 0.2)
        out.append((p[0] - k * (d0[1] + d1[1]), p[1] + k * (d0[0] + d1[0])))
    return out


def inside(p: V2, polygon: Sequence[V2]) -> bool:
    hit = False
    for (x0, y0), (x1, y1) in zip(polygon, [*polygon[1:], polygon[0]]):
        if (y0 > p[1]) != (y1 > p[1]) and p[0] < (x1 - x0) * (p[1] - y0) / (y1 - y0) + x0:
            hit = not hit
    return hit


def to_line(p: V2, a: V2, b: V2) -> float:
    d = (b[0] - a[0], b[1] - a[1])
    long = d[0] ** 2 + d[1] ** 2
    k = max(0.0, min(1.0, ((p[0] - a[0]) * d[0] + (p[1] - a[1]) * d[1]) / long)) if long else 0.0
    return math.dist(p, (a[0] + k * d[0], a[1] + k * d[1]))


# ---------- solids ----------


def rounded_box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float, r: float, tag: str, leave: str = "") -> Solid:
    """Box with round edges: 24 points, as a sharp one has. `leave` names sides that nobody sees ("y0 x1"); the others reach full to them."""
    ends = ((x0, x1), (y0, y1), (z0, z1))
    gone = {("xyz".index(s[0]), int(s[1])) for s in leave.split()}

    def at(corner: tuple[int, int, int], axis: int) -> Corner:
        place = [ends[k][corner[k]] + (0.0 if k == axis or (k, corner[k]) in gone else (r if corner[k] == 0 else -r)) for k in range(3)]
        return tuple(place), tuple((1.0 if corner[k] else -1.0) if k == axis else 0.0 for k in range(3))  # type: ignore[return-value]

    out = Solid()
    for axis in range(3):
        j, k = (axis + 1) % 3, (axis + 2) % 3
        for side in (0, 1):
            if (axis, side) in gone:
                continue
            ring = []
            for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
                corner = [0, 0, 0]
                corner[axis], corner[j], corner[k] = side, a, b
                ring.append(at(tuple(corner), axis))  # type: ignore[arg-type]
            out.face(ring, tag)
            if r <= 0:
                continue
            for other in (0, 1):
                if (j, other) in gone:
                    continue
                pair = []
                for b in (0, 1):
                    corner = [0, 0, 0]
                    corner[axis], corner[j], corner[k] = side, other, b
                    pair.append(tuple(corner))
                out.face((at(pair[0], axis), at(pair[1], axis), at(pair[1], j), at(pair[0], j)), tag)  # type: ignore[arg-type]
    if r > 0:
        for corner in ((a, b, c) for a in (0, 1) for b in (0, 1) for c in (0, 1)):
            if not any((k, corner[k]) in gone for k in range(3)):
                out.face([at(corner, k) for k in range(3)], tag)
    return out


def prism(outline: Sequence[Edge], axes: str, a: float, b: float, tag: str, ends: float = 0.0, caps: tuple[bool | None, bool | None] = (True, True), tags: Sequence[str | None] = ()) -> Solid:
    """The outline drawn out from a to b. `axes`: which axis its first and second coordinate and the way out lie on, as "zyx".
    `ends` rounds the edges of the caps; the corners of the outline must then be at least as round. A cap of None has its round edge and no
    face, for a drawing to lie there; so has a side whose tag in `tags` (one for each edge of the outline) is None."""
    iu, iv, iw = ("xyz".index(c) for c in axes)

    def at(p: V2, w: float, n: V2, nw: float) -> Corner:
        place, normal = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
        place[iu], place[iv], place[iw] = p[0], p[1], w
        normal[iu], normal[iv], normal[iw] = n[0], n[1], nw
        return tuple(place), tuple(normal)  # type: ignore[return-value]

    out = Solid()
    low, high = a + (ends if caps[0] is not False else 0.0), b - (ends if caps[1] is not False else 0.0)
    rows = [[at(p, w, n, 0.0) for p, n in outline] for w in (low, high)]
    count = len(outline)

    def around(one: list[Corner], two: list[Corner], drawn: bool) -> None:
        for i in range(count):
            own = tags[i] if tags else tag
            if own or not drawn:
                out.strip([one[i], one[(i + 1) % count]], [two[i], two[(i + 1) % count]], own or tag)

    around(rows[0], rows[1], True)
    for w, row, facing, closed in ((a, rows[0], -1.0, caps[0]), (b, rows[1], 1.0, caps[1])):
        if closed is not False:
            cap = [at((p[0] - ends * n[0], p[1] - ends * n[1]), w, (0.0, 0.0), facing) for p, n in outline]
            if ends:
                around(row, cap, False)
            if closed:
                out.face(cap, tag)
    return out


def lathe(profile: Sequence[Edge], centre: V3, axis: str, n: int, tag: str) -> Solid:
    """`profile` of (radius, distance along the axis) with its normals, turned round the axis through `centre`."""
    iw = "xyz".index(axis)
    iu, iv = (iw + 1) % 3, (iw + 2) % 3
    out = Solid()

    def row(p: V2, normal: V2) -> list[Corner]:
        corners = []
        for k in range(n):
            a = 2 * math.pi * k / n
            place, facing = list(centre), [0.0, 0.0, 0.0]
            place[iu] += p[0] * math.cos(a)
            place[iv] += p[0] * math.sin(a)
            place[iw] += p[1]
            facing[iu], facing[iv], facing[iw] = normal[0] * math.cos(a), normal[0] * math.sin(a), normal[1]
            corners.append((tuple(place), tuple(facing)))
        return corners  # type: ignore[return-value]

    rows = [row(p, normal) for p, normal in profile]
    for (p, _), (q, _), one, two in zip(profile, profile[1:], rows, rows[1:]):
        if math.dist(p, q) < 1e-9:
            continue
        if q[0] < 1e-9:
            out.face(one, tag)  # flat to the middle: one face, not a fan
        elif p[0] < 1e-9:
            out.face(two, tag)
        else:
            out.strip(one, two, tag, closed=True)
    return out


def tube(path: Sequence[V3], r: float, n: int, tag: str, caps: bool = True) -> Solid:
    """Round bar along `path`, mitred where it bends."""
    ways = [unit(add(b, a, -1)) for a, b in zip(path, path[1:])]
    out = Solid()
    side = unit(cross((0.0, 1.0, 0.0) if abs(ways[0][1]) < 0.9 else (1.0, 0.0, 0.0), ways[0]))  # type: ignore[arg-type]
    up = cross(ways[0], side)  # type: ignore[arg-type]
    angles = [2 * math.pi * k / n for k in range(n)]
    ring = [add((side[0] * math.cos(a), side[1] * math.cos(a), side[2] * math.cos(a)), up, math.sin(a)) for a in angles]
    rows = [[(add(path[0], m, r), m) for m in ring]]
    # `ring` holds the normals of the piece before a point. Behind it each is turned the shortest way into the next piece, so the bar never twists.
    for p, a, b in zip(path[1:], ways, [*ways[1:], ways[-1]]):
        lean = [math.sumprod(m, b) / (1 + math.sumprod(a, b)) for m in ring]
        turned = [add(add(m, a, -k), b, -k) for m, k in zip(ring, lean)]  # type: ignore[arg-type]
        rows.append([(add(p, add(m, a, -k), r), unit(add(m, q))) for m, k, q in zip(ring, lean, turned)])  # type: ignore[arg-type,misc]
        ring = turned
    for one, two in zip(rows, rows[1:]):
        out.strip(one, two, tag, closed=True)
    if caps:
        for row, t, sign in ((rows[0], ways[0], -1), (rows[-1], ways[-1], 1)):
            out.face([(p, tuple(sign * c for c in t)) for p, _ in row], tag)  # type: ignore[misc]
    return out


# ---------- drawings on a surface ----------


def flat(origin: V3, u: V3, v: V3) -> Surface:
    """The plane through `origin` whose coordinates run along u and v; its front is u x v."""
    normal = cross(u, v)
    return lambda a, b: (add(add(origin, u, a), v, b), normal)


class Drawing:
    """A plan in the coordinates of a surface: a border, holes in it, paint and seams on it, cut into triangles along all of its lines."""

    def __init__(self, border: Sequence[V2], tag: str) -> None:
        self.border, self.tag = list(border), tag
        self.holes: list[list[V2]] = []
        self.paints: list[tuple[list[V2], str]] = []
        self.seams: list[tuple[list[V2], float, str]] = []
        self.dots: list[V2] = []

    def hole(self, outline: Sequence[V2]) -> None:
        self.holes.append(list(outline))

    def paint(self, outline: Sequence[V2], tag: str) -> None:
        """The last one that covers a place counts."""
        self.paints.append((list(outline), tag))

    def seam(self, path: Sequence[V2], width: float, tag: str) -> None:
        self.seams.append((list(path), width, tag))

    def tag_at(self, p: V2) -> str | None:
        if not inside(p, self.border) or any(inside(p, h) for h in self.holes):
            return None
        for path, w, tag in self.seams:
            if min(to_line(p, a, b) for a, b in zip(path, path[1:])) < w / 2 + 1e-6:
                return tag
        return next((tag for outline, tag in reversed(self.paints) if inside(p, outline)), self.tag)

    def lay(self, surface: Surface, out: Solid, sink: float = 0.0) -> None:
        """Adds its triangles to `out`, `sink` metres under the surface."""
        points: list[V2] = []
        edges: list[tuple[int, int]] = []

        def line(path: Sequence[V2], closed: bool) -> None:
            base = len(points)
            points.extend(path)
            edges.extend((base + i, base + (i + 1) % len(path)) for i in range(len(path) if closed else len(path) - 1))

        line(self.border, True)
        for outline in (*self.holes, *(o for o, _ in self.paints)):
            line(outline, True)
        for path, w, _ in self.seams:
            closed = math.dist(path[0], path[-1]) < 1e-9
            left, right = offset(path, w / 2), offset(path, -w / 2)
            line(left, closed)
            line(right, closed)
            if not closed:
                line([left[0], path[0], right[0]], False)
                line([left[-1], path[-1], right[-1]], False)
        lines = [(points[a], points[b]) for a, b in edges]
        points.extend(p for p in self.dots if all(to_line(p, a, b) > 0.02 for a, b in lines))
        verts, _, faces, origins, _, _ = delaunay_2d_cdt(points, edges, [], 0, 1e-6)
        exact = [points[o[0]] if o else (v[0], v[1]) for v, o in zip(verts, origins)]
        corners = []
        for p in exact:
            place, normal = surface(*p)
            corners.append((add(place, normal, -sink), normal))
        for f in faces:
            tag = self.tag_at((sum(exact[i][0] for i in f) / len(f), sum(exact[i][1] for i in f) / len(f)))
            if tag:
                out.face([corners[i] for i in f], tag)


def offset(path: Sequence[V2], by: float) -> list[V2]:
    """The line `path` moved sideways, to its left for by > 0."""
    closed = math.dist(path[0], path[-1]) < 1e-9
    line = list(path[:-1]) if closed else list(path)
    out = []
    for i, p in enumerate(line):
        d0 = unit((p[0] - line[i - 1][0], p[1] - line[i - 1][1])) if closed or i else None
        q = line[(i + 1) % len(line)]
        d1 = unit((q[0] - p[0], q[1] - p[1])) if closed or i < len(line) - 1 else None
        a, b = d0 or d1, d1 or d0
        k = by / max(1 + a[0] * b[0] + a[1] * b[1], 0.3)  # type: ignore[index]
        out.append((p[0] - k * (a[1] + b[1]), p[1] + k * (a[0] + b[0])))  # type: ignore[index]
    return out


def rim(surface: Surface, outline: Sequence[V2], lip: float, depth: float, tag: str, out: Solid, sink: float = 0.0, turned: bool = True) -> list[V2]:
    """The edge of a part that is set in: from `outline` on the surface down to a line `lip` further in and `depth` lower. Its light turns
    from that of the surface to that of a wall, as on a rubber seal. With depth < 0 the part stands out. Returns the inner line.
    `turned` False leaves it the light of the surface: on a metal, black too, a wall seen along itself mirrors all light as a white line."""
    lower = shrink(outline, lip)
    rows: tuple[list[Corner], list[Corner]] = ([], [])
    for p, q in zip(outline, lower):
        (top, n0), (under, n1) = surface(*p), surface(*q)
        way = add(under, top, -1)
        way = add(way, n0, -sum(x * y for x, y in zip(way, n0)))
        rows[0].append((add(top, n0, -sink), n0))
        way = way if depth > 0 else (-way[0], -way[1], -way[2])
        rows[1].append((add(under, n1, -sink - depth), unit(way) if turned else n1))  # type: ignore[arg-type]
    out.strip(*rows, tag, closed=True)
    return lower


def pane(surface: Surface, outline: Sequence[V2], lip: float, depth: float, seal: str, tag: str, out: Solid, dots: Sequence[V2] = (), sink: float = 0.0, paints: Sequence[tuple[Sequence[V2], str]] = (), turned: bool = True) -> None:
    """A plate set into the surface (or standing out, with depth < 0), with its seal and what is painted on it."""
    plate = Drawing(rim(surface, outline, lip, depth, seal, out, sink, turned), tag)
    plate.dots = [p for p in dots if inside(p, plate.border)]
    for area, colour in paints:
        plate.paint(area, colour)
    plate.lay(surface, out, sink + depth)
