# Smart Waste Monitoring - Mobile GIS Web Portal (OpenLayers)

A **Mobile GIS Web Portal** built with OpenLayers and Google Maps tiles to monitor
waste bins from `bins.csv`, track how full each bin is, and capture
**geotagged live photos** of overflowing bins using a mobile or laptop camera.

---

## Folder Structure

```
smart_waste/
|-- index.html              (main Mobile GIS web app - OpenLayers)
|-- bins.csv                (waste bin data: name, city, latitude, longitude, fill_level)
|-- code.csv                (copy of bins.csv)
|-- map_geojson.html        (basic map - Leaflet)
|-- point_geojson.html      (Point, LineString, Polygon - separate GeoJSON objects)
|-- line_geojson.html       (Point, LineString, Polygon - one FeatureCollection)
|-- start_server.bat        (run local server + open app)
|-- start_online_tunnel.bat (open app on any mobile network)
|-- allow_firewall.bat      (allow port 8000 in Windows firewall)
|-- README.md
```

---

## How to Run

1. Install Python 3 (tick "Add Python to PATH").
2. Open the `smart_waste` folder in File Explorer and double-click **`start_server.bat`**.
   Keep the black window open. It starts `server.py`, which shows the app and saves data.
3. PC: the browser opens `http://localhost:8000/index.html`
4. Phone (same Wi-Fi / hotspot): scan the **Mobile QR** in the app, or type the link shown in the black window.
   (Run `allow_firewall.bat` once as Administrator if the phone cannot connect.)
5. For phone GPS and camera use `start_online_tunnel.bat` and open the https link it prints.

## How the data is saved (important)

- `server.py` keeps **bins.csv** as the master data. When any user adds a bin, changes a fill level,
  deletes a bin or imports a CSV, the change is written into `bins.csv` immediately.
- Photos are saved in the `photos` folder and listed in `photos.json`.
- Every phone and PC reads the same data and refreshes automatically every 8 seconds,
  so 10 bins + 1 new bin = 11 bins everywhere.
- The green badge under the title says **Synced with server**. If it says
  "Local mode", the app was not opened through `server.py` and data stays on that device only.
- Do not keep `bins.csv` open in Excel while using the app (Windows locks the file).

## Features

1. Google Maps Roadmap / Satellite background (toggle button on map)
2. Waste bins shown as coloured markers with fill %:
   - Green = Empty (below 50%)
   - Orange = Half Full (50% to 79%)
   - Red = Full (80% and above)
3. Search bin, filter All / Full Bins / Nearest
4. Live GPS location and distance from you to each bin
5. Update fill level of a bin
6. Add new bin (type coordinates, click on map, or use GPS)
7. Live camera photo with GPS + date/time watermark
8. Export CSV / GeoJSON for QGIS / ArcGIS
9. Mobile QR code

## CSV Format

```
name,city,latitude,longitude,fill_level
Swargate Bus Stand Bin,Pune,18.5018,73.8636,92
```
