# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate a selected QGIS feature and copy its polygon into a study area."""

from math import cos, isfinite, radians, sin

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsCsException,
    QgsFeatureRequest,
    QgsGeometry,
    QgsPointXY,
    QgsVectorLayer,
    QgsWkbTypes,
)

from ..contracts import StudyArea, StudyAreaError, StudyAreaErrorCode as ErrorCode

TYROL_CRS = "EPSG:31254"
MAX_AREA_M2 = 10_000_000
MAX_BOUNDS_AREA_M2 = 10_000_000
MAX_RADIUS_M = 1581


def study_area_from_selection(
    layer: QgsVectorLayer | None,
    transform_context: QgsCoordinateTransformContext,
) -> StudyArea:
    """Snapshot one polygon selection on the QGIS main thread."""
    if layer is None:
        raise StudyAreaError(ErrorCode.NO_LAYER)
    if (
        not isinstance(layer, QgsVectorLayer)
        or not layer.isValid()
        or layer.geometryType() != Qgis.GeometryType.Polygon
    ):
        raise StudyAreaError(ErrorCode.INVALID_LAYER)

    count = layer.selectedFeatureCount()
    if count == 0:
        raise StudyAreaError(ErrorCode.NO_SELECTION)
    if count != 1:
        raise StudyAreaError(ErrorCode.MULTIPLE_SELECTION)

    request = QgsFeatureRequest().setNoAttributes()
    features = layer.getSelectedFeatures(request)
    try:
        selected = next(features, None)
    finally:
        features.close()
    if selected is None or not selected.isValid():
        raise StudyAreaError(ErrorCode.FEATURE_UNAVAILABLE)
    return study_area_from_polygon(selected.geometry(), layer.crs(), transform_context)


def study_area_from_polygon(
    polygon: QgsGeometry,
    source_crs: QgsCoordinateReferenceSystem,
    transform_context: QgsCoordinateTransformContext,
) -> StudyArea:
    """Validate an input polygon and snapshot it on the Tyrol metric grid."""
    geometry = QgsGeometry(polygon)
    if geometry.isEmpty():
        raise StudyAreaError(ErrorCode.EMPTY_GEOMETRY)
    polygon_types = (Qgis.WkbType.Polygon, Qgis.WkbType.MultiPolygon)
    if (
        QgsWkbTypes.flatType(geometry.wkbType()) not in polygon_types
        or not geometry.isGeosValid()
    ):
        raise StudyAreaError(ErrorCode.INVALID_GEOMETRY)

    if QgsWkbTypes.hasZ(geometry.wkbType()) or QgsWkbTypes.hasM(geometry.wkbType()):
        xy = geometry.get()
        xy.dropZValue()
        xy.dropMValue()
    _project_geometry(geometry, source_crs, transform_context)
    return _snapshot(geometry)


def study_area_from_radius(
    point: QgsPointXY,
    radius_m: float,
    source_crs: QgsCoordinateReferenceSystem,
    transform_context: QgsCoordinateTransformContext,
) -> StudyArea:
    """Buffer a map point in the projected CRS where distances are in metres."""
    if not isfinite(radius_m) or radius_m <= 0 or not all(map(isfinite, (point.x(), point.y()))):
        raise StudyAreaError(ErrorCode.INVALID_GEOMETRY)
    if radius_m > MAX_RADIUS_M:
        raise StudyAreaError(ErrorCode.BOUNDS_TOO_LARGE)
    center = QgsGeometry.fromPointXY(point)
    _project_geometry(center, source_crs, transform_context)
    return _snapshot(center.buffer(radius_m, 32))


def study_area_from_rectangle(
    center: QgsPointXY,
    width_m: float,
    height_m: float,
    rotation_deg: float,
    source_crs: QgsCoordinateReferenceSystem,
    transform_context: QgsCoordinateTransformContext,
) -> StudyArea:
    """Build a rectangle of exact metric size around a map point.

    The rotation turns the width axis counterclockwise from EPSG:31254 east.
    """
    values = (center.x(), center.y(), width_m, height_m, rotation_deg)
    if not all(map(isfinite, values)) or width_m <= 0 or height_m <= 0:
        raise StudyAreaError(ErrorCode.INVALID_GEOMETRY)
    middle = QgsGeometry.fromPointXY(center)
    _project_geometry(middle, source_crs, transform_context)
    origin = middle.asPoint()
    east, north = cos(radians(rotation_deg)), sin(radians(rotation_deg))
    ring = [
        QgsPointXY(
            origin.x() + x * width_m / 2 * east - y * height_m / 2 * north,
            origin.y() + x * width_m / 2 * north + y * height_m / 2 * east,
        )
        for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))
    ]
    return _snapshot(QgsGeometry.fromPolygonXY([ring]))


def _project_geometry(
    geometry: QgsGeometry,
    source_crs: QgsCoordinateReferenceSystem,
    context: QgsCoordinateTransformContext,
) -> None:
    target_crs = QgsCoordinateReferenceSystem(TYROL_CRS)
    if not source_crs.isValid() or not target_crs.isValid():
        raise StudyAreaError(ErrorCode.INVALID_CRS)
    if source_crs == target_crs:
        return
    transform = QgsCoordinateTransform(source_crs, target_crs, context)
    if not transform.isValid():
        raise StudyAreaError(ErrorCode.TRANSFORM_FAILED)
    try:
        result = geometry.transform(transform)
    except QgsCsException as error:
        raise StudyAreaError(ErrorCode.TRANSFORM_FAILED) from error
    if (
        result != Qgis.GeometryOperationResult.Success
        or geometry.isEmpty()
        or not geometry.isGeosValid()
    ):
        raise StudyAreaError(ErrorCode.TRANSFORM_FAILED)


def _snapshot(geometry: QgsGeometry) -> StudyArea:
    extent = geometry.boundingBox()
    bounds = (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
    area = geometry.area()
    if not all(map(isfinite, bounds)) or not isfinite(area) or area <= 0:
        raise StudyAreaError(ErrorCode.INVALID_GEOMETRY)
    if area > MAX_AREA_M2:
        raise StudyAreaError(ErrorCode.AREA_TOO_LARGE)
    if extent.width() * extent.height() > MAX_BOUNDS_AREA_M2:
        raise StudyAreaError(ErrorCode.BOUNDS_TOO_LARGE)

    return StudyArea(bytes(geometry.asWkb()), TYROL_CRS, bounds, area)
