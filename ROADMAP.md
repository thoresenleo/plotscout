# Roadmap

| Milestone | Status | Acceptance criteria |
|---|---|---|
| M0 — QGIS foundation | Complete | Local repository, documented architecture, native bilingual dock and reproducible ZIP. ZIP installation, opening, unload and reload passed in separate QGIS 3.44.14 Desktop profiles for German and English on Windows. |
| M1 — Study area | Complete | Use a selected feature in an existing polygon layer. Validate geometry and CRS, display metric area and reject invalid or oversized input. Verified offline, including ZIP installation and reload in German and English on QGIS 3.44.14 Desktop for Windows. |
| M2 — First data provider | Complete locally | An explicit, bounded and cancellable 5 m TIRIS request produces a polygon-masked GeoTIFF and source metadata. Local tests cover partial and empty coverage, timeout, cancellation, project clearing and repeated runs from cache. Land Tirol notification remains part of public release preparation. |
| M3 — Complete study area and terrain tools | Complete locally | Draw polygons or buffer a clicked point in metres. Generate clipped contours, slope and aspect from buffered TIRIS terrain. Verify analytical reference values, NoData, polygon holes, cache reuse and map-tool restoration. Passed a live ZIP test in both languages on QGIS 3.44.14 Desktop for Windows. |
| M4 — Complete data and design workflow | Complete locally | Editable building roof outlines and roads and paths, local RGBA orthophoto and black figure-ground styling. Verify multipolygons, empty extracts, attribution and persistence after reopening a project. All four live sources pass in German and English from the installed ZIP on Windows. |
| M5 — MVP release candidate | Complete locally | `0.1.0-rc.1` installs on QGIS 3.44.14 LTR for Windows. German and English checks cover live acquisition, cache, cancellation and recovery, rendered outputs, attribution and saved edits. The [release checklist](docs/releasing.md) records the remaining public release gates. |

## MVP boundary

One user-selected study area in Tyrol per run. Choose datasets individually and derive only the requested analyses. Support rectangle and polygon drawing, point plus radius and a feature from a polygon layer. Results are grouped and styled in the current QGIS project. Save vector results as editable GeoPackage layers and rasters as local GeoTIFFs with editable QGIS symbology and metadata.

The terrain default is 5 m; 0.5 to 10 m are selectable. M1 starts with a 10 km² AOI area and a 10 km² request-envelope cap, both configurable in code after performance measurements. M2 adds explicit per-dataset pixel, transfer and timeout budgets. Reject out-of-region areas where coverage is known, and report partial or unknown coverage explicitly.

The MVP includes buildings, roads and paths, an orthophoto, terrain, contours, slope, aspect and a figure-ground view of the building layer. Parcels, zoning, hazards, public transport, CAD/BIM exports, reports, additional regions and automation APIs follow the MVP.

## Work queue

- **Completed** — M0–M5 (under the former name OpenSite), the rename to PlotScout, output credit fixes, public documentation the rectangle study area (`0.1.0-rc.4`), and the base map, selectable terrain resolution and terrain position fix (`0.1.0-rc.5`), the DXF export (`0.1.0-rc.6`), and typed rectangles, saved areas, OBJ/STL terrain, the surface model and building heights (`0.1.0-rc.7`), and parcels, zoning, river flood zones, the PDF site plan and the icon (`0.1.0`).
- **Released** — `0.1.0`, experimental, at [github.com/thoresenleo/plotscout](https://github.com/thoresenleo/plotscout).
- **Open** — QGIS plugin catalog submission and the Land Tirol application notification.

## Known gaps (2026-12-22)

- Desktop testing covers QGIS 3.44.14 on Windows only. Linux, macOS, screen reader use and maximum-size live requests are unverified.
- DXF, OBJ and STL have not been checked in CAD programs.
- Building heights are not compared with surveyed values.

## Next work items

Compared on 2026-12-22 with the installed plugin “Geländemodell Tirol” 0.94 (GPL-2.0-or-later), from its dock, README and metadata. It focuses on terrain exports for CAD, 3D printing and laser cutting. PlotScout focuses on GIS layers and already covers buildings, roads, figure-ground, slope, aspect and polygon areas, which the other plugin does not list. Write own code; agree on any reuse or cooperation with its author first.

| Priority | Item | Why |
|---|---|---|
| Done | Base map button in the dock (basemap.at, hillshade or orthophoto preview) | An empty project gives no way to find the site. |
| Done | Finer terrain: selectable 0.5 to 10 m, with new transfer limits | 5 m is coarse for a building site. |
| Done | DXF export of contours, buildings and roads with elevations | Architects continue in CAD. |
| Done | Rectangle with typed width, height and rotation, movable after drawing | Matches a model base or plan sheet. |
| Done | 3D terrain export (OBJ or STL) | Massing studies and physical models. |
| Done | Surface model (DSM) and building heights derived from DSM minus DTM | Needed for 3D context. Verify accuracy. |
| Done | Saved study areas in the project | Repeat or compare a site without redrawing. |
| Done | Plugin icon, tooltips and a size estimate before start | Usability. |
| Done | Scaled plan or PDF layout with the required credit | Printable site plan. |
| Done | Parcels, zoning and river flood layers | High value for architects. |
| Open | Torrent and avalanche hazard zones (WLV) | Only a national download and map service is offered. |

Laser-cut layer models and print-ready solids are the other plugin's strength. Consider them only after agreeing with its author.

### M1 integration

The integration lead owns `plotscout/contracts.py`, `plotscout/aoi/`, their tests and the plugin wiring for M1. The UI implementation came from `ui/m1-study-area`. See the callback and error codes in [Architecture](docs/architecture.md) and the regression checks in [Testing](docs/testing.md).
