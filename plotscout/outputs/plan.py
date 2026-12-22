# SPDX-License-Identifier: GPL-3.0-or-later
"""Lay out a scaled site plan of one run and export it as PDF. Main thread only."""

from datetime import date
from pathlib import Path

from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsFeature, QgsFillSymbol, QgsGeometry,
    QgsLayoutExporter,
    QgsLayoutItemLabel, QgsLayoutItemLegend, QgsLayoutItemMap, QgsLayoutItemScaleBar,
    QgsLayoutPoint, QgsLayoutSize, QgsLegendStyle, QgsMapLayer, QgsPrintLayout,
    QgsProject, QgsRectangle, QgsSingleSymbolRenderer, QgsTextFormat,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QFont

from ..contracts import RunError, RunErrorCode, StudyArea

FILENAME = "plan.pdf"
# Paper width and height in millimetres, landscape.
PAPER_MM = {"A4": (297, 210), "A3": (420, 297)}
SCALES = (100, 200, 250, 500, 1000, 2000, 2500, 5000, 10_000, 20_000, 25_000, 50_000)
_MARGIN = 10
_FOOTER = 32


def fitting_scale(width_m: float, height_m: float, frame_mm: tuple[float, float]) -> int:
    """Smallest common scale that shows the area with a little room around it."""
    needed = max(width_m / frame_mm[0], height_m / frame_mm[1]) * 1000 * 1.08
    return next((scale for scale in SCALES if scale >= needed), SCALES[-1])


def _text(layout, text: str, size: float, x: float, y: float, width: float, height: float):
    label = QgsLayoutItemLabel(layout)
    label.setText(text)
    style = QgsTextFormat()
    style.setFont(QFont("Arial"))
    style.setSize(size)
    label.setTextFormat(style)
    layout.addLayoutItem(label)
    label.attemptMove(QgsLayoutPoint(x, y))
    label.attemptResize(QgsLayoutSize(width, height))
    return label


def _legend(layout, frame_item, layers, x: float, y: float) -> None:
    """Explain the colours of planning layers, listing only classes on the plan."""
    legend = QgsLayoutItemLegend(layout)
    legend.setTitle("")
    legend.setLinkedMap(frame_item)
    legend.setAutoUpdateModel(False)
    root = legend.model().rootGroup()
    root.clear()
    for layer in layers:
        root.addLayer(layer)
    legend.setLegendFilterByMapEnabled(True)
    legend.setColumnCount(min(3, len(layers) + 1))
    legend.setSplitLayer(True)
    legend.setSymbolHeight(2.5)
    legend.setSymbolWidth(4)
    for part in (QgsLegendStyle.Style.Subgroup, QgsLegendStyle.Style.SymbolLabel):
        style = QgsTextFormat()
        style.setFont(QFont("Arial"))
        style.setSize(7)
        legend.rstyle(part).setTextFormat(style)
    layout.addLayoutItem(legend)
    legend.attemptMove(QgsLayoutPoint(x, y))
    legend.adjustBoxSize()


def _outline(area: StudyArea) -> QgsVectorLayer:
    layer = QgsVectorLayer(f"Polygon?crs={area.crs_auth_id}", "area", "memory")
    geometry = QgsGeometry()
    geometry.fromWkb(area.geometry_wkb)
    feature = QgsFeature()
    feature.setGeometry(geometry)
    layer.dataProvider().addFeature(feature)
    layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({
        "style": "no", "outline_color": "200,30,90,255", "outline_width": "0.6",
        "outline_style": "dash",
    })))
    return layer


def write_plan(
    project: QgsProject,
    layers: list[QgsMapLayer],
    area: StudyArea,
    path: Path,
    paper: str,
    credit: str,
    german: bool,
    warning: str = "",
    legend_layers: tuple[QgsMapLayer, ...] = (),
) -> int:
    """Export the given layers, first on top, and return the scale denominator."""
    width, height = PAPER_MM[paper]
    frame = (width - 2 * _MARGIN, height - 2 * _MARGIN - _FOOTER)
    xmin, ymin, xmax, ymax = area.bounds
    scale = fitting_scale(xmax - xmin, ymax - ymin, frame)
    half_w, half_h = frame[0] * scale / 2000, frame[1] * scale / 2000
    middle_x, middle_y = (xmin + xmax) / 2, (ymin + ymax) / 2

    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.pageCollection().page(0).setPageSize(QgsLayoutSize(width, height))
    outline = _outline(area)

    frame_item = QgsLayoutItemMap(layout)
    layout.addLayoutItem(frame_item)
    frame_item.attemptMove(QgsLayoutPoint(_MARGIN, _MARGIN))
    frame_item.attemptResize(QgsLayoutSize(*frame))
    frame_item.setCrs(QgsCoordinateReferenceSystem(area.crs_auth_id))
    frame_item.setExtent(QgsRectangle(
        middle_x - half_w, middle_y - half_h, middle_x + half_w, middle_y + half_h
    ))
    frame_item.setLayers([outline, *layers])
    frame_item.setFrameEnabled(True)

    top = height - _MARGIN - _FOOTER + 3
    title = "Lageplan" if german else "Site plan"
    today = f"{date.today():%d.%m.%Y}" if german else date.today().isoformat()
    _text(layout, f"{title} 1:{scale} ({paper})", 13, _MARGIN, top, 90, 8)
    # Grid north equals the top of the page in the projected CRS.
    _text(layout, f"{today}   ↑ N", 9, _MARGIN, top + 8, 90, 6)

    bar = QgsLayoutItemScaleBar(layout)
    bar.setStyle("Single Box")
    bar.setLinkedMap(frame_item)
    bar.setUnits(Qgis.DistanceUnit.Meters)
    bar.setUnitLabel("m")
    bar.setNumberOfSegments(2)
    bar.setNumberOfSegmentsLeft(0)
    # One segment of roughly 20 mm on paper, rounded to a readable length.
    bar.setUnitsPerSegment(min(SCALES, key=lambda value: abs(value / 100 - scale / 50)) / 100 * 1.0)
    bar.setHeight(2.5)
    layout.addLayoutItem(bar)
    bar.attemptMove(QgsLayoutPoint(_MARGIN, top + 15))
    bar.update()

    if legend_layers:
        _legend(layout, frame_item, legend_layers, _MARGIN + 62, top)

    notice = (
        "Kein rechtsverbindlicher Plan." if german else "Not a legally binding plan."
    )
    source = _text(
        layout, "\n".join(filter(None, (credit, notice, warning))), 7,
        width - _MARGIN - 80, top, 80, _FOOTER - 3,
    )
    source.setHAlign(Qt.AlignmentFlag.AlignRight)

    exporter = QgsLayoutExporter(layout)
    settings = QgsLayoutExporter.PdfExportSettings()
    settings.dpi = 300
    if exporter.exportToPdf(str(path), settings) != QgsLayoutExporter.ExportResult.Success:
        raise RunError(RunErrorCode.OUTPUT)
    return scale
