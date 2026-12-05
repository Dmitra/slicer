"""Write the .gcode and Bambu-style .gcode.3mf package (plate_1.gcode + MD5 + metadata + thumbnails)."""
from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr
import numpy as np
import trimesh
from PIL import Image, ImageDraw
from document import config_values
from metadata import slice_info, model_settings, plate_json, project_settings
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from config import Settings

THUMB_SIZE = 512
SMALL_SIZE = 128
MAX_THUMB_FACES = 200_000


def render_thumbnail(meshes: list[trimesh.Trimesh], size: int) -> Image.Image:
    mesh = trimesh.util.concatenate(meshes)
    if len(mesh.faces) > MAX_THUMB_FACES:
        keep = np.random.default_rng(0).choice(len(mesh.faces), MAX_THUMB_FACES, replace=False)
        mesh = trimesh.Trimesh(mesh.vertices, mesh.faces[keep], process=False)
    view = trimesh.transformations.euler_matrix(np.radians(-55), 0, np.radians(-30), "sxyz")[:3, :3]
    vertices = (mesh.vertices - mesh.bounds.mean(axis=0)) @ view.T
    span = np.ptp(vertices[:, :2], axis=0).max() or 1.0
    scale = size * 0.86 / span
    xy = vertices[:, :2] * scale * np.array([1, -1]) + size / 2
    triangles = mesh.faces
    normals = np.cross(vertices[triangles[:, 1]] - vertices[triangles[:, 0]],
                       vertices[triangles[:, 2]] - vertices[triangles[:, 0]])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    light = np.array([0.3, 0.4, 0.86])
    shade = np.clip(np.abs(normals @ light), 0.15, 1.0)
    order = np.argsort(vertices[triangles].mean(axis=1)[:, 2])
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for face in order:
        level = int(90 + 150 * shade[face])
        draw.polygon([tuple(p) for p in xy[triangles[face]]], fill=(level, level, level, 255))
    return image


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def content_types() -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
            ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
            ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
            ' <Default Extension="png" ContentType="image/png"/>\n'
            ' <Default Extension="gcode" ContentType="text/x.gcode"/>\n'
            '</Types>')


def relationships() -> str:
    thumb = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            ' <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
            f' <Relationship Target="/Metadata/plate_1.png" Id="rel-2" Type="{thumb}"/>\n'
            ' <Relationship Target="/Metadata/plate_1.png" Id="rel-4" '
            'Type="http://schemas.bambulab.com/package/2021/cover-thumbnail-middle"/>\n'
            ' <Relationship Target="/Metadata/plate_1_small.png" Id="rel-5" '
            'Type="http://schemas.bambulab.com/package/2021/cover-thumbnail-small"/>\n'
            '</Relationships>')


def model_xml(meshes: list[trimesh.Trimesh], names: list[str]) -> str:
    parts = ['<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
             ' <metadata name="Application">custom-python-slicer</metadata>\n <resources>\n']
    for index, (mesh, name) in enumerate(zip(meshes, names), start=1):
        parts.append(f'  <object id="{index}" name={quoteattr(name)} type="model">\n   <mesh>\n    <vertices>\n')
        parts.extend(f'     <vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>\n' for x, y, z in mesh.vertices)
        parts.append('    </vertices>\n    <triangles>\n')
        parts.extend(f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>\n' for a, b, c in mesh.faces)
        parts.append('    </triangles>\n   </mesh>\n  </object>\n')
    parts.append(' </resources>\n <build>\n')
    parts.extend(f'  <item objectid="{i}" printable="1"/>\n' for i in range(1, len(meshes) + 1))
    parts.append(' </build>\n</model>\n')
    return "".join(parts)


def object_names(count: int) -> list[str]:
    return ["Skadis tray" if k == 0 else f"Part {k + 1}" for k in range(count)]


def write_package(out_stem: str, gcode: str, meshes: list[trimesh.Trimesh], summary: dict, settings: Settings,
                  names: list[str] | None = None) -> Path:
    names = names or object_names(len(meshes))
    out_stem = Path(out_stem)
    gcode_bytes = gcode.encode("utf-8")
    out_stem.with_suffix(".gcode").write_bytes(gcode_bytes)
    big = render_thumbnail(meshes, THUMB_SIZE)
    small = big.resize((SMALL_SIZE, SMALL_SIZE), Image.LANCZOS)
    files = {
        "[Content_Types].xml": content_types(),
        "_rels/.rels": relationships(),
        "3D/3dmodel.model": model_xml(meshes, names),
        "Metadata/plate_1.gcode": gcode_bytes,
        "Metadata/plate_1.gcode.md5": hashlib.md5(gcode_bytes).hexdigest().upper(),
        "Metadata/plate_1.png": png_bytes(big),
        "Metadata/plate_no_light_1.png": png_bytes(big),
        "Metadata/plate_1_small.png": png_bytes(small),
        "Metadata/plate_1.json": plate_json(meshes, names, settings),
        "Metadata/slice_info.config": slice_info(summary, names, settings),
        "Metadata/model_settings.config": model_settings(names, settings),
        "Metadata/project_settings.config": project_settings(settings, config_values(settings)),
    }
    target = out_stem.with_suffix(".gcode.3mf")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return target
