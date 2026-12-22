# SPDX-License-Identifier: GPL-3.0-or-later
"""Named study areas stored inside the QGIS project."""

import json

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransformContext, QgsGeometry, QgsProject,
)

from ..contracts import StudyArea, StudyAreaError, StudyAreaErrorCode
from .selection import TYROL_CRS, study_area_from_polygon

_SCOPE, _KEY = "PlotScout", "study_areas"


def saved_areas(project: QgsProject) -> dict[str, str]:
    """Return names and hex WKB in EPSG:31254. Unreadable entries are skipped."""
    text, _ = project.readEntry(_SCOPE, _KEY, "{}")
    try:
        document = json.loads(text)
        return {str(name): str(value) for name, value in document.items()}
    except (ValueError, AttributeError):
        return {}


def save_area(project: QgsProject, name: str, area: StudyArea) -> None:
    """Add or replace one named area. It is kept when the project is saved."""
    areas = saved_areas(project)
    areas[name] = area.geometry_wkb.hex()
    project.writeEntry(_SCOPE, _KEY, json.dumps(areas, ensure_ascii=False))


def delete_area(project: QgsProject, name: str) -> None:
    areas = saved_areas(project)
    if areas.pop(name, None) is not None:
        project.writeEntry(_SCOPE, _KEY, json.dumps(areas, ensure_ascii=False))


def load_area(
    project: QgsProject, name: str, context: QgsCoordinateTransformContext
) -> StudyArea:
    """Validate a stored area again, so that edited project files obey the limits."""
    try:
        wkb = bytes.fromhex(saved_areas(project)[name])
    except (KeyError, ValueError) as error:
        raise StudyAreaError(StudyAreaErrorCode.FEATURE_UNAVAILABLE) from error
    geometry = QgsGeometry()
    geometry.fromWkb(wkb)
    return study_area_from_polygon(geometry, QgsCoordinateReferenceSystem(TYROL_CRS), context)
