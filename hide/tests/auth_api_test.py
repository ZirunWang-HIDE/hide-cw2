#!/usr/bin/env python3
"""End-to-end Bearer JWT + RBAC + CRUD gateway test for local Flask and cloud Azure Function.

Usage (stdlib only):
    python auth_api_test.py
    python auth_api_test.py --base https://func-hide-2612.azurewebsites.net/api
"""
import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request


def http(method, url, body=None, token=None, headers=None, timeout=90):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json"}
    if token:
        hdrs["Authorization"] = "Bearer " + token
    if headers:
        hdrs.update(headers)
    for attempt in range(4):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                txt = resp.read().decode("utf-8", "replace")
                try:
                    payload = json.loads(txt) if txt.strip() else {}
                except ValueError:
                    payload = {"raw": txt}
                return resp.status, payload, dict(resp.headers)
        except urllib.error.HTTPError as exc:
            txt = exc.read().decode("utf-8", "replace")
            try:
                payload = json.loads(txt)
            except ValueError:
                payload = {"raw": txt}
            return exc.code, payload, dict(exc.headers)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise
            time.sleep(3)


def run_suite(base):
    base = base.rstrip("/")
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond)))
        print(("  PASS  " if cond else "  FAIL  ") + name + (("  -> " + str(detail)[:140]) if not cond else ""))

    print("\n=== Testing auth gateway: %s ===" % base)

    st, body, _ = http("GET", base + "/auth/meta")
    check("GET /auth/meta public role matrix", st == 200 and "warden" in body.get("roles", {}), (st, body))

    toks = {}
    for u, pw, role in [("warden", "Warden123!", "warden"), ("anna", "Anna123!", "recorder"), ("viewer", "Viewer123!", "viewer")]:
        st, body, _ = http("POST", base + "/auth/login", {"username": u, "password": pw})
        check("POST /auth/login %s returns Bearer JWT + %s role" % (u, role),
              st == 200 and body.get("tokenType") == "Bearer" and body.get("user", {}).get("role") == role,
              (st, body))
        if st == 200:
            toks[u] = body["token"]

    st, _, _ = http("POST", base + "/auth/login", {"username": "warden", "password": "wrong-password"})
    check("POST /auth/login wrong password -> 401", st == 401, st)

    st, me, _ = http("GET", base + "/auth/me", token=toks.get("warden"))
    check("GET /auth/me with Bearer token -> 200 warden", st == 200 and me.get("user", {}).get("username") == "warden", (st, me))
    st, _, _ = http("GET", base + "/auth/me")
    check("GET /auth/me without token -> 401", st == 401, st)

    uname = "rec%d" % (int(time.time()) % 1000000)
    st, body, _ = http("POST", base + "/auth/register", {"username": uname, "password": "Secret123!", "role": "recorder"})
    check("POST /auth/register new recorder -> 201 + token", st == 201 and bool(body.get("token")), (st, body))
    reg_tok = body.get("token")
    st, _, _ = http("POST", base + "/auth/register", {"username": uname, "password": "Secret123!", "role": "recorder"})
    check("POST /auth/register duplicate username -> 409", st == 409, st)
    st, _, _ = http("POST", base + "/auth/register", {"username": uname + "w", "password": "Secret123!", "role": "warden"})
    check("POST /auth/register self-assign warden -> 403", st == 403, st)

    doc_id = "m-auth-test-" + str(int(time.time()))
    doc = {
        "id": doc_id,
        "recorderId": "test-recorder",
        "speciesCode": "STO",
        "speciesName": "Stoat (RBAC test)",
        "sensitivityClass": "green",
        "mediaType": "photo",
        "title": "Auth API test record",
        "description": "Created by auth_api_test.py — safe to delete",
        "observedAt": "2026-12-28T10:00:00Z",
        "county": "Highland",
        "gridRef": "NH90",
        "gridPrecisionKm": 10,
        "publication": {"visibleTo": "public", "grid": "NH90"},
        "blob": None,
        "verificationStatus": "unverified",
        "retention": {"class": "standard"},
        "createdAt": "2026-12-28T10:00:00Z",
        "updatedAt": "2026-12-28T10:00:00Z",
    }

    st, _, _ = http("POST", base + "/records", doc)
    check("POST /records without token -> 401", st == 401, st)
    st, _, _ = http("POST", base + "/records", doc, token=toks.get("viewer"))
    check("POST /records viewer token -> 403", st == 403, st)
    st, created, _ = http("POST", base + "/records", doc, token=toks.get("anna"))
    check("POST /records recorder token -> 200/201 via Logic App", st in (200, 201), (st, created))

    st, got, _ = http("GET", base + "/records/" + urllib.parse.quote(doc_id) + "?recorderId=test-recorder")
    check("GET /records/<id> public retrieve-individual -> 200", st == 200 and got.get("id") == doc_id, (st, got))

    updated = dict(doc, title="Updated by recorder", updatedAt="2026-12-28T11:00:00Z")
    st, body, _ = http("PUT", base + "/records", updated, token=toks.get("anna"))
    check("PUT /records non-verification field as recorder -> 200/201", st in (200, 201), (st, body))

    bad_verify = dict(updated, verificationStatus="verified")
    st, body, _ = http("PUT", base + "/records", bad_verify, token=toks.get("anna"))
    check("PUT /records verificationStatus change as recorder -> 403", st == 403, (st, body))

    st, body, _ = http("PUT", base + "/records", bad_verify, token=toks.get("warden"))
    check("PUT /records verificationStatus=verified as warden -> 200/201", st in (200, 201), (st, body))

    del_url = base + "/records?id=" + urllib.parse.quote(doc_id) + "&recorderId=test-recorder"
    st, _, _ = http("DELETE", del_url, token=toks.get("viewer"))
    check("DELETE /records as viewer -> 403", st == 403, st)
    st, _, _ = http("DELETE", del_url, token=toks.get("anna"))
    check("DELETE /records as recorder -> 403", st == 403, st)

    st, body, _ = http("GET", base + "/users", token=toks.get("viewer"))
    check("GET /users as viewer -> 403", st == 403, st)
    st, body, _ = http("GET", base + "/users", token=toks.get("warden"))
    check("GET /users as warden -> 200 user list", st == 200 and body.get("count", 0) >= 4, (st, body))

    uadmin = "adm%d" % (int(time.time()) % 1000000)
    st, body, _ = http("POST", base + "/users", {"username": uadmin, "password": "Pass1234!", "role": "viewer"}, token=toks.get("warden"))
    check("POST /users as warden -> 201", st == 201, (st, body))
    st, body, _ = http("PATCH", base + "/users/" + uadmin, {"role": "recorder"}, token=toks.get("warden"))
    check("PATCH /users/<name> promote to recorder -> 200", st == 200 and body.get("user", {}).get("role") == "recorder", (st, body))
    st, body, _ = http("POST", base + "/auth/login", {"username": uadmin, "password": "Pass1234!"})
    check("login promoted user reflects updated role claim", st == 200 and body.get("user", {}).get("role") == "recorder", (st, body))
    st, body, _ = http("DELETE", base + "/users/" + uadmin, token=toks.get("warden"))
    check("DELETE /users/<name> as warden -> 200", st == 200, (st, body))
    st, body, _ = http("DELETE", base + "/users/warden", token=toks.get("warden"))
    check("DELETE self warden account guarded -> 400", st == 400, (st, body))

    # cleanup test record before logout revocation check

    st, body, _ = http("DELETE", del_url, token=toks.get("warden"))
    check("DELETE /records as warden cleanup -> 200", st in (200, 204), (st, body))

    st, body, _ = http("POST", base + "/auth/logout", {}, token=reg_tok)
    check("POST /auth/logout -> 200 revokes jti", st == 200 and body.get("ok") is True, (st, body))
    st, _, _ = http("GET", base + "/auth/me", token=reg_tok)
    check("GET /auth/me with logged-out token -> 401 (server-side revocation)", st == 401, st)
    st_lu, body_lu, _ = http("POST", base + "/auth/login", {"username": "warden", "password": "Warden123!"})
    wtok = body_lu.get("token") or toks.get("warden")
    http("DELETE", base + "/users/" + uname, token=wtok)

    failed = [n for n, ok in results if not ok]
    print("SUMMARY %s: %d passed, %d failed" % (base, len(results) - len(failed), len(failed)))
    return len(failed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", help="Run only one gateway base URL (e.g. https://.../api or http://127.0.0.1:5000/api)")
    args = ap.parse_args()
    if args.base:
        raise SystemExit(1 if run_suite(args.base) else 0)

    failures = 0
    # CORS preflight check on local Flask (Private Network Access from public HTTPS static site)
    try:
        st, _, hdrs = http("OPTIONS", "http://127.0.0.1:5000/api/auth/login", headers={
            "Origin": "https://sthide2612.z28.web.core.windows.net",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
            "Access-Control-Request-Private-Network": "true",
        })
        print("Local Flask CORS preflight ->", st, hdrs.get("Access-Control-Allow-Private-Network"))
    except Exception as exc:
        print("Local Flask preflight failed:", exc)
        failures += 1

    failures += run_suite("http://127.0.0.1:5000/api")
    failures += run_suite("https://func-hide-2612.azurewebsites.net/api")
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
