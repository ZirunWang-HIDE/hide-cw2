#!/usr/bin/env python3
"""HIDE — local mock backend for demos and UI development (stdlib only).

    python tests/mock_server.py            -> http://127.0.0.1:8787/

It serves ../frontend and emulates the Azure back end with the SAME contract the
Logic Apps / Function / Translator / QnA implement in the cloud:

    POST   /api/records                 create record (Cosmos upsert)        -> 201
    GET    /api/records                 retrieve all                         -> 200 [..]
    GET    /api/records/<id>?recorderId= retrieve individual                -> 200 / 404
    PUT    /api/records/<id>            update record                        -> 200 / 404
    DELETE /api/records/<id>?recorderId= delete record                       -> 200 / 404
    POST   /api/upload-intent           SAS for one blob                     -> 200
    PUT    /api/blob-put/<name>?sig=mock  direct-to-blob upload (SAS PUT)    -> 201
    GET    /blob/<name>                 public blob download
    POST   /api/grid-fuzz               Azure Function grid-fuzz             -> 200
    POST   /api/translate               Azure AI Translator (mock)           -> 200
    POST   /api/qna                     Custom Question Answering (mock)     -> 200
"""
import argparse
import datetime as dt
import json
import math
import mimetypes
import os
import re
import secrets
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FRONT = os.path.join(ROOT, "frontend")
BLOBS = os.path.join(HERE, "_mock_blobs")
DB_PATH = os.path.join(HERE, "_mock_db.json")

# --------------------------------------------------------------------------- grid (same as function_app.py)

def _wgs84_to_osgb36(lat, lng):
    a, b = 6378137.0, 6356752.3142
    e2 = (a * a - b * b) / (a * a)
    phi, lam = math.radians(lat), math.radians(lng)
    sinphi, cosphi = math.sin(phi), math.cos(phi)
    nu = a / math.sqrt(1 - e2 * sinphi * sinphi)
    x = nu * cosphi * math.cos(lam)
    y = nu * cosphi * math.sin(lam)
    z = (1 - e2) * nu * sinphi
    tx, ty, tz = -446.448, 125.157, -542.060
    rx, ry, rz = (math.radians(-0.1502 / 3600.0), math.radians(-0.2470 / 3600.0), math.radians(-0.8421 / 3600.0))
    s = 20.4894e-6 + 1.0
    x2 = tx + x * s - y * rz + z * ry
    y2 = ty + x * rz + y * s - z * rx
    z2 = tz - x * ry + y * rx + z * s
    a2, b2 = 6377563.396, 6356256.909
    e2b = (a2 * a2 - b2 * b2) / (a2 * a2)
    p = math.sqrt(x2 * x2 + y2 * y2)
    phi2 = math.atan2(z2, p * (1 - e2b))
    for _ in range(8):
        nu2 = a2 / math.sqrt(1 - e2b * math.sin(phi2) ** 2)
        phi2 = math.atan2(z2 + e2b * nu2 * math.sin(phi2), p)
    return phi2, math.atan2(y2, x2)


def _osgb_en(phi, lam):
    a, b = 6377563.396, 6356256.909
    f0 = 0.9996012717
    n0, e0 = -100000.0, 400000.0
    phi0, lam0 = math.radians(49.0), math.radians(-2.0)
    e2 = 1 - (b * b) / (a * a)
    n = (a - b) / (a + b)
    sinphi, cosphi, tanphi = math.sin(phi), math.cos(phi), math.tan(phi)
    nu = a * f0 / math.sqrt(1 - e2 * sinphi * sinphi)
    rho = a * f0 * (1 - e2) / (1 - e2 * sinphi * sinphi) ** 1.5
    eta2 = nu / rho - 1
    ma = (1 + n + 5 / 4 * n * n + 5 / 4 * n ** 3) * (phi - phi0)
    mb = (3 * n + 3 * n * n + 21 / 8 * n ** 3) * math.sin(phi - phi0) * math.cos(phi + phi0)
    mc = (15 / 8 * n * n + 15 / 8 * n ** 3) * math.sin(2 * (phi - phi0)) * math.cos(2 * (phi + phi0))
    md = (35 / 24 * n ** 3) * math.sin(3 * (phi - phi0)) * math.cos(3 * (phi + phi0))
    m = b * f0 * (ma - mb + mc - md)
    cos3, cos5 = cosphi ** 3, cosphi ** 5
    i = m + n0
    ii = (nu / 2) * sinphi * cosphi
    iii = (nu / 24) * sinphi * cos3 * (5 - tanphi * tanphi + 9 * eta2)
    iiia = (nu / 720) * sinphi * cos5 * (61 - 58 * tanphi * tanphi + tanphi ** 4)
    iv = nu * cosphi
    v = (nu / 6) * cos3 * (nu / rho - tanphi * tanphi)
    vi = (nu / 120) * cos5 * (5 - 18 * tanphi * tanphi + tanphi ** 4 + 14 * eta2 - 58 * tanphi * tanphi * eta2)
    dl = lam - lam0
    return e0 + iv * dl + v * dl ** 3 + vi * dl ** 5, i + ii * dl ** 2 + iii * dl ** 4 + iiia * dl ** 6


def grid_ref_10km(lat, lng):
    if not (49.5 <= lat <= 61.5 and -9.5 <= lng <= 2.5):
        raise ValueError("coordinates are outside Great Britain")
    e, n = _osgb_en(*_wgs84_to_osgb36(lat, lng))
    e100k, n100k = int(e // 100000), int(n // 100000)
    l1 = (19 - n100k) - (19 - n100k) % 5 + (e100k + 10) // 5
    l2 = (19 - n100k) * 5 % 25 + e100k % 5
    if l1 > 7:
        l1 += 1
    if l2 > 7:
        l2 += 1
    square = chr(ord("A") + l1) + chr(ord("A") + l2)
    de, dn = int((e % 100000) // 10000), int((n % 100000) // 10000)
    return {"gridRef": "%s %d%d" % (square, de, dn), "square100k": square,
            "easting": int(round(e)), "northing": int(round(n)),
            "precisionKm": 10, "lat": lat, "lng": lng}


# --------------------------------------------------------------------------- mock knowledge base (mirrors docs/qna-kb.tsv)

KB = [
    ("How do I report a wildlife sighting?",
     "Open the Report a sighting tab, choose who you are and which species you saw, describe what you observed, enter the coordinates and attach your photo, clip or audio recording, then press Upload & publish sighting. HIDE converts your coordinates into a 10 km grid reference with the Azure Function grid-fuzz, uploads the file straight to Blob storage using a short-lived SAS, and creates the metadata record in Cosmos DB through the create Logic App."),
    ("What is a 10 km grid reference?",
     "A 10 km grid reference is the British National Grid square, for example NH 82, that contains the recorded location. HIDE stores and publishes only this square, never the raw latitude and longitude, so a sensitive nest, holt or roost cannot be pinpointed from a public record."),
    ("Why are exact coordinates hidden for the public?",
     "Many recorded species, such as the Northern Goshawk or the Eurasian Otter, are vulnerable to disturbance, egg collecting or persecution. The HIDE design rule is that no location finer than a 10 km square is ever published, and the fuzzing is enforced server-side in the grid-fuzz Azure Function."),
    ("Which species are sensitive?",
     "Each species has a sensitivity class: red, amber or green. Red species such as the Northern Goshawk go to the sealed evidence tier and are only visible to wardens and ecologists. Amber and green species are published in the public gallery."),
    ("Where is my file stored?",
     "Your photo, video clip or audio recording is stored in the Azure Blob storage account of the reserve. Public records go into the public container and red-listed records go into the evidence container. The browser uploads the bytes directly to Blob storage with a short-lived SAS URL issued by the upload-intent Logic App."),
    ("What information is kept about each record?",
     "Each record, stored as a document in the Cosmos DB container hidemetadata and partitioned by recorderId, holds the media id, recorder id, species code and name, media type, title, description, observed time, county, the 10 km grid reference, the blob location, the publication visibility, the retention class, the verification status and timestamps."),
    ("How does verification work?",
     "Every new record starts as unverified. A warden or ecologist opens the Verification tab, reviews the record and presses Verify or Reject. That sends an update to the update Logic App, which writes the new verification status to Cosmos DB."),
    ("How long is evidence kept?",
     "Red-listed records are sealed evidence with a five-year retention rule. They are marked retention.class sealed and publication.visibleTo wardens, so they are excluded from the public gallery."),
    ("What is HIDE?",
     "HIDE stands for Habitat Image and Data Exchange. It is a cloud-native platform for protected-area wardens and volunteer wildlife recorders to publish a sighting's image, clip or audio call while keeping the precise location of protected species secret."),
    ("Can I edit or delete a record?",
     "Yes. Open any record in the gallery, change its title or description and press Save changes to call the update Logic App, or press Delete to remove the Cosmos DB document through the delete Logic App."),
    ("What are the advanced features?",
     "HIDE uses three Azure advanced features: an Azure Function called grid-fuzz that turns coordinates into a 10 km grid reference server-side, an Azure AI Translator button that translates a sighting description, and HIDE Helper, a Custom Question Answering bot that answers questions from the HIDE knowledge base."),
]
STOP = set("a an the is are was were of to in on for and or do does i my me how what which can you your it its be by with from at as if this that".split())


def _words(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 2]


def qna_mock(question):
    qw = set(_words(question))
    best, best_score = None, 0.0
    for q, a in KB:
        kw = set(_words(q + " " + a))
        if not qw or not kw:
            continue
        score = len(qw & kw) / float(len(qw))
        if score > best_score:
            best, best_score = (q, a), score
    if not best or best_score <= 0.15:
        return {"answer": "Sorry, I could not find that in the HIDE knowledge base. Try asking about reporting a sighting, "
                          "the 10 km grid, sensitive species, verification, or the advanced features.",
                "score": 0.05, "source": "none"}
    return {"answer": best[1], "score": round(min(1.0, 0.35 + best_score * 0.65), 2),
            "source": "qna-kb.tsv: " + best[0]}


TRANSLATE_HINT = "[zh-Hans · mock] "


# --------------------------------------------------------------------------- storage helpers

def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (dt.datetime.now().microsecond // 1000)


def _load_db():
    if os.path.exists(DB_PATH):
        with open(DB_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"records": {}}


def _save_db(db):
    with open(DB_PATH, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=1)


def _svg(title, subtitle, c1, c2):
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">'
            '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0" stop-color="%s"/><stop offset="1" stop-color="%s"/></linearGradient></defs>'
            '<rect width="640" height="360" fill="url(#g)"/>'
            '<circle cx="500" cy="90" r="46" fill="#ffffff" opacity=".18"/>'
            '<path d="M0 300 L160 190 L280 270 L420 160 L640 300 L640 360 L0 360 Z" fill="#0b1f16" opacity=".65"/>'
            '<text x="32" y="70" font-family="Segoe UI, sans-serif" font-size="30" font-weight="700" fill="#ffffff">%s</text>'
            '<text x="32" y="104" font-family="Segoe UI, sans-serif" font-size="17" fill="#d9efe2">%s</text>'
            '</svg>') % (c1, c2, title, subtitle)


SEED_RECORDS = [
    {"id": "m-seed-otter", "recorderId": "rec-anna", "speciesCode": "OTTER", "speciesName": "Eurasian Otter",
     "sensitivityClass": "amber", "mediaType": "photo", "title": "Otter spraint on river bank",
     "description": "Fresh spraint found on a boulder by the river bend during the morning survey. No animals seen, tracks in mud nearby.",
     "observedAt": "2026-11-02T07:40:00.000Z", "county": "Highland", "gridRef": "NH 90", "gridPrecisionKm": 10,
     "publication": {"visibleTo": "public", "grid": "NH 90"},
     "blob": {"container": "public", "name": "seed-otter.svg", "contentType": "image/svg+xml", "bytes": 900, "url": "/blob/seed-otter.svg"},
     "verificationStatus": "verified", "retention": {"class": "standard"},
     "createdAt": "2026-11-02T09:12:00.000Z", "updatedAt": "2026-11-03T10:00:00.000Z"},
    {"id": "m-seed-goshawk", "recorderId": "rec-tom", "speciesCode": "GOSHAWK", "speciesName": "Northern Goshawk",
     "sensitivityClass": "red", "mediaType": "photo", "title": "Goshawk pair at nest ledge — pine plantation",
     "description": "Display call heard at dawn, male seen bringing prey to the female at the nest ledge. Exact position withheld.",
     "observedAt": "2026-11-08T06:55:00.000Z", "county": "Highland", "gridRef": "NH 81", "gridPrecisionKm": 10,
     "publication": {"visibleTo": "wardens", "grid": "NH 81"},
     "blob": {"container": "evidence", "name": "seed-goshawk.svg", "contentType": "image/svg+xml", "bytes": 900, "url": ""},
     "verificationStatus": "verified", "retention": {"class": "sealed"},
     "createdAt": "2026-11-08T08:30:00.000Z", "updatedAt": "2026-11-08T08:30:00.000Z"},
    {"id": "m-seed-pinemarten", "recorderId": "rec-eira", "speciesCode": "PINE_MARTEN", "speciesName": "Pine Marten",
     "sensitivityClass": "amber", "mediaType": "video", "title": "Pine marten kit on cairn, night clip",
     "description": "Trail camera clip of a pine marten exploring the cairn for ten minutes after dusk.",
     "observedAt": "2026-11-15T19:20:00.000Z", "county": "Highland", "gridRef": "NH 92", "gridPrecisionKm": 10,
     "publication": {"visibleTo": "public", "grid": "NH 92"},
     "blob": {"container": "public", "name": "seed-pinemarten.svg", "contentType": "image/svg+xml", "bytes": 900, "url": "/blob/seed-pinemarten.svg"},
     "verificationStatus": "unverified", "retention": {"class": "standard"},
     "createdAt": "2026-11-15T21:05:00.000Z", "updatedAt": "2026-11-15T21:05:00.000Z"},
    {"id": "m-seed-roedeer", "recorderId": "rec-anna", "speciesCode": "ROE_DEER", "speciesName": "Roe Deer",
     "sensitivityClass": "green", "mediaType": "photo", "title": "Roe deer pair at woodland edge",
     "description": "Two roe deer grazing at the woodland edge at first light, light frost on the grass.",
     "observedAt": "2026-11-22T07:15:00.000Z", "county": "Highland", "gridRef": "NH 90", "gridPrecisionKm": 10,
     "publication": {"visibleTo": "public", "grid": "NH 90"},
     "blob": {"container": "public", "name": "seed-roedeer.svg", "contentType": "image/svg+xml", "bytes": 900, "url": "/blob/seed-roedeer.svg"},
     "verificationStatus": "unverified", "retention": {"class": "standard"},
     "createdAt": "2026-11-22T08:00:00.000Z", "updatedAt": "2026-11-22T08:00:00.000Z"},
]


def ensure_seed():
    os.makedirs(BLOBS, exist_ok=True)
    svgs = {
        "seed-otter.svg": _svg("Eurasian Otter", "river bank survey · grid NH 90 (10 km)", "#1f6f8b", "#0d3b4f"),
        "seed-goshawk.svg": _svg("Northern Goshawk", "SEALED EVIDENCE · wardens only", "#5a2a22", "#2a1410"),
        "seed-pinemarten.svg": _svg("Pine Marten", "night trail-camera clip · grid NH 92", "#4b5d2a", "#1f2a12"),
        "seed-roedeer.svg": _svg("Roe Deer", "woodland edge · grid NH 90", "#3d6b4f", "#16301f"),
    }
    for name, content in svgs.items():
        p = os.path.join(BLOBS, name)
        if not os.path.exists(p):
            with open(p, "w", encoding="utf-8") as f:
                f.write(content)
    if not os.path.exists(DB_PATH):
        _save_db({"records": {r["id"]: r for r in SEED_RECORDS}})


# --------------------------------------------------------------------------- HTTP handler

class Handler(BaseHTTPRequestHandler):
    server_version = "HIDE-mock/1.0"

    def log_message(self, fmt, *args):  # concise logging
        sys.stderr.write("[mock] " + (fmt % args) + "\n")

    # ---- helpers
    def _send(self, status, payload=None, ctype="application/json", raw=None):
        data = raw if raw is not None else (b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,DELETE,OPTIONS")
        if status != 204:
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if status != 204 and data:
            self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n > 0 else b""

    def _json_body(self):
        raw = self._body()
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return None

    def do_OPTIONS(self):
        self._send(204)

    # ---- GET
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path, qs = u.path, urllib.parse.parse_qs(u.query)
        if path == "/api/records":
            db = _load_db()
            recs = sorted(db["records"].values(), key=lambda r: r.get("createdAt") or "", reverse=True)
            return self._send(200, recs)
        m = re.match(r"^/api/records/([^/]+)$", path)
        if m:
            rid = urllib.parse.unquote(m.group(1))
            rec = _load_db()["records"].get(rid)
            if not rec:
                return self._send(404, {"error": "record %s not found" % rid})
            return self._send(200, rec)
        if path.startswith("/blob/"):
            name = os.path.basename(urllib.parse.unquote(path[len("/blob/"):]))
            fp = os.path.join(BLOBS, name)
            if not os.path.isfile(fp):
                return self._send(404, {"error": "blob not found"})
            with open(fp, "rb") as f:
                data = f.read()
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            return self._send(200, raw=data, ctype=ctype)
        # static frontend
        rel = "index.html" if path in ("/", "") else urllib.parse.unquote(path.lstrip("/"))
        fp = os.path.normpath(os.path.join(FRONT, rel))
        if not fp.startswith(os.path.normpath(FRONT)) or not os.path.isfile(fp):
            return self._send(404, {"error": "not found"})
        with open(fp, "rb") as f:
            data = f.read()
        ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        return self._send(200, raw=data, ctype=ctype)

    # ---- POST
    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        if path == "/api/records":
            doc = self._json_body()
            if not isinstance(doc, dict) or not doc.get("id") or not doc.get("recorderId"):
                return self._send(400, {"error": "record must be a JSON object with 'id' and 'recorderId'"})
            db = _load_db()
            now = _now()
            existing = db["records"].get(doc["id"])
            doc.setdefault("createdAt", existing.get("createdAt") if existing else now)
            doc["updatedAt"] = now
            db["records"][doc["id"]] = doc
            _save_db(db)
            return self._send(201, doc)
        if path == "/api/upload-intent":
            body = self._json_body() or {}
            original = str(body.get("fileName") or "file.bin")
            ext = os.path.splitext(original)[1].lower()
            if not re.match(r"^\.[a-z0-9]{1,8}$", ext or ""):
                ext = ".bin"
            name = secrets.token_hex(8) + ext
            container = "evidence" if body.get("visibility") == "evidence" else "public"
            return self._send(200, {"blobName": name, "container": container,
                                    "sasUrl": "/api/blob-put/%s?sig=mock" % name,
                                    "webUrl": "/blob/%s" % name})
        if path == "/api/grid-fuzz":
            body = self._json_body() or {}
            try:
                return self._send(200, grid_ref_10km(float(body.get("lat")), float(body.get("lng"))))
            except (TypeError, ValueError) as exc:
                return self._send(422, {"error": str(exc)})
        if path == "/api/translate":
            body = self._json_body() or {}
            return self._send(200, {"translatedText": TRANSLATE_HINT + str(body.get("text") or ""), "to": body.get("to") or "zh-Hans"})
        if path == "/api/qna":
            body = self._json_body() or {}
            return self._send(200, qna_mock(str(body.get("question") or "")))
        return self._send(404, {"error": "no such endpoint: POST " + path})

    # ---- PUT
    def do_PUT(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        m = re.match(r"^/api/blob-put/([^/]+)$", path)
        if m:
            name = os.path.basename(urllib.parse.unquote(m.group(1)))
            data = self._body()
            if not data:
                return self._send(400, {"error": "empty body"})
            os.makedirs(BLOBS, exist_ok=True)
            with open(os.path.join(BLOBS, name), "wb") as f:
                f.write(data)
            return self._send(201, raw=b"", ctype="application/octet-stream")
        m = re.match(r"^/api/records/([^/]+)$", path)
        if m:
            rid = urllib.parse.unquote(m.group(1))
            doc = self._json_body()
            if not isinstance(doc, dict):
                return self._send(400, {"error": "body must be a JSON document"})
            db = _load_db()
            existing = db["records"].get(rid)
            if not existing:
                return self._send(404, {"error": "record %s not found" % rid})
            doc["id"] = rid
            doc.setdefault("recorderId", existing.get("recorderId"))
            doc["createdAt"] = existing.get("createdAt")
            doc["updatedAt"] = _now()
            db["records"][rid] = doc
            _save_db(db)
            return self._send(200, doc)
        return self._send(404, {"error": "no such endpoint: PUT " + path})

    # ---- DELETE
    def do_DELETE(self):
        u = urllib.parse.urlparse(self.path)
        m = re.match(r"^/api/records/([^/]+)$", u.path)
        if m:
            rid = urllib.parse.unquote(m.group(1))
            db = _load_db()
            if rid not in db["records"]:
                return self._send(404, {"error": "record %s not found" % rid})
            del db["records"][rid]
            _save_db(db)
            return self._send(200, {"deleted": rid})
        return self._send(404, {"error": "no such endpoint: DELETE " + u.path})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--reset", action="store_true", help="wipe _mock_db.json and re-seed")
    args = ap.parse_args()
    if args.reset and os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    ensure_seed()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("HIDE mock server on http://127.0.0.1:%d/  (frontend: %s)" % (args.port, FRONT))
    print("Ctrl+C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
