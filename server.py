"""
Smart Waste Monitoring - simple web server  (Python 3, no extra install needed)

Run it with:   python server.py        (or double-click start_server.bat)

What it does
  1. Shows the web app (index.html) to every phone / PC on the Wi-Fi.
  2. Saves every change (add bin, update fill level, delete bin, photo) into bins.csv
     so ALL users see the same data.  Photos are saved in the "photos" folder.
"""
import csv, json, os, base64, time, threading, socket
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

PORT = 8000
BASE = os.path.dirname(os.path.abspath(__file__))
CSV_FILE = os.path.join(BASE, 'bins.csv')
PHOTO_DIR = os.path.join(BASE, 'photos')
PHOTO_INDEX = os.path.join(BASE, 'photos.json')
FIELDS = ['name', 'city', 'latitude', 'longitude', 'fill_level']
LOCK = threading.Lock()          # makes sure two phones never write the file at the same time


class ApiError(Exception):
    def __init__(self, message, code=400):
        Exception.__init__(self, message)
        self.code = code


# ------------------------------------------------------------------
# Read / write the CSV file and the photo list
# ------------------------------------------------------------------
def read_bins():
    bins = []
    if not os.path.exists(CSV_FILE):
        return bins
    with open(CSV_FILE, newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            try:
                bins.append({
                    'name': row['name'].strip(),
                    'city': (row.get('city') or 'Pune').strip(),
                    'latitude': float(row['latitude']),
                    'longitude': float(row['longitude']),
                    'fill': int(float(row.get('fill_level') or 0)),
                })
            except (KeyError, ValueError, TypeError, AttributeError):
                continue                       # skip a broken row
    return bins


def write_bins(bins):
    tmp = CSV_FILE + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        for b in bins:
            w.writerow([b['name'], b['city'], b['latitude'], b['longitude'], b['fill']])
    try:
        os.replace(tmp, CSV_FILE)
    except PermissionError:
        raise ApiError('bins.csv is open in another program (Excel?). Close it and try again.', 500)


def read_photos():
    if os.path.exists(PHOTO_INDEX):
        try:
            with open(PHOTO_INDEX, encoding='utf-8') as f:
                return json.load(f)
        except ValueError:
            pass
    return {}


def write_photos(photos):
    with open(PHOTO_INDEX, 'w', encoding='utf-8') as f:
        json.dump(photos, f)


# ------------------------------------------------------------------
# Check the data sent by the app
# ------------------------------------------------------------------
def clamp_fill(value):
    try:
        v = int(float(value))
    except (ValueError, TypeError):
        raise ApiError('Fill level must be a number from 0 to 100')
    if v < 0 or v > 100:
        raise ApiError('Fill level must be from 0 to 100')
    return v


def clean_bin(d):
    name = str(d.get('name', '')).strip()
    if not name or len(name) > 100:
        raise ApiError('Bin name is required (max 100 letters)')
    try:
        lat = float(d.get('latitude'))
        lng = float(d.get('longitude'))
    except (ValueError, TypeError):
        raise ApiError('Latitude and longitude must be numbers')
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ApiError('Latitude or longitude is out of range')
    return {'name': name, 'city': str(d.get('city') or 'Pune').strip()[:60],
            'latitude': lat, 'longitude': lng, 'fill': clamp_fill(d.get('fill', 0))}


def find_bin(bins, name):
    for b in bins:
        if b['name'] == name:
            return b
    raise ApiError('Bin not found: ' + str(name), 404)


# ------------------------------------------------------------------
# The actions (add / update / delete / photo / replace)
# ------------------------------------------------------------------
def handle_post(path, data):
    bins = read_bins()
    photos = read_photos()

    if path == '/api/add':
        nb = clean_bin(data)
        for b in bins:
            if b['name'].lower() == nb['name'].lower():
                raise ApiError('A bin named "' + nb['name'] + '" already exists', 409)
        bins.append(nb)
        write_bins(bins)

    elif path == '/api/update':
        b = find_bin(bins, data.get('name'))
        b['fill'] = clamp_fill(data.get('fill'))
        write_bins(bins)

    elif path == '/api/delete':
        b = find_bin(bins, data.get('name'))
        bins.remove(b)
        photos.pop(b['name'], None)
        write_bins(bins)
        write_photos(photos)

    elif path == '/api/photo':
        b = find_bin(bins, data.get('name'))
        img = str(data.get('img', ''))
        if not img.startswith('data:image') or ',' not in img:
            raise ApiError('Photo data is not valid')
        raw = base64.b64decode(img.split(',', 1)[1])
        os.makedirs(PHOTO_DIR, exist_ok=True)
        stamp = int(time.time() * 1000)
        while os.path.exists(os.path.join(PHOTO_DIR, str(stamp) + '.jpg')):
            stamp += 1
        with open(os.path.join(PHOTO_DIR, str(stamp) + '.jpg'), 'wb') as f:
            f.write(raw)
        photos.setdefault(b['name'], []).append({
            'img': 'photos/' + str(stamp) + '.jpg',
            'caption': str(data.get('caption') or 'Waste bin photo')[:200],
            'time': str(data.get('time') or ''),
            'lat': data.get('lat'), 'lng': data.get('lng')})
        write_photos(photos)

    elif path == '/api/replace':            # used by CSV import and Reset
        new_bins, seen = [], set()
        for item in data.get('bins', []):
            nb = clean_bin(item)
            if nb['name'].lower() not in seen:
                seen.add(nb['name'].lower())
                new_bins.append(nb)
        if not new_bins:
            raise ApiError('No valid bins found')
        write_bins(new_bins)
        if data.get('clearPhotos'):
            photos = {}
        else:
            photos = {k: v for k, v in photos.items() if k in [b['name'] for b in new_bins]}
        write_photos(photos)
        bins = new_bins

    else:
        raise ApiError('Unknown API', 404)

    return {'bins': bins, 'photos': photos}


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return '127.0.0.1'


# ------------------------------------------------------------------
# Web server
# ------------------------------------------------------------------
class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        SimpleHTTPRequestHandler.__init__(self, *args, directory=BASE, **kwargs)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Access-Control-Allow-Origin', '*')
        SimpleHTTPRequestHandler.end_headers(self)

    def log_message(self, fmt, *args):
        if '/api/data' not in self.requestline:     # do not print the auto refresh requests
            SimpleHTTPRequestHandler.log_message(self, fmt, *args)

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/api/data':
            with LOCK:
                self.send_json({'bins': read_bins(), 'photos': read_photos()})
        elif path == '/api/ip':
            self.send_json({'ip': lan_ip(), 'port': PORT})
        else:
            SimpleHTTPRequestHandler.do_GET(self)

    def do_POST(self):
        path = self.path.split('?')[0]
        try:
            length = int(self.headers.get('Content-Length', 0))
            if length > 10 * 1024 * 1024:
                return self.send_json({'error': 'Request too large'}, 413)
            data = json.loads(self.rfile.read(length).decode('utf-8') or '{}')
        except Exception:
            return self.send_json({'error': 'Bad request'}, 400)
        try:
            with LOCK:
                result = handle_post(path, data)
            self.send_json(result)
        except ApiError as e:
            self.send_json({'error': str(e)}, e.code)
        except Exception as e:
            self.send_json({'error': 'Server error: ' + str(e)}, 500)


if __name__ == '__main__':
    os.makedirs(PHOTO_DIR, exist_ok=True)
    server = ThreadingHTTPServer(('0.0.0.0', PORT), Handler)
    print('=' * 60)
    print(' Smart Waste server is running')
    print(' On this PC     : http://localhost:%d/index.html' % PORT)
    print(' On your phone  : http://%s:%d/index.html' % (lan_ip(), PORT))
    print(' Data file      : ' + CSV_FILE)
    print(' Keep this window open. Press Ctrl+C to stop.')
    print('=' * 60)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nServer stopped.')
