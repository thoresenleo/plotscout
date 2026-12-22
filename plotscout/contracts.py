# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared values for the PlotScout workflow."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


@dataclass(frozen=True, slots=True)
class StudyArea:
    """Validated XY polygon snapshot in a projected CRS with metre units."""

    geometry_wkb: bytes
    crs_auth_id: str
    bounds: tuple[float, float, float, float]
    area_m2: float


class StudyAreaErrorCode(StrEnum):
    """Stable identifiers for expected M1 validation failures."""

    NO_LAYER = "no_layer"
    INVALID_LAYER = "invalid_layer"
    NO_SELECTION = "no_selection"
    MULTIPLE_SELECTION = "multiple_selection"
    FEATURE_UNAVAILABLE = "feature_unavailable"
    EMPTY_GEOMETRY = "empty_geometry"
    INVALID_GEOMETRY = "invalid_geometry"
    INVALID_CRS = "invalid_crs"
    TRANSFORM_FAILED = "transform_failed"
    AREA_TOO_LARGE = "area_too_large"
    BOUNDS_TOO_LARGE = "bounds_too_large"


class StudyAreaError(ValueError):
    """Expected rejection whose code can be localized at the UI boundary."""

    def __init__(self, code: StudyAreaErrorCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True, slots=True)
class DatasetSpec:
    """Source information shared by the dock and the output writer."""

    region_id: str
    dataset_id: str
    source_url: str
    catalog_url: str
    attribution: str
    license_url: str
    resolution_m: float | None = None


class TerrainAnalysis(StrEnum):
    CONTOURS = "contours"
    SLOPE = "slope"
    ASPECT = "aspect"


@dataclass(frozen=True, slots=True)
class RunRequest:
    """Explicitly selected datasets and their shared study area."""

    study_area: StudyArea
    region_id: str
    dataset_ids: tuple[str, ...]
    output_directory: Path
    analyses: tuple[TerrainAnalysis, ...] = ()
    contour_interval_m: float = 10.0
    figure_ground: bool = False
    orthophoto_resolution_m: float = 0.5
    terrain_resolution_m: float = 5.0
    dxf: bool = False
    mesh_formats: tuple[str, ...] = ()
    building_heights: bool = False
    # Empty, "A4" or "A3".
    plan_paper: str = ""
    sun_resolution_m: float = 1.0


class RunStage(StrEnum):
    CACHE = "cache"
    DOWNLOAD = "download"
    PROCESS = "process"
    ANALYZE = "analyze"
    CANCELING = "canceling"
    CANCELED = "canceled"
    FAILED = "failed"
    COMPLETE = "complete"
    PARTIAL = "partial"


class RunErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"
    REQUEST_LIMIT = "request_limit"
    TIMEOUT = "timeout"
    NETWORK = "network"
    SERVICE_RESPONSE = "service_response"
    TRANSFER_LIMIT = "transfer_limit"
    INVALID_RASTER = "invalid_raster"
    NO_COVERAGE = "no_coverage"
    NO_CELLS = "no_cells"
    OUTPUT = "output"
    ANALYSIS_FAILED = "analysis_failed"
    CONTOUR_LIMIT = "contour_limit"
    MESH_LIMIT = "mesh_limit"
    HEIGHT_RESOLUTION = "height_resolution"
    DEPENDENCY = "dependency"
    ORTHOPHOTO_LIMIT = "orthophoto_limit"
    FEATURE_LIMIT = "feature_limit"
    INVALID_FEATURES = "invalid_features"
    MISSING_DATA = "missing_data"
    OUTSIDE_DATA = "outside_data"
    UNEXPECTED = "unexpected"


class RunError(Exception):
    def __init__(self, code: RunErrorCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True, slots=True)
class RunStatus:
    stage: RunStage
    progress: int | None = None
    error: RunErrorCode | None = None
    output: Path | None = None
    from_cache: bool = False
    dataset_id: str | None = None
    coverage_unknown: bool = False
