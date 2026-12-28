"""HIDE — Azure Function (Python v2 programming model, HTTP trigger).

Advanced feature #1: "grid-fuzz"
    POST /api/grid-fuzz   {"lat": 57.08, "lng": -3.68}
    ->  200 {"gridRef": "NH 82", "square100k": "NH", "easting": ..., "northing": ...,
             "precisionKm": 10, "lat": ..., "lng": ...}

Supporting route: "upload-intent" (short-lived write SAS for a single blob)
    POST /api/upload-intent  {"fileName": "photo.jpg", "contentType": "image/jpeg",
                              "visibility": "public" | "evidence"}
    ->  200 {"blobName": "...", "container": "public", "sasUrl": "https://...?sig=...",
             "webUrl": "https://.../public/...", "expiresAt": "..."}

Why this matters for HIDE (CW1): sensitive records (red-list raptors, otter holts, nesting
sites) must never publish a location finer than a 10 km grid square. The fuzzing is done
here, server-side, so the browser only ever sends raw coordinates to this function and the
metadata written to Cosmos DB contains the 10 km grid reference only. The upload-intent
route keeps the storage account key on the server: the browser only ever receives a
15-minute, single-blob, write-only service SAS (HMAC-SHA256, standard library only) scoped
to the correct container (red-list evidence always lands in the private "evidence" container).

The WGS84 -> OSGB36 -> British National Grid conversion follows the standard published
algorithm (Ordnance Survey guide / C. Veness, movable-type.co.uk).
"""
import base64
import datetime
import hashlib
import hmac
import json
import math
import os
import re
import uuid
from urllib.parse import quote, urlencode

import azure.functions as func

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)


# ------------------------------------------------------------------------ shared-key SAS
def _connection_parts(conn):
    """Parse an Azure Storage connection string into a dict."""
    parts = {}
    for chunk in conn.split(";"):
        if "=" in chunk:
            k, v = chunk.split("=", 1)
            parts[k.strip()] = v.strip()
    return parts


def _blob_sas_url(conn, container, blob_name, expiry, permissions="cw", sv="2020-12-06"):
    """Build a service SAS URL for one blob using the account key (HMAC-SHA256).

    The signed string follows the published Blob service SAS format for sv >= 2020-12-06
    (sp, st, se, canonicalizedResource, si, sip, spr, sv, sr, snapshot, encryptionScope,
    rscc, rscd, rsce, rscl, rsct).  Done with the standard library on purpose: the function
    package then needs nothing beyond azure-functions, so deployment cannot break on pip.
    """
    p = _connection_parts(conn)
    account, key = p.get("AccountName", ""), p.get("AccountKey", "")
    if not account or not key:
        raise ValueError("connection string has no AccountName/AccountKey")
    endpoint = p.get("BlobEndpoint") or "%s://%s.blob.%s" % (
        p.get("DefaultEndpointsProtocol", "https"), account, p.get("EndpointSuffix", "core.windows.net"))
    endpoint = endpoint.rstrip("/")
    canonical = "/blob/%s/%s/%s" % (account, container, blob_name)
    se = expiry.strftime("%Y-%m-%dT%H:%M:%SZ")
    string_to_sign = "\n".join([
        permissions,   # sp
        "",            # st  (empty = valid immediately)
        se,            # se
        canonical,     # canonicalizedResource
        "",            # si  signedIdentifier
        "",            # sip signedIP
        "https",       # spr signedProtocol
        sv,            # sv  signedVersion
        "b",           # sr  signedResource
        "",            # signedSnapshotTime
        "",            # signedEncryptionScope
        "", "", "", "", ""  # rscc, rscd, rsce, rscl, rsct
    ])
    sig = base64.b64encode(hmac.new(base64.b64decode(key), string_to_sign.encode("utf-8"),
                                    hashlib.sha256).digest()).decode()
    query = urlencode([("sv", sv), ("sr", "b"), ("sp", permissions), ("se", se),
                       ("spr", "https"), ("sig", sig)])
    web_url = "%s/%s/%s" % (endpoint, container, quote(blob_name))
    return web_url, "%s?%s" % (web_url, query)


# --------------------------------------------------------------------------- geometry
def _wgs84_to_osgb36(lat, lng):
    """Helmert transform WGS84 -> OSGB36 (Airy 1830), returns (phi, lam) in radians."""
    a, b = 6378137.0, 6356752.3142          # WGS84
    e2 = (a * a - b * b) / (a * a)
    phi, lam = math.radians(lat), math.radians(lng)
    sinphi, cosphi = math.sin(phi), math.cos(phi)
    nu = a / math.sqrt(1 - e2 * sinphi * sinphi)
    x = nu * cosphi * math.cos(lam)
    y = nu * cosphi * math.sin(lam)
    z = (1 - e2) * nu * sinphi
    # WGS84 -> OSGB36 Helmert (OS document "A guide to coordinate systems in Great Britain")
    tx, ty, tz = -446.448, 125.157, -542.060
    rx, ry, rz = (math.radians(-0.1502 / 3600.0), math.radians(-0.2470 / 3600.0),
                  math.radians(-0.8421 / 3600.0))
    s = 20.4894e-6 + 1.0
    x2 = tx + x * s - y * rz + z * ry
    y2 = ty + x * rz + y * s - z * rx
    z2 = tz - x * ry + y * rx + z * s
    # cartesian -> geodetic on Airy 1830
    a2, b2 = 6377563.396, 6356256.909
    e2b = (a2 * a2 - b2 * b2) / (a2 * a2)
    p = math.sqrt(x2 * x2 + y2 * y2)
    phi2 = math.atan2(z2, p * (1 - e2b))
    for _ in range(8):
        nu2 = a2 / math.sqrt(1 - e2b * math.sin(phi2) ** 2)
        phi2 = math.atan2(z2 + e2b * nu2 * math.sin(phi2), p)
    lam2 = math.atan2(y2, x2)
    return phi2, lam2


def _osgb_easting_northing(phi, lam):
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
    northing = i + ii * dl ** 2 + iii * dl ** 4 + iiia * dl ** 6
    easting = e0 + iv * dl + v * dl ** 3 + vi * dl ** 5
    return easting, northing


def grid_ref_10km(lat, lng):
    """Return the British National Grid 10 km square containing (lat, lng)."""
    if not (49.5 <= lat <= 61.5 and -9.5 <= lng <= 2.5):
        raise ValueError("coordinates are outside Great Britain")
    phi, lam = _wgs84_to_osgb36(lat, lng)
    e, n = _osgb_easting_northing(phi, lam)
    if e < 0 or n < 0:
        raise ValueError("coordinates fall outside the National Grid")
    e100k, n100k = int(e // 100000), int(n // 100000)
    l1 = (19 - n100k) - (19 - n100k) % 5 + (e100k + 10) // 5
    l2 = (19 - n100k) * 5 % 25 + e100k % 5
    if l1 > 7:
        l1 += 1                      # skip 'I'
    if l2 > 7:
        l2 += 1                      # skip 'I'
    square = chr(ord("A") + l1) + chr(ord("A") + l2)
    de = int((e % 100000) // 10000)  # 10 km digit easting
    dn = int((n % 100000) // 10000)  # 10 km digit northing
    return {
        "gridRef": "%s %d%d" % (square, de, dn),
        "square100k": square,
        "easting": int(round(e)),
        "northing": int(round(n)),
        "precisionKm": 10,
        "lat": lat,
        "lng": lng,
    }


# --------------------------------------------------------------------------- endpoint
def _json(payload, status=200):
    return func.HttpResponse(json.dumps(payload), status_code=status, mimetype="application/json")


@app.route(route="grid-fuzz", methods=["POST"])
def grid_fuzz(req: func.HttpRequest) -> func.HttpResponse:
    """POST /api/grid-fuzz  {"lat": number, "lng": number} -> 10 km grid reference."""
    try:
        body = req.get_json()
    except ValueError:
        return _json({"error": "request body must be JSON: {\"lat\": 57.08, \"lng\": -3.68}"}, 400)
    try:
        lat = float(body.get("lat"))
        lng = float(body.get("lng"))
    except (TypeError, ValueError, AttributeError):
        return _json({"error": "numeric 'lat' and 'lng' are required"}, 400)
    try:
        return _json(grid_ref_10km(lat, lng), 200)
    except ValueError as exc:
        return _json({"error": str(exc)}, 422)


@app.route(route="upload-intent", methods=["POST"])
def upload_intent(req: func.HttpRequest) -> func.HttpResponse:
    """POST /api/upload-intent -> single-blob, write-only SAS URL valid for 15 minutes."""
    try:
        body = req.get_json()
    except ValueError:
        return _json({"error": "request body must be JSON"}, 400)
    if not isinstance(body, dict):
        return _json({"error": "request body must be a JSON object"}, 400)
    file_name = str(body.get("fileName") or "file.bin")
    content_type = str(body.get("contentType") or "application/octet-stream")
    # Red-list (evidence) uploads can never be placed in the public container.
    container = "evidence" if str(body.get("visibility") or "").lower() == "evidence" else "public"
    ext = os.path.splitext(file_name)[1].lower()
    ext = ext if re.fullmatch(r"\.[a-z0-9]{1,8}", ext) else ".bin"
    blob_name = "%s%s" % (uuid.uuid4().hex, ext)

    conn = os.environ.get("AzureWebJobsStorage") or os.environ.get("HIDE_STORAGE_CONNECTION")
    if not conn:
        return _json({"error": "AzureWebJobsStorage is not configured"}, 500)
    try:
        expiry = datetime.datetime.utcnow() + datetime.timedelta(minutes=15)
        web_url, sas_url = _blob_sas_url(conn, container, blob_name, expiry, permissions="cw")
        return _json({
            "blobName": blob_name,
            "container": container,
            "contentType": content_type,
            "sasUrl": sas_url,
            "webUrl": web_url,
            "expiresAt": expiry.replace(microsecond=0).isoformat() + "Z",
        }, 200)
    except Exception as exc:  # noqa: BLE001 - surface a short message to the caller
        return _json({"error": "could not create upload intent: %s" % exc}, 500)


@app.route(route="health", methods=["GET"])
def health(req: func.HttpRequest) -> func.HttpResponse:
    return _json({"status": "ok", "service": "hide-functions",
                  "endpoints": ["POST /api/grid-fuzz", "POST /api/upload-intent"]})


# ---------------------------------------------------------------------------
# Bearer JWT auth + RBAC CRUD gateway (ANONYMOUS at host level; JWT verified in code)
# Shares auth_core.py with the local Flask backend (auth_backend/app.py).
# State (users + revoked token JTIs) is stored in blob "authstate/auth_users.json".
# ---------------------------------------------------------------------------
import threading
import urllib.request as _urlreq
import urllib.error
import urllib.parse as _urlparse
import time as _time
from email.utils import formatdate as _formatdate

from auth_core import AuthService

_AUTH_SVC = None
_AUTH_LOCK = threading.RLock()


from azure.storage.blob import BlobServiceClient, ContainerClient
from azure.core.exceptions import ResourceNotFoundError, ResourceExistsError


class _BlobJsonStateStore:
    def __init__(self, conn_str, container="authstate", blob="auth_users.json"):
        self.conn_str = conn_str
        self.container = container
        self.blob = blob
        self.lock = threading.RLock()
        self._svc = BlobServiceClient.from_connection_string(conn_str)
        self._cont = self._svc.get_container_client(container)
        self._ensure_container()

    def _ensure_container(self):
        try:
            self._cont.create_container()
        except ResourceExistsError:
            pass

    def load(self):
        with self.lock:
            try:
                data = self._cont.get_blob_client(self.blob).download_blob().readall()
                txt = data.decode("utf-8", "replace")
                return json.loads(txt) if txt.strip() else {}
            except ResourceNotFoundError:
                return {}

    def save(self, state):
        with self.lock:
            self._ensure_container()
            self._cont.get_blob_client(self.blob).upload_blob(
                json.dumps(state).encode("utf-8"), overwrite=True, content_type="application/json"
            )


def _auth_service():
    global _AUTH_SVC
    if _AUTH_SVC is None:
        with _AUTH_LOCK:
            if _AUTH_SVC is None:
                conn = os.environ.get("AzureWebJobsStorage") or os.environ.get("HIDE_STORAGE_CONNECTION")
                logic_urls = {
                    "create": os.environ.get("HIDE_URL_CREATE", ""),
                    "list": os.environ.get("HIDE_URL_LIST", ""),
                    "get": os.environ.get("HIDE_URL_GET", ""),
                    "update": os.environ.get("HIDE_URL_UPDATE", ""),
                    "remove": os.environ.get("HIDE_URL_DELETE", ""),
                }
                secret = os.environ.get("HIDE_JWT_SECRET") or "hide-cw2-function-jwt-fallback-secret"
                _AUTH_SVC = AuthService(_BlobJsonStateStore(conn), secret, logic_urls)
    return _AUTH_SVC


def _auth_dispatch(req: func.HttpRequest, subpath: str) -> func.HttpResponse:
    if req.method == "OPTIONS":
        return func.HttpResponse(status_code=200, headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
        })
    raw_body = req.get_body() if req.method in ("POST", "PUT", "PATCH", "DELETE") else None
    try:
        with _AUTH_LOCK:
            status, payload = _auth_service().handle(req.method, subpath, dict(req.headers.items()), dict(req.params), raw_body)
    except Exception as exc:
        status, payload = 500, {"error": "Auth backend init/runtime error: %s" % exc}
    out_headers = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Authorization, Content-Type",
                   "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS"}
    if status == 401:
        out_headers["WWW-Authenticate"] = 'Bearer realm="hide-api"'
    return func.HttpResponse(json.dumps(payload), status_code=status, mimetype="application/json", headers=out_headers)


@app.route(route="auth/{*subpath}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], auth_level=func.AuthLevel.ANONYMOUS)
def auth_api(req: func.HttpRequest) -> func.HttpResponse:
    sp = req.route_params.get("subpath") or req.params.get("subpath") or ""
    return _auth_dispatch(req, "auth/" + sp.lstrip("/"))


@app.route(route="users", methods=["GET", "POST", "OPTIONS"], auth_level=func.AuthLevel.ANONYMOUS)
def users_root_api(req: func.HttpRequest) -> func.HttpResponse:
    return _auth_dispatch(req, "users")


@app.route(route="users/{username}", methods=["GET", "PATCH", "PUT", "DELETE", "OPTIONS"], auth_level=func.AuthLevel.ANONYMOUS)
def users_item_api(req: func.HttpRequest) -> func.HttpResponse:
    return _auth_dispatch(req, "users/" + (req.route_params.get("username") or ""))


@app.route(route="records", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"], auth_level=func.AuthLevel.ANONYMOUS)
def records_root_api(req: func.HttpRequest) -> func.HttpResponse:
    return _auth_dispatch(req, "records")


@app.route(route="records/{rec_id}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"], auth_level=func.AuthLevel.ANONYMOUS)
def records_item_api(req: func.HttpRequest) -> func.HttpResponse:
    return _auth_dispatch(req, "records/" + (req.route_params.get("rec_id") or ""))
