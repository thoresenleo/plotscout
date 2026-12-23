# SPDX-License-Identifier: GPL-3.0-or-later
"""Capture a rectangle, polygon or radius center on the QGIS map canvas."""

from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY, QgsProject,
)
from qgis.gui import QgsMapCanvas, QgsMapMouseEvent, QgsMapTool, QgsRubberBand
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QPoint, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QCursor, QKeyEvent
from qgis.PyQt.QtWidgets import QApplication

from ..contracts import StudyArea, StudyAreaError, StudyAreaErrorCode
from .selection import (
    TYROL_CRS, study_area_from_polygon, study_area_from_radius, study_area_from_rectangle,
)


class StudyAreaMapTool(QgsMapTool):
    finished = pyqtSignal(object)
    segment_type = Qgis.GeometryType.Polygon
    max_vertices = 4000

    def __init__(
        self, canvas: QgsMapCanvas, project: QgsProject, color: tuple[int, int, int] = (30, 105, 175)
    ) -> None:
        super().__init__(canvas)
        self._project = project
        self._band = QgsRubberBand(canvas, self.segment_type)
        self._band.setStrokeColor(QColor(*color))
        self._band.setFillColor(QColor(*color, 45))
        self._band.setWidth(2)
        self.setCursor(QCursor(Qt.CursorShape.CrossCursor))
        self._drawing = False
        self._radius: float | None = None
        self._rectangle = False
        self._size: tuple[float, float, float] | None = None
        self._press: QPoint | None = None
        self._previous: QgsMapTool | None = None
        self._vertices: list[QgsPointXY] = []
        canvas.destinationCrsChanged.connect(self.cancel)

    def begin(
        self, radius_m: float | None = None, *, rectangle: bool = False,
        size: tuple[float, float, float] | None = None,
    ) -> None:
        """Start a capture. A size is width, height and rotation of a placed rectangle."""
        self.cancel()
        canvas = self.canvas()
        previous = canvas.mapTool()
        # Never return to another capture that this one interrupts.
        if isinstance(previous, StudyAreaMapTool):
            previous = previous._previous
        self._previous = previous
        self._radius = radius_m
        self._rectangle = rectangle
        self._size = size
        self._drawing = True
        canvas.setMapTool(self)
        canvas.setFocus()

    def canvasPressEvent(self, event: QgsMapMouseEvent) -> None:
        if (
            self._drawing and self._rectangle and not self._vertices
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._press = event.pos()
            self._vertices.append(QgsPointXY(event.mapPoint()))

    def canvasReleaseEvent(self, event: QgsMapMouseEvent) -> None:
        if not self._drawing:
            return
        if event.button() == Qt.MouseButton.RightButton:
            if self._radius is None and not self._rectangle and self._size is None:
                self._accept_polygon()
            else:
                self.cancel()
        elif event.button() == Qt.MouseButton.LeftButton:
            point = QgsPointXY(event.mapPoint())
            if self._size is not None:
                try:
                    result = self._sized(point)
                except StudyAreaError as error:
                    self._finish(error)
                else:
                    self._finish(result)
            elif self._radius is not None:
                try:
                    result = study_area_from_radius(
                        point, self._radius, self.canvas().mapSettings().destinationCrs(),
                        self._project.transformContext(),
                    )
                except StudyAreaError as error:
                    self._finish(error)
                else:
                    self._finish(result)
            elif self._rectangle:
                # A drag finishes on release. A click leaves the second corner open.
                if (
                    self._vertices
                    and (event.pos() - self._press).manhattanLength()
                    >= QApplication.startDragDistance()
                ):
                    self._vertices = self._corners(self._vertices[0], point)
                    self._accept_polygon()
            elif not self._vertices or self._vertices[-1] != point:
                if len(self._vertices) >= self.max_vertices:
                    self._accept_polygon()
                    return
                self._vertices.append(point)
                self._preview()

    def canvasMoveEvent(self, event: QgsMapMouseEvent) -> None:
        if self._drawing and self._size is not None:
            try:
                area = self._sized(QgsPointXY(event.mapPoint()))
            except StudyAreaError:
                self._band.reset(self.segment_type)
                return
            geometry = QgsGeometry()
            geometry.fromWkb(area.geometry_wkb)
            self._band.setToGeometry(geometry, QgsCoordinateReferenceSystem(TYROL_CRS))
        elif self._drawing and self._radius is None and self._vertices:
            self._preview(event.mapPoint())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._drawing:
            return
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            self.cancel()
        elif (self._radius, self._size) == (None, None) and not self._rectangle and event.key() in (
            Qt.Key.Key_Return, Qt.Key.Key_Enter
        ):
            event.accept()
            self._accept_polygon()
        elif self._radius is None and event.key() == Qt.Key.Key_Backspace:
            event.accept()
            if self._vertices:
                self._vertices.pop()
                self._preview()
        else:
            event.ignore()

    def _preview(self, cursor: QgsPointXY | None = None) -> None:
        self._band.reset(self.segment_type)
        points = self._vertices if cursor is None else [*self._vertices, cursor]
        if self._rectangle and len(points) == 2:
            points = self._corners(*points)
        for index, point in enumerate(points):
            self._band.addPoint(point, index == len(points) - 1)

    def _sized(self, center: QgsPointXY) -> StudyArea:
        return study_area_from_rectangle(
            center, *self._size, self.canvas().mapSettings().destinationCrs(),
            self._project.transformContext(),
        )

    @staticmethod
    def _corners(first: QgsPointXY, opposite: QgsPointXY) -> list[QgsPointXY]:
        """Return a rectangle aligned with the map view."""
        return [
            first, QgsPointXY(opposite.x(), first.y()),
            QgsPointXY(opposite), QgsPointXY(first.x(), opposite.y()),
        ]

    def _accept_polygon(self) -> None:
        if len(self._vertices) < 3:
            self._finish(StudyAreaError(StudyAreaErrorCode.INVALID_GEOMETRY))
            return
        ring = list(self._vertices)
        if ring[-1] != ring[0]:
            ring.append(ring[0])
        try:
            result = study_area_from_polygon(
                QgsGeometry.fromPolygonXY([ring]),
                self.canvas().mapSettings().destinationCrs(),
                self._project.transformContext(),
            )
        except StudyAreaError as error:
            self._finish(error)
        else:
            self._finish(result)

    def _finish(self, result: StudyArea | StudyAreaError | None) -> None:
        self._drawing = False
        canvas = self.canvas()
        previous, self._previous = self._previous, None
        if canvas.mapTool() is self:
            if previous is not None and not sip.isdeleted(previous):
                canvas.setMapTool(previous)
            else:
                canvas.unsetMapTool(self)
        self.finished.emit(result)

    def cancel(self) -> None:
        if self._drawing:
            self._finish(None)

    def deactivate(self) -> None:
        self._band.reset(self.segment_type)
        self._vertices.clear()
        super().deactivate()
        if self._drawing:
            self._drawing = False
            self._previous = None
            self.finished.emit(None)

    def dispose(self) -> None:
        self.cancel()
        self.canvas().destinationCrsChanged.disconnect(self.cancel)
        sip.delete(self._band)
        self.deleteLater()
