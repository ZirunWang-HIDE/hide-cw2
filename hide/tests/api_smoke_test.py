#!/usr/bin/env python3
"""HIDE — end-to-end smoke test of the CRUD contract (stdlib only).

    python tests/api_smoke_test.py [base_url]          # default http://127.0.0.1:8787 (mock server)

Exercises the same REST contract that the Logic Apps expose on Azure:
create -> retrieve-all -> retrieve-individual -> upload (SAS PUT) -> update -> delete -> 404.
"""
import json
import sys
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787").rstrip("/")
passed = 0


def req(method, path, body=None, headers=None, raw=False):
    url = path if path.startswith("http") else BASE + path
    data = None
    h = dict(headers or {})
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        else:
            data = json.dumps(body).encode("utf-8")
            h.setdefault("Content-Type", "application/json")
    r = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            payload = resp.read()
            status = resp.status
    except urllib.error.HTTPError as e:
        payload = e.read()
        status = e.code
    if raw:
        return status, payload
    try:
        return status, json.loads(payload.decode("utf-8")) if payload else None
    except ValueError:
        return status, payload


def check(name, cond, detail=""):
    global passed
    mark = "PASS" if cond else "FAIL"
    print("  [%s] %s%s" % (mark, name, (" — " + str(detail)) if detail else ""))
    if cond:
        passed += 1
    else:
        raise SystemExit(1)


print("HIDE smoke test against", BASE)

# 0. grid-fuzz (Azure Function)
st, g = req("POST", "/api/grid-fuzz", {"lat": 57.08, "lng": -3.68})
check("POST /api/grid-fuzz -> 10 km grid", st == 200 and g.get("gridRef") == "NH 90", g)

# 1. upload intent + direct blob PUT
st, intent = req("POST", "/api/upload-intent", {"fileName": "smoke-test.png", "contentType": "image/png"})
sas = intent.get("sasUrl") or intent.get("SasUrl") or ""
check("POST /api/upload-intent -> SAS url + blobName", st == 200 and sas and intent.get("blobName"), {"blobName": intent.get("blobName")})
st, _ = req("PUT", sas, b"\x89PNG\r\n\x1a\nsmoke", {"x-ms-blob-type": "BlockBlob", "Content-Type": "image/png"})
check("PUT <sasUrl> -> blob stored (201)", st in (200, 201), st)

# 2. create
doc = {
    "id": "m-smoke-%s" % __import__("secrets").token_hex(3),
    "recorderId": "rec-anna", "speciesCode": "ROE_DEER", "speciesName": "Roe Deer",
    "sensitivityClass": "green", "mediaType": "photo", "title": "Smoke test sighting",
    "description": "Created by api_smoke_test.py", "observedAt": "2026-12-01T08:00:00.000Z",
    "county": "Highland", "gridRef": g.get("gridRef"), "gridPrecisionKm": 10,
    "publication": {"visibleTo": "public", "grid": g.get("gridRef")},
    "blob": {"container": "public", "name": intent.get("blobName"), "contentType": "image/png", "bytes": 12, "url": intent.get("webUrl", "")},
    "verificationStatus": "unverified", "retention": {"class": "standard"},
    "createdAt": "2026-12-01T08:00:00.000Z", "updatedAt": "2026-12-01T08:00:00.000Z",
}
st, created = req("POST", "/api/records", doc)
check("POST /api/records -> 201 created", st in (200, 201), st)

# 3. retrieve all
st, allrec = req("GET", "/api/records")
items = allrec if isinstance(allrec, list) else (allrec or {}).get("documents", [])
check("GET /api/records -> list contains new record", st == 200 and any(r.get("id") == doc["id"] for r in items), "%d records" % len(items))

# 4. retrieve individual
st, one = req("GET", "/api/records/%s?recorderId=rec-anna" % doc["id"])
check("GET /api/records/{id} -> 200 record", st == 200 and one.get("id") == doc["id"], one.get("title") if isinstance(one, dict) else one)

# 5. update
upd = dict(one, title="Smoke test sighting (edited)", verificationStatus="verified")
st, updated = req("PUT", "/api/records/%s" % doc["id"], upd)
check("PUT /api/records/{id} -> 200 updated", st == 200 and updated.get("title", "").endswith("(edited)"), updated.get("title") if isinstance(updated, dict) else updated)

# 6. delete
st, _ = req("DELETE", "/api/records/%s?recorderId=rec-anna" % doc["id"])
check("DELETE /api/records/{id} -> 200/204", st in (200, 202, 204), st)
st, _ = req("GET", "/api/records/%s?recorderId=rec-anna" % doc["id"])
check("GET deleted record -> 404", st == 404, st)

# 7. advanced features
st, tr = req("POST", "/api/translate", {"text": "Two roe deer grazing at the woodland edge.", "to": "zh-Hans"})
check("POST /api/translate -> translatedText", st == 200 and tr.get("translatedText"), tr.get("translatedText", "")[:40] + "…")
st, qa = req("POST", "/api/qna", {"question": "Why are exact coordinates hidden for the public?"})
check("POST /api/qna -> answer + score", st == 200 and qa.get("answer") and qa.get("score", 0) > 0.5, "score=%s" % qa.get("score"))

print("ALL %d CHECKS PASSED" % passed)
