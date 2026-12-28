#!/usr/bin/env python3
"""Browser E2E test of the live HIDE site auth + RBAC + CRUD + advanced features.

Run with Playwright venv python:
  C:\\Users\\ROG\\Documents\\Qoder\\2026-11-08\\1b906788\\cw2\\_shots\\.venv\\Scripts\\python.exe auth_ui_e2e.py
"""
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

URL = "https://sthide2612.z28.web.core.windows.net/?e2e=" + str(int(time.time()))
HERE = os.path.dirname(os.path.abspath(__file__))
SHOTS = os.path.join(HERE, "_shots_live")
os.makedirs(SHOTS, exist_ok=True)


def main():
    checks = []

    def check(name, cond, detail=""):
        checks.append((name, bool(cond)))
        print(("  PASS  " if cond else "  FAIL  ") + name + (("  -> " + str(detail)[:180]) if not cond else ""), flush=True)

    page_errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, accept_downloads=False, permissions=["local-network-access"])
        page = ctx.new_page()
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on("dialog", lambda d: d.accept())

        page.goto(URL, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_selector("#galGrid .card", timeout=60000)
        cards = page.locator("#galGrid .card").count()
        check("Live gallery loads seeded records from Cosmos DB via GET Logic App", cards >= 6, cards)
        page.screenshot(path=os.path.join(SHOTS, "01_gallery_public.png"))

        # 1. route guard blocks Report when unauthenticated
        page.click('#tabs button[data-view="report"]')
        page.wait_for_selector("#authModal:not(.hidden)", timeout=5000)
        check("Route guard blocks #report for anonymous user and opens login modal",
              not page.locator("#view-report.active").count() and page.locator("#authModal").is_visible())
        page.screenshot(path=os.path.join(SHOTS, "02_route_guard_blocked.png"))

        # 2. one-click login as anna (recorder)
        page.click('.demo[data-u="anna"]')
        page.wait_for_selector("#authModal.hidden", state="attached", timeout=30000)
        page.wait_for_selector("#view-report.active", timeout=5000)
        chip = page.inner_text("#userArea")
        check("Login anna -> token stored, userchip shows anna/recorder and pending route #report opens",
              "anna" in chip.lower() and "recorder" in chip, chip)
        page.screenshot(path=os.path.join(SHOTS, "03_anna_report_logged_in.png"))

        # 3. full report create via gateway (fuzz + POST Bearer to /records -> Logic App -> Cosmos)
        title = "E2E sighting " + str(int(time.time()) % 100000)
        page.fill("#fTitle", title)
        page.fill("#fDesc", "Adult pine marten foraging along woodland edge; E2E verification of Bearer-protected CRUD.")
        page.click("#btnFuzz")
        page.wait_for_function("document.getElementById('gridResult').innerText.indexOf('—') === -1", timeout=30000)
        page.click("#btnSubmit")
        page.wait_for_function("document.querySelector('#reportSteps li[data-step=create]').classList.contains('done') || document.getElementById('reportResult').innerText.indexOf('ERROR:') === 0", timeout=180000)
        res_txt = page.inner_text("#reportResult")
        check("Recorder POST via Bearer gateway + grid-fuzz + Logic App -> record created", "ERROR:" not in res_txt, res_txt[:150])

        page.click('#tabs button[data-view="gallery"]')
        page.wait_for_selector("#view-gallery.active", timeout=5000)
        page.fill("#galSearch", title)
        page.wait_for_selector('#galGrid .card', timeout=30000)
        page.locator('#galGrid .card').first.click()
        page.wait_for_selector("#modal:not(.hidden)", timeout=5000)

        # 4. recorder update allowed (PUT via gateway)
        page.fill("#dTitle", title + " (edited)")
        page.click("#dSave")
        page.wait_for_function("document.getElementById('toast').innerText.indexOf('PUT 200') >= 0 || document.getElementById('toast').innerText.indexOf('Update failed') >= 0", timeout=60000)
        check("Recorder PUT /records via gateway succeeds", "PUT 200" in page.inner_text("#toast"), page.inner_text("#toast"))

        # 5. translator advanced feature on detail description
        page.click("#dTranslate")
        page.wait_for_function("!document.getElementById('dTranslated').innerText.startsWith('Translating') && document.getElementById('dTranslated').innerText.length > 4", timeout=60000)
        tr_txt = page.inner_text("#dTranslated")
        check("Azure AI Translator returns translated description", "Azure AI Translator" in tr_txt and len(tr_txt) > 10, tr_txt[:120])
        page.screenshot(path=os.path.join(SHOTS, "04_recorder_update_translate.png"))

        # 6. recorder delete -> 403 from gateway RBAC
        page.click("#dDelete")
        page.wait_for_function("document.getElementById('toast').innerText.indexOf('Delete failed') >= 0 || document.getElementById('toast').innerText.indexOf('Deleted') >= 0", timeout=60000)
        check("Recorder DELETE denied by server RBAC (403 in API log / toast)", "Delete failed: 403" in page.inner_text("#toast"), page.inner_text("#toast"))
        page.click("#modalClose")

        # 7. recorder route guard on Verification (needs warden 'verify')
        page.click('#tabs button[data-view="verify"]')
        page.wait_for_selector("#authModal:not(.hidden)", timeout=5000)
        check("Route guard blocks recorder from #verify (403 message in modal)",
              not page.locator("#view-verify.active").count() and "403" in page.inner_text("#authNotice"), page.inner_text("#authNotice"))
        page.screenshot(path=os.path.join(SHOTS, "05_recorder_verify_guard_403.png"))
        page.click("#authClose")

        # 8. logout + login warden
        page.click("#btnLogout")
        page.wait_for_selector("#btnOpenAuth", timeout=10000)
        page.click("#btnOpenAuth")
        page.click('.demo[data-u="warden"]')
        page.wait_for_selector("#authModal.hidden", state="attached", timeout=30000)
        check("Logout + login warden shows warden role badge", "warden" in page.inner_text("#userArea"), page.inner_text("#userArea"))

        # 9. warden verify queue -> verify test record
        page.click('#tabs button[data-view="verify"]')
        page.wait_for_selector("#view-verify.active", timeout=5000)
        page.evaluate("() => { document.getElementById('galSearch').value=''; }")
        # find card containing E2E title via API refresh
        page.click("#verifyRefresh")
        page.wait_for_timeout(2500)
        vc = page.locator('#verifyList .card', has_text="E2E sighting")
        check("Warden opens Verification queue and sees test record", vc.count() >= 1, vc.count())
        if vc.count() >= 1:
            vc.first.locator('button[data-act="verify"]').click()
            page.wait_for_function("document.getElementById('toast').innerText.indexOf('verified') >= 0 || document.getElementById('toast').innerText.indexOf('failed') >= 0", timeout=60000)
            check("Warden verifyRecord PUT (verificationStatus change) succeeds", "verified" in page.inner_text("#toast"), page.inner_text("#toast"))
        page.screenshot(path=os.path.join(SHOTS, "06_warden_verify_queue.png"))

        # 10. Users admin view CRUD
        page.click('#tabs button[data-view="users"]')
        page.wait_for_selector("#view-users.active", timeout=5000)
        page.wait_for_function("document.querySelectorAll('#usersTbody tr[data-user]').length >= 3", timeout=30000)
        check("Warden loads Users admin table (warden/anna/viewer rows)", page.locator("#usersTbody tr[data-user='anna']").count() == 1)
        page.screenshot(path=os.path.join(SHOTS, "07_users_admin_table.png"))

        uname = "uiuser" + str(int(time.time()) % 100000)
        page.fill("#nuUsername", uname)
        page.fill("#nuPassword", "Pass12345!")
        page.select_option("#nuRole", "viewer")
        page.click("#newUserForm button[type=submit]")
        page.wait_for_selector("#usersTbody tr[data-user='%s']" % uname, timeout=30000)
        row = page.locator("#usersTbody tr[data-user='%s']" % uname)
        row.locator(".uRole").select_option("recorder")
        row.locator(".uSave").click()
        page.wait_for_function("document.getElementById('toast').innerText.indexOf('updated') >= 0", timeout=30000)
        check("Warden creates user and promotes viewer->recorder (POST + PATCH /users)", True)
        page.locator("#usersTbody tr[data-user='%s'] .uDel" % uname).click()
        page.wait_for_function("!document.querySelector(\"#usersTbody tr[data-user='%s']\")" % uname, timeout=30000)
        check("Warden deletes temporary user (DELETE /users)", page.locator("#usersTbody tr[data-user='%s']" % uname).count() == 0)

        # 11. warden deletes test record (cleanup)
        page.click('#tabs button[data-view="gallery"]')
        page.wait_for_selector("#view-gallery.active", timeout=5000)
        page.fill("#galSearch", "E2E sighting")
        page.wait_for_timeout(600)
        ec = page.locator("#galGrid .card", has_text="E2E sighting")
        if ec.count():
            ec.first.click()
            page.wait_for_selector("#modal:not(.hidden)")
            page.click("#dDelete")
            page.wait_for_function("document.getElementById('toast').innerText.indexOf('Deleted') >= 0 || document.getElementById('toast').innerText.indexOf('Delete failed') >= 0", timeout=60000)
            check("Warden DELETE removes test record from Cosmos DB", "Deleted" in page.inner_text("#toast"), page.inner_text("#toast"))
        if page.locator("#modal").is_visible():
            page.click("#modalClose")

        # 12. CQA Helper advanced feature
        page.click('#tabs button[data-view="helper"]')
        page.wait_for_selector("#view-helper.active", timeout=5000)
        page.fill("#chatInput", "How do I report a sighting?")
        page.click("#chatForm button[type=submit]")
        page.wait_for_function("document.querySelectorAll('#chatLog .msg.bot .conf').length >= 1", timeout=60000)
        bot = page.locator("#chatLog .msg.bot").last.inner_text()
        check("HIDE Helper CQA returns grounded answer with confidenceScore", "score" in bot and len(bot) > 40, bot[:140])
        page.screenshot(path=os.path.join(SHOTS, "09_cqa_helper.png"))

        # 13. switch to local Flask backend from public HTTPS site & login
        page.click("#btnLogout")
        page.wait_for_selector("#btnOpenAuth", timeout=10000)
        page.click("#btnOpenAuth")
        page.select_option("#authBackendQuick", "http://127.0.0.1:5000/api")
        page.click('.demo[data-u="anna"]')
        page.wait_for_selector("#authModal.hidden", state="attached", timeout=30000)
        st = page.inner_text("#userArea")
        check("Public HTTPS site authenticates against LOCAL Flask 127.0.0.1:5000 (PNA CORS + Bearer)",
              "anna" in st.lower() and "recorder" in st, st)
        page.click("#toggleLog")
        page.wait_for_timeout(500)
        logtxt = page.inner_text("#logRows")
        check("API log shows calls to 127.0.0.1:5000", "127.0.0.1:5000" in logtxt, logtxt[:200])
        page.screenshot(path=os.path.join(SHOTS, "10_local_flask_login.png"))

        check("Zero uncaught JS page errors throughout entire E2E session", len(page_errors) == 0, page_errors)
        browser.close()

    failed = [n for n, ok in checks if not ok]
    print("\nE2E SUMMARY: %d passed, %d failed" % (len(checks) - len(failed), len(failed)))
    if failed:
        print("Failed:", failed)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
