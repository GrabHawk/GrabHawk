"""Does the real work in every section, with a real video, before a release goes out: a download, conversions, a scan, a watermark, subtitles
from real speech burned into a new video, and clips (the sample, and a video the app has to listen to itself).
windows_check.py runs it inside the built app on Windows; on Linux and Mac it can be run by hand against a started app:
    python tests/real_files.py http://127.0.0.1:PORT/       (needs playwright and Chrome)

js(code) runs code in the app's page and gives back its value; check(name, ok, more) notes a result."""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
TALK = os.path.join(HERE, "..", "app", "clipping", "engine", "studio", "sample", "talk.mp4")
LINK = "https://raw.githubusercontent.com/GrabHawk/GrabHawk/main/app/clipping/engine/studio/sample/talk.mp4"


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", path],
                       capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    s = d.get("streams") or []
    v = next((x for x in s if x["codec_type"] == "video"), {})
    return {"kinds": sorted({x["codec_type"] for x in s}), "size": [v.get("width"), v.get("height")],
            "secs": round(float((d.get("format") or {}).get("duration") or 0), 1)}


def run(js, check, folder):
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    talk = os.path.join(folder, "real talk.mp4")
    shutil.copyfile(TALK, talk)

    def call(name, **body):
        return json.loads(js(f"api({json.dumps(name)},{json.dumps(body)}).then(r=>JSON.stringify(r||{{}}),e=>JSON.stringify({{error:e.message}}))"))

    def files():
        return {f for f in os.listdir(folder)}

    def wait(secs):
        """Until nothing is being worked on. Gives back the tasks."""
        t0, tasks = time.time(), []
        while time.time() - t0 < secs:
            time.sleep(1.5)
            tasks = json.loads(js("api('state').then(s=>JSON.stringify(s.tasks.map(t=>({id:t.id,status:t.status,detail:t.detail}))),()=>'[]')") or "[]")
            if tasks and all(t["status"] in ("Done", "Error", "Cancelled") for t in tasks):
                break
        return tasks

    def section(name, work):
        before = files()
        try:
            work(before)
        except Exception as ex:  # noqa: BLE001 - said, and it fails
            check(name, False, f"{type(ex).__name__}: {str(ex)[:300]}")

    def download(before):
        r = call("add", urls=[LINK], opts={"mode": "video", "folder": folder, "quality": "Best"}, start=True)
        t = wait(180)
        new = [f for f in files() - before if f.endswith(".mp4")]
        i = probe(os.path.join(folder, new[0])) if new else {}
        check("Download: a real video is saved", i.get("kinds") == ["audio", "video"] and i["secs"] > 40, f"{new} {i} {r if not new else ''} {t[-1:] if not new else ''}")

    def convert(before):
        for fmt, want in (("MP3", ["audio"]), ("GIF", ["video"]), ("MKV", ["audio", "video"])):
            r = call("convert_add", items=[{"path": talk, "opts": {"fmt": fmt, "folder": folder}}])
            t = wait(240)
            new = [f for f in files() - before if f.lower().endswith("." + fmt.lower())]
            i = probe(os.path.join(folder, new[0])) if new else {}
            check(f"Convert: video to {fmt}", i.get("kinds") == want, f"{new} {i} {(r, t[-1:]) if not new else ''}")

    def tools(before):
        from PIL import Image, ImageDraw, ImageFont
        page = Image.new("RGB", (1240, 1754), "white")
        font = ImageFont.truetype(os.path.join(HERE, "..", "app", "clipping", "engine", "studio", "fonts", "Poppins-ExtraBold.ttf"), 44)
        ImageDraw.Draw(page).multiline_text((120, 160), "Rent agreement for the shop\nMonthly rent is 45000 rupees\nSigned on 12 March", font=font, fill="black", spacing=30)
        scan, photo = os.path.join(folder, "scan.pdf"), os.path.join(folder, "photo.jpg")
        page.save(scan, "PDF", resolution=150)
        Image.new("RGB", (1200, 800), (40, 90, 140)).save(photo, quality=95)

        def tool(name, ending, **more):
            old = files()
            r = call("tool", tool=name, folder=folder, **more)
            t = wait(300)
            new = [f for f in files() - old if f.endswith(ending)]
            return (os.path.join(folder, new[0]) if new else ""), (r, t[-1:])
        if call("ocr").get("ready"):
            f, why = tool("scan_text", ".txt", files=[scan], lang="eng", txt=True)
            text = open(f, encoding="utf-8").read() if f else ""
            check("Tools: a scanned PDF is read", "45000" in text and "agreement" in text, repr(text[:120]) if f else why)
            f, why = tool("scan_text", ".pdf", files=[scan], lang="eng")
            check("Tools: a scan becomes a PDF with words in it", f and os.path.getsize(f) > 3000, why)
        else:
            print("     (Tesseract is not on this computer: reading scans is not tested)")
        f, why = tool("watermark", ".jpg", files=[photo], text="@grabhawk", spot="br", see="60")
        dots = len(Image.open(f).convert("RGB").crop((600, 500, 1200, 800)).resize((120, 60)).getcolors(9000)) if f else 0
        check("Tools: a watermark on a photo", dots > 20, dots if f else why)
        f, why = tool("watermark", ".mp4", files=[talk], text="@grabhawk", spot="tile", see="30", level="Small")
        i = probe(f) if f else {}
        check("Tools: a watermark on a video", i.get("kinds") == ["audio", "video"] and i["size"] == [1280, 720] and i["secs"] > 40, i or why)

    def subtitles(before):
        e = call("sub_engine")
        check("Subtitles: the speech engine comes with the app", e.get("installed"), "")
        r = call("sub_transcribe", path=talk, opts={"language": "auto", "task": "transcribe", "model": "base", "words": 5})
        wait(600)
        got = call("sub_result", id=r.get("id"))
        text = " ".join(s["text"] for s in got.get("segments", []))
        check("Subtitles: the words are heard right", "stop watching" in text and "nobody watched it" in text, f"{len(got.get('segments', []))} captions: {text[:160]}")
        b = call("sub_burn", path=talk, segments=got.get("segments", []), style={"font": "Poppins", "size": 6, "pos": "bottom"},
                 opts={"fmt": "MP4", "quality": "Balanced", "speed": "Fast"}, folder=folder)
        t = wait(400)
        new = [f for f in files() - before if f.endswith(".mp4")]
        i = probe(os.path.join(folder, new[0])) if new else {}
        check("Subtitles: the video with captions is made", i.get("kinds") == ["audio", "video"] and i["secs"] > 40, f"{new} {i} {(b, t[-1:]) if not new else ''}")

    def clips(_before):
        base = ""
        for _ in range(40):
            base = (call("clipping") or {}).get("url") or ""
            if base.startswith("http"):
                break
            time.sleep(1)
        base = "/".join(base.split("/")[:3])

        def studio(path, data=None, kind="application/json"):
            q = urllib.request.Request(base + path, data=data, headers={"Content-Type": kind, "Origin": base})
            with urllib.request.urlopen(q, timeout=60) as a:
                return json.load(a)

        def finish(jid, secs):
            t0 = time.time()
            while time.time() - t0 < secs:
                j = studio("/api/jobs/" + jid)
                if j["status"] in ("done", "error") and all(c["status"] in ("done", "error") for c in j["clips"]):
                    return j, round(time.time() - t0)
                time.sleep(2)
            return j, secs

        j, secs = finish(studio("/api/sample", b"{}")["id"], 240)
        check("Clips: the sample gives two finished clips", len(j["clips"]) == 2 and all(c["status"] == "done" for c in j["clips"]),
              f"{secs} s, {j.get('error') or [c.get('error') or c['title'] for c in j['clips']]}")
        mark = uuid.uuid4().hex
        with open(talk, "rb") as f:
            film = f.read()
        body = (f'--{mark}\r\nContent-Disposition: form-data; name="options"\r\n\r\n{{"max_clips":2,"min_len":10,"max_len":25}}\r\n--{mark}\r\n'
                f'Content-Disposition: form-data; name="file"; filename="real talk.mp4"\r\nContent-Type: video/mp4\r\n\r\n').encode() + film + f"\r\n--{mark}--\r\n".encode()
        j, secs = finish(studio("/api/upload", body, "multipart/form-data; boundary=" + mark)["id"], 900)
        ok = [c for c in j["clips"] if c["status"] == "done"]
        check("Clips: a video is listened to and its moments are found without an AI", ok and all(c["title"] and c["hook"] for c in ok),
              f"{secs} s, {j.get('error') or [(c.get('error') or c['title'], c['score'], c.get('layout')) for c in j['clips']]}")

    section("Download", download)
    section("Convert", convert)
    section("Tools", tools)
    section("Subtitles", subtitles)
    section("Clips", clips)
    shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    res = []

    def say(name, ok, more=""):
        res.append(bool(ok))
        print(("PASS " if ok else "FAIL ") + name + (f" ({more})" if more != "" else ""), flush=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome")
        pg = b.new_page()
        pg.goto(sys.argv[1])
        pg.wait_for_timeout(2500)
        run(pg.evaluate, say, os.path.join(sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser("~"), "GrabHawk real files"))
        b.close()
    print(f"{res.count(True)}/{len(res)} passed")
    sys.exit(0 if all(res) else 1)
