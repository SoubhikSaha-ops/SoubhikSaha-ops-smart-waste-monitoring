
"""
Smart Waste Monitoring Application
Render-compatible Python web server
Python 3 - Standard Library Only

Local:
    python server.py

Render:
    Start Command: python server.py

Environment variables:
    PORT=Render automatically assigns this
    DATA_DIR=/var/data

Persistent storage:
    Store bins.csv, photos.json and photos/ inside DATA_DIR.
"""

import os
import csv
import json
import base64
import time
import socket
import threading
import mimetypes

from urllib.parse import unquote
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


# ============================================================
# 1. SERVER CONFIGURATION
# ============================================================

# Render automatically provides the PORT environment variable.
# 8000 is only the fallback for local development.

PORT = int(os.environ.get("PORT", 8000))

# Render persistent disk mount directory.
# On your local computer, the project folder is used by default.

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DATA_DIR = os.environ.get("DATA_DIR", BASE_DIR)

# Create storage directories.

os.makedirs(DATA_DIR, exist_ok=True)

PHOTO_DIR = os.path.join(DATA_DIR, "photos")

os.makedirs(PHOTO_DIR, exist_ok=True)

CSV_FILE = os.path.join(DATA_DIR, "bins.csv")

PHOTO_INDEX = os.path.join(DATA_DIR, "photos.json")

FIELDS = [
    "name",
    "city",
    "latitude",
    "longitude",
    "fill_level"
]

# Thread lock to protect shared data.

LOCK = threading.RLock()


# ============================================================
# 2. API ERROR HANDLING
# ============================================================

class ApiError(Exception):

    def __init__(self, message, code=400):

        super().__init__(message)

        self.code = code


# ============================================================
# 3. INITIALIZE DATA FILES
# ============================================================

def initialize_files():

    if not os.path.exists(CSV_FILE):

        with open(
            CSV_FILE,
            "w",
            newline="",
            encoding="utf-8"
        ) as f:

            writer = csv.writer(f)

            writer.writerow(FIELDS)

    if not os.path.exists(PHOTO_INDEX):

        with open(
            PHOTO_INDEX,
            "w",
            encoding="utf-8"
        ) as f:

            json.dump({}, f)


# ============================================================
# 4. READ BIN DATA
# ============================================================

def read_bins():

    bins = []

    if not os.path.exists(CSV_FILE):

        return bins

    with open(
        CSV_FILE,
        newline="",
        encoding="utf-8-sig"
    ) as f:

        reader = csv.DictReader(f)

        for row in reader:

            try:

                bins.append({

                    "name": row["name"].strip(),

                    "city": (
                        row.get("city") or "Pune"
                    ).strip(),

                    "latitude": float(row["latitude"]),

                    "longitude": float(row["longitude"]),

                    "fill": int(
                        float(row.get("fill_level") or 0)
                    )

                })

            except (
                KeyError,
                ValueError,
                TypeError,
                AttributeError
            ):

                continue

    return bins


# ============================================================
# 5. WRITE BIN DATA SAFELY
# ============================================================

def write_bins(bins):

    temp_file = CSV_FILE + ".tmp"

    with open(
        temp_file,
        "w",
        newline="",
        encoding="utf-8"
    ) as f:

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

    try:

        os.replace(temp_file, CSV_FILE)

    except OSError as e:

        if os.path.exists(temp_file):
            os.remove(temp_file)

        raise ApiError(
            "Unable to save bin data: " + str(e),
            500
        )


# ============================================================
# 6. READ AND WRITE PHOTO INDEX
# ============================================================

def read_photos():

    if os.path.exists(PHOTO_INDEX):

        try:

            with open(
                PHOTO_INDEX,
                "r",
                encoding="utf-8"
            ) as f:

                return json.load(f)

        except (ValueError, OSError):

            pass

    return {}


def write_photos(photos):

    temp_file = PHOTO_INDEX + ".tmp"

    with open(
        temp_file,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(photos, f, ensure_ascii=False)

    os.replace(temp_file, PHOTO_INDEX)


# ============================================================
# 7. VALIDATE FILL LEVEL
# ============================================================

def clamp_fill(value):

    try:

        v = int(float(value))

    except (ValueError, TypeError):

        raise ApiError(
            "Fill level must be a number from 0 to 100"
        )

    if v < 0 or v > 100:

        raise ApiError(
            "Fill level must be between 0 and 100"
        )

    return v


# ============================================================
# 8. VALIDATE BIN INFORMATION
# ============================================================

def clean_bin(data):

    name = str(
        data.get("name", "")
    ).strip()

    if not name or len(name) > 100:

        raise ApiError(
            "Bin name is required (maximum 100 characters)"
        )

    try:

        latitude = float(data.get("latitude"))

        longitude = float(data.get("longitude"))

    except (ValueError, TypeError):

        raise ApiError(
            "Latitude and longitude must be numbers"
        )

    if not (
        -90 <= latitude <= 90
        and -180 <= longitude <= 180
    ):

        raise ApiError(
            "Invalid latitude or longitude"
        )

    return {

        "name": name,

        "city": str(
            data.get("city") or "Pune"
        ).strip()[:60],

        "latitude": latitude,

        "longitude": longitude,

        "fill": clamp_fill(
            data.get("fill", 0)
        )

    }


# ============================================================
# 9. FIND BIN
# ============================================================

def find_bin(bins, name):

    for b in bins:

        if b["name"] == name:

            return b

    raise ApiError(
        "Bin not found: " + str(name),
        404
    )


# ============================================================
# 10. ADD / UPDATE / DELETE / PHOTO / REPLACE
# ============================================================

def handle_post(path, data):

    bins = read_bins()

    photos = read_photos()

    # ---------------- ADD BIN ----------------

    if path == "/api/add":

        new_bin = clean_bin(data)

        for b in bins:

            if (
                b["name"].lower()
                == new_bin["name"].lower()
            ):

                raise ApiError(
                    "This bin already exists",
                    409
                )

        bins.append(new_bin)

        write_bins(bins)

    # ---------------- UPDATE BIN ----------------

    elif path == "/api/update":

        b = find_bin(
            bins,
            data.get("name")
        )

        b["fill"] = clamp_fill(
            data.get("fill")
        )

        write_bins(bins)

    # ---------------- DELETE BIN ----------------

    elif path == "/api/delete":

        b = find_bin(
            bins,
            data.get("name")
        )

        bins.remove(b)

        photos.pop(b["name"], None)

        write_bins(bins)

        write_photos(photos)

    # ---------------- UPLOAD PHOTO ----------------

    elif path == "/api/photo":

        b = find_bin(
            bins,
            data.get("name")
        )

        img = str(
            data.get("img", "")
        )

        if not img.startswith("data:image") or "," not in img:

            raise ApiError(
                "Invalid photo data"
            )

        try:

            mime_type, encoded = img.split(",", 1)

            extension = (
                mime_type.split(";")[0]
                .split("/")[1]
                .lower()
            )

            allowed = {
                "jpeg": ".jpg",
                "jpg": ".jpg",
                "png": ".png",
                "webp": ".webp",
                "gif": ".gif"
            }

            if extension not in allowed:

                raise ApiError(
                    "Unsupported image format"
                )

            raw = base64.b64decode(
                encoded,
                validate=True
            )

        except ApiError:

            raise

        except Exception:

            raise ApiError(
                "Unable to decode photo"
            )

        if not raw or len(raw) > 8 * 1024 * 1024:

            raise ApiError(
                "Photo must be smaller than 8 MB"
            )

        stamp = int(time.time() * 1000)

        filename = (
            str(stamp) + allowed[extension]
        )

        filepath = os.path.join(
            PHOTO_DIR,
            filename
        )

        while os.path.exists(filepath):

            stamp += 1

            filename = (
                str(stamp) + allowed[extension]
            )

            filepath = os.path.join(
                PHOTO_DIR,
                filename
            )

        with open(filepath, "wb") as f:

            f.write(raw)

        photos.setdefault(
            b["name"], []
        ).append({

            "img": "photos/" + filename,

            "caption": str(
                data.get("caption") or "Waste bin photo"
            )[:200],

            "time": str(
                data.get("time") or ""
            ),

            "lat": data.get("lat"),

            "lng": data.get("lng")

        })

        write_photos(photos)

    # ---------------- IMPORT / RESET ----------------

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

            raise ApiError(
                "No valid bins found"
            )

        write_bins(new_bins)

        if data.get("clearPhotos"):

            photos = {}

        else:

            valid_names = {
                b["name"] for b in new_bins
            }

            photos = {
                k: v
                for k, v in photos.items()
                if k in valid_names
            }

        write_photos(photos)

        bins = new_bins

    else:

        raise ApiError(
            "Unknown API endpoint",
            404
        )

    return {

        "bins": bins,

        "photos": photos

    }


# ============================================================
# 11. HTTP REQUEST HANDLER
# ============================================================

class Handler(SimpleHTTPRequestHandler):

    def __init__(
        self,
        *args,
        **kwargs
    ):

        super().__init__(
            *args,
            directory=BASE_DIR,
            **kwargs
        )

    # ---------------- HEADERS ----------------

    def end_headers(self):

        self.send_header(
            "Cache-Control",
            "no-store"
        )

        self.send_header(
            "Access-Control-Allow-Origin",
            "*"
        )

        super().end_headers()

    # ---------------- LOGGING ----------------

    def log_message(self, fmt, *args):

        if "/api/data" not in self.requestline:

            super().log_message(fmt, *args)

    # ---------------- JSON RESPONSE ----------------

    def send_json(self, obj, code=200):

        body = json.dumps(
            obj,
            ensure_ascii=False
        ).encode("utf-8")

        self.send_response(code)

        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )

        self.send_header(
            "Content-Length",
            str(len(body))
        )

        self.end_headers()

        self.wfile.write(body)

    # ---------------- OPTIONS ----------------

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

    # ========================================================
    # GET REQUESTS
    # ========================================================

    def do_GET(self):

        path = unquote(
            self.path.split("?", 1)[0]
        )

        # ---------------- APP DATA ----------------

        if path == "/api/data":

            with LOCK:

                self.send_json({

                    "bins": read_bins(),

                    "photos": read_photos()

                })

            return

        # ---------------- SERVER INFORMATION ----------------

        if path == "/api/ip":

            self.send_json({

                "ip": socket.gethostbyname(
                    socket.gethostname()
                ),

                "port": PORT

            })

            return

        # ---------------- SERVE UPLOADED PHOTOS ----------------

        if path.startswith("/photos/"):

            filename = path[len("/photos/"):]

            # Only allow a filename, never a directory path.

            if (
                not filename
                or os.path.basename(filename) != filename
                or filename in (".", "..")
            ):

                self.send_error(404)

                return

            filepath = os.path.join(
                PHOTO_DIR,
                filename
            )

            if not os.path.isfile(filepath):

                self.send_error(404)

                return

            try:

                with open(filepath, "rb") as f:

                    content = f.read()

                content_type = (
                    mimetypes.guess_type(filepath)[0]
                    or "application/octet-stream"
                )

                self.send_response(200)

                self.send_header(
                    "Content-Type",
                    content_type
                )

                self.send_header(
                    "Content-Length",
                    str(len(content))
                )

                self.end_headers()

                self.wfile.write(content)

            except OSError:

                self.send_error(500)

            return

        # ---------------- STATIC WEB APP ----------------

        super().do_GET()

    # ========================================================
    # POST REQUESTS
    # ========================================================

    def do_POST(self):

        path = unquote(
            self.path.split("?", 1)[0]
        )

        try:

            length = int(
                self.headers.get(
                    "Content-Length", 0
                )
            )

            if length <= 0:

                return self.send_json(
                    {"error": "Empty request"},
                    400
                )

            if length > 10 * 1024 * 1024:

                return self.send_json(
                    {"error": "Request too large"},
                    413
                )

            raw_data = self.rfile.read(length)

            data = json.loads(
                raw_data.decode("utf-8")
            )

            if not isinstance(data, dict):

                raise ValueError(
                    "JSON body must be an object"
                )

        except Exception:

            return self.send_json(
                {"error": "Invalid request data"},
                400
            )

        try:

            with LOCK:

                result = handle_post(
                    path,
                    data
                )

            self.send_json(result)

        except ApiError as e:

            self.send_json(
                {"error": str(e)},
                e.code
            )

        except Exception as e:

            print(
                "Server error:",
                repr(e)
            )

            self.send_json(
                {"error": "Internal server error"},
                500
            )


# ============================================================
# 12. START SERVER
# ============================================================

def main():

    initialize_files()

    server = ThreadingHTTPServer(
        ("0.0.0.0", PORT),
        Handler
    )

    print("=" * 60)

    print(" SMART WASTE MONITORING SERVER")

    print("=" * 60)

    print("Server host       : 0.0.0.0")

    print("Server port       :", PORT)

    print("Project directory :", BASE_DIR)

    print("Data directory    :", DATA_DIR)

    print("CSV file          :", CSV_FILE)

    print("Photo directory   :", PHOTO_DIR)

    print("=" * 60)

    print("Server is running...")

    print("Keep this process running.")

    print("=" * 60)

    try:

        server.serve_forever()

    except KeyboardInterrupt:

        print("\nServer stopped.")

    finally:

        server.server_close()


if __name__ == "__main__":

    main()
