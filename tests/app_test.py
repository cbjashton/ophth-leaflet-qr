"""EyeLeaflets checks, run in a headless phone-sized Chromium.

    pip install playwright zxing-cpp opencv-python-headless
    python3 tests/app_test.py [path/to/chromium]

Serves the main folder locally, then checks: every QR code decodes to its leaflet's address,
the A-Z letter headings and side index, stars on each version, search ranking, tabs and filter,
Recent, text size, welcome cards, offline start-up, the pilot staying silent while switched off,
and that nothing scrolls sideways. Prints PASS/FAIL per check and a total.
"""
import asyncio, json, os, re, subprocess, sys, time
import urllib.parse as up
import cv2, numpy as np, zxingcpp
from playwright.async_api import async_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8811
URL = f"http://localhost:{PORT}/index.html"
EXE = sys.argv[1] if len(sys.argv) > 1 else None
DATA = json.load(open(os.path.join(ROOT, "leaflets.json")))
LEAF = DATA["leaflets"]
SEEN = "try{localStorage.setItem('lqr-toured','true');localStorage.setItem('lqr-getAppHidden','true')}catch(e){}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"   [{str(detail)[:300]}]"))


def decode(png):
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    img = cv2.copyMakeBorder(img, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255)
    r = zxingcpp.read_barcodes(img)
    return r[0].text if r else ""


async def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", str(PORT), "-d", ROOT],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.8)
    async with async_playwright() as p:
        b = await p.chromium.launch(**({"executable_path": EXE} if EXE else {}))

        OFF = json.dumps({**DATA, "statsCode": ""})
        posted = []

        async def page(seen=True, pilot=False, **kw):
            c = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                    service_workers=kw.pop("sw", "block"), **kw)
            if seen:
                await c.add_init_script(SEEN)
            # counts never leave the test: GoatCounter is answered here
            await c.route("**/*goatcounter.com/**", lambda r: r.fulfill(status=200, body=""))
            await c.route("**/formResponse*", lambda r: (posted.append(r.request.post_data or ""), r.fulfill(status=200, body=""))[1])
            if not pilot:   # main checks run with the pilot switched off, as before
                await c.route("**/leaflets.json*", lambda r: r.fulfill(status=200, body=OFF, content_type="application/json"))
            pg = await c.new_page()
            errs, gc = [], []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("request", lambda r: gc.append(r.url) if "goatcounter" in r.url else None)
            await pg.goto(URL)
            await pg.wait_for_timeout(800)
            return c, pg, errs, gc

        # ---------- every QR code ----------
        c, pg, errs, gc = await page()
        bad = []
        for l in LEAF:
            await pg.evaluate("id=>openCard(byId()[id])", l["id"])
            got = decode(await pg.locator("#sQr").screenshot())
            if got != l["url"]:
                bad.append((l["id"], got))
            await pg.evaluate("hideCard()")
        check(f"All {len(LEAF)} QR codes decode to their leaflet's address", not bad, bad[:3])
        await pg.click("#shareBtn")
        share = decode(await pg.locator("#shQr").screenshot())
        check("Share-the-app code decodes to the app's own address", share == URL.replace("index.html", ""), share)
        wa = await pg.get_attribute("#shWa", "href"); mail = await pg.get_attribute("#shMail", "href")
        check("Share screen can send the link by WhatsApp and email", wa.startswith("https://wa.me/?text=") and "ophth-leaflet-qr" in wa.replace("%2F", "/") or URL.replace("index.html","") in __import__("urllib.parse").parse.unquote(wa), wa)
        check("…and email", mail.startswith("mailto:?subject=") and "EyeLeaflets" in __import__("urllib.parse").parse.unquote(mail))
        await pg.click("#shClose")
        check("No page errors while showing codes", not errs, errs)
        await c.close()

        # ---------- A-Z headings and side index ----------
        c, pg, errs, gc = await page()
        await pg.evaluate("localStorage.setItem('lqr-tab','\"all\"');localStorage.removeItem('lqr-specs')")
        await pg.reload(); await pg.wait_for_timeout(600)
        heads = await pg.locator("#list > li.lh").all_inner_texts()
        rows = await pg.locator("#list > li:not(.lh) .row .t").all_inner_texts()
        firsts = sorted({re.sub(r"[^A-Z]", "", t.upper()[:1]) or "#" for t in rows})
        check("A-Z: one heading per starting letter, in order", heads == firsts, (heads, firsts))
        order = await pg.evaluate("[...document.querySelectorAll('#list > li')].map(li=>li.classList.contains('lh')?'#'+li.textContent:(li.querySelector('.t')||{}).textContent)")
        ok, cur = True, ""
        for x in order:
            if x.startswith("#"):
                cur = x[1:]
            elif re.sub(r"[^A-Z]", "", x.upper()[:1]) != cur:
                ok = False
        check("A-Z: every leaflet sits under its own letter", ok)
        check("Index hidden at the top of the screen (doesn't cover tabs)", await pg.locator("#azIdx").is_hidden())
        await pg.evaluate("scrollTo(0, 150)"); await pg.wait_for_timeout(150)
        tb = await pg.locator("#tabs").bounding_box(); ib = await pg.locator("#azIdx").bounding_box() if await pg.locator("#azIdx").is_visible() else None
        check("Index never covers the tabs while they're on screen", ib is None or tb["y"] + tb["height"] < 0 or ib["y"] > tb["y"] + tb["height"], (tb, ib))
        await pg.evaluate("document.getElementById('az-C').scrollIntoView()"); await pg.wait_for_timeout(200)
        check("Index appears over the A-Z list", await pg.locator("#azIdx").is_visible())
        idx = await pg.locator("#azIdx span").all_inner_texts()
        want = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + (["#"] if "#" in heads else [])
        check("Letter bar shows the whole alphabet", idx == want, idx)
        greyed = await pg.locator("#azIdx span.none").all_inner_texts()
        check("Letters with no leaflets are greyed out", sorted(greyed) == sorted(set(want) - set(heads)), (greyed, heads))
        async def touch(L, hold=False):
            bx = await pg.locator("#azIdx span", has_text=re.compile("^" + re.escape(L) + "$")).bounding_box()
            await pg.mouse.move(bx["x"] + bx["width"] / 2, bx["y"] + bx["height"] / 2); await pg.mouse.down()
            if not hold: await pg.mouse.up()
            await pg.wait_for_timeout(150)
        at = lambda L: pg.evaluate(f"document.getElementById('az-{L}').getBoundingClientRect().top")
        await touch("M"); top = await at("M")
        check("Touching M jumps straight to M", 0 <= top < 40, top)
        missing = [L for L in want if L not in heads and L != "#"]
        if missing:
            L = missing[0]; nxt = next((h for h in heads if h > L), heads[-1])
            await touch(L); top = await at(nxt)
            check(f"A greyed letter ({L}) goes to the next letter with leaflets ({nxt})", 0 <= top < 40, top)
        await touch("C", hold=True)
        check("Big letter shows while touching", await pg.locator("#azBubble").is_visible() and (await pg.locator("#azBubble").inner_text()) == "C")
        bx = await pg.locator("#azIdx span", has_text=re.compile("^S$")).bounding_box()
        await pg.mouse.move(bx["x"] - 60, bx["y"] + bx["height"] / 2, steps=6); await pg.wait_for_timeout(150)
        top = await at("S")
        check("Sliding down follows the finger, even drifting off the bar (C to S)", 0 <= top < 40, top)
        await pg.mouse.up(); await pg.wait_for_timeout(700)
        check("Big letter goes after letting go", await pg.locator("#azBubble").is_hidden())
        # a real finger slide (touch events, as on iPhone) from C to the last letter, bar must stay up throughout
        await pg.evaluate("document.getElementById('az-C').scrollIntoView()"); await pg.wait_for_timeout(200)
        cdp = await pg.context.new_cdp_session(pg)
        mid = lambda L: pg.evaluate(f"(()=>{{const r=document.querySelector('#azIdx [data-l={L}]').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}})()")
        last = want[-1]; fx, fy = await mid("C"); _, ly = await mid(last)
        await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": fx, "y": fy}]})
        seen, shown = [], True
        for k in range(1, 25):
            await cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": fx - (30 if k > 12 else 0), "y": fy + (ly - fy) * k / 24}]})
            await pg.wait_for_timeout(30)
            t, h = await pg.evaluate("[document.getElementById('azBubble').textContent, document.getElementById('azIdx').hidden]")
            seen.append(t); shown = shown and not h
        sy0 = await pg.evaluate("scrollY")
        await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}); await pg.wait_for_timeout(100)
        check("Finger slide runs through the letters to the end", seen[-1] == last and len(set(seen)) > 15, seen)
        check("Letter bar stays on screen for the whole slide", shown)
        check("The page doesn't drift after the finger lifts", await pg.evaluate("scrollY") == sy0)
        await pg.wait_for_timeout(600)
        check("Big letter goes by itself shortly after a finger slide", await pg.locator("#azBubble").is_hidden())
        await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": fx, "y": fy}]})
        await cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": fx, "y": fy + 60}]})
        await pg.wait_for_timeout(1500)
        check("Big letter doesn't stay up even if the finger rests on the bar", await pg.locator("#azBubble").is_hidden())
        await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}); await pg.wait_for_timeout(50)
        await pg.mouse.move(fx, fy); await pg.mouse.down(); await pg.wait_for_timeout(50)
        await pg.evaluate("scrollBy(0,-200)"); await pg.mouse.up(); await pg.wait_for_timeout(100)
        await pg.evaluate("scrollBy(0,150)"); await pg.wait_for_timeout(100)
        check("Big letter goes at once when the page is scrolled normally", await pg.locator("#azBubble").is_hidden())
        check("Pilot banner shows under the header", await pg.locator("#pilotBar").is_visible() and "pilot stage" in await pg.locator("#pilotTxt").inner_text())
        if DATA["pilot"].get("requireEmail"):
            check("Banner has no separate sign-up button (email is part of sign-up)", await pg.locator("#pilotSu").is_hidden())
        else:
            su = await pg.locator("#pilotSu").get_attribute("href")
            check("Banner sign-up button opens the sign-up form", await pg.locator("#pilotSu").is_visible() and su == DATA["pilot"]["surveyForm"], su)
        fburls = await pg.evaluate("FB_DEFAULT.filter(o=>!o.action).map(o=>fbUrl(o))")
        want_fb = ["Request a leaflet", "Report a leaflet problem", "Something isn't working", "General feedback or ideas"]
        import urllib.parse as up
        got = [up.parse_qs(up.urlparse(u).query).get("entry.649337013", [""])[0] for u in fburls]
        check("Each feedback option opens the new form with that option ticked", got == want_fb and all("1FAIpQLSdIMElrDE05" in u for u in fburls), fburls)
        check("No grey strip behind the letters while touching", await pg.evaluate("getComputedStyle(document.getElementById('azIdx')).backgroundColor") in ("rgba(0, 0, 0, 0)", "transparent"))
        nb = await pg.locator("#azIdx").bounding_box(); rb = await pg.locator("#list > li:not(.lh)").first.bounding_box()
        check("Letter bar doesn't overlap the leaflet cards", rb["x"] + rb["width"] <= nb["x"] + 2, (rb, nb))
        same = await pg.evaluate("(()=>{const a=document.querySelector('#list > li:not(.lh)'),y=scrollY;dispatchEvent(new Event('resize'));return a===document.querySelector('#list > li:not(.lh)')&&scrollY===y})()")
        check("Scrolling (address-bar resize) doesn't rebuild the list or move it", same)
        await pg.fill("#q", "kera"); await pg.wait_for_timeout(150)
        check("No letter headings or index while searching", await pg.locator("#list > li.lh").count() == 0 and await pg.locator("#azIdx").is_hidden())
        await pg.fill("#q", "")

        # ---------- cards look ----------
        radius = await pg.locator("#list > li:not(.lh)").first.evaluate("e=>getComputedStyle(e).borderRadius")
        gap = await pg.evaluate("(()=>{const r=[...document.querySelectorAll('#list > li:not(.lh)')];const a=r[0].getBoundingClientRect(),b=r[1].getBoundingClientRect();return b.top-a.bottom})()")
        check("Each leaflet is its own rounded card with a gap between", radius == "18px" and gap >= 8, (radius, gap))

        # ---------- stars on versions ----------
        g = pg.locator("#list > li.grp", has_text="Blepharitis")
        await g.scroll_into_view_if_needed()
        star = g.get_by_role("button", name="Add to favourites: Blepharitis (for parents)")
        check("Each version has its own star", await g.locator(".audstar").count() == await g.locator(".audbtn").count() >= 2)
        await star.click(); await pg.wait_for_timeout(150)
        favs = await pg.evaluate("JSON.parse(localStorage.getItem('lqr-favs')||'[]')")
        check("Star saves that version to Favourites", "m-blepharitis-for-parents" in favs, favs)
        g = pg.locator("#list > li.grp", has_text="Blepharitis")
        on = await g.get_by_role("button", name="Remove from favourites: Blepharitis (for parents)").get_attribute("aria-pressed")
        check("Its star shows as filled", on == "true")
        await pg.locator('#tabs .tab[data-k="fav"]').click(); await pg.wait_for_timeout(150)
        check("It appears in the Favourites tab", "Blepharitis (for parents)" in await pg.locator("#list .row .t").all_inner_texts())
        await pg.locator('#tabs .tab[data-k="all"]').click(); await pg.wait_for_timeout(150)
        await pg.locator("#list > li.grp", has_text="Blepharitis").get_by_role("button", name="Remove from favourites: Blepharitis (for parents)").click()
        check("Tapping again removes it", "m-blepharitis-for-parents" not in await pg.evaluate("JSON.parse(localStorage.getItem('lqr-favs')||'[]')"))
        b2 = pg.locator("#list > li.grp", has_text="Blepharitis").get_by_role("button", name="Show code: Blepharitis (teens and parents)")
        await b2.click(); await pg.wait_for_timeout(200)
        check("Version button still opens its own code", await pg.locator("#sTitle").inner_text() == "Blepharitis (teens and parents)")
        await pg.evaluate("hideCard()")

        # ---------- search ----------
        for q, first in [("kera", "Keratoconus"), ("keratoconous", "Keratoconus"), ("kc", "Keratoconus"), ("lazy eye", None)]:
            await pg.fill("#q", q); await pg.wait_for_timeout(120)
            t = await pg.locator("#list .row .t").all_inner_texts()
            check(f"Search '{q}'" + (f" puts {first} first" if first else " finds amblyopia"),
                  (t and t[0] == first) if first else any("Amblyopia" in x for x in t), t[:3])
        await pg.fill("#q", "zzqxw"); await pg.wait_for_timeout(120)
        check("A search with no results offers 'Request this leaflet'", await pg.locator("#list .reqlink").is_visible())
        await pg.fill("#q", "")

        # ---------- tabs, filter ----------
        ys = await pg.locator("#tabs .tab").evaluate_all("a=>a.map(x=>Math.round(x.getBoundingClientRect().top))")
        check("Tabs on two rows of three", len(ys) == 6 and len(set(ys)) == 2, ys)
        await pg.locator('#tabs .tab[data-k="surgery"]').click(); await pg.wait_for_timeout(150)
        kinds = await pg.evaluate("[...document.querySelectorAll('#list > li:not(.lh) .row .t')].length")
        want = sum(1 for l in LEAF if l["kind"] == "surgery")
        check("Surgery tab shows surgery leaflets", 0 < kinds <= want, (kinds, want))
        await pg.locator('#tabs .tab[data-k="all"]').click()
        await pg.click("#specBtn"); await pg.locator("#specGrid .specopt", has_text="Paediatrics").first.click()
        await pg.keyboard.press("Escape"); await pg.wait_for_timeout(200)
        t = await pg.locator("#list .row .t").all_inner_texts()
        check("Paediatrics filter includes the pre-dilation drops and the red reflex",
              "Cyclopentolate eye drops for pre-dilation" in t and "The red reflex" in t)
        await pg.click("#specClear")
        for f, should in [("Vitreoretinal", True), ("Cataract", True), ("Cornea", False)]:
            await pg.click("#specBtn"); await pg.locator("#specGrid .specopt", has_text=f).first.click()
            await pg.keyboard.press("Escape"); await pg.wait_for_timeout(150)
            has = "Endophthalmitis" in await pg.locator("#list .row .t").all_inner_texts()
            check(f"Endophthalmitis {'under' if should else 'not under'} {f}", has == should)
            await pg.click("#specClear")
        check("Tab renamed 'Treatments'", (await pg.locator('#tabs .tab[data-k="medicines"]').inner_text()).strip() == "Treatments")
        check("Hospital passport removed", not any("passport" in l["title"].lower() for l in LEAF))

        # ---------- recent, text size, sideways scroll ----------
        for i in ["m-keratoconus", "m-corneal-cross-linking", "m-microbial-keratitis", "m-chalazion", "m-blepharitis"]:
            await pg.evaluate("id=>{openCard(byId()[id]);hideCard()}", i)
        ys = await pg.locator("#recent .chip").evaluate_all("a=>a.map(x=>x.offsetTop)")
        check("Recent: newest first, at most two lines", (await pg.locator("#recent .chip span").first.inner_text()) == "Blepharitis" and len(set(ys)) <= 2, ys)
        for s in (0, 2):
            await pg.click("#aaBtn"); await pg.locator("#aaSeg button").nth(s).click(); await pg.wait_for_timeout(150)
            wide = await pg.evaluate("document.documentElement.scrollWidth>innerWidth")
            check(f"Nothing scrolls sideways at text size {['A','A+','A++'][s]}", not wide)
        await pg.click("#aaBtn"); await pg.locator("#aaSeg button").nth(0).click()
        check("No page errors", not errs, errs)
        check("Pilot off: nothing sent to GoatCounter", not gc, gc)
        await c.close()

        # ---------- pilot switched on (the real leaflets.json) ----------
        c, pg, errs, gc = await page(pilot=True)
        code = DATA.get("statsCode", "")
        if code:
            check("Pilot: sign-up screen shows on first open", await pg.locator("#pilotSheet").is_visible())
            check("Pilot: nothing sent before sign-up", not gc, gc)
            if DATA["pilot"].get("requireEmail"):
                check("Pilot: sign-up asks for NHS email, with accept-and-continue and opt-out wording", await pg.locator("#pEmail").is_visible() and "opt out" in (await pg.locator("#pPriv").inner_text()) and (await pg.locator("#pSave").inner_text()).strip() == "Accept and continue" and await pg.locator("#pSurvey").is_hidden())
            await pg.select_option("#pRoleSel", "Consultant")
            await pg.locator("#pArea .pchip", has_text="Cornea").click()
            await pg.locator("#pArea .pchip", has_text="Cataract").click()
            if DATA["pilot"].get("requireEmail"):
                check("Pilot: can't close sign-up without an email", await pg.locator("#pClose").is_hidden() and await pg.locator("#pSave").is_disabled())
                await pg.fill("#pEmail", "someone@gmail.com")
                check("Pilot: a non-NHS email is refused", await pg.locator("#pSave").is_disabled() and "nhs" in (await pg.locator("#pNeed").inner_text()).lower())
                await pg.fill("#pEmail", "A.Tester@moorfields.nhs.uk")
                check("Pilot: an NHS trust email is accepted", await pg.locator("#pSave").is_enabled())
            await pg.click("#pSave"); await pg.wait_for_timeout(600)
            if DATA["pilot"].get("requireEmail"):
                f = DATA["pilot"]["emailForm"]; body = up.parse_qs(posted[-1]) if posted else {}
                check("Pilot: email sent once to the sign-up form, with consent", len(posted) == 1 and body.get(f["email"]) == ["a.tester@moorfields.nhs.uk"]
                      and body.get(f["consent"]) == [f["consentValue"]], posted)
                check("Pilot: banner's separate sign-up button is hidden", await pg.locator("#pilotSu").is_hidden())
            check("Pilot: sign-up screen closes after saving", await pg.locator("#pilotSheet").is_hidden())
            await pg.locator("#list li:not(.lh) .rowmain, #list li:not(.lh)").first.click(); await pg.wait_for_timeout(800)
            hosts = {u.split("/")[2] for u in gc}
            paths = [up.unquote(up.parse_qs(up.urlparse(u).query).get("p", [""])[0]) for u in gc]
            check("Pilot: counts go to " + code + ".goatcounter.com", hosts == {code + ".goatcounter.com"}, hosts)
            check("Pilot: sign-up, open and QR code counted with role and areas",
                  any(x.startswith("signup/consultant/cornea") for x in paths) and any(x.startswith("open/consultant/") for x in paths)
                  and any(x.startswith("code/consultant/cornea-and-external-eye+cataract/") for x in paths), paths)
            check("Pilot: counts carry no email or search words", not any("@" in up.unquote(u) or "tester" in u.lower() for u in gc))
            n_post, n_gc = len(posted), len(gc)
            await pg.reload(); await pg.wait_for_timeout(1200)
            check("Pilot: asked only once (reopening doesn't ask again)", await pg.locator("#pilotSheet").is_hidden() and await pg.locator("#list li").count() > 100)
            check("Pilot: email not sent a second time on reopening", len(posted) == n_post, posted)
            await pg.evaluate("localStorage.setItem('lqr-pilot-round', JSON.stringify(Pilot.profile() && 'pilot-2026-12'))")
            await pg.reload(); await pg.wait_for_timeout(1000)
            check("Pilot: still signed up after reopening again", await pg.locator("#pilotSheet").is_hidden())
            check("Pilot: no page errors", not errs, errs)
        await c.close()

        # ---------- welcome cards ----------
        c, pg, errs, gc = await page(seen=False)
        check("Welcome cards show on first open", await pg.locator("#tour").is_visible())
        await pg.click("#tourSkip")
        await pg.reload(); await pg.wait_for_timeout(500)
        check("…and not again after Skip", await pg.locator("#tour").is_hidden())
        await c.close()

        # ---------- dark mode still readable ----------
        c, pg, errs, gc = await page(color_scheme="dark")
        bg = await pg.evaluate("getComputedStyle(document.body).backgroundColor")
        card = await pg.locator("#list > li:not(.lh)").first.evaluate("e=>getComputedStyle(e).backgroundColor")
        check("Dark mode: dark page with cards that stand out", bg != card and bg.startswith("rgb(") and int(re.findall(r"\d+", bg)[0]) < 60, (bg, card))
        await c.close()

        # ---------- offline ----------
        c, pg, errs, gc = await page(sw="allow")
        await pg.evaluate("navigator.serviceWorker.ready.then(()=>1)")
        for _ in range(80):
            if any(k.startswith("leaflet-qr-") for k in await pg.evaluate("caches.keys()")):
                break
            await pg.wait_for_timeout(100)
        await pg.reload(); await pg.wait_for_timeout(600)
        await c.set_offline(True)
        srv.terminate(); srv.wait()
        p2 = await c.new_page()
        await p2.goto(URL); await p2.wait_for_timeout(800)
        n = await p2.locator("#list > li:not(.lh)").count()
        await p2.evaluate("openCard(byId()['m-keratoconus'])")
        got = decode(await p2.locator("#sQr").screenshot())
        check("Offline: app opens and shows a working code", n > 100 and got == next(l["url"] for l in LEAF if l["id"] == "m-keratoconus"), (n, got))
        keys = await p2.evaluate("caches.keys()")
        check("Offline copy only uses its own 'leaflet-qr-' cache", keys and all(k.startswith("leaflet-qr-") for k in keys), keys)
        await c.close()
        await b.close()
    print(f"\n{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


asyncio.run(main())
