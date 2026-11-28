"""
Smart Waste Monitoring - web server (works on your PC and on Render)

Local PC :  python server.py            ->  http://localhost:8000
Render   :  Build command  pip install -r requirements.txt
            Start command  python server.py

Only Python's standard library is used, so nothing extra has to be installed.
The first time the server starts, it copies bins.csv from the GitHub repository
into a writable data folder. After that, every change made in the app
(add / update / delete / photo) is saved there.
"""
import base64
import csv
import json
import os
import shutil
import socket
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))

# Render gives the port in the PORT environment variable. On your PC it is 8000.
PORT = int(os.environ.get("PORT", "8000"))

FIELDS = ["name", "city", "latitude", "longitude", "fill_level"]
LOCK = threading.RLock()      # stops two users writing the file at the same moment


# ------------------------------------------------------------------
# 1. Choose a folder where the server is allowed to write files
# ------------------------------------------------------------------
def is_writable(folder):
    try:
        os.makedirs(folder, exist_ok=True)
        probe = os.path.join(folder, ".write_test")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def pick_data_dir():
    # 1) DATA_DIR (for example /var/data when a Render Disk is attached)
    wanted = os.environ.get("DATA_DIR", "").strip()
    if wanted:
        if is_writable(wanted):
            return wanted
        print("WARNING: DATA_DIR=%r is not writable. Trying other folders." % wanted, flush=True)
    # 2) the project folder itself
    if is_writable(BASE):
        return BASE
    # 3) the temporary folder (always writable)
    return os.path.join(tempfile.gettempdir(), "smart_waste_data")


DATA_DIR = pick_data_dir()
CSV_FILE = os.path.join(DATA_DIR, "bins.csv")
PHOTO_DIR = os.path.join(DATA_DIR, "photos")
PHOTO_INDEX = os.path.join(DATA_DIR, "photos.json")
SEED_CSV = os.path.join(BASE, "bins.csv")      # the file you uploaded to GitHub


class ApiError(Exception):
    def __init__(self, message, code=400):
        Exception.__init__(self, message)
        self.code = code


# ------------------------------------------------------------------
# 2. Start-up: create folders and copy bins.csv from GitHub on first run
# ------------------------------------------------------------------
def initialise_storage():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(PHOTO_DIR, exist_ok=True)

    if not os.path.exists(CSV_FILE):
        if os.path.isfile(SEED_CSV) and os.path.abspath(SEED_CSV) != os.path.abspath(CSV_FILE):
            shutil.copyfile(SEED_CSV, CSV_FILE)
            print("Copied bins.csv from the repository into " + DATA_DIR, flush=True)
        else:
            with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(FIELDS)
            print("WARNING: bins.csv not found in the repository. Created an empty one.", flush=True)

    print("Data folder : " + DATA_DIR, flush=True)
    print("Loaded %d bin records from %s" % (len(read_bins()), CSV_FILE), flush=True)


# ------------------------------------------------------------------
# 3. Read / write bins.csv and the photo list
# ------------------------------------------------------------------
def first_value(row, names, default=""):
    for n in names:
        if row.get(n) not in (None, ""):
            return row[n]
    return default


def read_bins():
    bins = []
    if not os.path.exists(CSV_FILE):
        return bins
    with open(CSV_FILE, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        line = 1
        for raw in reader:
            line += 1
            # make the column names forgiving: "Fill Level" / "fill_level" / "FILL" all work
            row = {}
            for k, v in raw.items():
                if k is not None:
                    row[k.strip().lower().replace(" ", "_")] = (v or "").strip()
            try:
                name = row.get("name", "")
                if not name:
                    continue
                bins.append({
                    "name": name,
                    "city": row.get("city") or "Pune",
                    "latitude": float(first_value(row, ["latitude", "lat"])),
                    "longitude": float(first_value(row, ["longitude", "lng", "lon", "long"])),
                    "fill": int(float(first_value(row, ["fill_level", "fill", "level"], "0"))),
                })
            except (ValueError, TypeError):
                print("WARNING: skipped bad row at line %d of bins.csv" % line, flush=True)
    return bins


def write_bins(bins):
    tmp = CSV_FILE + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(FIELDS)
        for b in bins:
            writer.writerow([b["name"], b["city"], b["latitude"], b["longitude"], b["fill"]])
    try:
        os.replace(tmp, CSV_FILE)
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise ApiError("bins.csv could not be saved (it may be open in another program).", 500)


def read_photos():
    if os.path.exists(PHOTO_INDEX):
        try:
            with open(PHOTO_INDEX, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    return {}


def write_photos(photos):
    with open(PHOTO_INDEX, "w", encoding="utf-8") as f:
        json.dump(photos, f)


# ------------------------------------------------------------------
# 4. Check the data sent by the web page
# ------------------------------------------------------------------
def clamp_fill(value):
    try:
        v = int(float(value))
    except (ValueError, TypeError):
        raise ApiError("Fill level must be a number from 0 to 100")
    if v < 0 or v > 100:
        raise ApiError("Fill level must be from 0 to 100")
    return v


def clean_bin(d):
    name = str(d.get("name", "")).strip()
    if not name or len(name) > 100:
        raise ApiError("Bin name is required (max 100 letters)")
    try:
        lat = float(d.get("latitude"))
        lng = float(d.get("longitude"))
    except (ValueError, TypeError):
        raise ApiError("Latitude and longitude must be numbers")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ApiError("Latitude or longitude is out of range")
    return {"name": name, "city": str(d.get("city") or "Pune").strip()[:60],
            "latitude": lat, "longitude": lng, "fill": clamp_fill(d.get("fill", 0))}


def find_bin(bins, name):
    for b in bins:
        if b["name"] == name:
            return b
    raise ApiError("Bin not found: " + str(name), 404)


# ------------------------------------------------------------------
# 5. The actions: add / update / delete / photo / replace
# ------------------------------------------------------------------
def handle_post(path, data):
    bins = read_bins()
    photos = read_photos()

    if path == "/api/add":
        nb = clean_bin(data)
        for b in bins:
            if b["name"].lower() == nb["name"].lower():
                raise ApiError('A bin named "' + nb["name"] + '" already exists', 409)
        bins.append(nb)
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
            raise ApiError("Photo data is not valid")
        try:
            raw = base64.b64decode(img.split(",", 1)[1])
        except ValueError:
            raise ApiError("Photo data is not valid")
        os.makedirs(PHOTO_DIR, exist_ok=True)
        stamp = int(time.time() * 1000)
        while os.path.exists(os.path.join(PHOTO_DIR, str(stamp) + ".jpg")):
            stamp += 1
        with open(os.path.join(PHOTO_DIR, str(stamp) + ".jpg"), "wb") as f:
            f.write(raw)
        photos.setdefault(b["name"], []).append({
            "img": "photos/" + str(stamp) + ".jpg",
            "caption": str(data.get("caption") or "Waste bin photo")[:200],
            "time": str(data.get("time") or ""),
            "lat": data.get("lat"), "lng": data.get("lng")})
        write_photos(photos)

    elif path == "/api/replace":            # used by CSV import and Reset
        new_bins, seen = [], set()
        for item in data.get("bins", []):
            nb = clean_bin(item)
            if nb["name"].lower() not in seen:
                seen.add(nb["name"].lower())
                new_bins.append(nb)
        if not new_bins:
            raise ApiError("No valid bins found")
        write_bins(new_bins)
        if data.get("clearPhotos"):
            photos = {}
        else:
            names = [b["name"] for b in new_bins]
            photos = {k: v for k, v in photos.items() if k in names}
        write_photos(photos)
        bins = new_bins

    else:
        raise ApiError("Unknown API", 404)

    return {"bins": bins, "photos": photos}


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


# ------------------------------------------------------------------
# 6. The web server
# ------------------------------------------------------------------
class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        SimpleHTTPRequestHandler.__init__(self, *args, directory=BASE, **kwargs)

    def translate_path(self, path):
        # photos are stored in DATA_DIR, which can be different from the project folder
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if clean.startswith("/photos/"):
            return os.path.join(PHOTO_DIR, os.path.basename(clean))
        return SimpleHTTPRequestHandler.translate_path(self, path)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        SimpleHTTPRequestHandler.end_headers(self)

    def log_message(self, fmt, *args):
        if "/api/data" not in self.requestline and "/api/health" not in self.requestline:
            SimpleHTTPRequestHandler.log_message(self, fmt, *args)

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/data":
            with LOCK:
                self.send_json({"bins": read_bins(), "photos": read_photos()})
        elif path == "/api/health":
            self.send_json({"status": "ok", "bins": len(read_bins()), "data_dir": DATA_DIR})
        elif path == "/api/ip":
            self.send_json({"ip": lan_ip(), "port": PORT})
        else:
            SimpleHTTPRequestHandler.do_GET(self)

    def do_POST(self):
        path = self.path.split("?")[0]
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length > 10 * 1024 * 1024:
                return self.send_json({"error": "Request too large"}, 413)
            data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            return self.send_json({"error": "Bad request"}, 400)
        try:
            with LOCK:
                result = handle_post(path, data)
            self.send_json(result)
        except ApiError as e:
            self.send_json({"error": str(e)}, e.code)
        except Exception as e:
            self.send_json({"error": "Server error: " + str(e)}, 500)


def main():
    try:
        initialise_storage()
    except Exception as e:          # never let a storage problem stop the web server
        print("WARNING: storage start-up problem: %s" % e, flush=True)

    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("=" * 60, flush=True)
    print(" Smart Waste server is running on port %d" % PORT, flush=True)
    print(" On this PC    : http://localhost:%d/index.html" % PORT, flush=True)
    print(" Health check  : /api/health   Data: /api/data", flush=True)
    print("=" * 60, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Server stopped.", flush=True)


if __name__ == "__main__":
    main()
