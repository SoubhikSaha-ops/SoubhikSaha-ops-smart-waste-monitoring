"""
Smart Waste Monitoring - Render-compatible Python web server.

Local:
    python server.py

Render:
    Build command: pip install -r requirements.txt
    Start command: python server.py

Keep bins.csv in the same GitHub repository directory as server.py.
If a writable persistent disk is mounted and DATA_DIR points to it, the
server stores live data there and seeds it from the repository CSV.
"""

import base64
import csv
import json
import os
import shutil
import socket
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))

# Render supplies PORT automatically. Local development falls back to 8000.
PORT = int(os.environ.get("PORT", "8000"))

# If DATA_DIR is configured (for example /var/data), use it only when it
# can actually be created and written. Otherwise safely fall back to BASE.
_requested_data_dir = os.environ.get("DATA_DIR", "").strip()
if _requested_data_dir:
    try:
        os.makedirs(_requested_data_dir, exist_ok=True)
        _probe = os.path.join(_requested_data_dir, ".write_test")
        with open(_probe, "w", encoding="utf-8") as probe_file:
            probe_file.write("ok")
        os.remove(_probe)
        DATA_DIR = _requested_data_dir
    except OSError:
        print(
            "WARNING: DATA_DIR={!r} is not writable; using application "
            "directory instead. Attach a Render persistent disk to use it."
            .format(_requested_data_dir),
            flush=True,
        )
        DATA_DIR = BASE
else:
    DATA_DIR = BASE

CSV_FILE = os.path.join(DATA_DIR, "bins.csv")
PHOTO_DIR = os.path.join(DATA_DIR, "photos")
PHOTO_INDEX = os.path.join(DATA_DIR, "photos.json")
SEED_CSV = os.path.join(BASE, "bins.csv")

FIELDS = ["name", "city", "latitude", "longitude", "fill_level"]
LOCK = threading.RLock()


class ApiError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def initialise_storage():
    """Create storage and seed it from the repository CSV on first startup."""
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(PHOTO_DIR, exist_ok=True)

    if not os.path.exists(CSV_FILE):
        if os.path.isfile(SEED_CSV) and os.path.abspath(SEED_CSV) != os.path.abspath(CSV_FILE):
            shutil.copyfile(SEED_CSV, CSV_FILE)
            print("Seeded bins.csv from repository dataset.", flush=True)
        elif os.path.isfile(SEED_CSV):
            print("Using repository bins.csv as the live data file.", flush=True)
        else:
            with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(FIELDS)
            print("Created an empty bins.csv; no seed dataset was found.", flush=True)

    # Validate and report the initial dataset count.
    initial_bins = read_bins()
    print("Loaded {} bin records from {}".format(len(initial_bins), CSV_FILE), flush=True)


def read_bins():
    bins = []
    if not os.path.exists(CSV_FILE):
        return bins

    with open(CSV_FILE, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                name = (row.get("name") or "").strip()
                if not name:
                    continue
                bins.append({
                    "name": name,
                    "city": (row.get("city") or "Pune").strip(),
                    "latitude": float(row["latitude"]),
                    "longitude": float(row["longitude"]),
                    "fill": int(float(row.get("fill_level") or 0)),
                })
            except (KeyError, ValueError, TypeError, AttributeError):
                continue
    return bins


def write_bins(bins):
    tmp = CSV_FILE + ".tmp"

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

    try:
        os.replace(tmp, CSV_FILE)

    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass

        raise
