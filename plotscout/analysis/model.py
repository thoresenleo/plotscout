# SPDX-License-Identifier: GPL-3.0-or-later
"""Analysis-facing inputs, results and staging helpers."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from os import link, name as os_name
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypeAlias

from qgis.core import Qgis, QgsMessageLog

Metadata: TypeAlias = tuple[tuple[str, str], ...]
CancellationCheck: TypeAlias = Callable[[], bool] | None

LOG_TAG = "PlotScout.Analysis"


@dataclass(frozen=True)
class GeometryInput:
    geometry_wkb: bytes
    crs: str


@dataclass(frozen=True)
class RasterSource:
    path: Path
    band: int = 1
    assume_metres: bool = False
    metadata: Metadata = ()


@dataclass(frozen=True)
class VectorSource:
    path: Path
    layer_name: str
    metadata: Metadata = ()


@dataclass(frozen=True)
class RasterCoverage:
    selected_cells: int
    valid_cells: int
    aoi_within_source_extent: bool


@dataclass(frozen=True)
class ElevationSummary:
    minimum_m: float
    maximum_m: float
    mean_m: float


@dataclass(frozen=True)
class AnalysisResult:
    path: Path
    layer_name: str | None
    crs_wkt: str
    source_metadata: Metadata
    parameters: Metadata
    feature_count: int | None = None
    resolution_m: float | None = None
    coverage: RasterCoverage | None = None
    elevations: ElevationSummary | None = None


class AnalysisError(Exception):
    """Stable error code with a diagnostic for the calling workflow."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def check_cancelled(cancelled: CancellationCheck) -> None:
    if cancelled is not None and cancelled():
        raise AnalysisError("analysis_cancelled", "Analysis was cancelled.")


@contextmanager
def staged_output(
    destination: Path, suffix: str, operation: str, cancelled: CancellationCheck
) -> Iterator[Path]:
    """Stage next to the destination and atomically publish a complete file."""
    try:
        check_cancelled(cancelled)
        if destination.suffix.lower() != suffix or not destination.parent.is_dir():
            raise AnalysisError(
                "invalid_output", f"Expected a staging path for {suffix}."
            )
        if destination.exists():
            raise AnalysisError("output_exists", "The output path is already occupied.")
        with TemporaryDirectory(prefix=".plotscout-", dir=destination.parent) as scratch:
            staged = Path(scratch) / f"result{suffix}"
            yield staged
            check_cancelled(cancelled)
            if os_name == "nt":
                staged.rename(destination)
            else:
                try:
                    link(staged, destination)
                except FileExistsError:
                    raise
                except OSError:
                    # exFAT, FAT and some network shares have no hard links.
                    if destination.exists():
                        raise FileExistsError(destination) from None
                    staged.rename(destination)
    except FileExistsError as error:
        raise AnalysisError(
            "output_exists", "The output path is already occupied."
        ) from error
    except AnalysisError as error:
        if error.code != "analysis_cancelled":
            QgsMessageLog.logMessage(
                f"operation={operation} code={error.code}", LOG_TAG, Qgis.Warning
            )
        raise
    except (OSError, RuntimeError) as error:
        QgsMessageLog.logMessage(
            f"operation={operation} code=analysis_failed", LOG_TAG, Qgis.Warning
        )
        raise AnalysisError("analysis_failed", f"{operation} failed.") from error
