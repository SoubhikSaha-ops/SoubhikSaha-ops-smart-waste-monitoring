
"""
Smart Waste Monitoring - Render-compatible shared data server

Local:
    python server.py

Render:
    Start command: python server.py
    Environment variable: DATA_DIR=/var/data
    Persistent disk mount: /var/data

API:
    GET  /api/data
    GET  /api/ip
    POST /api/add
    POST /api/update
    POST /api/delete
    POST /api/photo
    POST /api/replace
"""

import csv
import json
import os
import base64
import time
import threading
import socket
import shutil
import mimetypes

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote


# ---------------------------------------------------------
# SERVER CONFIGURATION
# ---------------------------------------------------------

PORT = int(os.environ.get("PORT", "8000"))

BASE = os.path.dirname(os.path.abspath(__file__))

# Local: saves inside project folder.
# Render: set DATA_DIR=/var/data and attach a persistent disk.
DATA_DIR = os.environ.get("DATA_DIR", BASE)

os.makedirs(DATA_DIR, exist_ok=True)

CSV_FILE = os.path.join(DATA_DIR, "bins.csv")
PHOTO_DIR = os.path.join(DATA_DIR, "photos")
PHOTO_INDEX = os.path.join(DATA_DIR, "photos.json")

FIELDS = ["name", "city", "latitude", "longitude", "fill_level"]

LOCK = threading.RLock()


class ApiError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------
# INITIALIZE DATA
# ---------------------------------------------------------

def initialize_storage():

    os.makedirs(PHOTO_DIR, exist_ok=True)

    # Copy the original project CSV to persistent storage
    # only when the persistent CSV does not exist.
    if not os.path.exists(CSV_FILE):
        source = os.path.join(BASE, "bins.csv")

        if os.path.exists(source):
            shutil.copy2(source, CSV_FILE)
        else:
            with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(FIELDS)

    if not os.path.exists(PHOTO_INDEX):
        source = os.path.join(BASE, "photos.json")

        if os.path.exists(source):
            shutil.copy2(source, PHOTO_INDEX)
        else:
            write_json_atomic(PHOTO_INDEX, {})


def write_json_atomic(path, data):

    tmp = path + ".tmp"

    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

    os.replace(tmp, path)


# ---------------------------------------------------------
# CSV OPERATIONS
# ---------------------------------------------------------

def read_bins():

    bins = []

    if not os.path.exists(CSV_FILE):
        return bins

    with open(CSV_FILE, newline="", encoding="utf-8-sig") as f:

        for row in csv.DictReader(f):

            try:
                bins.append({
                    "name": row["name"].strip(),
                    "city": (row.get("city") or "Pune").strip(),
                    "latitude": float(row["latitude"]),
                    "longitude": float(row["longitude"]),
                    "fill": int(float(row.get("fill_level") or 0))
                })

            except (KeyError, ValueError, TypeError, AttributeError):
                continue

    return bins


def write_bins(bins):

    tmp = CSV_FILE + ".tmp"

    try:
        with open(tmp, "w", newline="", encoding="utf-8") as f:

            writer = csv.writer(f)
            writer.writerow(FIELDS)

            for b in bins:
                writer.writerow([
                    b["name"],
                    b["city"],
                    b["latitude"],
                    b["longitude"],
                    b["fill"]
                ])

        os.replace(tmp, CSV_FILE)

    except PermissionError:
        raise ApiError("Cannot write bins.csv. Close the file and try again.", 500)


# ---------------------------------------------------------
# PHOTO OPERATIONS
# ---------------------------------------------------------

def read_photos():

    if os.path.exists(PHOTO_INDEX):

        try:
            with open(PHOTO_INDEX, encoding="utf-8") as f:
                return json.load(f)

        except (ValueError, OSError):
            pass

    return {}


def write_photos(photos):
    write_json_atomic(PHOTO_INDEX, photos)


# ---------------------------------------------------------
# VALIDATION
# ---------------------------------------------------------

def clamp_fill(value):

    try:
        v = int(float(value))

    except (ValueError, TypeError):
        raise ApiError("Fill level must be a number from 0 to 100")

    if not 0 <= v <= 100:
        raise ApiError("Fill level must be from 0 to 100")

    return v


def clean_bin(data):

    name = str(data.get("name", "")).strip()

    if not name or len(name) > 100:
        raise ApiError("Bin name is required (maximum 100 characters)")

    try:
        lat = float(data.get("latitude"))
        lng = float(data.get("longitude"))

    except (ValueError, TypeError):
        raise ApiError("Latitude and longitude must be numbers")

    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ApiError("Latitude or longitude is out of range")

    return {
        "name": name,
        "city": str(data.get("city") or "Pune").strip()[:60],
        "latitude": lat,
        "longitude": lng,
        "fill": clamp_fill(data.get("fill", 0))
    }


def find_bin(bins, name):

    for b in bins:

        if b["name"] == name:
            return b

    raise ApiError("Bin not found: " + str(name), 404)


# ---------------------------------------------------------
# API ACTIONS
# ---------------------------------------------------------

def handle_post(path, data):

    bins = read_bins()
    photos = read_photos()

    if path == "/api/add":

        new_bin = clean_bin(data)

        for b in bins:

            if b["name"].lower() == new_bin["name"].lower():
                raise ApiError("This bin already exists", 409)

        bins.append(new_bin)
        write_bins(bins)

    elif path == "/api/update":

        b = find_bin(bins, data.get("name"))

        b["fill"] = clamp_fill(data.get("fill"))
        write_bins(bins)

    elif path == "/api/delete":

        b = find_bin(bins, data.get("name"))

        bins.remove(b)
        photos.pop(b["name"], None)

        write_bins(bins)
        write_photos(photos)

    elif path == "/api/photo":

        b = find_bin(bins, data.get("name"))

        img = str(data.get("img", ""))

        if not img.startswith("data:image") or "," not in img:
            raise ApiError("Invalid photo data")

        try:
            raw = base64.b64decode(
                img.split(",", 1)[1],
                validate=True
            )
        except Exception:
            raise ApiError("Unable to decode photo")

        if len(raw) > 8 * 1024 * 1024:
            raise ApiError("Photo is too large")

        stamp = int(time.time() * 1000)

        filename = str(stamp) + ".jpg"

        while os.path.exists(os.path.join(PHOTO_DIR, filename)):
            stamp += 1
            filename = str(stamp) + ".jpg"

        photo_path = os.path.join(PHOTO_DIR, filename)

        with open(photo_path, "wb") as f:
            f.write(raw)

        photos.setdefault(b["name"], []).append({
            "img": "photos/" + filename,
            "caption": str(data.get("caption") or "Waste bin photo")[:200],
            "time": str(data.get("time") or ""),
            "lat": data.get("lat"),
            "lng": data.get("lng")
        })

        write_photos(photos)

    elif path == "/api/replace":

        new_bins = []
        seen = set()

        for item in data.get("bins", []):

            new_bin = clean_bin(item)
            key = new_bin["name"].lower()

            if key not in seen:
                seen.add(key)
                new_bins.append(new_bin)

        if not new_bins:
            raise ApiError("No valid bins found")

        write_bins(new_bins)

        if data.get("clearPhotos"):
            photos = {}

        else:
            valid_names = {b["name"] for b in new_bins}
            photos = {
                k: v for k, v in photos.items()
                if k in valid_names
            }

        write_photos(photos)
        bins = new_bins

    else:
        raise ApiError("Unknown API", 404)

    return {
        "bins": bins,
        "photos": photos
    }


# ---------------------------------------------------------
# NETWORK INFORMATION
# ---------------------------------------------------------

def lan_ip():

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip

    except OSError:
        return "127.0.0.1"


# ---------------------------------------------------------
# HTTP REQUEST HANDLER
# ---------------------------------------------------------

class Handler(SimpleHTTPRequestHandler):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE, **kwargs)

    def end_headers(self):

        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")

        super().end_headers()

    def log_message(self, fmt, *args):

        if "/api/data" not in self.requestline:
            super().log_message(fmt, *args)

    def send_json(self, obj, code=200):

        body = json.dumps(obj).encode("utf-8")

        self.send_response(code)

        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )

        self.send_header("Content-Length", str(len(body)))

        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):

        self.send_response(204)

        self.send_header(
            "Access-Control-Allow-Methods",
            "GET, POST, OPTIONS"
        )

        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type"
        )

        self.end_headers()

    def do_GET(self):

        path = urlsplit(self.path).path

        if path == "/api/data":

            with LOCK:
                self.send_json({
                    "bins": read_bins(),
                    "photos": read_photos()
                })

        elif path == "/api/ip":

            self.send_json({
                "ip": lan_ip(),
                "port": PORT
            })

        elif path.startswith("/photos/"):

            filename = os.path.basename(unquote(path[len("/photos/"):]))

            if not filename or filename != unquote(path[len("/photos/"):]):
                return self.send_json({"error": "Invalid photo path"}, 400)

            photo_path = os.path.join(PHOTO_DIR, filename)

            if not os.path.isfile(photo_path):
                return self.send_json({"error": "Photo not found"}, 404)

            content_type = mimetypes.guess_type(photo_path)[0] or "application/octet-stream"

            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

            with open(photo_path, "rb") as f:
                shutil.copyfileobj(f, self.wfile)

        else:
            super().do_GET()

    def do_POST(self):

        path = urlsplit(self.path).path

        try:

            length = int(self.headers.get("Content-Length", 0))

            if length <= 0 or length > 10 * 1024 * 1024:
                return self.send_json(
                    {"error": "Invalid or oversized request"},
                    413
                )

            data = json.loads(
                self.rfile.read(length).decode("utf-8")
            )

            if not isinstance(data, dict):
                raise ApiError("Request must contain a JSON object")

        except (ValueError, UnicodeDecodeError):
            return self.send_json({"error": "Invalid JSON request"}, 400)

        try:

            with LOCK:
                result = handle_post(path, data)

            self.send_json(result)

        except ApiError as e:

            self.send_json({"error": str(e)}, e.code)

        except Exception as e:

            print("API ERROR:", repr(e))
            self.send_json({"error": "Internal server error"}, 500)


# ---------------------------------------------------------
# START SERVER
# ---------------------------------------------------------

if __name__ == "__main__":

    initialize_storage()

    server = ThreadingHTTPServer(
        ("0.0.0.0", PORT),
        Handler
    )

    print("=" * 65)
    print("SMART WASTE MONITORING - SHARED DATA SERVER")
    print("=" * 65)

    print("Project folder :", BASE)
    print("Storage folder :", DATA_DIR)
    print("CSV file       :", CSV_FILE)
    print("Photos folder  :", PHOTO_DIR)
    print("Port           :", PORT)

    print("Local URL      : http://localhost:%d/index.html" % PORT)

    print("=" * 65)
    print("Server is running.")
    print("Keep this process running.")
    print("=" * 65)

    try:
        server.serve_forever()

    except KeyboardInterrupt:
        print("Server stopped.")

    finally:
        server.server_close()
