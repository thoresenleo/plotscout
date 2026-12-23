# SPDX-License-Identifier: GPL-3.0-or-later
"""Step 4: a simple building mass, its figures and its shadow on the neighbours.

The design is stored in the QGIS project and drawn on the map.
"""

import json

from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY, QgsProject,
)
from qgis.gui import QgsMapCanvas, QgsRubberBand
from qgis.PyQt import sip
from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from ..aoi.map_tool import StudyAreaMapTool
from ..analysis.sun import to_local
from ..aoi.selection import TYROL_CRS
from ..contracts import RunError, StudyArea, StudyAreaError
from ..design.building import (
    BASEMENT_FLOORS, FLAT, FLOOR_HEIGHT_M, FLOORS, GABLE, PITCH_DEG, SLAB_M, WORKING_SPACE_M,
    Design, DesignError, clean_ring, figures, mean_terrain, rectangle, validate,
)
from ..outputs.scene import read_footprints
from ..outputs.site_layers import (
    add_loss_layer, add_shadow_layer, find_layer_file, find_sun_data,
)
from ..workflow.site import compute_impact, load_grid
from .steps import Section, StepContext, note, primary
from .sun_step import SunStep

PROJECT_SCOPE, PROJECT_KEY = "PlotScout", "design"
# Centre, length, width and rotation of a rectangle, so it stays adjustable.
RECTANGLE_KEY = "design_rectangle"
EMBER_RGB = (184, 72, 26)

_DESIGN_ERRORS = {
    "footprint_points": ("The outline needs at least three different corners.",
                         "Der Grundriss braucht mindestens drei verschiedene Ecken."),
    "footprint_crosses": ("The outline crosses itself. Draw it again without crossings.",
                          "Der Grundriss überschneidet sich. Zeichnen Sie ihn neu ohne Kreuzungen."),
    "footprint_size": ("The footprint must be between 1 m² and 10 ha.",
                       "Die Grundfläche muss zwischen 1 m² und 10 ha liegen."),
    "stored_design": ("The design stored in this project cannot be read. Draw it again.",
                      "Der im Projekt gespeicherte Entwurf ist nicht lesbar. Zeichnen Sie ihn neu."),
}
_INPUT_ERROR = ("Check the values of the design.", "Prüfen Sie die Werte des Entwurfs.")


class BuildingStep(QWidget):
    design_changed = pyqtSignal()

    def __init__(
        self, context: StepContext, sun: SunStep, canvas: QgsMapCanvas | None
    ) -> None:
        super().__init__()
        self._context = context
        self._sun = sun
        self._canvas = canvas
        label = self._label = context.label
        self._footprint: tuple = ()
        # Centre of a rectangle with size, which follows later size changes.
        self._centre: tuple[float, float] | None = None
        # Centre and sizes that made the current footprint, if it is a rectangle.
        self._rectangle: tuple[float, ...] | None = None
        # Project entries of the last deleted design.
        self._deleted: tuple | None = None
        self._design: Design | None = None
        self._outlines_key = None
        self._outlines: list[QgsGeometry] = []
        self._loading = False
        self._grid = None
        self._grid_key = None
        self._tool = None
        self._outline = None
        if canvas is not None:
            self._tool = StudyAreaMapTool(canvas, QgsProject.instance(), EMBER_RGB)
            self._tool.finished.connect(self._captured)
            self._outline = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
            self._outline.setStrokeColor(QColor(*EMBER_RGB))
            self._outline.setFillColor(QColor(*EMBER_RGB, 70))
            self._outline.setWidth(2)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        def field(target: QVBoxLayout, text: str, widget: QWidget, name: str) -> QLabel:
            widget.setObjectName(name)
            caption = QLabel(text)
            caption.setWordWrap(True)
            caption.setBuddy(widget)
            target.addWidget(caption)
            target.addWidget(widget)
            return caption

        def decimal(limits, value, suffix, step=0.1) -> QDoubleSpinBox:
            spin = QDoubleSpinBox()
            spin.setLocale(context.locale)
            spin.setRange(*limits)
            spin.setValue(value)
            spin.setSuffix(suffix)
            spin.setSingleStep(step)
            spin.setKeyboardTracking(False)
            return spin

        def whole(limits, value) -> QSpinBox:
            spin = QSpinBox()
            spin.setRange(*limits)
            spin.setValue(value)
            spin.setKeyboardTracking(False)
            return spin

        self._shape = QComboBox()
        self._shape.addItem(label("Draw corners", "Ecken zeichnen"), "draw")
        self._shape.addItem(label("Rectangle with size", "Rechteck mit Maßen"), "sized")
        field(layout, label("&Outline", "&Grundriss"), self._shape, "PlotScoutDesignShape")

        self._size_controls = QWidget()
        sizes = QVBoxLayout(self._size_controls)
        sizes.setContentsMargins(0, 0, 0, 0)
        self._width = decimal((1, 300), 12, " m", 0.5)
        self._depth = decimal((1, 300), 9, " m", 0.5)
        self._rotation = decimal((-180, 180), 0, " °", 5)
        field(sizes, label("&Length", "&Länge"), self._width, "PlotScoutDesignWidth")
        field(sizes, label("&Width", "&Breite"), self._depth, "PlotScoutDesignDepth")
        field(sizes, label("R&otation (counterclockwise)", "&Drehung (gegen Uhrzeiger)"),
              self._rotation, "PlotScoutDesignRotation")
        layout.addWidget(self._size_controls)
        self._size_controls.hide()

        self._draw = QPushButton()
        self._draw.setObjectName("PlotScoutDesignDraw")
        layout.addWidget(self._draw)
        self._hint = note(name="PlotScoutDesignHint", muted=True)
        layout.addWidget(self._hint)

        self._floors = whole(FLOORS, 2)
        field(layout, label("Storeys above ground", "Geschosse über Erde"),
              self._floors, "PlotScoutDesignFloors")
        self._floor_height = decimal(FLOOR_HEIGHT_M, 3.0, " m")
        field(layout, label("Storey height", "Geschosshöhe"), self._floor_height,
              "PlotScoutDesignFloorHeight")
        self._roof = QComboBox()
        self._roof.addItem(label("Flat roof", "Flachdach"), FLAT)
        self._roof.addItem(label("Gable roof", "Satteldach"), GABLE)
        field(layout, label("&Roof", "Dach&form"), self._roof, "PlotScoutDesignRoof")
        self._gable = QWidget()
        gable = QVBoxLayout(self._gable)
        gable.setContentsMargins(0, 0, 0, 0)
        self._pitch = decimal(PITCH_DEG, 35.0, " °", 1)
        field(gable, label("Roof pitch", "Dachneigung"), self._pitch, "PlotScoutDesignPitch")
        self._across = QCheckBox(label("Turn the ridge by 90°", "First um 90° drehen"))
        self._across.setObjectName("PlotScoutDesignRidgeAcross")
        gable.addWidget(self._across)
        layout.addWidget(self._gable)
        self._gable.hide()
        self._basement = whole(BASEMENT_FLOORS, 0)
        field(layout, label("Basement storeys", "Kellergeschosse"), self._basement,
              "PlotScoutDesignBasement")

        advanced = Section(label("Advanced", "Erweitert"), "PlotScoutMore_building")
        self._basement_height = decimal(FLOOR_HEIGHT_M, 2.8, " m")
        field(advanced.content, label("Basement storey height", "Höhe je Kellergeschoss"),
              self._basement_height, "PlotScoutDesignBasementHeight")
        self._slab = decimal(SLAB_M, 0.3, " m", 0.05)
        field(advanced.content, label("Floor slab below the lowest floor",
                                      "Bodenplatte unter dem untersten Geschoss"),
              self._slab, "PlotScoutDesignSlab")
        self._space = decimal(WORKING_SPACE_M, 0.0, " m")
        field(advanced.content, label("Working space around the pit",
                                      "Arbeitsraum rund um die Baugrube"),
              self._space, "PlotScoutDesignWorkingSpace")
        self._automatic = QCheckBox(label("Ground floor level from terrain",
                                          "Erdgeschoss-Höhe aus Gelände"))
        self._automatic.setObjectName("PlotScoutDesignAutoLevel")
        self._automatic.setChecked(True)
        advanced.content.addWidget(self._automatic)
        self._level = decimal((-400, 4900), 600.0, " m")
        self._level_caption = field(
            advanced.content, label("Ground floor level (sea level)",
                                    "Erdgeschoss-Höhe (über Adria)"),
            self._level, "PlotScoutDesignLevel",
        )
        layout.addWidget(advanced)

        heading = QLabel(label("Figures", "Kennzahlen"))
        heading.setProperty("heading", True)
        layout.addWidget(heading)
        self._figures = note(name="PlotScoutDesignFigures")
        layout.addWidget(self._figures)

        self._impact = primary(QPushButton(label(
            "&Shadow on neighbours", "Schatten auf &Nachbarn"
        )))
        self._impact.setObjectName("PlotScoutDesignImpact")
        layout.addWidget(self._impact)
        self._moment = note(name="PlotScoutDesignMoment", muted=True)
        layout.addWidget(self._moment)
        self._result = note(name="PlotScoutDesignResult")
        self._result.hide()
        layout.addWidget(self._result)
        self._remove = QPushButton(label("Delete design", "Entwurf löschen"))
        self._remove.setObjectName("PlotScoutDesignDelete")
        layout.addWidget(self._remove)
        self._restore = QPushButton(label("&Undo delete", "Löschen &rückgängig"))
        self._restore.setObjectName("PlotScoutDesignUndo")
        layout.addWidget(self._restore)

        self._shape.currentIndexChanged.connect(self._shape_changed)
        self._draw.clicked.connect(self._start_drawing)
        self._remove.clicked.connect(self.clear)
        self._restore.clicked.connect(self._undo_delete)
        self._impact.clicked.connect(self._calculate)
        for spin in (self._width, self._depth, self._rotation):
            spin.valueChanged.connect(self._resize)
        for spin in (self._floors, self._floor_height, self._pitch, self._basement,
                     self._basement_height, self._slab, self._space, self._level):
            spin.valueChanged.connect(self._input)
        self._across.toggled.connect(self._input)
        self._automatic.toggled.connect(self._level_mode_changed)
        self._roof.currentIndexChanged.connect(self._input)
        sun.moment_changed.connect(self._update_moment)
        context.calculations.busy_changed.connect(lambda _busy: self._update_buttons())
        project = QgsProject.instance()
        project.readProject.connect(self._load)
        project.cleared.connect(self._reset)
        self._shape_changed()
        self._update_moment()
        self._load()

    @property
    def design(self) -> Design | None:
        return self._design

    def cancel_drawing(self) -> None:
        if self._tool is not None:
            self._tool.cancel()

    def _shape_changed(self, *_args) -> None:
        self.cancel_drawing()
        sized = self._shape.currentData() == "sized"
        self._size_controls.setVisible(sized)
        self._draw.setText(
            self._label("&Place on map", "In Karte &setzen") if sized
            else self._label("&Draw on map", "In Karte &zeichnen")
        )

    def _start_drawing(self) -> None:
        if self._tool is None:
            return
        self._hint.setVisible(True)
        if self._shape.currentData() == "sized":
            self._tool.begin(
                size=(self._width.value(), self._depth.value(), self._rotation.value())
            )
            self._hint.setText(self._label(
                "Click the centre of the building on the map. Esc cancels.",
                "Klicken Sie die Mitte des Gebäudes in der Karte an. Esc bricht ab.",
            ))
        else:
            self._tool.begin()
            self._hint.setText(self._label(
                "Left-click the corners. Right-click or Enter finishes, Backspace removes "
                "the last corner, Esc cancels.",
                "Ecken links anklicken. Rechtsklick oder Eingabe schließt ab, Rücktaste "
                "nimmt die letzte Ecke zurück, Esc bricht ab.",
            ))

    def _captured(self, result: StudyArea | StudyAreaError | None) -> None:
        if isinstance(result, StudyArea):
            geometry = QgsGeometry()
            geometry.fromWkb(result.geometry_wkb)
            parts = geometry.asMultiPolygon() if geometry.isMultipart() else [geometry.asPolygon()]
            ring = [(point.x(), point.y()) for point in parts[0][0]]
            centre = None
            if self._shape.currentData() == "sized":
                middle = geometry.centroid().asPoint()
                centre = (middle.x(), middle.y())
            self.set_footprint(ring, centre)
        elif isinstance(result, StudyAreaError):
            self._hint.setText(self._label(*_DESIGN_ERRORS["footprint_crosses"]))
        else:
            self._update_hint()

    def set_footprint(self, points, centre: tuple[float, float] | None = None) -> None:
        """Replace the outline, in EPSG:31254 metres."""
        self._footprint = clean_ring(points)
        self._centre = centre
        self._rectangle = None if centre is None else (
            *centre, self._width.value(), self._depth.value(), self._rotation.value()
        )
        if self._footprint:
            self._deleted = None
        self._input()

    def _resize(self, *_args) -> None:
        if self._loading or self._centre is None or self._shape.currentData() != "sized":
            return
        self.set_footprint(rectangle(
            *self._centre, self._width.value(), self._depth.value(), self._rotation.value()
        ), self._centre)

    def _current(self) -> Design:
        return Design(
            self._footprint,
            floors=self._floors.value(),
            floor_height_m=self._floor_height.value(),
            roof=self._roof.currentData(),
            pitch_deg=self._pitch.value(),
            ridge_across=self._across.isChecked(),
            basement_floors=self._basement.value(),
            basement_height_m=self._basement_height.value(),
            ground_level_m=None if self._automatic.isChecked() else self._level.value(),
            slab_m=self._slab.value(),
            working_space_m=self._space.value(),
        )

    def _level_mode_changed(self, automatic: bool) -> None:
        """A typed level starts from the level taken from the terrain."""
        if not automatic and not self._loading and self._design is not None:
            terrain = self._terrain()
            if terrain is not None:
                level = mean_terrain(self._design, terrain.heights, terrain.transform)
                if level is not None:
                    self._level.blockSignals(True)
                    self._level.setValue(level)
                    self._level.blockSignals(False)
        self._input()

    def _input(self, *_args) -> None:
        self._gable.setVisible(self._roof.currentData() == GABLE)
        manual = not self._automatic.isChecked()
        self._level.setVisible(manual)
        self._level_caption.setVisible(manual)
        if self._loading:
            return
        self._result.hide()
        self._design, problem = None, ""
        if self._footprint:
            design = self._current()
            try:
                validate(design)
            except DesignError as error:
                problem = self._label(*_DESIGN_ERRORS.get(error.code, _INPUT_ERROR))
            else:
                self._design = design
                self._store()
        self._show(problem)

    def _show(self, problem: str = "") -> None:
        """Outline on the map, figures and buttons for the current design."""
        if self._outline is not None:
            if self._footprint:
                ring = QgsGeometry.fromWkt("POLYGON((" + ",".join(
                    f"{x:.3f} {y:.3f}" for x, y in (*self._footprint, self._footprint[0])
                ) + "))")
                self._outline.setToGeometry(ring, QgsCoordinateReferenceSystem(TYROL_CRS))
            else:
                self._outline.reset(Qgis.GeometryType.Polygon)
        self._update_figures(problem)
        self._update_hint()
        self._update_buttons()
        self.design_changed.emit()

    def _update_hint(self) -> None:
        self._hint.setText(
            self._label("Draw the outline of your building on the map.",
                        "Zeichnen Sie den Grundriss Ihres Gebäudes in die Karte.")
            if not self._footprint else ""
        )
        self._hint.setVisible(not self._footprint)

    def _terrain(self):
        """The loaded terrain grid, read once per file."""
        project = QgsProject.instance()
        data = find_sun_data(project)
        if data is not None:
            path = data.terrain
        else:
            found = find_layer_file(project, "terrain")
            path = None if found is None else found[0]
        if path is None or not path.is_file():
            self._grid = self._grid_key = None
            return None
        key = (path, path.stat().st_mtime_ns)
        if key != self._grid_key:
            try:
                self._grid = load_grid(path)
            except RunError:
                self._grid = None
            self._grid_key = key
        return self._grid

    def _update_figures(self, problem: str = "") -> None:
        label = self._label
        if self._design is None:
            self._figures.setText(problem or label(
                "Figures appear once there is an outline.",
                "Kennzahlen erscheinen, sobald ein Grundriss da ist.",
            ))
            return
        terrain = self._terrain()
        result = figures(
            self._design,
            None if terrain is None else terrain.heights,
            None if terrain is None else terrain.transform,
        )
        locale = self._context.locale

        def number(value: float, decimals: int = 0) -> str:
            return locale.toString(float(value), "f", decimals)

        rows = [
            label("Footprint: {v} m²", "Grundfläche: {v} m²").format(
                v=number(result.footprint_m2)),
            label("Gross floor area: {v} m²", "Brutto-Geschossfläche: {v} m²").format(
                v=number(result.floor_area_m2)),
            label("Volume above ground: {v} m³", "Rauminhalt über Erde: {v} m³").format(
                v=number(result.volume_above_m3)),
        ]
        if result.volume_below_m3:
            rows.append(label("Volume below ground: {v} m³", "Rauminhalt unter Erde: {v} m³")
                        .format(v=number(result.volume_below_m3)))
        if self._design.roof == GABLE:
            rows.append(label("Eaves / ridge: {e} m / {r} m", "Traufe / First: {e} m / {r} m")
                        .format(e=number(result.eaves_height_m, 2),
                                r=number(result.top_height_m, 2)))
        else:
            rows.append(label("Height: {v} m", "Höhe: {v} m").format(
                v=number(result.top_height_m, 2)))
        if result.ground_level_m is not None:
            rows.append(label("Ground floor level: {v} m above sea level",
                              "Erdgeschoss: {v} m ü. A.").format(
                v=number(result.ground_level_m, 2)))
        if result.cut_m3 is not None:
            rows.append(label("Excavation: {c} m³ · fill: {f} m³",
                              "Aushub: {c} m³ · Auffüllung: {f} m³")
                        .format(c=number(result.cut_m3), f=number(result.fill_m3)))
        else:
            rows.append(label(
                "Excavation: needs terrain data for this place (step 2).",
                "Aushub: braucht Geländedaten an dieser Stelle (Schritt 2).",
            ))
        replaced = self._buildings_under_design()
        if replaced:
            rows.append(label(
                "Overlaps existing buildings: {n}. The shadow study treats what is inside "
                "your outline as demolished.",
                "Überschneidet Bestandsgebäude: {n}. Beim Schatten gilt alles innerhalb "
                "Ihres Grundrisses als abgerissen.",
            ).format(n=replaced))
        rows.append(label("Early design estimates.", "Schätzwerte für den Vorentwurf."))
        self._figures.setText("\n".join(rows))

    def _buildings_under_design(self) -> int:
        """How many loaded roof outlines the design covers by more than a sliver."""
        found = find_layer_file(QgsProject.instance(), "buildings")
        if found is None or self._design is None:
            return 0
        if found != self._outlines_key:
            try:
                footprints = read_footprints(*found)
            except RunError:
                footprints = []
            self._outlines_key, self._outlines = found, [
                QgsGeometry.fromPolygonXY([
                    [QgsPointXY(*point) for point in ring] for ring in footprint.rings
                ])
                for footprint in footprints
            ]
        design = QgsGeometry.fromPolygonXY(
            [[QgsPointXY(*point) for point in self._design.footprint]]
        )
        return sum(
            1 for outline in self._outlines
            if outline.boundingBox().intersects(design.boundingBox())
            and outline.intersection(design).area() > 1.0
        )

    def _update_buttons(self) -> None:
        busy = self._context.calculations.busy
        ready = self._design is not None and find_sun_data(QgsProject.instance()) is not None
        self._impact.setEnabled(ready and not busy)
        self._draw.setEnabled(self._tool is not None and not busy)
        self._remove.setVisible(bool(self._footprint))
        self._remove.setEnabled(not busy)
        self._restore.setVisible(self._deleted is not None)
        self._restore.setEnabled(not busy)

    def _update_moment(self) -> None:
        day = self._sun.day().strftime(self._label("%Y-%m-%d", "%d.%m.%Y"))
        clock = f"{to_local(self._sun.moment()):%H:%M}"
        self._moment.setText(self._label(
            "For {d} at {t}, as chosen in step 3. Needs sun data.",
            "Für den {d} um {t} Uhr, wie in Schritt 3 gewählt. Braucht Sonnendaten.",
        ).format(d=day, t=clock))
        self._result.hide()

    def refresh(self, *_args) -> None:
        """Data layers came or went."""
        self._update_figures()
        self._update_buttons()

    def _store(self) -> None:
        project = QgsProject.instance()
        project.writeEntry(PROJECT_SCOPE, PROJECT_KEY, json.dumps(self._design.as_dict()))
        if self._rectangle is None:
            project.removeEntry(PROJECT_SCOPE, RECTANGLE_KEY)
        else:
            project.writeEntry(PROJECT_SCOPE, RECTANGLE_KEY, json.dumps(self._rectangle))

    def _reset(self) -> None:
        if self._tool is not None:
            self._tool.cancel()
        self._footprint, self._centre, self._design = (), None, None
        self._rectangle = self._deleted = None
        self._result.hide()
        self._show()

    def _load(self, *_args) -> None:
        self._reset()
        text, found = QgsProject.instance().readEntry(PROJECT_SCOPE, PROJECT_KEY, "")
        if not found or not text:
            return
        try:
            design = Design.from_dict(json.loads(text))
        except (ValueError, TypeError):
            self._update_figures(self._label(*_DESIGN_ERRORS["stored_design"]))
            return
        self._loading = True
        try:
            self._floors.setValue(design.floors)
            self._floor_height.setValue(design.floor_height_m)
            self._roof.setCurrentIndex(self._roof.findData(design.roof))
            self._pitch.setValue(design.pitch_deg)
            self._across.setChecked(design.ridge_across)
            self._basement.setValue(design.basement_floors)
            self._basement_height.setValue(design.basement_height_m)
            self._slab.setValue(design.slab_m)
            self._space.setValue(design.working_space_m)
            self._automatic.setChecked(design.ground_level_m is None)
            if design.ground_level_m is not None:
                self._level.setValue(design.ground_level_m)
        finally:
            self._loading = False
        self._footprint, self._design = design.footprint, design
        self._load_rectangle()
        self._gable.setVisible(design.roof == GABLE)
        self._level.setVisible(design.ground_level_m is not None)
        self._level_caption.setVisible(design.ground_level_m is not None)
        self._show()

    def _load_rectangle(self) -> None:
        """A stored rectangle can be resized again after reopening the project."""
        text, found = QgsProject.instance().readEntry(PROJECT_SCOPE, RECTANGLE_KEY, "")
        if not found or not text:
            return
        try:
            x, y, width, depth, rotation = (float(value) for value in json.loads(text))
        except (ValueError, TypeError):
            return
        self._loading = True
        try:
            self._shape.setCurrentIndex(self._shape.findData("sized"))
            self._width.setValue(width)
            self._depth.setValue(depth)
            self._rotation.setValue(rotation)
        finally:
            self._loading = False
        self._centre = (x, y)
        self._rectangle = (x, y, width, depth, rotation)

    def clear(self) -> None:
        project = QgsProject.instance()
        deleted = None if self._design is None else tuple(
            (key, project.readEntry(PROJECT_SCOPE, key, "")[0])
            for key in (PROJECT_KEY, RECTANGLE_KEY)
        )
        for key in (PROJECT_KEY, RECTANGLE_KEY):
            project.removeEntry(PROJECT_SCOPE, key)
        self._reset()
        self._deleted = deleted
        self._update_buttons()

    def _undo_delete(self) -> None:
        if self._deleted is None:
            return
        for key, text in self._deleted:
            if text:
                QgsProject.instance().writeEntry(PROJECT_SCOPE, key, text)
        self._load()

    def _calculate(self) -> None:
        project = QgsProject.instance()
        data = find_sun_data(project)
        if data is None or self._design is None:
            self._update_buttons()
            return
        label = self._label
        design = self._design
        buildings = find_layer_file(project, "buildings")
        day, when, step = self._sun.day(), self._sun.moment(), self._sun.step_minutes()
        root = data.directory.parent

        def calculate(canceled, progress):
            neighbours = None if buildings is None else [
                footprint.rings[0] for footprint in read_footprints(*buildings)
            ]
            return compute_impact(
                data, design, neighbours, root, day, when, step, canceled, progress
            )

        def publish(result) -> None:
            shown = result.day.strftime(label("%Y-%m-%d", "%d.%m.%Y"))
            add_shadow_layer(
                project, result.new_shadow,
                label("New shadow {d} {t}", "Neuer Schatten {d} {t}").format(
                    d=shown, t=f"{result.when:%H:%M}"),
                (label("Unchanged", "Unverändert"), label("New shadow", "Neuer Schatten")),
                (*EMBER_RGB, 170),
            )
            add_loss_layer(
                project, result.loss,
                label("Lost sun hours {d}", "Verlorene Sonnenstunden {d}").format(d=shown),
                result.worst_loss_h,
            )

        def report(result, error: str) -> None:
            if result is None:
                self._result.setText(error)
                self._result.show()
                return
            locale = self._context.locale

            def number(value: float, decimals: int = 0) -> str:
                return locale.toString(float(value), "f", decimals)

            lines = [
                label("Area losing at least half an hour of sun: {v} m²",
                      "Fläche mit mindestens einer halben Stunde weniger Sonne: {v} m²")
                .format(v=number(result.lost_area_m2)),
                label("Largest loss: {v} h", "Größter Verlust: {v} h")
                .format(v=number(result.worst_loss_h, 1)),
                label("New shadow at {t}: {v} m²", "Neuer Schatten um {t} Uhr: {v} m²")
                .format(t=f"{result.when:%H:%M}", v=number(result.new_shadow_m2)),
            ]
            if result.neighbours is None:
                lines.append(label(
                    "Neighbouring buildings: load “Buildings” in step 2 to count them.",
                    "Nachbargebäude: in Schritt 2 „Gebäude“ laden, um sie zu zählen.",
                ))
            else:
                lines.append(label(
                    "Neighbouring buildings in the loaded area: {n}, affected: {a}",
                    "Nachbargebäude im geladenen Gebiet: {n}, betroffen: {a}",
                ).format(n=result.neighbours, a=result.neighbours_affected))
                if result.neighbours_affected:
                    lines.append(label("Hardest hit building: {v} h less",
                                       "Am stärksten betroffen: {v} h weniger")
                                 .format(v=number(result.neighbour_worst_h, 1)))
            if not result.skyline:
                lines.append(label("Without distant mountains.", "Ohne ferne Berge."))
            lines.append(label("Layers added. Not a legal shadow study.",
                               "Layer hinzugefügt. Kein rechtliches Schattengutachten."))
            self._result.setText("\n".join(lines))
            self._result.show()

        self._result.hide()
        self._context.calculations.run(calculate, publish, report)

    def dispose(self) -> None:
        project = QgsProject.instance()
        project.readProject.disconnect(self._load)
        project.cleared.disconnect(self._reset)
        if self._tool is not None:
            self._tool.dispose()
            self._tool = None
        if self._outline is not None:
            sip.delete(self._outline)
            self._outline = None
