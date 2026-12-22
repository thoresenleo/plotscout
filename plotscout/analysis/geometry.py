# SPDX-License-Identifier: GPL-3.0-or-later
"""Geometry validation, AOI transformation and metric measurements."""

from dataclasses import dataclass
from math import isfinite

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsCsException,
    QgsDistanceArea,
    QgsGeometry,
)

from .model import AnalysisError, GeometryInput

XY_TYPES = {
    Qgis.WkbType.Point,
    Qgis.WkbType.MultiPoint,
    Qgis.WkbType.LineString,
    Qgis.WkbType.MultiLineString,
    Qgis.WkbType.Polygon,
    Qgis.WkbType.MultiPolygon,
}


def read_crs(definition: str) -> QgsCoordinateReferenceSystem:
    crs = QgsCoordinateReferenceSystem(definition)
    if not crs.isValid():
        raise AnalysisError(
            "invalid_crs", "A valid coordinate reference system is required."
        )
    return crs


def read_geometry(wkb: bytes) -> QgsGeometry:
    geometry = QgsGeometry()
    geometry.fromWkb(wkb)
    if geometry.wkbType() not in XY_TYPES or geometry.isEmpty():
        raise AnalysisError(
            "invalid_geometry", "A nonempty simple or multi XY geometry is required."
        )
    if any(not (isfinite(point.x()) and isfinite(point.y())) for point in geometry.vertices()):
        raise AnalysisError("invalid_geometry", "Geometry coordinates must be finite.")
    if not geometry.isGeosValid():
        raise AnalysisError(
            "invalid_geometry", "The geometry is topologically invalid."
        )
    return geometry


def prepare_aoi(
    aoi: GeometryInput,
    target_crs: QgsCoordinateReferenceSystem,
    context: QgsCoordinateTransformContext,
) -> QgsGeometry:
    geometry = read_geometry(aoi.geometry_wkb)
    if geometry.type() != Qgis.GeometryType.Polygon:
        raise AnalysisError(
            "invalid_aoi", "The study area must be a polygon or multipolygon."
        )
    source_crs = read_crs(aoi.crs)
    if source_crs == target_crs:
        return geometry
    transform = QgsCoordinateTransform(source_crs, target_crs, context)
    transform.setAllowFallbackTransforms(False)
    transform.setBallparkTransformsAreAppropriate(False)
    transform.disableFallbackOperationHandler(True)
    try:
        if geometry.transform(transform) != Qgis.GeometryOperationResult.Success:
            raise AnalysisError(
                "transform_failed", "The study area could not be transformed."
            )
    except QgsCsException as error:
        raise AnalysisError(
            "transform_failed", "The study area could not be transformed."
        ) from error
    return read_geometry(bytes(geometry.asWkb()))


@dataclass(frozen=True)
class Measurement:
    method: str
    area_m2: float | None = None
    perimeter_m: float | None = None
    length_m: float | None = None


def measure(
    value: GeometryInput,
    *,
    context: QgsCoordinateTransformContext,
    ellipsoid: str | None = None,
) -> Measurement:
    """Measure an XY line or polygon with explicit planar or ellipsoidal semantics."""
    geometry = read_geometry(value.geometry_wkb)
    if geometry.type() == Qgis.GeometryType.Point:
        raise AnalysisError(
            "invalid_geometry", "Measurements require a line or polygon."
        )
    crs = read_crs(value.crs)
    calculator = QgsDistanceArea()
    calculator.setSourceCrs(crs, context)
    if ellipsoid is None:
        if (
            crs.type() != Qgis.CrsType.Projected
            or crs.mapUnits() == Qgis.DistanceUnit.Unknown
        ):
            raise AnalysisError(
                "invalid_crs", "Planar measurements require a projected CRS."
            )
        method = "planar"
    else:
        if not calculator.setEllipsoid(ellipsoid) or not calculator.willUseEllipsoid():
            raise AnalysisError(
                "invalid_ellipsoid", "An explicit valid ellipsoid is required."
            )
        method = f"ellipsoidal:{calculator.ellipsoid()}"
    try:
        if geometry.type() == Qgis.GeometryType.Polygon:
            area = calculator.convertAreaMeasurement(
                calculator.measureArea(geometry), Qgis.AreaUnit.SquareMeters
            )
            perimeter = calculator.convertLengthMeasurement(
                calculator.measurePerimeter(geometry), Qgis.DistanceUnit.Meters
            )
            if isfinite(area) and isfinite(perimeter):
                return Measurement(method, area_m2=area, perimeter_m=perimeter)
        else:
            length = calculator.convertLengthMeasurement(
                calculator.measureLength(geometry), Qgis.DistanceUnit.Meters
            )
            if isfinite(length):
                return Measurement(method, length_m=length)
    except QgsCsException as error:
        raise AnalysisError(
            "measurement_failed", "The geometry could not be measured."
        ) from error
    raise AnalysisError("measurement_failed", "The measurement is not finite.")
