# SPDX-License-Identifier: GPL-3.0-or-later
"""The dock: five steps from the site to the 3D export."""

from collections.abc import Callable

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsMapLayer,
    QgsMessageLog,
    QgsProject,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas, QgsMapLayerComboBox, QgsRubberBand
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QLocale, Qt, pyqtSlot
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..aoi.map_tool import StudyAreaMapTool
from ..aoi.selection import MAX_RADIUS_M, TYROL_CRS, study_area_from_rectangle
from ..contracts import StudyArea, StudyAreaError, StudyAreaErrorCode
from ..outputs.site_layers import find_layer_file, find_sun_data
from ..workflow.compute import ComputeJob
from ..workflow.run import RunController
from . import theme
from .basemap import BaseMapControls
from .building_step import BuildingStep
from .datasets import DatasetControls
from .export_step import ExportStep
from .saved import SavedAreaControls
from .steps import Calculations, Section, StepContext, Steps
from .sun_step import SunStep


_ERROR_MESSAGES = {
    StudyAreaErrorCode.NO_LAYER: (
        "Choose a polygon layer from the project.",
        "Wählen Sie einen Polygonlayer aus dem Projekt.",
    ),
    StudyAreaErrorCode.INVALID_LAYER: (
        "The layer cannot be used. Choose a valid polygon layer.",
        "Der Layer ist nicht verwendbar. Wählen Sie einen gültigen Polygonlayer.",
    ),
    StudyAreaErrorCode.NO_SELECTION: (
        "Select one feature in QGIS.",
        "Wählen Sie in QGIS genau ein Objekt aus.",
    ),
    StudyAreaErrorCode.MULTIPLE_SELECTION: (
        "Reduce the selection to one feature in QGIS.",
        "Reduzieren Sie die Auswahl in QGIS auf ein Objekt.",
    ),
    StudyAreaErrorCode.FEATURE_UNAVAILABLE: (
        "The selected feature is unavailable. Select it again in QGIS.",
        "Das Objekt ist nicht verfügbar. Wählen Sie es in QGIS erneut aus.",
    ),
    StudyAreaErrorCode.EMPTY_GEOMETRY: (
        "The selected feature has no geometry. Choose another feature.",
        "Das gewählte Objekt hat keine Geometrie. Wählen Sie ein anderes Objekt.",
    ),
    StudyAreaErrorCode.INVALID_GEOMETRY: (
        "The polygon geometry is invalid. Choose another feature or fix the geometry.",
        "Die Polygongeometrie ist ungültig. Wählen Sie ein anderes Objekt "
        "oder korrigieren Sie die Geometrie.",
    ),
    StudyAreaErrorCode.INVALID_CRS: (
        "The layer has no valid coordinate reference system. Check the layer CRS.",
        "Der Layer hat kein gültiges Koordinatenreferenzsystem. "
        "Prüfen Sie das Layer-KBS.",
    ),
    StudyAreaErrorCode.TRANSFORM_FAILED: (
        "The polygon could not be transformed. "
        "Check the layer CRS or choose another feature.",
        "Das Polygon konnte nicht transformiert werden. Prüfen Sie das Layer-KBS "
        "oder wählen Sie ein anderes Objekt.",
    ),
    StudyAreaErrorCode.AREA_TOO_LARGE: (
        "The area exceeds the limit. Choose a smaller polygon.",
        "Die Fläche überschreitet den Grenzwert. Wählen Sie ein kleineres Polygon.",
    ),
    StudyAreaErrorCode.BOUNDS_TOO_LARGE: (
        "The polygon's extent exceeds the limit. Choose a more compact polygon.",
        "Die Ausdehnung überschreitet den Grenzwert. "
        "Wählen Sie ein kompakteres Polygon.",
    ),
}
_VALIDATION_ERROR = (
    "The selection could not be checked. Try again or see the PlotScout message log.",
    "Die Auswahl konnte nicht geprüft werden. Versuchen Sie es erneut "
    "oder öffnen Sie die PlotScout-Protokollmeldungen.",
)


class PlotScoutDock(QDockWidget):
    def __init__(
        self,
        parent: QWidget,
        *,
        validate_study_area: Callable[[QgsVectorLayer], StudyArea],
        run_controller: RunController | None = None,
        map_canvas: QgsMapCanvas | None = None,
    ) -> None:
        super().__init__("PlotScout", parent)
        self.setObjectName("PlotScoutDock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self._validate_study_area = validate_study_area
        self._study_area: StudyArea | None = None
        self._layer: QgsVectorLayer | None = None
        self._run_controller = run_controller
        self._dataset_controls: DatasetControls | None = None
        self._map_tool = (
            StudyAreaMapTool(map_canvas, QgsProject.instance()) if map_canvas is not None else None
        )
        self._method: QComboBox | None = None
        self._saved: SavedAreaControls | None = None
        # True while the accepted area follows the typed rectangle size.
        self._sized_area = False
        self._outline = None
        if map_canvas is not None:
            self._outline = QgsRubberBand(map_canvas, Qgis.GeometryType.Polygon)
            self._outline.setStrokeColor(QColor(200, 30, 90))
            self._outline.setFillColor(QColor(0, 0, 0, 0))
            self._outline.setWidth(2)
        self._canvas = map_canvas

        # Use the QGIS UI language, including any override of the system locale.
        translation = QgsApplication.instance().translation().replace("-", "_")
        self._german = translation.split("_", 1)[0].lower() == "de"
        self._locale = QLocale("de" if self._german else "en")
        self._job = ComputeJob(QgsProject.instance(), self)
        self._build_ui()
        theme.apply(self)

        self._layer_picker.layerChanged.connect(self._set_layer)
        self._apply_button.clicked.connect(self._apply_selection)
        project = QgsProject.instance()
        self._transform_context = project.transformContext()
        project.transformContextChanged.connect(self._transform_context_changed)
        if self._map_tool is not None:
            self._map_tool.finished.connect(self._capture_finished)
            project.cleared.connect(self._capture_input_changed)
        for signal in (project.layersAdded, project.layersRemoved, project.cleared):
            signal.connect(self._refresh_steps)
        self._set_layer(self._layer_picker.currentLayer())
        if self._method is not None:
            # An empty project has no polygon to select, drawing always works.
            self._method.setCurrentIndex(self._method.findData("rectangle"))
        self._refresh_steps()
        self._steps.open("site")

    @property
    def study_area(self) -> StudyArea | None:
        """Return the snapshot accepted for the current input, if any."""
        return self._study_area

    def _label(self, english: str, german: str) -> str:
        return german if self._german else english

    def _build_ui(self) -> None:
        panel = QWidget()
        panel.setObjectName("PlotScoutPanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(0)
        steps = self._steps = Steps()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(steps)
        panel_layout.addWidget(scroll)
        self.setWidget(panel)
        label = self._label

        site = steps.add("site", label("Site", "Standort"))
        data = steps.add("data", label("Data", "Daten"))
        sun = steps.add("sun", label("Sun", "Sonne"))
        building = steps.add("building", label("Building", "Gebäude"))
        export = steps.add("export", label("Export", "Export"))
        steps.finish()

        area = QWidget()
        area.setObjectName("PlotScoutStudyArea")
        layout = QVBoxLayout(area)
        layout.setContentsMargins(0, 0, 0, 0)
        region = QLabel(label("Tyrol (Austria)", "Tirol (Österreich)"))
        region.setObjectName("PlotScoutRegion")
        region.setWordWrap(True)
        region.setProperty("muted", True)
        layout.addWidget(region)
        if self._canvas is not None:
            layout.addWidget(BaseMapControls(area, self._canvas, self._label))

        if self._map_tool is not None:
            self._method = QComboBox()
            self._method.setObjectName("PlotScoutAreaMethod")
            for value, text in (
                ("layer", self._label("Selected polygon", "Ausgewähltes Polygon")),
                ("rectangle", self._label("Rectangle", "Rechteck")),
                ("sized", self._label("Rectangle with size", "Rechteck mit Maßen")),
                ("draw", self._label("Draw polygon", "Polygon zeichnen")),
                ("radius", self._label("Point and radius", "Punkt und Radius")),
            ):
                self._method.addItem(text, value)
            method_label = QLabel(self._label("&Area method", "&Gebietsmethode"))
            method_label.setBuddy(self._method)
            layout.addWidget(method_label)
            layout.addWidget(self._method)

        self._layer_controls = QWidget()
        layer_layout = QVBoxLayout(self._layer_controls)
        layer_layout.setContentsMargins(0, 0, 0, 0)
        self._layer_picker = QgsMapLayerComboBox()
        self._layer_picker.setObjectName("PlotScoutPolygonLayer")
        self._layer_picker.setFilters(Qgis.LayerFilter.PolygonLayer)
        self._layer_picker.setMinimumContentsLength(12)
        self._layer_picker.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        layer_label = QLabel(self._label("&Polygon layer", "&Polygonlayer"))
        layer_label.setBuddy(self._layer_picker)
        layer_layout.addWidget(layer_label)
        layer_layout.addWidget(self._layer_picker)
        self._apply_button = QPushButton(
            self._label("&Apply selection", "&Auswahl übernehmen")
        )
        self._apply_button.setObjectName("PlotScoutApplySelection")
        layer_layout.addWidget(self._apply_button)
        layout.addWidget(self._layer_controls)
        if self._method is not None:
            self._build_capture_controls(layout)
            self._saved = SavedAreaControls(area, self._label)
            self._saved.loaded.connect(self._area_loaded)

        self._status = QLabel()
        self._status.setObjectName("PlotScoutStudyAreaStatus")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        if self._saved is not None:
            saved = Section(label("Saved areas", "Gespeicherte Gebiete"), "PlotScoutMore_saved")
            saved.content.addWidget(self._saved)
            layout.addWidget(saved)
        site.addWidget(area)

        self._run_footer = QFrame()
        self._run_footer.setProperty("footer", True)
        if self._run_controller is not None:
            footer = QVBoxLayout(self._run_footer)
            footer.setContentsMargins(9, 6, 9, 9)
            self._dataset_controls = DatasetControls(
                panel, self._run_controller, self._label, data, footer
            )
            self._dataset_controls.busy_changed.connect(
                lambda busy: area.setEnabled(not busy)
            )
            self._dataset_controls.busy_changed.connect(self._show_footer)
        panel_layout.addWidget(self._run_footer)

        calculations = Calculations(self._job, label)
        panel_layout.addWidget(calculations)
        context = StepContext(label, self._locale, calculations, self)
        self._sun = SunStep(context)
        self._building = BuildingStep(context, self._sun, self._canvas)
        self._export = ExportStep(context, lambda: self._building.design)
        sun.addWidget(self._sun)
        building.addWidget(self._building)
        export.addWidget(self._export)
        self._building.design_changed.connect(self._design_changed)
        self._sun.data_wanted.connect(self._select_sun_data)
        self._download_busy = False
        steps.changed.connect(lambda _key: self._show_footer())

    def _show_footer(self, busy: bool | None = None) -> None:
        """The download button belongs to the first two steps."""
        if busy is not None:
            self._download_busy = busy
        self._run_footer.setVisible(
            self._run_controller is not None
            and (self._download_busy or self._steps.current in ("site", "data"))
        )

    def _select_sun_data(self) -> None:
        if self._dataset_controls is not None:
            self._dataset_controls.select_sun_data()
        self._steps.open("data")

    def _design_changed(self) -> None:
        self._steps.set_done("building", self._building.design is not None)
        self._export.refresh()

    def _refresh_steps(self, *_args) -> None:
        """Loaded layers decide what the later steps can do."""
        project = QgsProject.instance()
        sun = find_sun_data(project) is not None
        self._steps.set_done(
            "data", sun or find_layer_file(project, "terrain") is not None
        )
        self._steps.set_done("sun", sun)
        self._sun.refresh()
        self._building.refresh()
        self._export.refresh()

    def _build_capture_controls(self, layout: QVBoxLayout) -> None:
        self._capture_controls = QWidget()
        capture_layout = QVBoxLayout(self._capture_controls)
        capture_layout.setContentsMargins(0, 0, 0, 0)
        self._radius_label = QLabel(self._label("&Radius", "&Radius"))
        self._radius = QSpinBox()
        self._radius.setObjectName("PlotScoutRadius")
        self._radius.setRange(1, MAX_RADIUS_M)
        self._radius.setValue(100)
        self._radius.setSuffix(" m")
        self._radius_label.setBuddy(self._radius)
        self._capture_button = QPushButton()
        self._capture_button.setObjectName("PlotScoutCaptureArea")
        self._size_controls = QWidget()
        size_layout = QVBoxLayout(self._size_controls)
        size_layout.setContentsMargins(0, 0, 0, 0)
        self._size_spins = []
        for name, caption, limits, value, suffix in (
            ("Width", self._label("&Width", "&Breite"), (1, 10_000), 50, " m"),
            ("Height", self._label("&Height", "H&öhe"), (1, 10_000), 30, " m"),
            ("Rotation", self._label("R&otation", "&Drehung"), (-180, 180), 0, " °"),
        ):
            spin = QDoubleSpinBox()
            spin.setObjectName(f"PlotScoutRectangle{name}")
            spin.setLocale(self._locale)
            spin.setRange(*limits)
            spin.setValue(value)
            spin.setSuffix(suffix)
            spin.setKeyboardTracking(False)
            if name == "Rotation":
                spin.setToolTip(self._label("Counterclockwise.", "Gegen den Uhrzeigersinn."))
            text = QLabel(caption)
            text.setBuddy(spin)
            size_layout.addWidget(text)
            size_layout.addWidget(spin)
            spin.valueChanged.connect(self._size_changed)
            self._size_spins.append(spin)
        capture_layout.addWidget(self._size_controls)
        capture_layout.addWidget(self._radius_label)
        capture_layout.addWidget(self._radius)
        capture_layout.addWidget(self._capture_button)
        self._capture_controls.hide()
        layout.addWidget(self._capture_controls)
        self._method.currentIndexChanged.connect(self._capture_input_changed)
        self._radius.valueChanged.connect(self._capture_input_changed)
        self._capture_button.clicked.connect(self._start_capture)

    @pyqtSlot()
    def _capture_input_changed(self) -> None:
        self._map_tool.cancel()
        method = self._method.currentData()
        self._layer_controls.setVisible(method == "layer")
        self._capture_controls.setVisible(method != "layer")
        self._radius_label.setVisible(method == "radius")
        self._radius.setVisible(method == "radius")
        self._size_controls.setVisible(method == "sized")
        if method == "layer":
            self._selection_changed()
        else:
            self._set_area(None)
            self._capture_button.setText(self._label(
                "&Choose point on map", "&Punkt in der Karte wählen"
            ) if method in ("radius", "sized") else self._label(
                "&Draw on map", "&In Karte zeichnen"
            ))
            self._status.setText(self._label(
                "Capture the study area on the map.", "Legen Sie das Gebiet in der Karte fest."
            ))

    @pyqtSlot()
    def _start_capture(self) -> None:
        self._set_area(None)
        method = self._method.currentData()
        radius = self._radius.value() if method == "radius" else None
        size = self._size() if method == "sized" else None
        self._map_tool.begin(radius, rectangle=method == "rectangle", size=size)
        if method == "sized":
            message = self._label(
                "Click the rectangle's center on the map. Esc cancels.",
                "Klicken Sie den Mittelpunkt des Rechtecks in der Karte an. Esc bricht ab.",
            )
        elif method == "rectangle":
            message = self._label(
                "Drag a rectangle or click two opposite corners. Esc cancels.",
                "Rechteck aufziehen oder zwei gegenüberliegende Ecken anklicken. Esc bricht ab.",
            )
        elif radius is None:
            message = self._label(
                "Left-click vertices. Right-click or press Enter to finish. Esc cancels.",
                "Eckpunkte links anklicken. Rechtsklick oder Eingabe schließt das Polygon ab. "
                "Esc bricht ab.",
            )
        else:
            message = self._label("Click the center on the map. Esc cancels.",
                                  "Wählen Sie den Mittelpunkt in der Karte. Esc bricht ab.")
        self._status.setText(message)

    def _capture_finished(self, result: StudyArea | StudyAreaError | None) -> None:
        if isinstance(result, StudyArea):
            self._show_area(result)
            self._sized_area = self._method.currentData() == "sized"
        elif isinstance(result, StudyAreaError):
            self._status.setText(self._label(*_ERROR_MESSAGES[result.code]))
        else:
            self._status.setText(self._label("Map capture canceled.", "Kartenerfassung abgebrochen."))

    def _size(self) -> tuple[float, float, float]:
        return tuple(spin.value() for spin in self._size_spins)

    def _size_changed(self, *_args) -> None:
        """Resize or turn a placed rectangle around its center."""
        self._map_tool.cancel()
        if not self._sized_area or self._study_area is None:
            return
        previous = self._study_area
        geometry = QgsGeometry()
        geometry.fromWkb(previous.geometry_wkb)
        try:
            area = study_area_from_rectangle(
                geometry.centroid().asPoint(), *self._size(),
                QgsCoordinateReferenceSystem(TYROL_CRS),
                QgsProject.instance().transformContext(),
            )
        except StudyAreaError as error:
            self._status.setText(self._label(*_ERROR_MESSAGES[error.code]))
            return
        self._show_area(area)
        self._sized_area = True

    def _area_loaded(self, result: StudyArea | StudyAreaError) -> None:
        self._map_tool.cancel()
        if isinstance(result, StudyAreaError):
            self._status.setText(self._label(*_ERROR_MESSAGES.get(result.code, _VALIDATION_ERROR)))
            return
        self._show_area(result)
        project = QgsProject.instance()
        extent = QgsCoordinateTransform(
            QgsCoordinateReferenceSystem(TYROL_CRS),
            self._canvas.mapSettings().destinationCrs(), project,
        )
        geometry = QgsGeometry()
        geometry.fromWkb(result.geometry_wkb)
        box = extent.transformBoundingBox(geometry.boundingBox())
        box.scale(2)
        self._canvas.setExtent(box)
        self._canvas.refresh()

    def closeEvent(self, event) -> None:
        if self._map_tool is not None:
            self._map_tool.cancel()
        if self._job is not None:
            self._building.cancel_drawing()
        super().closeEvent(event)

    def dispose(self) -> None:
        """Release map items, project signals and a running calculation."""
        project = QgsProject.instance()
        if self._job is not None:
            for signal in (project.layersAdded, project.layersRemoved, project.cleared):
                signal.disconnect(self._refresh_steps)
            self._building.dispose()
            self._job.shutdown()
            self._job = None
        if self._map_tool is not None:
            project = QgsProject.instance()
            project.cleared.disconnect(self._capture_input_changed)
            project.transformContextChanged.disconnect(self._transform_context_changed)
            self._map_tool.dispose()
            self._map_tool = None
        if self._outline is not None:
            sip.delete(self._outline)
            self._outline = None

    # QGIS 3.44 Desktop rejects this connection with a typed PyQt decorator.
    def _set_layer(self, layer: QgsMapLayer | None) -> None:
        if layer is not None and layer is self._layer:
            return
        if self._layer is not None:
            self._layer.selectionChanged.disconnect(self._selection_changed)
            self._layer.layerModified.disconnect(self._selection_changed)
            self._layer.crsChanged.disconnect(self._selection_changed)
            self._layer.dataSourceChanged.disconnect(self._selection_changed)
            self._layer.willBeDeleted.disconnect(self._clear_layer)

        self._layer = layer if isinstance(layer, QgsVectorLayer) else None
        if self._layer is not None:
            self._layer.selectionChanged.connect(self._selection_changed)
            self._layer.layerModified.connect(self._selection_changed)
            self._layer.crsChanged.connect(self._selection_changed)
            self._layer.dataSourceChanged.connect(self._selection_changed)
            self._layer.willBeDeleted.connect(self._clear_layer)

        self._selection_changed()

    @pyqtSlot()
    def _clear_layer(self) -> None:
        self._set_layer(None)

    @pyqtSlot()
    def _transform_context_changed(self) -> None:
        context = QgsProject.instance().transformContext()
        if context != self._transform_context:
            self._transform_context = context
            if self._method is None:
                self._selection_changed()
            else:
                self._capture_input_changed()

    @pyqtSlot()
    def _selection_changed(self) -> None:
        if self._method is not None and self._method.currentData() != "layer":
            return
        had_study_area = self._study_area is not None
        self._set_area(None)
        count = self._layer.selectedFeatureCount() if self._layer is not None else 0
        self._apply_button.setEnabled(count == 1)

        if self._layer is None:
            message = self._label(
                "Add or choose a polygon layer in the project.",
                "Fügen Sie einen Polygonlayer hinzu oder wählen Sie einen aus.",
            )
        elif count == 0:
            message = self._label(*_ERROR_MESSAGES[StudyAreaErrorCode.NO_SELECTION])
        elif count > 1:
            message = self._label(
                "{count} features selected. Select just one in QGIS.",
                "{count} Objekte ausgewählt. Wählen Sie in QGIS genau eines aus.",
            ).format(count=self._locale.toString(count))
        elif had_study_area:
            message = self._label(
                "The input changed. Apply the selection again.",
                "Die Eingabe hat sich geändert. Übernehmen Sie die Auswahl erneut.",
            )
        else:
            message = self._label(
                "One feature selected. Apply the selection to check the study area.",
                "Ein Objekt ausgewählt. Übernehmen Sie die Auswahl zur Prüfung.",
            )
        self._status.setText(message)

    @pyqtSlot()
    def _apply_selection(self) -> None:
        layer = self._layer
        if layer is None or layer.selectedFeatureCount() != 1:
            self._selection_changed()
            return

        self._set_area(None)
        try:
            area = self._validate_study_area(layer)
        except StudyAreaError as error:
            self._status.setText(
                self._label(*_ERROR_MESSAGES.get(error.code, _VALIDATION_ERROR))
            )
            return
        except Exception as error:
            QgsMessageLog.logMessage(
                f"Study area validation failed (study_area_unexpected_error): "
                f"{type(error).__name__}",
                "PlotScout",
                Qgis.MessageLevel.Critical,
            )
            self._status.setText(self._label(*_VALIDATION_ERROR))
            return

        self._show_area(area)

    def _set_area(self, area: StudyArea | None) -> None:
        self._steps.set_done("site", area is not None)
        self._sun.set_study_area(area)
        self._study_area = area
        self._sized_area = False
        if self._saved is not None:
            self._saved.set_study_area(area)
        if self._outline is not None:
            if area is None:
                self._outline.reset(Qgis.GeometryType.Polygon)
            else:
                geometry = QgsGeometry()
                geometry.fromWkb(area.geometry_wkb)
                self._outline.setToGeometry(geometry, QgsCoordinateReferenceSystem(TYROL_CRS))
        if self._dataset_controls is not None:
            self._dataset_controls.set_study_area(area)

    def _show_area(self, study_area: StudyArea) -> None:
        self._set_area(study_area)
        area_m2 = study_area.area_m2
        if area_m2 >= 1_000_000:
            area = f"{self._locale.toString(area_m2 / 1_000_000, 'f', 2)} km²"
        elif area_m2 < 0.01:
            area = f"< {self._locale.toString(0.01, 'f', 2)} m²"
        else:
            area = f"{self._locale.toString(area_m2, 'f', 2)} m²"
        self._status.setText(
            self._label(
                "Study area accepted · {area}",
                "Untersuchungsgebiet übernommen · {area}",
            ).format(area=area)
        )
