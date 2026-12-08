"""One-off check: every leaflet link opens a PDF, and the PDF's text matches the leaflet's title."""
import json, re, subprocess, sys, tempfile, os, urllib.request
STOP = set("a an and the of for in on to your you with after before or by at from is are be how what about care our".split())
AUD = re.compile(r"\((for parents|ages 8.12( and teens)?|teens( and parents)?|easy read|adult)\)", re.I)
def words(t):
    t = AUD.sub(" ", t.lower()).replace("&", " ")
    return [w for w in re.findall(r"[a-z0-9]+", t) if w not in STOP and len(w) > 2]
data = json.load(open("leaflets.json"))
rows, bad = [], 0
for l in data["leaflets"]:
    url, title = l["url"], l["title"]
    status, kind, score, note = "", "", 0.0, ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (EyeLeaflets link check)"})
        with urllib.request.urlopen(req, timeout=40) as r:
            body = r.read(); status = str(r.status); kind = r.headers.get("Content-Type", "")
        first = ""
        if not body.startswith(b"%PDF"):
            page = body.decode("utf-8", "ignore")
            heads = " ".join(re.findall(r"<(?:title|h1)[^>]*>(.*?)</(?:title|h1)>", page, re.S | re.I)).lower()
            heads = re.sub(r"<[^>]+>|&[a-z#0-9]+;", " ", heads); heads = re.sub(r"\s+", " ", heads)
            w = words(title); found = [x for x in w if x in heads or x.rstrip("s") in heads]
            score = len(found) / len(w) if w else 1.0
            if score < 0.6: note = "WEB PAGE HEADING DIFFERS: " + heads[:120]
            else: print("     web page heading: " + heads.strip()[:120], flush=True)
        if body.startswith(b"%PDF"):
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
                f.write(body); fn = f.name
            text = subprocess.run(["pdftotext", "-l", "3", fn, "-"], capture_output=True, text=True).stdout.lower()
            os.unlink(fn)
            text = re.sub(r"\s+", " ", text)
            w = words(title)
            found = [x for x in w if x in text or x.rstrip("s") in text]
            score = len(found) / len(w) if w else 1.0
            if not text.strip(): note = "PDF HAS NO TEXT (scanned?)"
            elif score < 0.6: note = "TITLE WORDS MISSING: " + ", ".join(x for x in w if x not in found)
            first = text.strip()[:110]
    except Exception as e:
        note = "LINK FAILED: " + str(e)[:120]; first = ""
    ok = not note
    bad += not ok
    rows.append((ok, l["id"], title, status, round(score, 2), note, first if not ok else ""))
    print(("OK   " if ok else "CHECK ") + f"{title} | {status} | match {score:.2f} | {note} | {first if not ok else ''}", flush=True)
print(f"\nSUMMARY: {len(rows)} leaflets, {len(rows)-bad} fine, {bad} to look at")
