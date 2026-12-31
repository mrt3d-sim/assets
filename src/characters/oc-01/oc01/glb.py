"""Binary glTF: reads the net of a model; writes nets with materials, one skeleton, shapes and clips."""

from __future__ import annotations

import io
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image

from .nets import Net
from .paths import WORK
from .turns import quaternion

KINDS = {np.dtype(k): v for k, v in (("f4", 5126), ("u4", 5125), ("u2", 5123), ("i2", 5122), ("u1", 5121), ("i1", 5120))}
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
VERTICES, TRIANGLES = 34962, 34963
MIRRORS = {"tshirt": 0.5, "hoodie": 0.5, "trousers": 0.54, "shoes": 0.6}
"""How much a cloth mirrors against leather and skin (1), as set in step 27."""

Shape = tuple[np.ndarray, np.ndarray]
"""How far every corner goes, and how far its direction turns."""


def read(path: Path) -> tuple[dict, bytes]:
    data = path.read_bytes()
    length = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20 : 20 + length]), data[28 + length :]


def numbers(doc: dict, data: bytes, index: int) -> np.ndarray:
    """The numbers of an accessor, one row for each."""
    a = doc["accessors"][index]
    view = doc["bufferViews"][a["bufferView"]]
    kind = next(k for k, v in KINDS.items() if v == a["componentType"])
    width = WIDTH[a["type"]]
    start = view.get("byteOffset", 0) + a.get("byteOffset", 0)
    return np.ndarray((a["count"], width), kind, data, start, (view.get("byteStride") or width * kind.itemsize, kind.itemsize)).copy()


def read_net(path: Path) -> Net:
    """The first mesh of a file."""
    doc, data = read(path)
    part = doc["meshes"][0]["primitives"][0]
    p, n, uv = (numbers(doc, data, part["attributes"][k]).astype(float) for k in ("POSITION", "NORMAL", "TEXCOORD_0"))
    return Net(p, n, uv, numbers(doc, data, part["indices"]).reshape(-1, 3).astype(np.int64))


def strongest(w: np.ndarray, most: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """The four bones that count most for every corner and their shares in 255ths, which make 255 together."""
    bones = np.argsort(-w, 1)[:, :most]
    share = np.take_along_axis(w, bones, 1)
    share = np.floor(share / share.sum(1, keepdims=True) * 255 + 1e-6).astype(int)
    share[:, 0] += 255 - share.sum(1)
    return np.where(share > 0, bones, 0).astype(np.uint8), share.astype(np.uint8)


def _bounds(a: np.ndarray) -> dict:
    return {"min": a.min(0).tolist(), "max": a.max(0).tolist()}


class Writer:
    def __init__(self) -> None:
        self.doc: dict = {
            "asset": {"version": "2.0", "generator": "oc-01"},
            "scene": 0,
            "scenes": [{"nodes": []}],
            "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}],
            **{k: [] for k in ("nodes", "meshes", "accessors", "bufferViews", "materials", "textures", "images", "skins", "extensionsUsed", "extensionsRequired")},
        }
        self.data = bytearray()
        self._pictures: dict[tuple[Path, int, int], int] = {}

    def add(self, what: str, entry: dict) -> int:
        self.doc[what].append(entry)
        return len(self.doc[what]) - 1

    def uses(self, extension: str, required: bool = False) -> None:
        for key in ("extensionsUsed", "extensionsRequired")[: 1 + required]:
            self.doc[key] = sorted({*self.doc[key], extension})

    def view(self, raw: bytes, target: int | None = None, **more) -> int:
        self.data += b"\0" * (-len(self.data) % 4)
        entry = {"buffer": 0, "byteOffset": len(self.data), "byteLength": len(raw), **({"target": target} if target else {}), **more}
        self.data += raw
        return self.add("bufferViews", entry)

    def accessor(self, a: np.ndarray, kind: str, target: int | None = None, normalized: bool = False, bounds: bool = False) -> int:
        a = np.ascontiguousarray(a)
        entry = {"bufferView": self.view(a.tobytes(), target), "componentType": KINDS[a.dtype], "count": a.size // WIDTH[kind], "type": kind}
        entry.update({"normalized": True} if normalized else {}, **(_bounds(a.reshape(-1, WIDTH[kind])) if bounds else {}))
        return self.add("accessors", entry)

    def _way(self, a: np.ndarray, kind: type) -> int:
        """Differences of less than one metre as whole numbers of 16 or 8 bits, filled up to four of them."""
        out = np.zeros((len(a), 4), kind)
        out[:, :3] = np.round(np.clip(a, -1, 1) * np.iinfo(kind).max)
        view = self.view(out.tobytes(), VERTICES, byteStride=4 * out.itemsize)
        return self.add("accessors", {"bufferView": view, "componentType": KINDS[out.dtype], "normalized": True, "count": len(a), "type": "VEC3", **_bounds(out[:, :3])})

    def picture(self, path: Path, size: int, quality: int = 88) -> int:
        """A texture as WebP; the packed picture is kept until its source changes."""
        key = (path, size, quality)
        if key not in self._pictures:
            packed = WORK / "packed" / f"{path.stem}.{size}.{quality}.webp"
            if not packed.exists() or packed.stat().st_mtime < path.stat().st_mtime:
                image = Image.open(path).convert("RGB")
                out = io.BytesIO()
                (image if image.width == size else image.resize((size, size), Image.LANCZOS)).save(out, "WEBP", quality=quality, method=6)
                packed.parent.mkdir(parents=True, exist_ok=True)
                packed.write_bytes(out.getvalue())
            image_index = self.add("images", {"bufferView": self.view(packed.read_bytes()), "mimeType": "image/webp"})
            self.uses("EXT_texture_webp", True)
            self._pictures[key] = self.add("textures", {"sampler": 0, "extensions": {"EXT_texture_webp": {"source": image_index}}})
        return self._pictures[key]

    def material(self, name: str, colour: int, surface: int, relief: int, both_sides: bool = False) -> int:
        """`surface`: red is the shade from all round, green the roughness, blue the metal."""
        entry = {
            "name": name,
            "pbrMetallicRoughness": {"baseColorTexture": {"index": colour}, "metallicRoughnessTexture": {"index": surface}},
            "occlusionTexture": {"index": surface},
            "normalTexture": {"index": relief},
            "doubleSided": both_sides,
        }
        if name in MIRRORS:
            entry["extensions"] = {"KHR_materials_specular": {"specularFactor": MIRRORS[name]}}
            self.uses("KHR_materials_specular")
        return self.add("materials", entry)

    def bones(self, names: list[str], parent: dict[str, str | None], axes: dict[str, np.ndarray], joints: dict[str, np.ndarray]) -> None:
        first = len(self.doc["nodes"])
        self.bone = {n: first + i for i, n in enumerate(names)}
        bind = np.zeros((len(names), 4, 4))
        for i, n in enumerate(names):
            up = parent[n]
            turn, place = (axes[up], joints[up]) if up else (np.eye(3), np.zeros(3))
            entry = {"name": n, "translation": (turn.T @ (joints[n] - place)).tolist(), "rotation": quaternion(turn.T @ axes[n]).tolist()}
            children = [self.bone[c] for c in names if parent[c] == n]
            self.add("nodes", entry | ({"children": children} if children else {}))
            bind[i] = np.block([[axes[n], joints[n][:, None]], [np.zeros((1, 3)), np.ones((1, 1))]])
        self.unbind = np.linalg.inv(bind)
        self.armature = self.add("nodes", {"name": "Armature", "children": [first]})
        self.doc["scenes"][0]["nodes"].append(self.armature)

    def skin(self, unbind: np.ndarray) -> int:
        matrices = self.accessor(unbind.transpose(0, 2, 1).reshape(-1, 16).astype(np.float32), "MAT4")
        return self.add("skins", {"joints": list(self.bone.values()), "inverseBindMatrices": matrices, "skeleton": next(iter(self.bone.values()))})

    def part(self, name: str, net: Net, w: np.ndarray, material: int, shapes: dict[str, Shape] | None = None) -> int:
        """One net on the skeleton; returns its node."""
        if not self.doc["skins"]:
            self.skin(self.unbind)
        bones, shares = strongest(w)
        single = np.float32
        primitive = {
            "attributes": {
                "POSITION": self.accessor(net.p.astype(single), "VEC3", VERTICES, bounds=True),
                "NORMAL": self.accessor(net.n.astype(single), "VEC3", VERTICES),
                "TEXCOORD_0": self.accessor(net.uv.astype(single), "VEC2", VERTICES),
                "JOINTS_0": self.accessor(bones, "VEC4", VERTICES),
                "WEIGHTS_0": self.accessor(shares, "VEC4", VERTICES, normalized=True),
            },
            "indices": self.accessor(net.tri.astype(np.uint16 if len(net.p) < 65535 else np.uint32), "SCALAR", TRIANGLES),
            "material": material,
        }
        mesh = {"name": name, "primitives": [primitive]}
        if shapes:
            primitive["targets"] = [{"POSITION": self._way(way, np.int16), "NORMAL": self._way(turn, np.int8)} for way, turn in shapes.values()]
            mesh |= {"weights": [0.0] * len(shapes), "extras": {"targetNames": list(shapes)}}
            self.uses("KHR_mesh_quantization", True)
        return self.hang({"name": name, "mesh": self.add("meshes", mesh), "skin": 0})

    def hang(self, node: dict) -> int:
        """A node beside the skeleton."""
        index = self.add("nodes", node)
        self.doc["nodes"][self.armature]["children"].append(index)
        return index

    def save(self, path: Path) -> None:
        self.data += b"\0" * (-len(self.data) % 4)
        doc = {k: v for k, v in self.doc.items() if v or v == 0} | {"buffers": [{"byteLength": len(self.data)}]}
        text = json.dumps(doc, separators=(",", ":")).encode()
        text += b" " * (-len(text) % 4)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(self.data)) + struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(self.data), 0x004E4942) + self.data
        )
