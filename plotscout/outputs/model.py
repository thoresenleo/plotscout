# SPDX-License-Identifier: GPL-3.0-or-later
"""Staged dataset results consumed by project publication."""

from dataclasses import dataclass

from ..contracts import DatasetSpec

# Change notices required by CC BY 4.0, keyed by output role.
MODIFICATIONS = {
    "terrain": (
        "Clipped to the selected polygon. Unlabelled zero fill and invalid "
        "pixels are set to NoData."
    ),
    "surface": (
        "Surface model with buildings and trees, clipped to the selected polygon. "
        "Unlabelled zero fill and invalid pixels are set to NoData."
    ),
    "contours": (
        "Derived from the Land Tirol terrain model: contour lines clipped to "
        "the selected polygon."
    ),
    "slope": (
        "Derived from the Land Tirol terrain model: slope in degrees (Horn "
        "method), masked to the selected polygon."
    ),
    "aspect": (
        "Derived from the Land Tirol terrain model: aspect in degrees (Horn "
        "method), masked to the selected polygon."
    ),
    "buildings": (
        "Reprojected to EPSG:31254, repaired where needed and clipped to the "
        "selected polygon."
    ),
    "roads": (
        "Filtered to road and path categories, reprojected to EPSG:31254, "
        "repaired where needed and clipped to the selected polygon."
    ),
    "parcels": (
        "Reprojected to EPSG:31254 and repaired where needed. Complete parcels that "
        "overlap the selected polygon are kept."
    ),
    "zoning": (
        "Reprojected to EPSG:31254, repaired where needed and clipped to the "
        "selected polygon."
    ),
    "flood_zones": (
        "Reprojected to EPSG:31254, repaired where needed and clipped to the "
        "selected polygon."
    ),
    "flood_areas": (
        "Reprojected to EPSG:31254, repaired where needed and clipped to the "
        "selected polygon."
    ),
    "figure_ground": (
        "Derived from the Land Tirol building roof outlines: clipped to the "
        "selected polygon and styled as a figure-ground."
    ),
    "orthophoto": (
        "Masked to the selected polygon. Pure-black data gaps are transparent."
    ),
    "sun_terrain": (
        "Terrain model of the study area and its surroundings for the shadow "
        "calculation. Unlabelled zero fill and invalid pixels are set to NoData."
    ),
    "sun_surface": (
        "Surface model of the study area and its surroundings for the shadow "
        "calculation. Unlabelled zero fill and invalid pixels are set to NoData."
    ),
    "horizon": (
        "Terrain model resampled to 20 m for the mountain skyline. Unlabelled "
        "zero fill and invalid pixels are set to NoData."
    ),
}


@dataclass(frozen=True, slots=True)
class LayerFile:
    role: str
    filename: str
    layer_name: str | None = None


@dataclass(frozen=True, slots=True)
class DatasetOutput:
    spec: DatasetSpec
    files: tuple[LayerFile, ...]
    metadata: dict
    from_cache: bool
    cache_warning: bool = False

    @property
    def partial(self) -> bool:
        return self.metadata["coverage"] == "partial"
