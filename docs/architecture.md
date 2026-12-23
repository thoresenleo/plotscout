# Architecture

PlotScout is a Python plugin loaded by QGIS through `classFactory(iface)`. The plugin owns the toolbar action and dock lifecycle. The dock uses the QGIS application translation language. Future regional providers plug into a registry with an explicit composition point. Adding one provider requires its own module and a registration entry. The UI and workflow consume region and dataset descriptors. [PyQGIS plugin cookbook](https://docs.qgis.org/3.44/en/docs/pyqgis_developer_cookbook/plugins/)

```text
QGIS -> plugin.py -> ui/dock.py
                 -> workflow/ -> providers/ -> cache/
                              -> analysis/
                              -> outputs/
                     aoi/ -> shared contracts
```

The plugin wires the dock, study area selector and run controller into QGIS. Provider requests, processing and durable outputs sit behind the run controller.

## Ownership

| Owning chat | Exclusive paths | Responsibilities |
|---|---|---|
| Integration lead | `plotscout/__init__.py`, `plotscout/plugin.py`, `plotscout/contracts.py`, `plotscout/workflow/`, `plotscout/metadata.txt`, shared docs | Wire the plugin, resolve dependencies, own shared contracts and integrate results. |
| UI | `plotscout/ui/`, `plotscout/i18n/` if catalogs are added | Dock, translations, input events and presentation of progress, errors and provenance. |
| AOI | `plotscout/aoi/`, `tests/aoi/` | Map tools and layer selection, geometry validation, CRS normalization and size checks. The integration lead owns these paths for M1. |
| Data | `plotscout/providers/`, `plotscout/cache/`, `docs/data-sources.md` | Provider discovery, bounded acquisition, validation, attribution and cache policy. |
| Analysis | `plotscout/analysis/` | Terrain derivatives and figure-ground geometry using QGIS and GDAL. |
| Output | `plotscout/outputs/` | Durable files, layer metadata, styles and project groups. |
| Release | `scripts/`, `.github/`, `docs/testing.md` | Packaging, CI and smoke-test harness. |

Each chat owns tests for its module under matching paths in `tests/`. Shared smoke coverage stays with release. Coordinate overlapping work with the lead and complete a cross-module change in the integration branch. A handoff includes intended files, branch, dependencies, tests run and remaining risks.

## Shared interfaces

Define immutable dataclasses using standard-library types as each interface lands.

| Interface | Payload and behavior |
|---|---|
| `StudyArea` (M1) | `geometry_wkb: bytes` (polygon or multipolygon, XY), `crs_auth_id: str`, `bounds: tuple[float, float, float, float]` (xmin, ymin, xmax, ymax in that CRS) and `area_m2: float`. Tyrol starts with EPSG:31254. AOI code performs transforms on the main thread using the project transform context and rejects empty, invalid or oversized geometry. The UI displays the result and translates AOI errors. |
| `RunRequest` (M2) | `StudyArea`, stable region ID, selected dataset IDs and analysis IDs, output directory and explicit named parameters. Resolve dependencies before requesting data and display any required dataset to the user. Snapshot once at start. |
| `DatasetSpec` (M2) | Stable region and dataset IDs, output type, title, source URL, attribution, license ID/URL, nominal resolution with unit, coverage and known access limits. IDs stay independent of locale and service layer names. |
| Provider (M2–M4) | Describe datasets and build bounded WCS or feature queries. Acquisition writes raw files to staging using the QGIS network manager. Verify raster or vector payloads before using them or storing them in the cache. |
| `DatasetOutput` (M4) | One dataset's staged files and optional GeoPackage layer names, source and license metadata, retrieval time, source date and resolution when known, coverage and processing parameters. A successful empty vector result has a valid empty layer and unknown coverage. |
| Analysis (M3) | Consume artifacts and explicit parameters and return new staged artifacts. Use Processing/GDAL algorithms with validated input units, model resolution, contour interval and NoData semantics. |
| Output (M2) | Validate staged files, commit a unique run directory, load and group layers on the main thread, and write persistent provenance. Keep editable output files independent of evictable cache entries. |

### M1 dock integration

The integration branch is `integration/m1-study-area`. The plugin passes `validate_study_area: Callable[[QgsVectorLayer], StudyArea]` to `PlotScoutDock(parent, *, validate_study_area)`. The callback calls `plotscout.aoi.study_area_from_selection(layer, project.transformContext())` on demand with the current QGIS project transform context. The UI calls it on the main thread when the user confirms a new selection. The result is a detached snapshot. Reset it on project or selected-layer changes and when the feature selection or selected feature changes.

Catch `plotscout.contracts.StudyAreaError` and translate its `code` using the `StudyAreaErrorCode` enum. Codes are `no_layer`, `invalid_layer`, `no_selection`, `multiple_selection`, `feature_unavailable`, `empty_geometry`, `invalid_geometry`, `invalid_crs`, `transform_failed`, `area_too_large` and `bounds_too_large`. A transform that returns unusable geometry is a transform failure. Project changes and temporary empty selections can use the same localized UI states.

The area calculation is planar in EPSG:31254. Polygon and multipolygon features with straight segments are supported. Any Z/M dimensions are dropped from the snapshot. Its envelope and surface area each have a 10 km² limit. Dataset coverage is checked when providers are integrated.

## Dock workflow proposal

The dock supports terrain, building roof outlines, roads and paths, imagery, terrain derivatives and figure-ground styling.

The first version used one scrolling column; version 0.2 replaced it with five steps (see below), and the rules here apply within each step. Keep the primary action and status below the scrolling form so that cancellation remains within reach in a short dock. Show each section as soon as it has working controls.

| Section | User action and feedback |
|---|---|
| Study area | Show Tyrol as text while it is the only region. The method selector offers existing layer selection, polygon drawing and point plus radius. The layer picker is filtered to polygons. Show guidance or the accepted metric area beside the capture controls. [QGIS layer selector](https://api.qgis.org/api/3.44/classQgsMapLayerComboBox.html) |
| Data | Present unchecked checkboxes with the TIRIS credit. Show the resolution picker when the orthophoto is selected. Persist per-dataset source details and record a missing source date as unknown. |
| Analysis | Show optional unchecked analyses once available. Reveal parameters only for selected analyses. If an analysis requires a missing dataset, name it beside the option and let the user enable it explicitly. Resolve dependencies before starting a job. |
| Output | Use a labelled QGIS folder picker. Propose an `PlotScout` directory alongside a saved QGIS project and require an explicit folder for an unsaved project. Display the path before start. The workflow validates it and writes each run to a unique destination. [QGIS folder picker](https://api.qgis.org/api/3.44/classQgsFileWidget.html) |
| Processing | Keep one prominent **Start** action in the footer. Show what blocks it when the form is incomplete. While running, show a stage label, progress and a **Cancel** action. After completion, show the outcome and result location. Use progress percentages when measured and an indeterminate indicator otherwise. [Qt 5 progress bar](https://doc.qt.io/archives/qt-5.15/qprogressbar.html) |

### Run behavior

1. Establish readiness with an accepted study area, an explicit dataset selection and a valid destination. Changing study area inputs invalidates the accepted snapshot. Preflight can return a localized field message without starting a download.
2. Freeze the submitted inputs during a run. Show the current stage, such as **Downloading terrain** or **Adding layer**. Keep the QGIS map and other panels responsive. Reopening the dock restores the current status.
3. **Cancel** sends one request and shows **Canceling…** until the workflow reports the outcome. Restore the inputs after the terminal event. Report which results were saved if any were committed before cancellation.
4. On success, QGIS displays the new layer group and the dock identifies the destination. On incomplete coverage, unavailable data or failure, say what happened and what the user can do. Retain the selections for retry. Keep detailed diagnostic information in the PlotScout log.

The UI consumes enabled descriptors and invokes a plugin-injected run controller with the immutable request. The workflow owns preflight, dependency checks, scheduling, transfer, cancellation and outputs. It reports run identity, stage, optional progress and a terminal outcome through main-thread callbacks. The dock renders the active run and translates stable codes. The controller handles unloading and project replacement so late results cannot attach to the wrong project.

### Interaction and acceptance

- Keep the tab order in form order, then **Start** or **Cancel**. Use labelled controls, short mnemonics, native visible focus and multiline status. Keep feedback beside the affected field or in the persistent footer. Convey states in text and preserve focus during background progress updates.
- Localize complete messages and format units using the UI locale. Example recoverable error in English and German: “The download timed out. Try again.” / “Der Download hat zu lange gedauert. Versuchen Sie es erneut.”
- Test a narrow dock and 200% desktop scaling in both languages. Verify that long path and status text leave the primary action reachable. Check keyboard-only start and cancel, and use NVDA on Windows to confirm that controls have names and state changes can be found with the screen reader.
- Test run states using a controllable fake workflow in UI tests. Check explicit opt-in, readiness, stage and progress changes, one cancellation request, retry, late events and reload. The M2 Desktop smoke test must also verify the real output layer from the installed ZIP.

### Version 0.2: sun, building and 3D

The dock is an accordion of five steps (`ui/dock.py`, `ui/steps.py`): site, data (`ui/datasets.py`), sun (`ui/sun_step.py`), building (`ui/building_step.py`) and export (`ui/export_step.py`). `ui/theme.py` styles the dock only.

| Module | Content |
|---|---|
| `analysis/sun.py`, `analysis/shadow.py` | Sun position and time, shadow casting and horizon on NumPy grids, without QGIS |
| `design/building.py` | Footprint, roof shapes, figures, earthwork and closed meshes |
| `workflow/site.py` | Loads a run's grids and computes shadows, sun hours, design impact and the scene |
| `workflow/compute.py` | One cancellable local calculation in a QGIS task |
| `outputs/scene.py`, `outputs/site_layers.py` | OBJ scene; result layers and lookup of loaded runs |

Sun datasets are ordinary runs: `RunController` writes their whole grids and marks the layers with the custom properties `plotscout/role` and `plotscout/run`. Later steps find the newest run through these properties, so they work after a project is reopened. The design is stored in the project entry `PlotScout/design`. Local results go into new folders next to the run they came from.

A job that follows another job's completion callback is started from the event loop, because a task added inside the callback can stay queued.

### M2 implementation

The terrain workflow receives an explicit `RunRequest` with a region ID, accepted `StudyArea` and absolute output directory. The plugin gives the controller the current project and a cache directory in the QGIS profile.

The Tyrol provider prepares the bounded WCS request. The workflow streams it through the QGIS network manager. A QGIS task validates the raster, writes the clipped output and handles the source cache. The controller adds a layer on the main thread. An output consists of a local GeoTIFF and its provenance JSON in a unique, atomically committed run directory. Cancellation and project clearing prevent an unfinished run from adding a layer.

Terrain resolution is a `RunRequest` field (`terrain_resolution_m`). The provider picks the WCS coverage and grid from it.

With `RunRequest.dxf`, the run keeps the unmasked terrain source beside the staged results and `outputs/dxf.py` writes `site.dxf` from the staged GeoPackages before the run directory is committed. It is a run file, not a project layer.

`RunRequest.building_heights` adds height fields to the staged buildings (`outputs/heights.py`) and `mesh_formats` writes the terrain surface (`outputs/mesh.py`), both before the DXF. Typed rectangles are built in `aoi/selection.py`; named areas are stored as WKB in the QGIS project by `aoi/saved.py`.

The planning datasets in `providers/tirol.py` reuse the feature pipeline; `outputs/features.py` maps each to a layer role. Parcels are copied whole, the others are clipped. `outputs/plan.py` lays out the optional PDF on the main thread after publication.

The base map is a preview outside the run workflow: `providers/basemap.py` describes the basemap.at tile layers and `ui/basemap.py` adds them to the project on request. It never becomes a run input.

### M3 implementation

The QGIS map tool captures rectangle corners, polygon vertices or a radius center on the main thread and restores the previous map tool when finished. AOI validation transforms the inputs into EPSG:31254 and returns the same immutable `StudyArea` as layer selection. The radius is applied in metres after transformation.

The request carries the selected terrain analyses and contour interval. The output adapter normalizes TIRIS NoData into a temporary DEM with its one-cell margin intact and hands it to the existing analysis engine. Contours use an exact polygon intersection. Slope and aspect are derived before masking and keep NoData where the required neighbors are unavailable.

### M4 implementation

`RunController` preflights the selected dataset IDs, figure-ground dependency and orthophoto resolution. It processes each source in order using asynchronous QGIS networking and worker tasks. ArcGIS vector requests enumerate object IDs first and verify that each bounded GeoJSON page contains exactly its requested IDs. GDAL reprojects the snapshot and the analysis engine clips it to the full study area, including holes. The orthophoto adapter writes a masked RGBA GeoTIFF.

All selected outputs and `source.json` are staged together, renamed into one unique run directory, and registered and styled on the main thread. Canceling or clearing the project prevents the active run from adding layers. Status carries the current dataset ID during acquisition and processing and reports partial raster coverage and unknown vector completeness.

## Execution and GIS constraints

- Run one job at a time per dock. Start from idle, report progress while running, then report completed, canceled, partial or failed with a stable error code and localized UI message. Unload must disconnect callbacks safely and request cancellation.
- Use asynchronous QGIS networking with explicit deadlines and bounded response sizes. Use QGIS tasks for suitable disk work with independently opened data. Keep project, canvas and main-thread Qt objects on their owning thread. Retain the Processing context and feedback for the task lifetime. [QGIS task cookbook](https://docs.qgis.org/3.44/en/docs/pyqgis_developer_cookbook/tasks.html)
- Cache complete validated source artifacts by provider, dataset version, normalized request extent, format and resolution. Write to a temporary path and publish atomically. Enforce expiry and size limits. Never cache failures or delete user outputs during eviction.
- Check request dimensions before transfer. Use provider CRS and axis order in service requests. Clip to the actual polygon, preserving holes, and retain necessary terrain margins before derivation. Validate GeoTIFF geotransform, NoData and vertical units. Document known vertical datum and any resampling.
- Use structured log context such as run ID, dataset ID and error code. Avoid logging project paths or study coordinates by default. Write provenance to durable run metadata and QGIS layer metadata.
- Use Qt enums and classes through `qgis.PyQt`, with translation and lifecycle changes local to the dock/plugin. Validate Qt6/QGIS 4 independently before widening version metadata. [QGIS plugin migration](https://plugins.qgis.org/docs/migrate-qgis4/)
