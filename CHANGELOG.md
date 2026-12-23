# Changelog

## 0.2.0

- The dock now has five steps: site, data, sun, building and export, in a light style that applies to the dock only. Rarely used options are folded away.
- **Sun data**: terrain and surface model with 200 m of surroundings and the mountains up to 10 km.
- Shadows at a date and time, and hours of direct sun per day as a raster.
- The sun step shows when the sun is above the mountains, and the building step says how many existing buildings the design overlaps.
- Sketch a building with a flat or gable roof and basement: areas, volumes, excavation and fill, and the shadow and lost sun hours on the neighbours. The design is stored in the project.
- Export terrain, existing buildings and the design as an OBJ scene for Rhino and other CAD programs, with crisp edges and every building as a closed solid.
- **Start** is now called **Load data**.
- Deleting a design can be undone until a new outline is drawn or another project is opened.
- Step 3 has a button that ticks sun data and buildings in step 2. Loading stays a separate click.
- Fixed: a run with several datasets could stay at the cache check forever.
- Fixed: after reopening a project, length, width and rotation change a rectangular design again.
- Contour interval now starts at 1 m (before: 10 m) and can be set down to 0.5 m.
- The dock remembers datasets, analyses, resolutions, output settings and the output folder of the last started run in the local QGIS profile. A saved project still suggests its own `PlotScout` folder.

## 0.1.0

- Add cadastral parcels (kept whole, labelled with their numbers), the zoning plan, and river flood hazard zones and function areas. Torrent and avalanche zones are not included.
- Export a scaled site plan as `plan.pdf` in A4 or A3 with scale bar, legend and credit.
- Add a plugin icon, more tooltips and the expected raster size before start; oversized requests are blocked with a hint.
- **Show base map** zooms to Tyrol when the current view lies outside it.
- DXF adds layers `GRUNDSTUECKE`, `WIDMUNG`, `GEFAHRENZONEN` and `FUNKTIONSBEREICHE`.

## 0.1.0-rc.7

- Place a rectangle with typed width, height and rotation. Changing a value turns or resizes it around its center.
- Save named study areas in the QGIS project, use them again or delete them. The accepted area is outlined on the map.
- Export the terrain surface as `terrain.obj` or `terrain.stl`, up to one million cells.
- Add the TIRIS surface model (buildings and trees) as a dataset and estimate building heights from surface minus terrain at 0.5 or 1 m. The DXF then has roof-level outlines on `GEBAEUDE_DACH`.

## 0.1.0-rc.6

- Add an opt-in DXF export for CAD (`site.dxf`, metres, EPSG:31254) with contours, building outlines and roads on separate layers and the Land Tirol credit as text. Heights come from the selected terrain model; without it the drawing is flat.

## 0.1.0-rc.5

- Add an opt-in base map (basemap.at street map, aerial image or terrain relief) to find a site. In an empty project PlotScout sets the project CRS to EPSG:31254 and shows Tyrol.
- Make the terrain resolution selectable: 0.5, 1, 2, 5 (default) or 10 m. Terrain limits are now 4,096 cells per axis, four million cells, 20 MiB and 60 seconds.
- Fix the position of the terrain model. Earlier candidates placed the 5 m terrain 2.5 m off in both directions. Repeat terrain runs made with them, including contours, slope and aspect.
- Keep the PlotScout layer group above other layers when it is created.
- Rename the terrain dataset ID from `tiris-dtm-5m` to `tiris-dtm`.

## 0.1.0-rc.4

- Add a rectangle study area: drag across the map or click two opposite corners. The rectangle follows the map view and is not rotated.

## 0.1.0-rc.3

- Rename the plugin from OpenSite to PlotScout, including the package folder, layer group, output folder prefix and log tags.
- Add the public contact address and the project, repository and issue tracker links to the catalog metadata.

Entries below were written under the former name.

## 0.1.0-rc.2

- Keep the Land Tirol credit and license with every output file: GDAL tags in slope and aspect rasters and QGIS metadata inside each GeoPackage.
- State the changes made to the source data in layer metadata and in `source.json` for figure-ground.
- Link the CC BY 4.0 license and the Land Tirol terms in the dock.
- Publish analysis results on filesystems without hard links outside Windows. This path is covered by a simulated test only.
- Prepare public documentation, issue forms, private vulnerability reporting and catalog metadata. Remove the `category` entry because the plugin sits in the Plugins menu.

## 0.1.0-rc.1

- Package the complete Tyrol site-study workflow as the first local MVP release candidate for QGIS 3.44 LTR.
- Cover ZIP installation and reload, keyboard start and cancellation, failure recovery, live downloads, cached runs and saved project edits in the German and English Desktop checks.

## 0.1.0-alpha.6

- Select TIRIS building roof outlines, roads and paths, and an RGB orthophoto in the dock.
- Save clipped editable GeoPackages, a masked orthophoto GeoTIFF and an optional black figure-ground layer.
- Stage selected datasets together, publish results in the QGIS layer tree and record per-dataset coverage and attribution.

## 0.1.0-alpha.5

- Draw a study polygon on the QGIS map or choose a center and a radius in metres.
- Generate clipped contour GeoPackages and slope and aspect GeoTIFFs using the OpenSite analysis engine.
- Preserve valid terrain neighbors during analysis and record output units, coverage and processing parameters.

## 0.1.0-alpha.4

- Download the 5 m TIRIS terrain model for an explicitly selected study area.
- Show progress and cancellation in the bilingual dock and reuse valid downloads offline.
- Save a polygon-masked GeoTIFF and provenance, report partial coverage and add the layer to QGIS.

## 0.1.0-alpha.3

- Document local installation, contributor onboarding and publication readiness.
- Verify the exact candidate ZIP in isolated QGIS profiles and include the changelog in the package.
- Configure build-only CI on Linux and Windows runners.

## 0.1.0-alpha.2

- Validate one selected polygon or multipolygon in the current QGIS project.
- Display the metric study area or a localized explanation when the input is rejected.
- Keep the validated snapshot independent of the source feature. Clear it when the input changes.

## 0.1.0-alpha.1

- Add a native, bilingual OpenSite dock and toolbar entry for QGIS 3.44.
- Add reproducible local ZIP packaging, CI packaging checks and a QGIS desktop smoke test.
- Document the MVP, module contracts, source research and integration workflow.
