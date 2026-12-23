# PlotScout: Kurzanleitung

PlotScout ist ein QGIS-Plugin für Standortanalysen in Tirol: Gelände, Gebäude und Planungsdaten laden, Sonne und Schatten rechnen, ein einfaches Gebäude entwerfen und alles als 3D-Modell exportieren. Alle Ergebnisse sind Schätzwerte für den Vorentwurf und nicht rechtsverbindlich.

## Installieren

1. In QGIS 3.44 LTR **Erweiterungen → Erweiterungen verwalten und installieren → Aus ZIP installieren** öffnen.
2. `plotscout-0.2.0.zip` wählen und **Erweiterung installieren**.
3. **PlotScout** über die Werkzeugleiste oder das Erweiterungsmenü öffnen.

## Die fünf Schritte

Das Dock führt von oben nach unten. Ein Häkchen zeigt, dass ein Schritt schon etwas enthält.

### 1. Standort

In einem leeren Projekt zuerst eine **Hintergrundkarte** anzeigen und zum Ort zoomen. Dann das Gebiet festlegen, zum Beispiel mit **Rechteck** oder **Polygon zeichnen**. Esc bricht das Zeichnen ab.

**Das Gebiet großzügig wählen.** Gebäude werden nur innerhalb geladen. Nachbarn außerhalb werden nicht mitgezählt.

### 2. Daten

**Sonnendaten** und **Gebäude** anhaken, Ausgabeordner wählen, **Daten laden**. Sonnendaten laden Gelände und Oberfläche mit 200 m Umgebung und die Berge bis 10 km. Dafür schickt PlotScout das Rechteck um Ihr Gebiet an den Dienst TIRIS des Landes Tirol.

Unter **Weitere Daten**, **Auswertungen** und **Ausgabeformate** liegen Straßen, Grundstücke, Widmung, Hochwasser, Höhenlinien, Hangneigung, DXF, PDF und mehr. Wildbach- und Lawinenzonen sind nicht enthalten.

### 3. Sonne

Datum und Uhrzeit (österreichische Zeit) wählen. Unter **Mit Bergen** steht, von wann bis wann die Sonne an diesem Tag wirklich über den Bergen steht (für die Mitte Ihres Gebiets). In Tirol ist das im Winter oft Stunden kürzer als Aufgang bis Untergang.

Fehlen die Sonnendaten noch, hakt **Daten in Schritt 2 auswählen** das Nötige an. Geladen wird erst mit **Daten laden**.

- **Schatten berechnen:** Layer mit allem, was in diesem Moment im Schatten liegt.
- **Sonnenstunden des Tages:** Raster mit den Stunden direkter Sonne je Zelle.

Gelände, Gebäude und Bäume werfen Schatten, ferne Berge als ein Horizont für den ganzen Ort. Wolken zählen nicht.

### 4. Gebäude

**Ecken zeichnen** (oder **Rechteck mit Maßen**) und den Grundriss in die Karte setzen. Geschosse, Geschosshöhe, Flach- oder Satteldach und Kellergeschosse einstellen. Darunter stehen Grundfläche, Brutto-Geschossfläche, Rauminhalt, Höhen, Aushub und Auffüllung. Der Aushub rechnet mit senkrechten Baugrubenwänden ohne Böschung.

**Schatten auf Nachbarn** nimmt Datum und Uhrzeit aus Schritt 3 und zeigt, wo wie viel Sonne verloren geht. Ein Bestandsgebäude unter Ihrem Grundriss gilt dabei als abgebrochen; PlotScout sagt bei den Kennzahlen, wie viele Gebäude Ihr Entwurf überschneidet. Das ist kein rechtliches Schattengutachten.

**Entwurf löschen** lässt sich mit **Löschen rückgängig** zurücknehmen, solange kein neuer Grundriss gezeichnet und kein anderes Projekt geöffnet wurde.

Der Entwurf wird im QGIS-Projekt gespeichert: Projekt speichern, sonst ist er weg.

### 5. Export

**3D-Modell exportieren** schreibt `plotscout_scene.obj` mit Gelände, Bestand und Entwurf, getrennt nach Gruppen. Einheit Meter, Z nach oben.

In Rhino: **Import**, **„Import OBJ groups as“ auf „Layers“** stellen, **„Map OBJ Y to Rhino Z“ ausschalten**, Modelleinheit Meter. Dann liegen Gelände, Bestand und Entwurf auf eigenen Ebenen und jedes Gebäude ist ein geschlossener Körper (in Rhino 8 geprüft).

Das Modell ist nahe an den Nullpunkt verschoben. Die Verschiebung steht im Kopf der Datei und in `scene.json`.

## Wenn etwas nicht geht

| Meldung oder Problem | Was tun |
|---|---|
| **Daten laden** ist grau | Die Zeile darüber sagt, was fehlt: Gebiet, Datensatz oder Ausgabeordner. |
| Knöpfe in Schritt 3 oder 4 sind grau | Sonnendaten fehlen (Schritt 2) oder in Schritt 4 fehlt der Grundriss. |
| „Der Entwurf liegt außerhalb der geladenen Daten“ | Ein Gebiet wählen, das den Entwurf umgibt, und die Daten neu laden. |
| „Zu groß“ | Kleineres Gebiet oder gröbere Auflösung wählen. |
| Keine Nachbargebäude gezählt | In Schritt 2 **Gebäude** mitladen. |

Datenquelle: Land Tirol - data.tirol.gv.at (CC BY 4.0). Hintergrundkarte: basemap.at (CC BY 4.0).
