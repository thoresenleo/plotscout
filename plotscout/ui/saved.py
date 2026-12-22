# SPDX-License-Identifier: GPL-3.0-or-later
"""Save, show and delete named study areas of the current project."""

from collections.abc import Callable

from qgis.core import QgsProject
from qgis.PyQt.QtCore import pyqtSignal, pyqtSlot
from qgis.PyQt.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from ..aoi.saved import delete_area, load_area, save_area, saved_areas
from ..contracts import StudyArea, StudyAreaError


class SavedAreaControls(QWidget):
    loaded = pyqtSignal(object)

    def __init__(self, parent: QWidget, label: Callable[[str, str], str]) -> None:
        super().__init__(parent)
        self._label = label
        self._area: StudyArea | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        caption = QLabel(label("Saved areas in this project", "Gespeicherte Gebiete im Projekt"))
        caption.setWordWrap(True)
        self._name = QLineEdit()
        self._name.setObjectName("PlotScoutAreaName")
        self._name.setMaxLength(60)
        self._name.setPlaceholderText(label("Name for this area", "Name für dieses Gebiet"))
        self._name.setAccessibleName(label("Area name", "Gebietsname"))
        self._save = QPushButton(label("Save area", "Gebiet speichern"))
        self._save.setObjectName("PlotScoutSaveArea")
        self._choice = QComboBox()
        self._choice.setObjectName("PlotScoutSavedArea")
        self._choice.setMinimumContentsLength(12)
        self._choice.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        caption.setBuddy(self._choice)
        self._show = QPushButton(label("Use", "Verwenden"))
        self._show.setObjectName("PlotScoutUseArea")
        self._delete = QPushButton(label("Delete", "Löschen"))
        self._delete.setObjectName("PlotScoutDeleteArea")
        buttons = QHBoxLayout()
        buttons.addWidget(self._show)
        buttons.addWidget(self._delete)
        for widget in (caption, self._name, self._save, self._choice):
            layout.addWidget(widget)
        layout.addLayout(buttons)

        self._name.textChanged.connect(self._update)
        self._save.clicked.connect(self._store)
        self._show.clicked.connect(self._load)
        self._delete.clicked.connect(self._remove)
        project = QgsProject.instance()
        project.readProject.connect(self.refresh)
        project.cleared.connect(self.refresh)
        self.refresh()

    def set_study_area(self, area: StudyArea | None) -> None:
        self._area = area
        self._update()

    def refresh(self, *_args) -> None:
        current = self._choice.currentText()
        self._choice.clear()
        self._choice.addItems(sorted(saved_areas(QgsProject.instance()), key=str.casefold))
        index = self._choice.findText(current)
        if index >= 0:
            self._choice.setCurrentIndex(index)
        self._update()

    def _update(self, *_args) -> None:
        self._save.setEnabled(self._area is not None and bool(self._name.text().strip()))
        self._show.setEnabled(self._choice.count() > 0)
        self._delete.setEnabled(self._choice.count() > 0)

    @pyqtSlot()
    def _store(self) -> None:
        name = self._name.text().strip()
        if self._area is None or not name:
            return
        save_area(QgsProject.instance(), name, self._area)
        self._name.clear()
        self.refresh()
        self._choice.setCurrentIndex(self._choice.findText(name))

    @pyqtSlot()
    def _load(self) -> None:
        project = QgsProject.instance()
        try:
            result = load_area(project, self._choice.currentText(), project.transformContext())
        except StudyAreaError as error:
            result = error
        self.loaded.emit(result)

    @pyqtSlot()
    def _remove(self) -> None:
        delete_area(QgsProject.instance(), self._choice.currentText())
        self.refresh()
