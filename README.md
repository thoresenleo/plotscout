# PlotScout

PlotScout is a free, open-source QGIS plugin for architectural site studies. The first target region is Tyrol, Austria.

PlotScout is experimental. It downloads terrain and surface models, building roof outlines, roads and paths, cadastral parcels, the zoning plan, river flood zones and an orthophoto from Land Tirol (TIRIS) for a selected area in Tyrol. It can derive contours, slope, aspect, a figure-ground layer and estimated building heights, and export a site plan as PDF, DXF, OBJ or STL. It calculates shadows and hours of sun, sketches a simple building with its areas, volumes, excavation and shadow on the neighbours, and exports terrain, existing buildings and the design as a 3D model. Results are information only, not legally binding. The dock follows the QGIS interface language for German and English.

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

The sun, shadow, building and 3D features are in version 0.2.0, which is not released yet; build it from source. For a released version, download the `plotscout-<version>.zip` attached to the release, then install it as a ZIP (below). GitHub's automatic **Source code** archives are not installable plugin packages.

**From a ZIP**

1. Open **Plugins → Manage and Install Plugins → Install from ZIP**.
2. Select `plotscout-<version>.zip` and choose **Install Plugin**.
3. Open **PlotScout** from the toolbar or Plugins menu. If needed, enable it under **Installed**.

To build the ZIP from source, run `python scripts/package_plugin.py` from a source checkout with Python 3.12 or later. It prints the ZIP path in `dist/`. To upgrade, install the newer ZIP in the same profile. The **Installed** tab shows the active version and offers disable and uninstall controls. A separate QGIS user profile keeps a trial apart from your regular work. [QGIS Plugin Manager guide](https://docs.qgis.org/3.44/en/docs/user_manual/plugins/plugins.html#the-install-from-zip-tab)

## Run a Tyrol site study

A German quick guide is in [docs/kurzanleitung.md](docs/kurzanleitung.md).

The dock has five steps. A tick marks a step that already has something in it. **Load data** in the footer belongs to steps 1 and 2; calculations in steps 3 to 5 run locally and can be canceled.

### 1. Site

To find your site in an empty project, pick a **Base map** (street map, aerial image or terrain relief), press **Show base map** and zoom in. Then choose an area method:

- **Rectangle** (preselected): press **Draw on map**, then drag across the map or click two opposite corners.
- **Selected polygon** takes one existing feature with **Apply selection**.
- **Rectangle with size**: type width, height and rotation (counterclockwise), then click the center. Changing a value updates the rectangle.
- **Draw polygon**: left-click the vertices and finish with right-click or Enter.
- **Point and radius**: enter metres and click the center.

Esc cancels a map capture. Under **Saved areas** you can name an area and keep it in the QGIS project. Choose the area generously: buildings are only loaded inside it, so neighbours outside are not counted.

### 2. Data

Tick what you need, choose an output folder and press **Load data**. PlotScout remembers your choices. For the steps after this, tick:

- **Sun data** for sun, shadows and design (steps 3 to 5),
- **Buildings** to count neighbouring buildings and to export them.

**Sun data** loads the terrain and surface model with 200 m of surroundings (1 m by default, the resolution appears below the box) and the mountains up to 10 km at 20 m.

**Terrain model** can be 0.5, 1, 2, 5 (default) or 10 m; **Orthophoto** 0.2, 0.5 (default), 1 or 2 m. **More data** holds roads and paths, parcels, the zoning plan and the river flood layers. Planning layers are information only, not a legal document. The hazard layers cover river floods; torrent and avalanche zones are **not** included, so an empty layer does not mean a site is safe. **Terrain analyses** holds contours, slope, aspect, figure-ground and building heights (needs **Buildings**, **Terrain model** and **Surface model** at 0.5 or 1 m). **Output formats** holds a site plan as `plan.pdf`, **DXF for CAD** and the terrain alone as OBJ or STL (up to one million cells).

On a cache miss, PlotScout sends the bounding box of the area (with the surroundings for sun data) to TIRIS. Results appear under **PlotScout** in the layer tree; each run folder has a `source.json` with sources, license and coverage.

The DXF uses metres in EPSG:31254 with the layers `HOEHENLINIEN` (contours), `GEBAEUDE` (buildings), `STRASSEN` (roads and paths) and `QUELLE` (the credit; keep it with the drawing). Heights need **Terrain model**. With **Building heights**, `GEBAEUDE_DACH` repeats each outline at its estimated roof level, and the building layer gets `ground_m`, `height_m` (median) and `height_max_m` (95th percentile).

### 3. Sun

Choose a date (buttons for 21 December, March and June) and a time in Austrian clock time. The dock shows the sun's azimuth and elevation, sunrise and sunset.

- **Calculate shadows** adds a layer with the shaded ground and roofs at that moment.
- **Sun hours of the day** adds a raster with the hours of direct sun for every cell.

Terrain, buildings and trees of the surface model cast shadows. Distant mountains are taken as one skyline for the site. Clouds are not considered.

### 4. Building

Choose **Draw corners** and **Draw on map**, or **Rectangle with size** and **Place on map**. Set storeys, storey height, a flat or gable roof with pitch, and basement storeys. Under **Advanced**: basement height, floor slab, working space around the pit and the ground floor level (from the terrain unless you type it).

The figures show footprint, gross floor area, volume above and below ground, height or eaves and ridge, and the excavation and fill volumes (vertical pit walls, no slopes). They are early design estimates.

**Shadow on neighbours** uses the date and time of step 3. It reports the area that loses at least half an hour of sun, the largest loss, the new shadow at the chosen time and the affected neighbouring buildings, and adds both as layers. The design replaces the surface inside its outline, so an existing building there counts as demolished. This is not a legal shadow study.

The design is stored in the QGIS project; save the project to keep it.

### 5. Export

**Export 3D model** writes `plotscout_scene.obj` with a material file into a new run folder. It contains the terrain (with surroundings if sun data is loaded), existing buildings as flat-roofed volumes at their estimated height, and your design. Groups: `Gelaende`, `Bestand`, `Bestand_unter_Entwurf`, `Entwurf`, `Entwurf_Keller`. Units are metres with Z up. The model is moved near the origin; the offset is in the file header and in `scene.json`. Tick **Keep map coordinates** under **Advanced** to keep EPSG:31254 coordinates.

In Rhino, use **Import**, set **Import OBJ groups as** to **Layers**, switch off **Map OBJ Y to Rhino Z** and set the model units to metres. This gives one layer each for the terrain (`Gelaende`), the existing buildings (`Bestand`) and your design (`Entwurf`), with every building as a closed solid. Checked in Rhino 8.

### Limits

PlotScout measures areas in EPSG:31254. The area and its request envelope each have a 10 km² limit. Elevation grids are limited to four million cells, about 1 km² at 0.5 m and 4 km² at 1 m; sun data includes 200 m around the area in that count. Building and road completeness is unknown. In the orthophoto, pure-black pixels are treated as transparent. Valid cached requests can be repeated offline. [TIRIS sources, methods and limits](docs/data-sources.md)

## Project links

[Contributing](CONTRIBUTING.md) · [Architecture](docs/architecture.md) · [Testing](docs/testing.md) · [Data sources](docs/data-sources.md) · [Changelog](CHANGELOG.md) · [Release checklist](docs/releasing.md) · [Security](SECURITY.md)

PlotScout source code is licensed under [GPL-3.0-or-later](LICENSE). Data products have their own licenses and attribution terms: TIRIS data requires the credit “Datenquelle: Land Tirol - data.tirol.gv.at” and is subject to the [Land Tirol terms](https://www.tirol.gv.at/data/nutzungsbedingungen/). The optional base map is “Data source: [basemap.at](https://basemap.at/)”, CC BY 4.0. Its tiles are requested from basemap.at for the map view you look at.

PlotScout is an independent project. It is not affiliated with or endorsed by Land Tirol.
