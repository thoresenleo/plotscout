# Tyrol data source catalog

Reviewed 2026-12-21. The local M4 build integrates four Land Tirol datasets. The sample requests below verify retrieval on a small public site in Innsbruck.

## Catalog

| Dataset | Published access and coverage | License, provenance and MVP use |
|---|---|---|
| Land Tirol 5 m digital terrain model | [Gelände Tirol WCS](https://gis.tirol.gv.at/arcgis/services/Service_Public/terrain/MapServer/WCSServer) supports area requests. WCS 1.0.0 coverage `1` is `Gelaendemodell_5m_M28`. The catalog also publishes standalone tiles and statewide 5 m and 10 m mosaics. Catalog CRS is MGI GK West/Central (EPSG:31254/31255) with Austrian heights in metres (GHA, EPSG:5778). | CC BY 4.0 with the Land Tirol terms below. Acquisition dates vary by area. Use the 5 m DTM in M2 as the elevation source for M3. [Catalog record](https://www.data.gv.at/datasets/0454f5f3-1d8c-464e-847d-541901eb021a), [product documentation](https://www.tirol.gv.at/sicherheit/geoinformation/geodaten-tiris/laserscandaten/) |
| Land Tirol current RGB orthophoto | [Orthofoto Tirol WCS](https://gis.tirol.gv.at/arcgis/services/Service_Public/orthofoto/MapServer/WCSServer) 1.0.0 coverage `1` is `Aktuell_RGB`. The current 20 cm RGB mosaic is also available as GeoTIFF tiles in EPSG:31254 or EPSG:31255. | CC BY 4.0 with the Land Tirol terms below. Use the current RGB coverage for the M4 GeoTIFF. Flight dates vary spatially and features above ground can be displaced. [Catalog record](https://www.data.gv.at/datasets/35691b6c-9ed7-4517-b4b3-688b0569729a?locale=de), [product documentation](https://www.tirol.gv.at/sicherheit/geoinformation/geodaten-tiris/orthofotos/) |
| Land Tirol buildings | [Gebäude Tirol WFS](https://dservices3.arcgis.com/hG7UfxX49PQ8XkXh/arcgis/services/Gebaeude/WFSServer?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=2.0.0), feature type `Gebaeude:Gebaeude`, and [ArcGIS query layer 0](https://services3.arcgis.com/hG7UfxX49PQ8XkXh/arcgis/rest/services/Gebaeude/FeatureServer/0). The default CRS is EPSG:31254. The polygons represent roof outlines captured from remote sensing. | CC BY 4.0 with the Land Tirol terms below. Use for the M4 building layer and figure-ground style. Describe the geometry as roof outlines in the output metadata. [Catalog record](https://www.data.gv.at/datasets/ac74b38e-57cd-4c8c-8fea-c397da185fcf?locale=de) |
| Land Tirol roads and paths | [Verkehrswege Tirol WFS](https://dservices3.arcgis.com/hG7UfxX49PQ8XkXh/arcgis/services/Verkehrswege/WFSServer?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=2.0.0), feature type `Verkehrswege:Verkehrswege`, and [ArcGIS query layer 0](https://services3.arcgis.com/hG7UfxX49PQ8XkXh/arcgis/rest/services/Verkehrswege/FeatureServer/0). EPSG:31254 lines from the GIP network. | CC BY 4.0 with the Land Tirol terms below. PlotScout selects `OBJEKT LIKE 'S-%'`, covering road, foot, cycling and hiking categories. The rail codes have a `B-` prefix. The editable GeoPackage retains the attributes. [Catalog record](https://www.datahub.tirol/leistungen/datenkatalog%26genericpageid%3D4531), [Land Tirol service directory](https://storymaps.arcgis.com/stories/2682072207814667bebceac30c3b5a20) |
| BEV DLM Bauwerke and administrative boundaries | [DLM Bauwerke](https://www.bev.gv.at/Services/Produkte/Digitales-Landschaftsmodell/Bauwerke.html) publishes a nationwide GeoPackage in EPSG:31255 through the [BEV Geoportal](https://data.bev.gv.at/) and a visualization WMS. Source vintages vary. [VGD Tirol](https://www.data.gv.at/datasets/8d824fec-2ea2-47a2-9443-674173343722?locale=de) offers dated shapefile snapshots including the state boundary. | BEV documents CC BY 4.0 for its open geoportal products and VGD catalog distributions. Verify the exact archive, vintage and credit for any import. Use VGD as a candidate for an offline administrative extent check. The boundary alone cannot establish raster coverage. Keep the nationwide DLM package as a candidate for local import. A free bounded feature endpoint was unconfirmed. [BEV Geoportal license summary](https://www.bev.gv.at/dam/jcr%3A3219284c-b985-487c-8459-e778d0b6b439/Services_des_BEV-Broschuere.pdf#page=11) |
| OpenStreetMap | [Public Overpass interpreter](https://overpass-api.de/api/interpreter) offers spatially filtered JSON/XML. OSM coordinates are WGS 84, and Overpass bounding boxes are south, west, north, east. [Geofabrik Austria](https://download.geofabrik.de/europe/austria/) distributes PBF and GeoPackage extracts. | ODbL 1.0 with OpenStreetMap contributor credit and applicable database-sharing terms. Coverage and freshness vary. Consider a local extract or an explicitly configured service for optional use. The operator discourages relying on public instances as an application backend. [OSM license](https://www.openstreetmap.org/copyright), [Overpass service policy](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html) |
| basemap.at orthophoto | [WMTS capabilities](https://mapsneu.wien.gv.at/basemapneu/1.0.0/WMTSCapabilities.xml) advertise `bmaporthofoto30cm`, style `normal`, matrix set `google3857` (EPSG:3857), and JPEG tiles. The publisher offers offline MBTiles and Esri Compact Cache distributions. The September 2026 WMTS release identifies 2025 flight vintage. | CC BY 4.0 with the provider's linked credit “Data source: basemap.at”. Use as a potential preview. Evaluate the offline distributions separately if offline basemap support is requested. [Product](https://basemap.at/en/orthofoto/), [release info](https://basemap.at/release-infos/), [terms](https://basemap.at/en/) |
| data.gv.at | [Offene Daten Österreich](https://www.data.gv.at/) catalogs metadata and links to publisher distributions. The portal documents its transition from CKAN to piveau. | Resolve the license and endpoint per distribution. Retain catalog record links for provenance and use the verified publisher endpoints for runtime requests. [Portal documentation](https://www.data.gv.at/info/ifg-infos-fuer-datenbereitstellende-organisationen/) |

The [Land Tirol terms](#land-tirol-terms) apply to all four integrated datasets. Store the distribution URL, license URL and credit, source date where known, retrieval time, CRS, resolution, coverage and processing steps with each result. A catalog update or service edit timestamp describes metadata or service activity. Record the actual survey or flight date only when there is supporting metadata for the site.

[BEV cadastre snapshots](https://www.bev.gv.at/Services/Produkte/Kataster-und-Verzeichnisse/Kataster-Stichtagsdaten.html) offer variants without owner information. Cadastre remains outside the MVP.

## Live checks

Small anonymous HTTP requests used public test coordinates. Rasters and GeoJSON were opened with the GDAL bundled in QGIS 3.44.14 Solothurn on Windows (Python 3.12.14, Qt 5.15.13, GDAL 3.13.3). The [testing guide](testing.md) covers the integrated ZIP workflow.

| Probe | Reproducible request | Observed result |
|---|---|---|
| DTM and RGB WCS | For each WCS use `SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage&COVERAGE=1&CRS=EPSG:31254&RESPONSE_CRS=EPSG:31254&BBOX=80350,236570,80430,236650&FORMAT=GeoTIFF`. Set `WIDTH` and `HEIGHT` to 16 for DTM or 400 for RGB. Prior checks obtained capabilities for 1.0.0 and 2.0.1 and GeoTIFF support in 1.0.0 `DescribeCoverage`. | Both returned HTTP 200 and EPSG:31254 GeoTIFF with the requested bounds. DTM was 16 × 16, one Float32 band at 5 m, 67,065 bytes, and sample range 577.33–578.97. RGB was 400 × 400, three Byte bands at 0.20 m and 788,007 bytes. Neither sample declared a band NoData value. The DTM band's unit tag was empty. Border and partial-coverage encoding remain open. |
| Buildings and roads WFS | WFS 2.0.0 `GetFeature`, `COUNT=20`, each advertised `TYPENAMES` and `BBOX=236570,80350,236650,80430,urn:ogc:def:crs:EPSG::31254`. | Both returned HTTP 200 and GML. Buildings returned 12 MultiSurface members with `numberMatched=unknown`. Roads returned 5 MultiCurve members, including local road and combined cycle/foot/hiking categories. The EPSG:31254 URN uses northing/easting on these WFS endpoints. The tested WCS bounding box uses easting/northing. |
| Buildings and roads REST | Send `geometry=80350,236570,80430,236650`, `geometryType=esriGeometryEnvelope`, `inSR=31254`, `where=1=1`, `spatialRel=esriSpatialRelIntersects` and `returnIdsOnly=true&f=json` to each layer's `/query`. Request a list of returned IDs via `objectIds`, `f=geojson&outSR=4326&outFields=*`. | The ID queries found 12 buildings and 5 transport lines, matching the WFS counts. Exact-ID pages returned GeoJSON with the requested IDs and the expected polygon and line geometries. An area with zero building matches returned an empty ID array. Synthetic fixtures exercise batches across page boundaries. [ArcGIS Query documentation](https://developers.arcgis.com/rest/services-reference/enterprise/query-feature-service-layer/) |
| basemap.at WMTS | Read the capabilities document and request [one advertised Innsbruck tile](https://mapsneu.wien.gv.at/basemap/bmaporthofoto30cm/normal/google3857/17/45959/69684.jpeg). | HTTP 200 and a decodable 256 × 256 RGB JPEG, 18,779 bytes. Service quotas and any tile mosaicking remain unverified. |
| Overpass and archive candidates | One Innsbruck road count request used a 5-second server budget and a 9-second client socket timeout. BEV and Geofabrik were checked against their official catalogs. | Overpass hit a read timeout. The earlier count probe recorded HTTP 406. The BEV product page links to a catalog search for DLM Bauwerke. No nationwide archives were fetched. |

The ArcGIS REST map descriptions publish maximum image dimensions of 4096 × 4096 for terrain and 6000 × 6000 for orthophoto. WCS-specific service limits remain unverified. Size transfer budgets using observed responses as well as requested pixels. The 16 × 16 terrain response exceeded a 64 KiB probe cap.

## PlotScout acquisition and coverage

M2 uses the published WCS 1.0.0 coverage for explicit local runs. Data files carry the required Land Tirol credit, the CC BY 4.0 link and the product record. See [Land Tirol terms](#land-tirol-terms) and [credit in the plugin and outputs](#credit-in-the-plugin-and-outputs).

A 5 m border probe in EPSG:31254 at `BBOX=71000,254500,72000,255500` returned a 200 × 200 float32 GeoTIFF. It contained 1,649 zero cells without a NoData value or band mask. An outside-coverage probe at `BBOX=-18000,290000,-17750,290250` returned only zeros. The M2 provider treats unlabelled zero fill as missing for this coverage and reports partial or empty coverage separately. Valid terrain measurements in the probes were above zero.

### Terrain resolutions

Checked 2026-12-22 with small requests to the same WCS. Besides coverage `1` (5 m) the service offers 0.5 m terrain in two parts: coverage `7` (`Gelaendemodell_50cm_M28`, western Tyrol, envelope x −18750.25 to 110000.25, y 179999.75 to 275000.25 in EPSG:31254) and coverage `9` (`Gelaendemodell_50cm_M31`, eastern and East Tyrol, native EPSG:31255). Coverage `9` answers EPSG:31254 requests. Samples near Innsbruck, Landeck and Reutte came from `7`, samples near Kitzbühel and Lienz from `9`. Both agreed within a few decimetres in their overlap near x 108000. A request outside a coverage envelope returns HTTP 404. A 2,048 × 2,048 request returned 16.8 MB in 9 seconds.

PlotScout uses coverage `1` for 5 and 10 m. For 0.5, 1 and 2 m it uses `7` when the study area bounds lie inside its envelope and `9` otherwise. The service resamples with nearest neighbour.

Cell centres must lie on multiples of the resolution, so request edges are offset by half a cell. Edges on multiples of 5 m, as used before `0.1.0-rc.5`, returned values from 2.5 m away in both directions. With offset edges the 5 m samples equalled the 0.5 m model at the same positions.

The client limits for terrain are 4,096 cells per axis, four million total cells, 20 MiB and 60 seconds. The grid is snapped outward with one extra cell per edge for terrain analysis.

### Surface model and building heights

Checked 2026-12-22. The same WCS publishes the surface model with buildings and trees as coverage `2` (5 m), `8` (0.5 m west, envelope x −18613.75 to 110000.25, y 180014.25 to 274008.75) and `10` (0.5 m east). The [data.gv.at record](https://www.data.gv.at/datasets/0454f5f3-1d8c-464e-847d-541901eb021a) describes terrain and surface model, CC BY 4.0. It uses the terrain grid and limits and encodes gaps as zero.

Building heights are the surface minus the terrain model inside each roof outline. On a 200 m sample in central Innsbruck all 45 outlines got a value, with a median of 14.3 m and a maximum of 37.8 m. They have not been compared with surveyed heights. Trees over roofs and different survey dates of outlines and models distort them.

### Sun data and calculation methods

**Sun data** uses the same WCS coverages as the terrain and surface model, on the whole grid without a polygon mask: terrain and surface with 200 m around the study area (0.5, 1, 2 or 5 m, default 1 m) and, for distant mountains, the 5 m terrain resampled to 20 m within 10 km of the site centre, clipped to the Tyrol coverage. Mountains outside that box, including those beyond the state border, are not seen. The horizon request has not been run against the live service yet.

The sun position follows the NOAA solar calculator (J. Meeus, *Astronomical Algorithms*). Its tests compare it with JPL Horizons (DE441) for Innsbruck and with the NREL SPA example, within 0.02 degrees. Austrian civil time uses the EU summer time rule.

A cell of the surface model is shaded when the model rises above the line to the sun; roofs and ground are treated alike. The skyline of the mountains includes Earth curvature and standard refraction and is taken once for the site centre. Sun hours add equal spans of the daylight, 10 minutes by default. Clouds, the sun's disc and vegetation transparency are not modelled: trees shade like solid bodies.

The design comparison puts the building into the surface model and repeats the calculation. A neighbouring building counts as affected when a cell on or within 2 m of its roof outline loses at least half an hour.

### Parcels, zoning plan and flood zones

Checked 2026-12-22 with live requests. All are queried like the buildings, within the same feature and transfer limits.

| Layer | Service | Record |
|---|---|---|
| Parcels | `ogd_basis` MapServer, layer 25, of the Land Tirol OGD map services | [BEV parcels, CC BY 4.0](https://www.data.gv.at/datasets/bev-datenthema-flurstuecke-grundstuecke-katasterparzellen) |
| Zoning plan | `FLW_Flaechenwidmung` FeatureServer | [data.gv.at, CC BY 4.0](https://www.data.gv.at/datasets/ae90dd7e-79c9-48aa-b685-732b357e9246) |
| Flood hazard zones and function areas | `Gefahrenzonen` and `Funktionsbereiche` FeatureServer | [data.gv.at, CC BY 4.0](https://www.data.gv.at/datasets/35d837e3-65b1-47d1-a167-00aea3e8e13f) |

The parcel record belongs to the BEV cadastre; the Land Tirol service that serves it has no separate data.gv.at entry, and Land Tirol updates its copy twice a year. Outputs credit both. Recheck this before publication. The WLV hazard zone plan (torrents, avalanches) is only offered as a national download and map service and is not included.

### Base map

[basemap.at](https://basemap.at/en/) is offered under CC BY 4.0 for any purpose, with the linked credit “Data source: basemap.at”. Checked 2026-12-22. The dock adds the WMTS layers `geolandbasemap`, `bmaporthofoto30cm` or `bmapgelaende` as QGIS XYZ layers only when asked. QGIS then loads and caches the tiles in view. PlotScout downloads none itself and uses no tile in its results. The publisher states no request limit.

The orthophoto defaults to 0.5 m, with 0.2, 1 and 2 m available. Limits are 4,096 pixels per axis, four million total pixels, 20 MiB and 25 seconds. Outside-coverage probes returned all-black RGB without a NoData tag or a band mask. The output alpha channel masks the study area's exterior, declared data gaps and pure-black pixels. Some genuine dark pixels may also be masked when all three channels are zero.

Vector requests acquire up to 5,000 features per dataset in batches of 200 with a 12 MiB cumulative transfer limit and a 75-second dataset deadline. The plugin retrieves matching features and clips them to the study area. An empty extract is valid. The service does not provide a coverage mask or site-specific completeness guarantee.

Validated sources use a seven-day, 128 MiB profile cache. Raster results with detected gaps are requested again on retry. Saved GeoTIFFs, GeoPackages and per-dataset provenance are independent of the cache.

## Land Tirol terms

Checked 2026-12-21 against the [terms of use](https://www.tirol.gv.at/data/nutzungsbedingungen/). This is a reading of the published texts, not legal advice.

| Topic | Published condition |
|---|---|
| License | [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/), with the extensions below. |
| Credit | Exactly “Datenquelle: Land Tirol - data.tirol.gv.at”. |
| Notification | A licensee who uses the data for applications or services agrees to actively tell the state where they can be found, at `opendata@tirol.gv.at`. The page names no deadline or form. The wording presupposes a findable location, so send it once the public URL exists, or earlier if the owner prefers. |
| State's rights | Land Tirol may publish information about such applications, report on them and link them from `data.tirol.gv.at`. |
| Use restriction | No use for applications or publications that support or incite criminal, illegal, racist, discriminatory, defamatory or pornographic activity. |
| Not addressed | The page has no rules on logos, coats of arms, product names, request volume or service availability. This is not permission to use official marks or to suggest endorsement ([CC BY 4.0, section 2(a)(6)](https://creativecommons.org/licenses/by/4.0/legalcode)). PlotScout ships no state logo. |
| General contact | The same page lists Sachgebiet Digitalisierung und E-Government, `digov@tirol.gv.at`, with a contact form. |

CC BY 4.0 [section 3(a)(1)](https://creativecommons.org/licenses/by/4.0/legalcode) also requires, when the material is shared, the license notice or link, a link to the material where practicable, and an indication of modifications. These duties apply to anyone who passes on PlotScout results.

### Records per dataset

| Dataset | License evidence on 2026-12-21 | Catalog contact and remarks |
|---|---|---|
| Terrain | [data.gv.at record](https://www.data.gv.at/datasets/0454f5f3-1d8c-464e-847d-541901eb021a): CC BY 4.0 on every distribution, including WCS. [WCS capabilities](https://gis.tirol.gv.at/arcgis/services/Service_Public/terrain/MapServer/WCSServer?SERVICE=WCS&REQUEST=GetCapabilities&VERSION=1.0.0): fees `none`, access constraint `CC BY 4.0 AT`. | `geoinformation@tirol.gv.at`. The record disclaims accuracy, completeness and liability for damage from improper use. |
| Orthophoto | [data.gv.at record](https://www.data.gv.at/datasets/35691b6c-9ed7-4517-b4b3-688b0569729a): CC BY 4.0. [WCS capabilities](https://gis.tirol.gv.at/arcgis/services/Service_Public/orthofoto/MapServer/WCSServer?SERVICE=WCS&REQUEST=GetCapabilities&VERSION=1.0.0): fees `none`, refers to the terms of use. | `geoinformation@tirol.gv.at`. The capabilities date the current RGB imagery to 2023–2025. This is a statewide range, not the flight date of a site. |
| Buildings | [data.gv.at record](https://www.data.gv.at/datasets/ac74b38e-57cd-4c8c-8fea-c397da185fcf): CC BY 4.0. [ArcGIS item](https://www.arcgis.com/sharing/rest/content/items/9fa2f10f991c46739d51e77dbbd39534?f=json) behind the queried layer (owner `tiris.ogd`): CC BY 4.0 and the required credit. WFS access constraint: `CC BY 4.0 AT`. | `raumordnung.statistik@tirol.gv.at`. |
| Roads and paths | [datahub.tirol record](https://www.datahub.tirol/leistungen/datenkatalog%26genericpageid%3D4531): CC BY 4.0. [ArcGIS item](https://www.arcgis.com/sharing/rest/content/items/a3b8885df1d44c45bd7c1afe87cfecaa?f=json) behind the queried layer: CC BY 4.0 and the required credit. | The [WFS capabilities](https://dservices3.arcgis.com/hG7UfxX49PQ8XkXh/arcgis/services/Verkehrswege/WFSServer?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=2.0.0) still say `CC BY 3.0 AT`. PlotScout queries the REST layer, whose item states 4.0. No data.gv.at record for this dataset was found. |

The [tiris service page](https://www.tirol.gv.at/statistik-budget/tiris/tiris-geodatendienste/) showed no usage or load limits. An absent published limit does not establish unlimited use.

## Credit in the plugin and outputs

State of `0.1.0-rc.2`, checked with synthetic fixtures on QGIS 3.44.14 for Windows.

| Place | Credit | License link | Modification notice |
|---|---|---|---|
| Dock | Yes | Yes, with the Land Tirol terms | Not applicable |
| `source.json` | Yes, per dataset | Yes | `processing` per dataset, method and parameters for contours, slope and aspect, and a figure-ground note |
| `terrain.tif`, `orthophoto.tif` tags | Yes | Yes | Yes |
| `slope.tif`, `aspect.tif` tags | Yes | Yes | Yes |
| GeoPackages (QGIS metadata stored in the file) | Yes | Yes, in the abstract | Yes |
| QGIS layer metadata (kept in the saved project) | Yes | Yes | Yes |

Since 0.2.0, shadow and sun-hour rasters carry the credit and license as GeoTIFF tags and in a `sun.json` or `design.json` beside them, and the OBJ scene has the credit in its header and in `scene.json`.

Tools other than QGIS may not read the metadata stored in a GeoPackage. Pass `source.json` along when a result goes to such a tool. Map layouts need the credit added by hand.

## Plugin package licensing

Inspected on `0.1.0-rc.1`; `0.1.0-rc.2` adds no new kind of content. The ZIP contains Python sources, `metadata.txt`, project documents and the full GPL version 3 text. Every Python file carries `SPDX-License-Identifier: GPL-3.0-or-later`. It contains no datasets, binaries, or other assets. Since `0.1.0` it also contains the project's own `icon.svg`. No third-party license header or vendored module was found. NumPy, GDAL, Qt and QGIS are imported from the QGIS installation and are not redistributed. The inspection did not compare the source against other plugins' code. The files carry no copyright line, and the author is given as “PlotScout contributors”.

## Notification to Land Tirol (draft, not sent)

Fill every bracket before sending. Do not commit the filled version.

- To: `opendata@tirol.gv.at`
- Subject: `Information über eine Anwendung mit Open Government Data des Landes Tirol: PlotScout (QGIS-Plugin)`

```text
Sehr geehrte Damen und Herren,

gemäß den Nutzungsbedingungen für die Open Government Data des Landes Tirol
(https://www.tirol.gv.at/data/nutzungsbedingungen/) informiere ich Sie über eine
Anwendung, die Daten des Landes Tirol verwendet.

Anwendung: PlotScout, ein kostenloses Open-Source-Plugin (GPL-3.0-or-later) für
QGIS 3.44 LTR zur Standortanalyse in der Architektur
Version: [VERSION], Stand [VERÖFFENTLICHUNGSDATUM]
Zu finden unter: [ÖFFENTLICHE URL DES PROJEKTS]
[weitere Bezugsquelle, z. B. URL im QGIS-Plugin-Verzeichnis]

Verwendete Datensätze:
- Digitales Geländemodell Tirol (0,5 m und 5 m, WCS)
- Digitales Oberflächenmodell Tirol (0,5 m und 5 m, WCS)
- Orthofoto Tirol, aktuelles RGB-Mosaik (WCS)
- Gebäude Tirol (ArcGIS Feature Service)
- Verkehrswege Tirol (ArcGIS Feature Service)
- Grundstücke (Kataster, OGD Map Service BASIS)
- Flächenwidmung Tirol (ArcGIS Feature Service)
- Gefahrenzonen und Funktionsbereiche der Bundeswasserbauverwaltung (ArcGIS Feature Service)

Die Nutzerinnen und Nutzer wählen ein kleines Untersuchungsgebiet und starten den
Abruf selbst. Das Plugin beschneidet die Daten auf dieses Gebiet, speichert sie
lokal und leitet auf Wunsch Höhenlinien, Hangneigung, Exposition und einen
Schwarzplan ab. Die Daten werden nicht mit dem Plugin weitergegeben. Die Anfragen
sind in Fläche, Datenmenge und Dauer begrenzt, gültige Antworten werden bis zu
sieben Tage lokal zwischengespeichert.

Als Quellenangabe verwendet PlotScout „Datenquelle: Land Tirol - data.tirol.gv.at“
mit Verweis auf CC BY 4.0.

Falls Sie Vorgaben zur Nutzung der Dienste oder zur Darstellung der
Quellenangabe haben, bitte ich um Rückmeldung.

Mit freundlichen Grüßen
[NAME DER ABSENDENDEN PERSON]
[KONTAKTADRESSE FÜR RÜCKFRAGEN]
```

Still missing: sender name, contact address, public project URL, optional catalog URL, released version and release date. Recheck the dataset list, limits and credit statement against that release.

## Related projects

- **QuickOSM** already handles Overpass querying and OSM relations. Evaluate its Processing integration if OSM support is requested. [QuickOSM](https://plugins.qgis.org/plugins/QuickOSM/)
- **AutoContour** covers contour, slope and aspect generation. Compare its outputs with PlotScout’s synthetic fixture expectations and reuse QGIS Processing for the actual algorithms. [AutoContour](https://plugins.qgis.org/plugins/autocontour/)
- **QuickMapServices** already solves general service discovery and basemap insertion. [QuickMapServices](https://plugins.qgis.org/plugins/quick_map_services/)
