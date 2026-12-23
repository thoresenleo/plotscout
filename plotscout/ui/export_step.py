# SPDX-License-Identifier: GPL-3.0-or-later
"""Step 5: terrain, existing buildings and the design as an OBJ for CAD."""

from collections.abc import Callable
from pathlib import Path

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QCheckBox, QPushButton, QVBoxLayout, QWidget

from ..design.building import Design
from ..outputs.site_layers import find_layer_file, find_sun_data
from ..workflow.site import compute_scene
from .steps import Section, StepContext, note, primary


class ExportStep(QWidget):
    def __init__(self, context: StepContext, design: Callable[[], Design | None]) -> None:
        super().__init__()
        self._context = context
        self._design = design
        label = self._label = context.label
        self._folder: Path | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(note(label(
            "3D model for Rhino and other CAD programs: one OBJ file with separate "
            "layers, in metres, Z up.",
            "3D-Modell für Rhino und andere CAD-Programme: eine OBJ-Datei mit getrennten "
            "Ebenen, in Metern, Z nach oben.",
        )))
        self._contents = note(name="PlotScoutSceneContents", muted=True)
        layout.addWidget(self._contents)
        self._export = primary(QPushButton(label("&Export 3D model", "3D-Modell &exportieren")))
        self._export.setObjectName("PlotScoutSceneExport")
        layout.addWidget(self._export)
        self._result = note(name="PlotScoutSceneResult")
        self._result.hide()
        layout.addWidget(self._result)
        self._open = QPushButton(label("Open &folder", "&Ordner öffnen"))
        self._open.setObjectName("PlotScoutSceneFolder")
        self._open.hide()
        layout.addWidget(self._open)

        advanced = Section(label("Advanced", "Erweitert"), "PlotScoutMore_export")
        self._keep = QCheckBox(label("Keep map coordinates", "Landeskoordinaten behalten"))
        self._keep.setObjectName("PlotScoutSceneKeep")
        advanced.content.addWidget(self._keep)
        advanced.content.addWidget(note(label(
            "Off: the model is moved close to the origin, which CAD programs handle more "
            "precisely. The offset is written in the file.",
            "Aus: Das Modell wird nahe an den Nullpunkt verschoben, damit rechnet CAD "
            "genauer. Die Verschiebung steht in der Datei.",
        ), muted=True))
        layout.addWidget(advanced)

        self._export.clicked.connect(self._run)
        self._open.clicked.connect(self._open_folder)
        context.calculations.busy_changed.connect(lambda _busy: self.refresh())
        self.refresh()

    def _sources(self):
        project = QgsProject.instance()
        data = find_sun_data(project)
        terrain = None if data is not None else find_layer_file(project, "terrain")
        buildings = find_layer_file(project, "buildings")
        return data, terrain, buildings

    def refresh(self, *_args) -> None:
        label = self._label
        data, terrain, buildings = self._sources()
        design = self._design()
        yes, no = "✓ ", "–  "
        if data is not None:
            first = yes + label("Terrain with surroundings", "Gelände mit Umgebung")
        elif terrain is not None:
            first = yes + label("Terrain of the study area", "Gelände des Gebiets")
        else:
            first = no + label("Terrain: load it in step 2", "Gelände: in Schritt 2 laden")
        self._contents.setText("\n".join((
            first,
            yes + label("Existing buildings", "Bestandsgebäude") if buildings is not None
            else no + label("Existing buildings: load “Buildings” in step 2",
                            "Bestand: in Schritt 2 „Gebäude“ laden"),
            yes + label("Your design", "Ihr Entwurf") if design is not None
            else no + label("Design: draw it in step 4", "Entwurf: in Schritt 4 zeichnen"),
        )))
        self._export.setEnabled(
            (data is not None or terrain is not None) and not self._context.calculations.busy
        )

    def _run(self) -> None:
        data, terrain, buildings = self._sources()
        if data is None and terrain is None:
            self.refresh()
            return
        label = self._label
        design = self._design()
        keep = self._keep.isChecked()
        source = data.directory if data is not None else terrain[0].parent
        root = source.parent
        terrain_path = None if terrain is None else terrain[0]

        def report(result, error: str) -> None:
            if result is None:
                self._result.setToolTip("")
                self._result.setText(error)
                self._result.show()
                return
            self._folder = result.path.parent
            # A full path cannot wrap and would widen the whole dock.
            self._result.setToolTip(str(result.path))
            lines = [
                label("Saved: {file}", "Gespeichert: {file}").format(file=result.path.name),
                label("Folder: {folder}", "Ordner: {folder}").format(folder=result.path.parent.name),
                label("Existing buildings: {n}", "Bestandsgebäude: {n}").format(
                    n=result.existing + result.replaced
                ),
            ]
            if result.skipped:
                lines.append(label("Outlines without a height, left out: {n}",
                                   "Umrisse ohne Höhe, weggelassen: {n}").format(n=result.skipped))
            lines.append(label(
                "Rhino: open with Import, set “Import OBJ groups as” to “Layers” and "
                "switch off “Map OBJ Y to Rhino Z”.",
                "Rhino: mit Import öffnen, „Import OBJ groups as“ auf „Layers“ stellen und "
                "„Map OBJ Y to Rhino Z“ ausschalten.",
            ))
            self._result.setText("\n".join(lines))
            self._result.show()
            self._open.show()

        self._result.hide()
        self._open.hide()
        self._context.calculations.run(
            lambda canceled, progress: compute_scene(
                data, terrain_path, buildings, design, root, keep, canceled, progress
            ),
            None, report,
        )

    def _open_folder(self) -> None:
        if self._folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._folder)))
