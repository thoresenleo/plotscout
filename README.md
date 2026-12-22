# PlotScout

PlotScout is a free, open-source QGIS plugin for architectural site studies. The first target region is Tyrol, Austria.

PlotScout is experimental. It downloads terrain and surface models, building roof outlines, roads and paths, cadastral parcels, the zoning plan, river flood zones and an orthophoto from Land Tirol (TIRIS) for a selected area in Tyrol. It can derive contours, slope, aspect, a figure-ground layer and estimated building heights, and export a site plan as PDF, DXF, OBJ or STL. Results are information only, not legally binding. The dock follows the QGIS interface language for German and English.

## Requirements and tested platforms

- QGIS 3.44 LTR. Other QGIS versions, including QGIS 4, are not supported.
- Internet access for live downloads. No account or extra Python package is needed.
- Study areas in Tyrol, Austria. The data comes from no other region.

| Platform | QGIS Desktop status |
|---|---|
| Windows 11, QGIS 3.44.14 | Verified |
| Linux | Not tested |
| macOS | Not tested |

There is no hosted CI yet. Manual screen reader use and maximum-size live requests are also untested. [Test evidence](docs/testing.md)

## Install

PlotScout is available as a GitHub release. It is not in the QGIS plugin catalog yet.

**From the QGIS plugin catalog**

1. Open **Plugins → Manage and Install Plugins → Settings** and enable **Show also experimental plugins**.
2. Under **All**, search for **PlotScout** and choose **Install Experimental Plugin** or **Install Plugin**.

**From a GitHub release**

Download the `plotscout-<version>.zip` attached to the release, then install it as a ZIP (below). GitHub's automatic **Source code** archives are not installable plugin packages.

**From a ZIP**

1. Open **Plugins → Manage and Install Plugins → Install from ZIP**.
2. Select `plotscout-<version>.zip` and choose **Install Plugin**.
3. Open **PlotScout** from the toolbar or Plugins menu. If needed, enable it under **Installed**.

To build the ZIP from source, run `python scripts/package_plugin.py` from a source checkout with Python 3.12 or later. It prints the ZIP path in `dist/`. To upgrade, install the newer ZIP in the same profile. The **Installed** tab shows the active version and offers disable and uninstall controls. A separate QGIS user profile keeps a trial apart from your regular work. [QGIS Plugin Manager guide](https://docs.qgis.org/3.44/en/docs/user_manual/plugins/plugins.html#the-install-from-zip-tab)

## Run a Tyrol site study

1. To find your site in an empty project, pick a **Base map** (street map, aerial image or terrain relief), press **Show base map** and zoom in. Then choose an area method in the dock. **Selected polygon** takes one existing feature with **Apply selection**. For **Rectangle**, drag across the map or click two opposite corners. For **Rectangle with size**, type width, height and rotation (counterclockwise), then click the center; changing a value afterwards updates the rectangle. For **Draw polygon**, left-click the vertices and finish with right-click or Enter. For **Point and radius**, enter metres and click the center on the map. Esc cancels an active map capture. To keep an area, name it and press **Save area**, then save the QGIS project.
2. Select the datasets you need. PlotScout remembers your choices from the last started run. For **Terrain model**, choose 0.5, 1, 2, 5 (default) or 10 m. **Contours**, **Slope** and **Aspect** use the terrain model at that resolution. **Figure-ground from buildings** uses building roof outlines. For **Orthophoto**, choose 0.2, 0.5 (default), 1 or 2 m. **Parcels**, **Zoning plan**, **Flood hazard zones** and **Flood function areas** add planning layers. They are information only, not a legal document. The hazard layers cover river floods; torrent and avalanche zones of the Wildbach- und Lawinenverbauung are **not** included, so an empty layer does not mean a site is safe. **Site plan as PDF** writes `plan.pdf` at a common scale.

Tick **DXF for CAD** to also get `site.dxf`, or **3D terrain as OBJ** or **STL** for a terrain surface in metres (no walls or base, up to one million cells). **Building heights** needs **Buildings**, **Terrain model** and **Surface model** at 0.5 or 1 m. Choose an output folder and press **Start**. On a cache miss, PlotScout sends the study area's bounding box to TIRIS. Use **Cancel** to stop an active run.
   The DXF uses metres in EPSG:31254 with the layers `HOEHENLINIEN` (contours, needs **Contours**), `GEBAEUDE` (buildings), `STRASSEN` (roads and paths) and `QUELLE` (the credit; keep it with the drawing). Heights need **Terrain model**: contours lie at their level, roads follow the ground, and each building outline lies flat at its lowest ground point. With **Building heights**, `GEBAEUDE_DACH` repeats each outline at its estimated roof level, and the building layer gets `ground_m`, `height_m` (median) and `height_max_m` (95th percentile). These are estimates from laser scan models, not surveyed heights.
3. PlotScout adds the files under **PlotScout** in the layer tree and saves each source, license and coverage in `source.json`. Buildings, roads and paths, contours and figure-ground are editable GeoPackages. Terrain, slope, aspect and orthophotos are masked GeoTIFFs. To view the figure-ground on its own, leave only its layer visible.

PlotScout measures areas and buffers points in EPSG:31254. The area and its request envelope each have a 10 km² limit. Terrain is also limited to four million cells, about 1 km² at 0.5 m and 4 km² at 1 m. For dense urban areas or high-resolution orthophotos, choose a smaller area or a coarser image resolution when the dataset limit is reached. Building and road completeness is unknown. In the orthophoto, PlotScout treats pure-black pixels as transparent because the service uses them to fill areas without data. Valid cached requests can be repeated offline. [TIRIS sources and limits](docs/data-sources.md)

## Project links

[Contributing](CONTRIBUTING.md) · [Architecture](docs/architecture.md) · [Testing](docs/testing.md) · [Data sources](docs/data-sources.md) · [Changelog](CHANGELOG.md) · [Release checklist](docs/releasing.md) · [Security](SECURITY.md)

PlotScout source code is licensed under [GPL-3.0-or-later](LICENSE). Data products have their own licenses and attribution terms: TIRIS data requires the credit “Datenquelle: Land Tirol - data.tirol.gv.at” and is subject to the [Land Tirol terms](https://www.tirol.gv.at/data/nutzungsbedingungen/). The optional base map is “Data source: [basemap.at](https://basemap.at/)”, CC BY 4.0. Its tiles are requested from basemap.at for the map view you look at.

PlotScout is an independent project. It is not affiliated with or endorsed by Land Tirol.
