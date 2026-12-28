#!/usr/bin/env python3
"""HIDE CW2 - LIVE API test against the deployed Azure resources.

    python live_api_test.py <status.json> [--proxy http://127.0.0.1:7890]

status.json comes from https://sthide2612.blob.core.windows.net/public/status.json (written by deploy.sh).
Checks: Function health + grid-fuzz + upload-intent, Blob PUT via SAS, Logic Apps CRUD
(create/list/get/update/delete), Translator, Language CQA runtime.
"""
import json
import secrets
import sys
import time
import urllib.parse

import requests


def q(url, **params):
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    query += [(k, str(v)) for k, v in params.items()]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, urllib.parse.urlencode(query), parts.fragment))


ok = 0
fails = []


def check(name, cond, detail=""):
    global ok
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ((" - " + str(detail)[:220]) if detail != "" else ""))
    if cond:
        ok += 1
    else:
        fails.append(name)


def req(s, method, url, tries=4, **kw):
    """requests with a few retries - the route to Azure occasionally drops a TLS handshake."""
    last = None
    for i in range(tries):
        try:
            return s.request(method, url, **kw)
        except requests.RequestException as exc:
            last = exc
            print("    (retry %d %s: %s)" % (i + 1, type(exc).__name__, str(exc)[:70]))
            time.sleep(2 + i)
    raise last


def short(r):
    try:
        return r.text[:220].replace("\n", " ")
    except Exception:
        return ""


def main():
    st = json.load(open(sys.argv[1], "r", encoding="utf-8-sig"))
    proxy = sys.argv[sys.argv.index("--proxy") + 1] if "--proxy" in sys.argv else None
    s = requests.Session()
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    ep = st.get("endpoints", {})
    fn_base = st["functionBase"].rstrip("/")
    fn_key = st["functionKey"]
    print("web:", st.get("web"))
    print("functionBase:", fn_base)
    print("endpoints set:", [k for k, v in ep.items() if v])

    # 0. function health + grid-fuzz + upload-intent
    r = req(s, "GET", f"{fn_base}/api/health?code={fn_key}", timeout=40)
    check("Function /api/health -> ok", r.status_code == 200 and '"ok"' in r.text, short(r))

    r = req(s, "POST", f"{fn_base}/api/grid-fuzz?code={fn_key}", json={"lat": 57.08, "lng": -3.68}, timeout=40)
    g = r.json() if r.status_code == 200 else {}
    check("Function grid-fuzz -> NH 90", r.status_code == 200 and g.get("gridRef") == "NH 90", short(r))

    # 1. upload-intent (Logic-less: Function URL already carries code) + direct Blob PUT via SAS
    r = req(s, "POST", ep.get("uploadIntent", ""), json={"fileName": "live-test.png", "contentType": "image/png", "visibility": "public"}, timeout=60)
    intent = r.json() if r.status_code == 200 else {}
    sas, blob_name = intent.get("sasUrl", ""), intent.get("blobName", "")
    check("POST uploadIntent -> sasUrl + blobName", r.status_code == 200 and sas and blob_name, {"status": r.status_code, "blobName": blob_name, "body": short(r) if not sas else ""})
    if sas:
        r = req(s, "PUT", sas, data=b"\x89PNG\r\n\x1a\nhide-live-test", headers={"x-ms-blob-type": "BlockBlob", "Content-Type": "image/png"}, timeout=60)
        check("PUT SAS url -> blob stored", r.status_code in (200, 201), r.status_code)

    # 2. create (Logic App hide-api-create)
    rid = "m-live-" + secrets.token_hex(3)
    doc = {
        "id": rid, "recorderId": "rec-anna", "speciesCode": "OTTER", "speciesName": "Eurasian Otter",
        "sensitivityClass": "amber", "mediaType": "photo", "title": "Live test sighting",
        "description": "Created by live_api_test.py against Azure Logic Apps + Cosmos DB.",
        "observedAt": "2026-12-01T08:00:00.000Z", "county": "Highland", "gridRef": g.get("gridRef", "NH 90"), "gridPrecisionKm": 10,
        "publication": {"visibleTo": "public", "grid": g.get("gridRef", "NH 90")},
        "blob": {"container": "public", "name": blob_name, "contentType": "image/png", "bytes": 20, "url": intent.get("webUrl", "")},
        "verificationStatus": "unverified", "retention": {"class": "standard"},
        "createdAt": "2026-12-01T08:00:00.000Z", "updatedAt": "2026-12-01T08:00:00.000Z",
    }
    r = req(s, "POST", ep.get("create", ""), json=doc, timeout=60)
    check("POST create -> 201", r.status_code in (200, 201), {"status": r.status_code, "body": short(r)})

    # 3. list (Logic App hide-api-list)
    r = req(s, "GET", ep.get("list", ""), timeout=60)
    data = None
    try:
        data = r.json()
    except ValueError:
        pass
    items = data if isinstance(data, list) else (data or {}).get("documents") or (data or {}).get("value") or (data or {}).get("body") if isinstance(data, dict) else []
    if isinstance(items, dict):
        items = items.get("documents", [])
    check("GET list -> 200 and contains new record", r.status_code == 200 and any(isinstance(x, dict) and x.get("id") == rid for x in (items or [])),
          {"status": r.status_code, "n": len(items or []), "keys": list(data.keys()) if isinstance(data, dict) else type(data).__name__})
    if not (items and any(isinstance(x, dict) and x.get("id") == rid for x in items)):
        print("    list raw:", short(r))

    # 4. get individual (partition key header)
    r = req(s, "GET", q(ep.get("get", ""), id=rid, recorderId="rec-anna"), timeout=60)
    try:
        one = r.json()
    except ValueError:
        one = {}
    check("GET ?id&recorderId -> 200 record", r.status_code == 200 and isinstance(one, dict) and one.get("id") == rid, {"status": r.status_code, "body": short(r) if not isinstance(one, dict) or one.get("id") != rid else one.get("title")})

    # 5. update (replace)
    base_doc = dict(doc)
    if isinstance(one, dict) and one.get("id") == rid:
        base_doc = one
    base_doc["title"] = "Live test sighting (edited)"
    base_doc["verificationStatus"] = "verified"
    r = req(s, "PUT", ep.get("update", ""), json=base_doc, timeout=60)
    try:
        upd = r.json()
    except ValueError:
        upd = {}
    check("PUT update -> 200 and title updated", r.status_code == 200 and isinstance(upd, dict) and str(upd.get("title", "")).endswith("(edited)"), {"status": r.status_code, "body": short(r) if not isinstance(upd, dict) else upd.get("title")})

    # 6. delete
    r = req(s, "DELETE", q(ep.get("remove", ""), id=rid, recorderId="rec-anna"), timeout=60)
    check("DELETE ?id&recorderId -> 200", r.status_code in (200, 202, 204), {"status": r.status_code, "body": short(r)})
    r = req(s, "GET", q(ep.get("get", ""), id=rid, recorderId="rec-anna"), timeout=60)
    check("GET deleted record -> not 200", r.status_code != 200, {"status": r.status_code, "body": short(r)})

    # 7. advanced: Translator
    tr = st.get("translator") if isinstance(st.get("translator"), dict) else {}
    if not tr and st.get("translatorKey"):
        tr = {"endpoint": "https://api.cognitive.microsofttranslator.com", "key": st["translatorKey"], "region": st.get("translatorRegion", "francecentral")}
    r = req(s, "POST", (tr.get("endpoint") or "https://api.cognitive.microsofttranslator.com").rstrip("/") + "/translate?api-version=3.0&from=en&to=zh-Hans",
               headers={"Ocp-Apim-Subscription-Key": tr.get("key", ""), "Ocp-Apim-Subscription-Region": tr.get("region", "francecentral"), "Content-Type": "application/json"},
               json=[{"Text": "Two roe deer grazing at the woodland edge."}], timeout=60)
    ttxt = ""
    try:
        ttxt = r.json()[0]["translations"][0]["text"]
    except Exception:  # noqa: BLE001
        pass
    check("Translator en->zh-Hans", r.status_code == 200 and bool(ttxt), {"status": r.status_code, "text": ttxt or short(r)})

    # 8. advanced: HIDE Helper (CQA runtime)
    qn = st.get("qna") or {}
    if not qn and st.get("languageEndpoint"):
        qn = {"endpoint": st["languageEndpoint"], "key": st["languageKey"], "projectName": "hide-helper", "deploymentName": "production"}
    r = req(s, "POST", qn.get("endpoint", "").rstrip("/") + f"/language/:query-knowledgebases?projectName={qn.get('projectName', 'hide-helper')}&deploymentName={qn.get('deploymentName', 'production')}&api-version=2021-10-01",
               headers={"Ocp-Apim-Subscription-Key": qn.get("key", ""), "Content-Type": "application/json"},
               json={"question": "Why are exact coordinates hidden for the public?", "top": 1, "scoreThreshold": 0.0, "includeUnstructuredSources": True}, timeout=60)
    ans = {}
    try:
        ans = r.json().get("answers", [{}])[0]
    except Exception:  # noqa: BLE001
        pass
    check("HIDE Helper QnA -> answer + score", r.status_code == 200 and ans.get("answer") and ans.get("score", ans.get("confidenceScore", 0)) > 0.3, {"status": r.status_code, "score": ans.get("score", ans.get("confidenceScore")), "answer": str(ans.get("answer", ""))[:90] or short(r)})

    print(f"\nLIVE API: {ok} passed, {len(fails)} failed" + ((" -> " + ", ".join(fails)) if fails else ""))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
