#!/usr/bin/env python3
"""HIDE CW2 - provision the Custom Question Answering project (hide-helper) from qna-kb.tsv.

Usage:
    python cqa_setup.py <status.json> [--tsv qna-kb.tsv] [--proxy http://127.0.0.1:7890]
                        [--token <entra-id-token>] [--no-aad] [--runtime-base https://francecentral.api.cognitive.microsoft.com]

Steps (REST authoring API, api-version 2023-04-01):
  1. PATCH  {endpoint}/language/authoring/query-knowledgebases/projects/hide-helper
  2. POST   {endpoint}/language/authoring/query-knowledgebases/projects/hide-helper/:import
  3. GET    Operation-Location (import job) until succeeded
  4. PUT    {endpoint}/language/authoring/query-knowledgebases/projects/hide-helper/deployments/production
  5. GET    Operation-Location (deploy job) until succeeded
  6. POST   {endpoint}/language/:query-knowledgebases?... (runtime test, API key)

Authoring auth: a single-service "Language" resource accepts the API key, but the
Azure AI Foundry multi-service account (kind AIServices) used on this subscription only
accepts a Microsoft Entra ID bearer token for authoring, and the signed-in user needs the
"Cognitive Services Language Owner" data-plane role on the account:

    az role assignment create --assignee <upn> --role "Cognitive Services Language Owner" \\
        --scope /subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.CognitiveServices/accounts/<name>

So this script takes the token from --token / $CQA_TOKEN, or else asks the Azure CLI
("az account get-access-token --resource https://cognitiveservices.azure.com").  Without a
token (or with --no-aad) it falls back to the subscription key.
"""
import json
import os
import subprocess
import sys
import time

import requests

API = "2023-04-01"
PROJECT = "hide-helper"
DEPLOYMENT = "production"
TOKEN_RESOURCE = "https://cognitiveservices.azure.com/"


def get_aad_token():
    """Return an Entra ID access token for Cognitive Services, or "" when az CLI is unavailable."""
    try:
        out = subprocess.run(
            ["az", "account", "get-access-token", "--resource", TOKEN_RESOURCE, "--query", "accessToken", "-o", "tsv"],
            capture_output=True, text=True, timeout=90, shell=(os.name == "nt"),
        )
        tok = (out.stdout or "").strip()
        if out.returncode == 0 and len(tok) > 100:
            return tok
        print("az get-access-token failed:", (out.stderr or "")[:200])
    except Exception as exc:  # noqa: BLE001
        print("az CLI not available for token auth:", exc)
    return ""


def read_tsv(path):
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\r\n")
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            rows.append((parts[0].strip(), parts[1].strip()))
    return rows


def poll(session, url, headers, label, timeout=300):
    t0 = time.time()
    delay = 2
    last = None
    while time.time() - t0 < timeout:
        r = session.get(url, headers=headers, timeout=30)
        if r.status_code >= 400:
            print(f"[{label}] GET {url} -> {r.status_code}: {r.text[:500]}")
            return None
        try:
            last = r.json()
        except ValueError:
            last = {"raw": r.text[:300]}
        status = str(last.get("status", "")).lower()
        print(f"[{label}] {int(time.time() - t0):3d}s status={status or last}")
        if status in ("succeeded", "partiallycompleted"):
            return last
        if status in ("failed", "cancelled"):
            print(f"[{label}] FAILED: {json.dumps(last, ensure_ascii=False)[:1500]}")
            return last
        time.sleep(delay)
        delay = min(delay + 1, 6)
    print(f"[{label}] timeout, last={last}")
    return last


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    status_path = sys.argv[1]
    tsv_path = sys.argv[sys.argv.index("--tsv") + 1] if "--tsv" in sys.argv else "qna-kb.tsv"
    proxy = sys.argv[sys.argv.index("--proxy") + 1] if "--proxy" in sys.argv else None

    st = json.load(open(status_path, "r", encoding="utf-8-sig"))
    # Authoring goes to the custom-subdomain endpoint (languageAuthoring) when present; the
    # regional endpoint (languageEndpoint) is only the runtime prediction base.
    endpoint = (st.get("languageAuthoring") or st["languageEndpoint"]).rstrip("/")
    key = st["languageKey"]
    region = st.get("languageRegion") or st.get("location") or "francecentral"
    token = (sys.argv[sys.argv.index("--token") + 1] if "--token" in sys.argv else os.environ.get("CQA_TOKEN", "")) or ""
    if not token and "--no-aad" not in sys.argv:
        token = get_aad_token()
    print("endpoint:", endpoint, "key:", (key[:6] + "..." + key[-4:]) if key else "(none)",
          "| auth:", "Entra ID bearer" if token else "api key")
    print("project :", st.get("qna", {}).get("projectName", PROJECT), "deployment:", st.get("qna", {}).get("deploymentName", DEPLOYMENT))

    s = requests.Session()
    if proxy:
        s.proxies = {"http": proxy, "https": proxy}
    if token:
        hdr_get = {"Authorization": "Bearer " + token}
    else:
        hdr_get = {"Ocp-Apim-Subscription-Key": key}
    hdr = dict(hdr_get, **{"Content-Type": "application/json"})

    # 1. create / update project
    body = {
        "description": "HIDE Helper - Habitat Image and Data Exchange Q&A (CW2)",
        "language": "en",
        "multilingualResource": False,
        "settings": {"defaultAnswer": "Sorry, I could not find an answer to that in the HIDE knowledge base. Try asking about reporting a sighting, grid references, sensitive species, storage, verification or retention."},
    }
    url = f"{endpoint}/language/authoring/query-knowledgebases/projects/{PROJECT}?api-version={API}"
    r = s.patch(url, headers=hdr, json=body, timeout=60)
    print("PATCH project ->", r.status_code, r.text[:300])
    if r.status_code >= 400:
        # project may need to be created with PUT on some API versions; try once
        r = s.put(url, headers=hdr, json=body, timeout=60)
        print("PUT project ->", r.status_code, r.text[:300])
        if r.status_code >= 400:
            return 1

    # 2. import QnAs
    rows = read_tsv(tsv_path)
    print(f"importing {len(rows)} QnA pairs from {tsv_path}")
    qnas = []
    for i, (q, a) in enumerate(rows, start=1):
        qnas.append({
            "id": i,
            "answer": a,
            "questions": [q],
            "source": "hidesite",
            "sourceDisplayName": "HIDE knowledge base",
            "metadata": {"topic": "hide"},
        })
    synonyms = [
        {"alterations": ["grid ref", "grid reference", "grid reference number", "10 km grid reference", "10km square"]},
        {"alterations": ["photo", "picture", "image", "clip", "recording", "media", "file"]},
        {"alterations": ["goshawk", "northern goshawk", "red listed species", "red species"]},
        {"alterations": ["edit", "change", "update", "modify", "delete", "remove"]},
    ]
    # Import via qnas PATCH operations (proven reliable on 2023-04-01; :import endpoint is flaky on Foundry accounts).
    patches = [{"op": "add", "value": dict(q, id=10000 + i)} for i, q in enumerate(qnas)]
    # Use fresh sequential ids that do not collide with existing qnas; on 4xx conflict retry with update/replace
    r_get = s.get(f"{endpoint}/language/authoring/query-knowledgebases/projects/{PROJECT}/qnas?api-version={API}", headers=hdr_get, timeout=60)
    existing_ids = [item.get("id") for item in (r_get.json().get("value", []) if r_get.status_code == 200 else []) if isinstance(item.get("id"), int)]
    next_id = (max(existing_ids) + 1) if existing_ids else 1
    patches = []
    for q in qnas:
        q2 = dict(q, id=next_id)
        next_id += 1
        patches.append({"op": "add", "value": q2})
    url = f"{endpoint}/language/authoring/query-knowledgebases/projects/{PROJECT}/qnas?api-version={API}"
    r = s.patch(url, headers=hdr, json=patches, timeout=120)
    print("PATCH qnas ->", r.status_code, "op:", r.headers.get("Operation-Location"), r.text[:300])
    if r.status_code >= 400:
        return 1
    op = r.headers.get("Operation-Location") or r.headers.get("operation-location")
    if op:
        res = poll(s, op, hdr_get, "qnas-add", timeout=420)
        if not res or str(res.get("status", "")).lower() not in ("succeeded", "partiallycompleted"):
            return 1

    # 3. deploy to production
    url = f"{endpoint}/language/authoring/query-knowledgebases/projects/{PROJECT}/deployments/{DEPLOYMENT}?api-version={API}"
    r = s.put(url, headers=hdr_get, timeout=60)
    print("PUT deploy ->", r.status_code, "op:", r.headers.get("Operation-Location"), r.text[:300])
    if r.status_code >= 400:
        return 1
    op = r.headers.get("Operation-Location") or r.headers.get("operation-location")
    if op:
        res = poll(s, op, hdr_get, "deploy", timeout=420)
        if not res or str(res.get("status", "")).lower() not in ("succeeded", "partiallycompleted"):
            return 1

    # 4. list deployments (sanity)
    r = s.get(f"{endpoint}/language/authoring/query-knowledgebases/projects/{PROJECT}/deployments?api-version={API}", headers=hdr_get, timeout=60)
    print("GET deployments ->", r.status_code, r.text[:400])

    # 5. runtime test (always API key, like the browser front end)
    # --runtime-base pins the prediction base (on AIServices accounts the regional endpoint
    # accepts the subscription key); otherwise try the custom subdomain first, then regional.
    rt_base = (sys.argv[sys.argv.index("--runtime-base") + 1].rstrip("/") if "--runtime-base" in sys.argv else endpoint)
    rt = f"{rt_base}/language/:query-knowledgebases?projectName={PROJECT}&deploymentName={DEPLOYMENT}&api-version=2021-10-01"
    ok = 0
    tests = [q for q, _ in rows[:4]] + ["What is the capital of France?"]
    for q in tests:
        r = s.post(rt, headers={"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/json"},
                   json={"question": q, "top": 1, "scoreThreshold": 0.0, "includeUnstructuredSources": True}, timeout=60)
        if r.status_code == 401 and rt_base == endpoint:
            # Foundry multi-service accounts can refuse key auth on the custom subdomain;
            # the regional endpoint of the same account accepts the key for runtime calls.
            rt_base = f"https://{region}.api.cognitive.microsoft.com"
            rt = f"{rt_base}/language/:query-knowledgebases?projectName={PROJECT}&deploymentName={DEPLOYMENT}&api-version=2021-10-01"
            print("runtime 401 on custom subdomain -> retry on", rt_base)
            r = s.post(rt, headers={"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/json"},
                       json={"question": q, "top": 1, "scoreThreshold": 0.0, "includeUnstructuredSources": True}, timeout=60)
        if r.status_code == 200:
            try:
                ans = r.json().get("answers", [{}])[0]
                print(f"Q: {q[:60]!r}\n   score={ans.get('score', ans.get('confidenceScore'))} answer={str(ans.get('answer'))[:110]!r}")
                score = ans.get('score', ans.get('confidenceScore', 0)) if q != tests[-1] else 0
                if score > 0.15:
                    ok += 1
            except Exception as exc:  # noqa: BLE001
                print("bad json", r.text[:300], exc)
        else:
            print("runtime ->", r.status_code, r.text[:300])
    print(f"runtime answers matched: {ok}/{len(tests) - 1}")

    # save CQA result for docs
    out = {"project": PROJECT, "deployment": DEPLOYMENT, "qnaCount": len(rows), "endpoint": endpoint, "runtimeBase": rt_base,
           "runtimeMatched": ok, "runtimeTests": len(tests) - 1, "auth": "entra-id" if token else "key"}
    json.dump(out, open("cqa_result.json", "w", encoding="utf-8"), indent=2)
    print("DONE" if ok >= len(tests) - 2 else "DONE_WITH_WARNINGS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
