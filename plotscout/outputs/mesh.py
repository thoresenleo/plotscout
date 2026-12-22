# SPDX-License-Identifier: GPL-3.0-or-later
"""Export the clipped terrain grid as a triangle surface in OBJ or STL."""

from collections.abc import Callable
from pathlib import Path

import numpy as np
from osgeo import gdal

from ..contracts import RunError, RunErrorCode

MAX_MESH_CELLS = 1_000_000
CHUNK = 50_000


def grid_mesh(
    heights: np.ndarray, valid: np.ndarray, x: float, y: float, spacing: float
) -> tuple[np.ndarray, np.ndarray]:
    """Vertices on a north-up grid starting at x, y and triangles facing up."""
    rows, columns = np.nonzero(valid)
    vertices = np.column_stack((
        x + columns * spacing, y - rows * spacing, heights[rows, columns]
    ))
    index = np.full(heights.shape, -1, dtype=np.int64)
    index[rows, columns] = np.arange(len(rows))
    north_west, north_east = index[:-1, :-1], index[:-1, 1:]
    south_west, south_east = index[1:, :-1], index[1:, 1:]
    # Counterclockwise seen from above. A square with one gap keeps one triangle.
    candidates = (
        (north_west, south_west, south_east), (north_west, south_east, north_east),
    )
    triangles = [
        np.stack(corners, axis=-1).reshape(-1, 3) for corners in candidates
    ]
    missing_north_west = north_west < 0
    missing_south_east = south_east < 0
    for one_gap, corners in (
        (missing_north_west, (south_west, south_east, north_east)),
        (missing_south_east, (north_west, south_west, north_east)),
    ):
        triangles.append(np.stack([corner[one_gap] for corner in corners], axis=-1))
    faces = np.concatenate(triangles)
    return vertices, faces[(faces >= 0).all(axis=1)]


def _mesh(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Vertices at cell centres in EPSG:31254 metres and triangles facing up."""
    with gdal.Open(str(path)) as raster:
        left, step, _, top, _, _ = raster.GetGeoTransform()
        band = raster.GetRasterBand(1)
        heights = band.ReadAsArray().astype(np.float64)
        valid = np.isfinite(heights) & (heights != band.GetNoDataValue())
    return grid_mesh(heights, valid, left + step / 2, top - step / 2, step)


def _write_obj(path: Path, vertices, faces, credit: str, canceled) -> None:
    with path.open("w", encoding="ascii", newline="\n") as target:
        target.write(f"# {credit}\n# EPSG:31254, metres, Z up\no terrain\n")
        for data, row in ((vertices, "v %.3f %.3f %.3f"), (faces + 1, "f %d %d %d")):
            for start in range(0, len(data), CHUNK):
                if canceled():
                    return
                np.savetxt(target, data[start:start + CHUNK], fmt=row)


def _write_stl(path: Path, vertices, faces, credit: str, canceled) -> None:
    record = np.dtype([("normal", "<f4", 3), ("points", "<f4", (3, 3)), ("extra", "<u2")])
    with path.open("wb") as target:
        target.write(credit.encode("ascii")[:80].ljust(80, b" "))
        target.write(np.uint32(len(faces)).tobytes())
        for start in range(0, len(faces), CHUNK):
            if canceled():
                return
            points = vertices[faces[start:start + CHUNK]]
            normals = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
            normals /= np.linalg.norm(normals, axis=1, keepdims=True)
            block = np.zeros(len(points), dtype=record)
            block["normal"], block["points"] = normals, points
            target.write(block.tobytes())


def write_mesh(
    terrain: Path,
    formats: tuple[str, ...],
    stage: Path,
    attribution: str,
    canceled: Callable[[], bool],
) -> dict | None:
    """Write terrain.obj and terrain.stl beside the run. Return provenance."""
    try:
        with gdal.ExceptionMgr():
            vertices, faces = _mesh(terrain)
        if not len(faces):
            raise RunError(RunErrorCode.NO_CELLS)
        writers = {"obj": _write_obj, "stl": _write_stl}
        credit = f"{attribution} (CC BY 4.0), modified"
        for name in formats:
            writers[name](stage / f"terrain.{name}", vertices, faces, credit, canceled)
            if canceled():
                return None
    except (OSError, RuntimeError) as error:
        raise RunError(RunErrorCode.OUTPUT) from error
    return {
        "files": [f"terrain.{name}" for name in formats],
        "horizontal_crs": "EPSG:31254",
        "units": "m",
        "vertices": len(vertices),
        "triangles": len(faces),
        "geometry": (
            "Open terrain surface through the cell centres, without walls or a base. "
            "STL stores single precision, about 2 cm at these coordinates."
        ),
    }
