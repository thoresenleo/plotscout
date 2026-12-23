# SPDX-License-Identifier: GPL-3.0-or-later
"""Show calculation results in the project. Main thread only."""

from pathlib import Path

from qgis.core import (
    QgsBasicNumericFormat, QgsColorRampLegendNodeSettings, QgsColorRampShader, QgsMapLayer,
    QgsPalettedRasterRenderer, QgsProject, QgsProviderRegistry, QgsRasterLayer, QgsRasterShader,
    QgsSingleBandPseudoColorRenderer,
)
from qgis.PyQt.QtGui import QColor

from ..contracts import RunError, RunErrorCode
from ..providers.tirol import ATTRIBUTION, LICENSE_URL
from ..workflow.run import ROLE_PROPERTY, RUN_PROPERTY
from ..workflow.site import SunData

GROUP = "PlotScout"


def find_sun_data(project: QgsProject) -> SunData | None:
    """The newest loaded sun data whose files still exist."""
    directories = {
        Path(layer.customProperty(RUN_PROPERTY))
        for layer in project.mapLayers().values()
        if layer.customProperty(ROLE_PROPERTY) == "sun_surface"
        and layer.customProperty(RUN_PROPERTY)
    }
    # Run folders carry their UTC time in the name.
    for directory in sorted(directories, key=lambda path: path.name, reverse=True):
        data = SunData.in_directory(directory)
        if data is not None:
            return data
    return None


def _newest(project: QgsProject, role: str) -> QgsMapLayer | None:
    layers = [
        layer for layer in project.mapLayers().values()
        if layer.customProperty(ROLE_PROPERTY) == role
    ]
    # Run folders carry their UTC time in the name.
    return max(
        layers, key=lambda layer: Path(layer.customProperty(RUN_PROPERTY) or "").name,
        default=None,
    )


def find_layer_file(project: QgsProject, role: str) -> tuple[Path, str | None] | None:
    """File and table of the newest loaded result of one kind, if it still exists."""
    layer = _newest(project, role)
    if layer is None:
        return None
    parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source())
    path = Path(parts.get("path") or layer.source())
    return (path, parts.get("layerName") or None) if path.is_file() else None


def _load(path: Path, title: str, role: str) -> QgsRasterLayer:
    layer = QgsRasterLayer(str(path), title, "gdal")
    if not layer.isValid():
        raise RunError(RunErrorCode.OUTPUT)
    layer.setCustomProperty(ROLE_PROPERTY, role)
    layer.setCustomProperty(RUN_PROPERTY, str(path.parent))
    metadata = layer.metadata()
    metadata.setTitle(title)
    metadata.setRights([ATTRIBUTION])
    metadata.setLicenses([f"CC BY 4.0 · {LICENSE_URL}"])
    layer.setMetadata(metadata)
    return layer


def _add(project: QgsProject, layer: QgsRasterLayer) -> None:
    tree = project.layerTreeRoot()
    group = tree.findGroup(GROUP) or tree.insertGroup(0, GROUP)
    project.addMapLayer(layer, False)
    group.insertLayer(0, layer)


def _ramp(layer: QgsRasterLayer, stops: tuple, suffix: str, opacity: float) -> None:
    shader = QgsColorRampShader(stops[0][0], stops[-1][0])
    shader.setColorRampType(QgsColorRampShader.Type.Interpolated)
    shader.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(value, QColor(*color), f"{value:g}{suffix}")
        for value, color in stops
    ])
    # The legend shows the two ends of the ramp. Without this they are bare numbers.
    number = QgsBasicNumericFormat()
    number.setNumberDecimalPlaces(1)
    number.setShowTrailingZeros(False)
    legend = QgsColorRampLegendNodeSettings()
    legend.setSuffix(suffix)
    legend.setNumericFormat(number)
    shader.setLegendSettings(legend)
    function = QgsRasterShader()
    function.setRasterShaderFunction(shader)
    renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, function)
    renderer.setClassificationMin(stops[0][0])
    renderer.setClassificationMax(stops[-1][0])
    renderer.setOpacity(opacity)
    layer.setRenderer(renderer)


def add_shadow_layer(
    project: QgsProject, path: Path, title: str, names: tuple[str, str],
    color: tuple[int, int, int, int] = (30, 34, 60, 140),
) -> None:
    """names label sunlit and shaded cells."""
    layer = _load(path, title, "shadow")
    classes = [
        QgsPalettedRasterRenderer.Class(0, QColor(0, 0, 0, 0), names[0]),
        QgsPalettedRasterRenderer.Class(1, QColor(*color), names[1]),
    ]
    layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(), 1, classes))
    _add(project, layer)


def add_hours_layer(project: QgsProject, path: Path, title: str, maximum: float) -> None:
    layer = _load(path, title, "sun_hours")
    top = max(1.0, round(maximum))
    _ramp(layer, (
        (0.0, (43, 43, 85)), (top / 3, (137, 55, 90)),
        (2 * top / 3, (214, 101, 45)), (top, (255, 224, 138)),
    ), " h", 0.75)
    _add(project, layer)


def add_loss_layer(project: QgsProject, path: Path, title: str, maximum: float) -> None:
    """Hours of sun a design takes away. Cells without loss stay clear."""
    layer = _load(path, title, "sun_loss")
    top = max(1.0, round(maximum, 1))
    _ramp(layer, (
        (0.0, (255, 255, 255, 0)), (0.24, (255, 255, 255, 0)), (0.25, (255, 214, 140, 180)),
        (top / 2 + 0.25, (214, 101, 45, 220)), (top + 0.25, (140, 20, 20, 240)),
    ), " h", 1.0)
    _add(project, layer)
