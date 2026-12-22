# Release and catalog drafts

Texts for releases. Replace every **PENDING** value before posting. Publishing needs explicit owner approval, as described in `docs/releasing.md`.

## Open items

- Land Tirol application notification.
- QGIS plugin catalog upload with the maintainer's OSGeo ID.

## GitHub release

Tag: `v<version>` (**PENDING**). Mark as **pre-release**. Attach the checked `plotscout-<version>.zip`.

Title: `PlotScout <version> (experimental)`

Body:

> First public experimental release of PlotScout, a QGIS plugin for architectural site studies in Tyrol, Austria.
>
> **What it does**
> - Draw a rectangle or polygon, select one, or pick a point and radius (up to 10 km²).
> - Show an optional basemap.at base map to find the site.
> - Download TIRIS terrain (0.5 to 10 m), building roof outlines, roads and paths, and an orthophoto.
> - Derive contours, slope, aspect and a figure-ground layer.
> - Export contours, buildings and roads as a DXF drawing for CAD, and the terrain as OBJ or STL.
> - Add cadastral parcels, the zoning plan and river flood hazard zones (not torrents or avalanches).
> - Export a scaled site plan as PDF.
> - Estimate building heights from the surface and terrain models.
> - Type rectangle sizes and save study areas in the project.
> - Save local GeoTIFFs and editable GeoPackages with source and license metadata. German and English interface.
>
> **Requirements:** QGIS 3.44 LTR and internet access for live downloads.
>
> **Tested:** QGIS 3.44.14 Desktop on Windows 11 only. Linux and macOS are untested, as are manual screen reader use and maximum-size live requests.
>
> **Install:** download `plotscout-<version>.zip` below, then use Plugins → Manage and Install Plugins → Install from ZIP. The “Source code” archives are not installable.
>
> **Data:** Datenquelle: Land Tirol - data.tirol.gv.at, CC BY 4.0, cadastre © BEV, subject to the Land Tirol terms (https://www.tirol.gv.at/data/nutzungsbedingungen/). PlotScout sends the bounding box of your study area to TIRIS. The optional base map (Data source: basemap.at, CC BY 4.0) requests the tiles in view.
>
> **License:** GPL-3.0-or-later. Not affiliated with Land Tirol.
>
> SHA-256: **PENDING**

## QGIS plugin catalog submission

The catalog reads its listing from `metadata.txt` inside the ZIP, so there is no separate listing text to type.

1. The owner signs in at https://plugins.qgis.org with an OSGeo ID.
2. Choose **Upload a plugin** and select the checked ZIP. Keep any fast-track or auto-approve option off.
3. Read the **Security** tab of the uploaded version and fix Critical findings with a new version number.
4. Report the version as submitted. It is published only after QGIS approves it.

Note for the reviewer, if a comment is useful:

> PlotScout is an experimental plugin for site studies in Tyrol, Austria. It requests data only after the user presses Start, from the TIRIS services of Land Tirol. It bundles no binaries or datasets and needs no packages beyond QGIS 3.44 LTR. Desktop testing covers Windows only. Compared with the existing “Geländemodell Tirol” plugin, which exports terrain models, PlotScout assembles a polygon-clipped study of terrain analyses, buildings, roads and orthophoto as editable QGIS layers.
