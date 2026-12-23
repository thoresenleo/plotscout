# SPDX-License-Identifier: GPL-3.0-or-later
"""Step 3: shadows at a time and hours of sun on a day."""

from datetime import date, datetime, time

from osgeo import gdal
from qgis.core import QgsProject
from qgis.PyQt.QtCore import QDate, QTime, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QDateEdit, QHBoxLayout, QLabel, QPushButton, QSpinBox, QTimeEdit, QVBoxLayout, QWidget,
)

from ..analysis.sun import daylight, from_local, sun_position, to_local
from ..contracts import RunError, StudyArea
from ..outputs.site_layers import add_hours_layer, add_shadow_layer, find_sun_data
from ..workflow.site import (
    compute_shadow, compute_sun_hours, direct_sun, load_skyline, locate,
)
from .steps import Section, StepContext, note, primary

DEFAULT_STEP_MINUTES = 10


class SunStep(QWidget):
    # The date or time changed. Other steps calculate for the same moment.
    moment_changed = pyqtSignal()
    data_wanted = pyqtSignal()

    def __init__(self, context: StepContext) -> None:
        super().__init__()
        self._context = context
        label = self._label = context.label
        self._study_area: StudyArea | None = None
        self._centre: tuple[float, float] | None = None
        self._skyline_key: str | None = None
        self._skyline = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._data_note = note(name="PlotScoutSunData", muted=True)
        layout.addWidget(self._data_note)
        self._want_data = QPushButton(label(
            "Select data in step &2", "Daten in Schritt &2 auswählen"
        ))
        self._want_data.setObjectName("PlotScoutSunWantData")
        self._want_data.setToolTip(label(
            "Ticks sun data and buildings. Nothing is downloaded yet.",
            "Hakt Sonnendaten und Gebäude an. Es wird noch nichts geladen.",
        ))
        self._want_data.clicked.connect(self.data_wanted)
        layout.addWidget(self._want_data)

        self._date = QDateEdit(QDate.currentDate())
        self._date.setObjectName("PlotScoutSunDate")
        self._date.setDisplayFormat(label("yyyy-MM-dd", "dd.MM.yyyy"))
        self._date.setCalendarPopup(True)
        self._date.setDateRange(QDate(1950, 1, 1), QDate(2050, 12, 31))
        self._date.setLocale(context.locale)
        caption = QLabel(label("&Date", "&Datum"))
        caption.setBuddy(self._date)
        layout.addWidget(caption)
        layout.addWidget(self._date)
        presets = QHBoxLayout()
        for month, text, tip in (
            (12, label("Dec 21", "21.12."), label("Shortest day", "Kürzester Tag")),
            (3, label("Mar 21", "21.03."), label("Spring equinox", "Frühlingsbeginn")),
            (6, label("Jun 21", "21.06."), label("Longest day", "Längster Tag")),
        ):
            button = QPushButton(text)
            button.setObjectName(f"PlotScoutSunPreset{month}")
            button.setToolTip(tip)
            button.clicked.connect(lambda _checked=False, m=month: self._date.setDate(
                QDate(self._date.date().year(), m, 21)
            ))
            presets.addWidget(button)
        layout.addLayout(presets)

        self._time = QTimeEdit(QTime(12, 0))
        self._time.setObjectName("PlotScoutSunTime")
        self._time.setDisplayFormat("HH:mm")
        caption = QLabel(label("&Time (Austrian clock)", "&Uhrzeit (österreichische Zeit)"))
        caption.setWordWrap(True)
        caption.setBuddy(self._time)
        layout.addWidget(caption)
        layout.addWidget(self._time)

        self._sky = note(name="PlotScoutSunPosition", muted=True)
        layout.addWidget(self._sky)

        self._shadow = primary(QPushButton(label("Calculate &shadows", "&Schatten berechnen")))
        self._shadow.setObjectName("PlotScoutSunShadow")
        self._hours = QPushButton(label("Sun &hours of the day", "Sonnen&stunden des Tages"))
        self._hours.setObjectName("PlotScoutSunHours")
        layout.addWidget(self._shadow)
        layout.addWidget(self._hours)

        self._result = note(name="PlotScoutSunResult")
        self._result.hide()
        layout.addWidget(self._result)

        advanced = Section(label("Advanced", "Erweitert"), "PlotScoutMore_sun")
        self._step = QSpinBox()
        self._step.setObjectName("PlotScoutSunStep")
        self._step.setRange(5, 60)
        self._step.setValue(DEFAULT_STEP_MINUTES)
        self._step.setSuffix(" min")
        caption = QLabel(label("Time step for sun hours", "Zeitschritt für Sonnenstunden"))
        caption.setWordWrap(True)
        caption.setBuddy(self._step)
        advanced.content.addWidget(caption)
        advanced.content.addWidget(self._step)
        advanced.content.addWidget(note(label(
            "Cloudless sky. Terrain, buildings and trees of the surface model cast "
            "shadows, distant mountains as one skyline for the site.",
            "Wolkenloser Himmel. Gelände, Gebäude und Bäume des Oberflächenmodells werfen "
            "Schatten, ferne Berge als ein Horizont für den ganzen Ort.",
        ), muted=True))
        layout.addWidget(advanced)

        self._date.dateChanged.connect(self._moment_input)
        self._time.timeChanged.connect(self._moment_input)
        self._shadow.clicked.connect(self._calculate_shadow)
        self._hours.clicked.connect(self._calculate_hours)
        context.calculations.busy_changed.connect(lambda _busy: self._update_buttons())
        self.refresh()

    def day(self) -> date:
        return self._date.date().toPyDate()

    def moment(self) -> datetime:
        """The chosen wall clock time in Austria as UTC."""
        return from_local(datetime.combine(self.day(), self._time.time().toPyTime()))

    def step_minutes(self) -> int:
        return self._step.value()

    def set_study_area(self, area: StudyArea | None) -> None:
        self._study_area = area
        self.refresh()

    def refresh(self, *_args) -> None:
        """Look for loaded sun data again."""
        label = self._label
        data = find_sun_data(QgsProject.instance())
        self._data = data
        self._want_data.setVisible(data is None)
        if data is None:
            self._data_note.setText(label(
                "No sun data yet. In step 2, tick “Sun data” and load it for your area.",
                "Noch keine Sonnendaten. Haken Sie in Schritt 2 „Sonnendaten“ an und "
                "laden Sie sie für Ihr Gebiet.",
            ))
        else:
            text = label("Sun data loaded.", "Sonnendaten geladen.")
            if data.horizon is None:
                text += " " + label(
                    "The mountain data is missing: shadows of distant mountains are ignored.",
                    "Die Bergdaten fehlen: Schatten ferner Berge werden nicht berücksichtigt.",
                )
            self._data_note.setText(text)
        self._load_skyline(data)
        self._centre = None
        if data is not None:
            raster = gdal.Open(str(data.surface))
            if raster is not None:
                left, step, _, top, _, _ = raster.GetGeoTransform()
                self._centre = (
                    left + raster.RasterXSize * step / 2, top - raster.RasterYSize * step / 2
                )
                del raster
        elif self._study_area is not None:
            xmin, ymin, xmax, ymax = self._study_area.bounds
            self._centre = ((xmin + xmax) / 2, (ymin + ymax) / 2)
        self._update_sky()
        self._update_buttons()

    def _moment_input(self, *_args) -> None:
        self._update_sky()
        self.moment_changed.emit()

    def _update_buttons(self) -> None:
        ready = self._data is not None and not self._context.calculations.busy
        self._shadow.setEnabled(ready)
        self._hours.setEnabled(ready)

    def _load_skyline(self, data) -> None:
        """Read the mountains once per data set; layers come and go far more often."""
        key = None if data is None or data.horizon is None else str(data.horizon)
        if key == self._skyline_key:
            return
        self._skyline_key, self._skyline = key, None
        if key is not None:
            try:
                self._skyline = load_skyline(data)
            except RunError:
                pass

    def _update_sky(self) -> None:
        if self._centre is None:
            self._sky.hide()
            return
        label = self._label
        location = locate(*self._centre)
        position = sun_position(self.moment(), location.latitude, location.longitude)

        def degrees(value: float) -> str:
            return self._context.locale.toString(value, "f", 1) + "°"

        def clock(when: datetime) -> str:
            return f"{to_local(when):%H:%M}"

        lines = [label("Sun: azimuth {a}, elevation {e}", "Sonne: Azimut {a}, Höhe {e}").format(
            a=degrees(position.azimuth), e=degrees(position.apparent_elevation)
        )]
        light = daylight(self.day(), location.latitude, location.longitude)
        if light is not None:
            lines.append(label(
                "Rises {r}, sets {s} on a flat horizon",
                "Aufgang {r}, Untergang {s} ohne Berge",
            ).format(r=clock(light[0]), s=clock(light[1])))
        if light is not None and self._skyline is not None:
            seen = direct_sun(*self._skyline, self.day())
            if seen is None:
                lines.append(label("With mountains: no direct sun all day",
                                   "Mit Bergen: den ganzen Tag keine direkte Sonne"))
            else:
                text = label("With mountains: sun from {a} to {b}",
                             "Mit Bergen: Sonne von {a} bis {b}").format(
                    a=clock(seen[0]), b=clock(seen[1]))
                if seen[2]:
                    text += label(", hidden at times", ", zeitweise verdeckt")
                lines.append(text)
        self._sky.setText("\n".join(lines))
        self._sky.show()

    def _show_result(self, text: str) -> None:
        self._result.setText(text)
        self._result.show()

    def _number(self, value: float, decimals: int = 1) -> str:
        return self._context.locale.toString(value, "f", decimals)

    def _calculate_shadow(self) -> None:
        data = find_sun_data(QgsProject.instance())
        if data is None:
            self.refresh()
            return
        label = self._label
        when = self.moment()
        root = data.directory.parent

        def publish(result) -> None:
            local = result.when
            add_shadow_layer(
                QgsProject.instance(), result.raster,
                label("Shadow {d}", "Schatten {d}").format(
                    d=local.strftime(label("%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M"))
                ),
                (label("Sun", "Sonne"), label("Shadow", "Schatten")),
            )

        def report(result, error: str) -> None:
            if result is None:
                self._show_result(error)
                return
            if result.below_horizon:
                text = label("The sun is below the horizon: everything is dark.",
                             "Die Sonne steht unter dem Horizont: alles ist dunkel.")
            elif result.behind_mountains:
                text = label("The sun is behind the mountains: the site is in shadow.",
                             "Die Sonne steht hinter den Bergen: der Ort liegt im Schatten.")
            else:
                text = label("{p} % of the area is in shadow.",
                             "{p} % der Fläche liegen im Schatten.").format(
                    p=self._number(result.share_shaded * 100, 0)
                )
            self._show_result(text + "\n" + label("Layer added.", "Layer hinzugefügt."))

        self._result.hide()
        self._context.calculations.run(
            lambda canceled, progress: compute_shadow(data, root, when, canceled, progress),
            publish, report,
        )

    def _calculate_hours(self) -> None:
        data = find_sun_data(QgsProject.instance())
        if data is None:
            self.refresh()
            return
        label = self._label
        day, step = self.day(), self.step_minutes()
        root = data.directory.parent

        def publish(result) -> None:
            add_hours_layer(
                QgsProject.instance(), result.raster,
                label("Sun hours {d}", "Sonnenstunden {d}").format(
                    d=day.strftime(label("%Y-%m-%d", "%d.%m.%Y"))
                ),
                result.maximum_hours,
            )

        def report(result, error: str) -> None:
            if result is None:
                self._show_result(error)
                return
            self._show_result(label(
                "Direct sun on a cloudless day: typically {m} h, at most {x} h.\nLayer added.",
                "Direkte Sonne an einem wolkenlosen Tag: typisch {m} h, höchstens {x} h.\n"
                "Layer hinzugefügt.",
            ).format(m=self._number(result.median_hours), x=self._number(result.maximum_hours)))

        self._result.hide()
        self._context.calculations.run(
            lambda canceled, progress: compute_sun_hours(
                data, root, day, step, canceled, progress
            ),
            publish, report,
        )
