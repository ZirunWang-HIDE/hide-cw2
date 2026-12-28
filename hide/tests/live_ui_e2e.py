# -*- coding: utf-8 -*-
"""HIDE CW2 - LIVE headless-browser end-to-end UI test against the deployed Azure site (Edge + CDP).

    python live_ui_e2e.py <status.json> [--proxy http://127.0.0.1:7890]

Reads the static-website URL from status.json, drives the real deployed front end in headless Edge:
report a sighting (grid-fuzz Function -> upload-intent Function -> SAS blob PUT -> create Logic App -> Cosmos DB),
open detail (get Logic App), edit + save (update Logic App), translate (Azure AI Translator), close,
verify (update Logic App), ask HIDE Helper (Custom Question Answering), delete (delete Logic App).
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "palace-fps", "tools"))
from cdp import CDP  # noqa: E402

st = json.load(open(sys.argv[1], "r", encoding="utf-8-sig"))
proxy = sys.argv[sys.argv.index("--proxy") + 1] if "--proxy" in sys.argv else None
BASE = st["web"].rstrip("/")
SHOTS = os.path.join(HERE, "_shots_live")
os.makedirs(SHOTS, exist_ok=True)

PNG_PATH = os.path.join(HERE, "_upload_sample.png")
try:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (640, 360), (24, 60, 44))
    dr = ImageDraw.Draw(im)
    dr.rectangle([0, 250, 640, 360], fill=(12, 32, 22))
    dr.ellipse([420, 60, 500, 140], fill=(240, 230, 180))
    dr.text((28, 40), "FIELD CAMERA 07 - 06:55", fill=(230, 245, 235))
    im.save(PNG_PATH)
except Exception:
    with open(PNG_PATH, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")

ok = 0
fails = []
d = None


def check(name, cond, detail=""):
    global ok
    print(("  [PASS] " if cond else "  [FAIL] ") + name + ((" - " + str(detail)[:200]) if detail != "" else ""))
    if cond:
        ok += 1
    else:
        fails.append(name)


def finish(code=0):
    try:
        cons = [c for c in d.console() if "error" in c.lower() or "exception" in c.lower()]
        if cons:
            print("  console errors:")
            for c in cons[:8]:
                print("   ", c[:300])
    except Exception:
        pass
    try:
        d.close()
    except Exception:
        pass
    print("LIVE UI E2E: %d passed, %d failed%s" % (ok, len(fails), (" -> " + ", ".join(fails)) if fails else ""))
    sys.exit(code if not fails else 1)


extra = ["--proxy-server=" + proxy] if proxy else None
d = CDP(port=9445, w=1440, h=900)
d.launch(BASE + "/", extra_args=extra)
d.send("Page.addScriptToEvaluateOnNewDocument", {"source": "window.confirm = function(){ return true; };"})
d.navigate(BASE + "/")
print("site:", BASE)

badge = d.wait("document.getElementById('modeBadge').textContent === 'AZURE' ? 'AZURE' : 0", timeout=20)
check("site loaded, mode badge = AZURE (config.js wired)", badge == "AZURE", d.eval("document.getElementById('modeBadge').textContent"))
loaded = d.wait("(function(){var r=document.querySelector('#logRows .logrow'); return r && r.querySelector('.s').textContent === '200';})()", timeout=40)
check("initial GET list -> 200 (list Logic App + Cosmos DB)", bool(loaded), d.eval("(document.querySelector('#logRows .logrow')||{}).textContent"))
n0 = d.eval("document.querySelectorAll('#galGrid .card').length") or 0
print("  gallery cards before:", n0)
d.shot(os.path.join(SHOTS, "01_gallery.png"))

# ---- report a sighting
TITLE = "Otter holt tracks by the burn"
d.eval("document.querySelector('#tabs button[data-view=report]').click()")
d.eval("(function(){document.getElementById('fSpecies').value='OTTER';document.getElementById('fTitle').value='%s';"
       "document.getElementById('fDesc').value='Tracks and spraint along the burn bank at dawn; no otter seen. Exact holt location withheld.';"
       "document.getElementById('fRecorder').value='rec-anna';})()" % TITLE)
d.send("DOM.enable")
doc = d.send("DOM.getDocument", {"depth": 2})
node = d.send("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": "#fFile"})
has_file = False
try:
    d.send("DOM.setFileInputFiles", {"nodeId": node["nodeId"], "files": [PNG_PATH]})
    has_file = True
except Exception as exc:  # noqa: BLE001
    print("  (file attach failed: %s)" % exc)

d.eval("document.getElementById('btnFuzz').click()")
grid_txt = d.wait("document.getElementById('gridResult').textContent.indexOf('NH') >= 0 ? document.getElementById('gridResult').textContent : 0", timeout=20)
check("grid-fuzz button -> grid reference shown (Function)", bool(grid_txt), grid_txt)

d.eval("document.getElementById('reportForm').requestSubmit()")
created = d.wait("document.getElementById('reportResult').textContent.indexOf('\"id\"') >= 0 ? document.getElementById('reportResult').textContent : 0", timeout=45)
check("report flow -> record created", bool(created), (created or "")[:80].replace("\n", " "))
if not created:
    print("  reportResult:", d.eval("document.getElementById('reportResult').textContent"))
    print("  toast:", d.eval("document.getElementById('toast').textContent"))
    finish(1)
rid = json.loads(created).get("id")
print("  created record id:", rid)
if has_file:
    done_steps = d.eval("document.querySelectorAll('#reportSteps li.done').length")
    check("all 4 pipeline steps done (fuzz, intent, SAS blob PUT, create)", done_steps == 4, done_steps)
time.sleep(0.5)
d.shot(os.path.join(SHOTS, "02_report_done.png"))
n1 = d.wait("document.querySelectorAll('#galGrid .card').length === %d ? %d : 0" % (n0 + 1, n0 + 1), timeout=20) or d.eval("document.querySelectorAll('#galGrid .card').length")
check("gallery refreshed with new record", n1 == n0 + 1, "%s -> %s" % (n0, n1))

# ---- open detail of the created record, edit, save
d.eval("document.querySelector('#tabs button[data-view=gallery]').click()")
d.eval("(document.querySelector('#galGrid .card[data-id=\"%s\"]')||{click:function(){}}).click()" % rid)
opened = d.wait("!document.getElementById('modal').classList.contains('hidden') && document.getElementById('dTitle') ? document.getElementById('dTitle').value : 0", timeout=10)
check("detail modal opened (retrieve individual via list cache)", opened == TITLE, opened)
NEW_TITLE = "Otter tracks by the burn (verified by Tom)"
d.eval("document.getElementById('dTitle').value = '%s'; document.getElementById('dSave').click()" % NEW_TITLE)
saved = d.wait("document.getElementById('dJson').textContent.indexOf('verified by Tom') >= 0 ? 1 : 0", timeout=30)
check("edit + save -> update Logic App 200 and raw doc updated", bool(saved), d.eval("document.getElementById('toast').textContent"))
d.eval("document.getElementById('dTranslate').click()")
tr = d.wait("(function(){var t=document.getElementById('dTranslated').textContent; return (t.indexOf('zh-Hans') >= 0 && t.indexOf('Translating') < 0) ? t : 0;})()", timeout=30)
check("translate description (Azure AI Translator)", bool(tr) and "failed" not in tr.lower(), (tr or "")[-80:])
if tr and "failed" in tr.lower():
    print("  translate raw:", tr[:300])
d.shot(os.path.join(SHOTS, "03_detail.png"))

# close modal
d.eval("document.getElementById('modalClose').click()")
closed = d.wait("document.getElementById('modal').classList.contains('hidden') ? 1 : 0", timeout=10)
check("modal closed", bool(closed))

# ---- verification queue: verify our record
d.eval("document.querySelector('#tabs button[data-view=verify]').click()")
in_queue = d.wait("document.querySelector('#verifyList .card[data-id=\"%s\"]') ? 1 : 0" % rid, timeout=20)
check("verification queue lists the unverified record", bool(in_queue))
d.eval("document.querySelector('#verifyList .card[data-id=\"%s\"] button[data-act=verify]').click()" % rid)
gone = d.wait("!document.querySelector('#verifyList .card[data-id=\"%s\"]') ? 1 : 0" % rid, timeout=30)
check("verify -> update Logic App, queue shrinks", bool(gone))

# ---- HIDE Helper (Custom Question Answering runtime)
d.eval("document.querySelector('#tabs button[data-view=helper]').click()")
d.eval("document.getElementById('chatInput').value = 'Why are exact coordinates hidden for the public?'; document.getElementById('chatForm').requestSubmit()")
ans = d.wait("(function(){var m=document.querySelector('#chatLog .msg.bot:last-child'); return (document.querySelectorAll('#chatLog .msg.bot').length >= 2 && m && m.textContent.indexOf('score') >= 0) ? m.textContent : 0;})()", timeout=30)
check("HIDE Helper answers with score (CQA)", bool(ans), (ans or "")[:90])
if not ans:
    print("  chat last:", d.eval("document.querySelector('#chatLog .msg.bot:last-child').textContent"))
d.shot(os.path.join(SHOTS, "04_helper.png"))

# ---- delete the record through the UI
d.eval("document.querySelector('#tabs button[data-view=gallery]').click()")
d.eval("var c=document.querySelector('#galGrid .card[data-id=\"%s\"]'); if(c) c.click(); 1" % rid)
d.wait("document.getElementById('dDelete') ? 1 : 0", timeout=10)
d.eval("document.getElementById('dDelete').click()")
closed = d.wait("document.getElementById('modal').classList.contains('hidden') ? 1 : 0", timeout=30)
check("delete -> delete Logic App 200, modal closed", bool(closed), d.eval("document.getElementById('toast').textContent"))
n2 = d.wait("document.querySelectorAll('#galGrid .card').length === %d ? %d : 0" % (n0, n0), timeout=15) or d.eval("document.querySelectorAll('#galGrid .card').length")
check("record removed from gallery", n2 == n0, "%s -> %s" % (n1, n2))
d.shot(os.path.join(SHOTS, "05_after_delete.png"))

# ---- API log contents
if d.eval("document.getElementById('apiLog').classList.contains('collapsed')"):
    d.eval("document.getElementById('toggleLog').click()")
logtxt = d.eval("document.getElementById('logRows').textContent") or ""
for needle in ["POST", "GET", "PUT", "DELETE", "grid-fuzz", "upload-intent", "translate", "query-knowledgebases"]:
    check("API log mentions " + needle, needle in logtxt)
d.shot(os.path.join(SHOTS, "06_apilog.png"))

cons = [c for c in d.console() if "error" in c.lower() or "exception" in c.lower()]
check("no console errors", len(cons) == 0, cons[:2])
finish(0)
