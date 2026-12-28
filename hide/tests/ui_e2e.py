# -*- coding: utf-8 -*-
"""HIDE — headless browser end-to-end UI test (Edge + CDP).

    python tests/ui_e2e.py            (requires the mock server on http://127.0.0.1:8787)

Drives the real front end in headless Edge: report a sighting (grid fuzz -> upload intent -> blob PUT -> create),
open the record, edit + save (PUT), translate (advanced feature), close, verify, ask HIDE Helper (QnA), delete (DELETE).
"""
import base64
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "palace-fps", "tools"))
from cdp import CDP  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787"
SHOTS = os.path.join(HERE, "_shots")
os.makedirs(SHOTS, exist_ok=True)

# a small real PNG to upload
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
        f.write(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="))

ok = 0


def check(name, cond, detail=""):
    global ok
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name, (" — " + str(detail)[:160]) if detail else ""))
    if not cond:
        d.close()
        raise SystemExit(1)
    ok += 1


d = CDP(port=9444, w=1440, h=900)
d.launch(BASE + "/")
d.send("Page.addScriptToEvaluateOnNewDocument", {"source": "window.confirm = function(){ return true; };"})
d.navigate(BASE + "/")
card_js = "document.querySelectorAll('#galGrid .card').length"
n0 = d.wait("document.querySelectorAll('#galGrid .card').length >= 4 ? document.querySelectorAll('#galGrid .card').length : 0", timeout=20)
check("gallery loaded from GET /api/records", bool(n0), "%s cards" % n0)
d.shot(os.path.join(SHOTS, "01_gallery.png"))

# ---- report a sighting
d.eval("document.querySelector('#tabs button[data-view=report]').click()")
d.eval("(function(){document.getElementById('fSpecies').value='OTTER';document.getElementById('fTitle').value='Otter holt tracks by the burn';"
       "document.getElementById('fDesc').value='Tracks and spraint along the burn bank at dawn; no otter seen. Exact holt location withheld.';"
       "document.getElementById('fRecorder').value='rec-anna';})()")
# attach the PNG to the file input through CDP
d.send("DOM.enable")
doc = d.send("DOM.getDocument", {"depth": 2})
node = d.send("DOM.querySelector", {"nodeId": doc["root"]["nodeId"], "selector": "#fFile"})
try:
    d.send("DOM.setFileInputFiles", {"nodeId": node["nodeId"], "files": [PNG_PATH]})
    has_file = True
except Exception as exc:
    has_file = False
    print("  (file attach skipped: %s)" % exc)

d.eval("document.getElementById('btnFuzz').click()")
grid_txt = d.wait("document.getElementById('gridResult').textContent.indexOf('NH') >= 0 ? document.getElementById('gridResult').textContent : 0", timeout=15)
check("grid-fuzz button -> grid reference shown", bool(grid_txt), grid_txt)

d.eval("document.getElementById('reportForm').requestSubmit()")
created = d.wait("document.getElementById('reportResult').textContent.indexOf('\"id\"') >= 0 ? document.getElementById('reportResult').textContent : 0", timeout=20)
check("report flow -> record created (steps fuzz/intent/blob/create done)", bool(created), (created or "")[:60].replace("\n", " "))
if has_file:
    done_steps = d.eval("document.querySelectorAll('#reportSteps li.done').length")
    check("all 4 pipeline steps done (incl. SAS upload)", done_steps == 4, done_steps)
time.sleep(0.8)
d.shot(os.path.join(SHOTS, "02_report_done.png"))
n1 = d.eval(card_js)
check("gallery refreshed with new record", n1 == n0 + 1, "%s -> %s" % (n0, n1))

# ---- open detail of the newest card (created record), edit, save
d.eval("document.querySelector('#tabs button[data-view=gallery]').click()")
d.eval("document.querySelector('#galGrid .card').click()")
opened = d.wait("!document.getElementById('modal').classList.contains('hidden') ? document.getElementById('dTitle').value : 0", timeout=10)
check("detail modal opened (retrieve individual)", bool(opened), opened)
d.eval("document.getElementById('dTitle').value = 'Otter tracks by the burn (verified by Tom)'; document.getElementById('dSave').click()")
saved = d.wait("document.getElementById('dJson').textContent.indexOf('verified by Tom') >= 0 ? 1 : 0", timeout=15)
check("edit + save -> PUT 200 and raw doc updated", bool(saved))
d.eval("document.getElementById('dTranslate').click()")
tr = d.wait("document.getElementById('dTranslated').textContent.indexOf('zh-Hans') >= 0 ? document.getElementById('dTranslated').textContent : 0", timeout=15)
check("translate description (advanced feature)", bool(tr), (tr or "")[:70])
d.shot(os.path.join(SHOTS, "03_detail.png"))

# ---- delete
d.eval("setTimeout(function(){ document.getElementById('dDelete').click(); }, 30); 1")
closed = d.wait("document.getElementById('modal').classList.contains('hidden') ? 1 : 0", timeout=15)
check("delete -> DELETE 200, modal closed", bool(closed))
time.sleep(0.6)
n2 = d.eval(card_js)
check("record removed from gallery", n2 == n0, "%s -> %s" % (n1, n2))

# ---- verification queue
d.eval("document.querySelector('#tabs button[data-view=verify]').click()")
vcount = d.wait("document.querySelectorAll('#verifyList .card').length ? document.querySelectorAll('#verifyList .card').length : 0", timeout=10)
check("verification queue lists unverified records", bool(vcount), "%s waiting" % vcount)
d.eval("document.querySelector('#verifyList button[data-act=verify]').click()")
time.sleep(0.9)
vcount2 = d.eval("document.querySelectorAll('#verifyList .card').length")
check("verify -> PUT, queue shrinks", vcount2 == vcount - 1, "%s -> %s" % (vcount, vcount2))

# ---- HIDE Helper (QnA)
d.eval("document.querySelector('#tabs button[data-view=helper]').click()")
d.eval("document.getElementById('chatInput').value = 'Why are exact coordinates hidden for the public?'; document.getElementById('chatForm').requestSubmit()")
ans = d.wait("(document.querySelectorAll('#chatLog .msg.bot').length >= 2 && document.querySelector('#chatLog .msg.bot:last-child').textContent.indexOf('score') >= 0) ? document.querySelector('#chatLog .msg.bot:last-child').textContent : 0", timeout=15)
check("HIDE Helper answers with score", bool(ans), (ans or "")[:70])
d.shot(os.path.join(SHOTS, "04_helper.png"))

# ---- API log contents
d.eval("document.getElementById('apiLog').classList.remove('collapsed')")
d.eval("document.querySelector('#tabs button[data-view=gallery]').click()")
logtxt = d.eval("document.getElementById('logRows').textContent")
for needle in ["POST", "GET", "PUT", "DELETE", "grid-fuzz", "upload-intent", "translate"]:
    check("API log mentions " + needle, needle in logtxt)
d.shot(os.path.join(SHOTS, "05_apilog.png"))

cons = [c for c in d.console() if "error" in c.lower() or "exception" in c.lower()]
check("no console errors", len(cons) == 0, cons[:2])
d.close()
print("UI E2E: ALL %d CHECKS PASSED" % ok)
