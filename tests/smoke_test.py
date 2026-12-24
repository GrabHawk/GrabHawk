"""End-to-end checks with real FFmpeg: thumbnails, the clip studio starting inside GrabHawk, a convert.
Needs FFmpeg on PATH. Run: python tests/smoke_test.py ."""
import os, tempfile, sys, json, time, threading, urllib.parse, urllib.request, http.client
home = tempfile.mkdtemp(); os.environ["HOME"] = os.environ["USERPROFILE"] = home; os.environ["GRABCLIP_FETCH_MODEL"] = "0"   # no 480 MB download in tests
APP = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "app")); sys.path.insert(0, APP); os.chdir(APP)
import grabhawk as og
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 0), og.Handler); og.PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
og.engine.start()
import subprocess
src = os.path.join(home, "src.mp4")
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", "-f", "lavfi", "-i", "sine=frequency=440",
                "-t", "20", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", src], check=True)
out = os.path.join(home, "out"); os.makedirs(out)
og.engine.settings["folder"] = out
H = {"Host": f"127.0.0.1:{og.PORT}", "Cookie": f"og_session={og.SESSION}", "X-Token": og.TOKEN, "Content-Type": "application/json"}
def req(m, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", og.PORT, timeout=60)
    c.request(m, path, body=json.dumps(body) if body is not None else None, headers=H); r = c.getresponse(); d = r.read()
    return r.status, r.getheader("Content-Type"), d
RES = []
ok = lambda c, m: (RES.append(bool(c)), print(("PASS " if c else "FAIL ") + m))
# 1 local thumb
th = og.engine.local_thumb(src); ok(th.startswith("og:"), f"local_thumb -> {th}")
st, ct, d = req("GET", f"/api/lthumb?id={th[3:]}"); ok(st == 200 and ct == "image/jpeg" and d[:2] == b"\xff\xd8", f"lthumb served {st} {ct} {len(d)}B")
for bad in ["../../etc/passwd", "zz", "A"*24, th[3:] + "x"]:
    st, _, _ = req("GET", f"/api/lthumb?id={bad}"); ok(st == 404, f"bad id rejected {bad[:12]} -> {st}")
H2 = dict(H); H2.pop("Cookie")
c = http.client.HTTPConnection("127.0.0.1", og.PORT); c.request("GET", f"/api/lthumb?id={th[3:]}", headers=H2); ok(c.getresponse().status == 401, "lthumb needs cookie")
# 2 media_info thumb
og.EXTRA_FORBIDDEN = getattr(og, "EXTRA_FORBIDDEN", ())
st, _, d = req("POST", "/api/media_info", {"path": src}); j = json.loads(d); ok(st == 200 and j.get("thumb") == th, f"media_info thumb {st} {j.get('thumb')}")
# 4 the clip studio, started by GrabHawk, framed by its page only
import clipping
clipping.start(home, os.path.join(home, "models"), f"http://127.0.0.1:{og.PORT}", og.media.tool("ffmpeg"), print)
for _ in range(120):
    if clipping.state["ready"] or clipping.state["error"]: break
    time.sleep(0.5)
st, _, d = req("POST", "/api/clipping", {}); cj = json.loads(d)
ok(st == 200 and cj.get("ready") and cj.get("url", "").startswith("http://127.0.0.1:"), f"clip studio is up {cj}")
r_ = urllib.request.urlopen(cj["url"]); csp_ = r_.headers.get("content-security-policy", "")
ok(r_.status == 200 and f"frame-ancestors http://127.0.0.1:{og.PORT}" in csp_ and not r_.headers.get("x-frame-options"), "only GrabHawk's page may frame the clip studio")
stj = json.loads(urllib.request.urlopen(clipping.url("/api/status")).read())
ok(stj.get("accounts") is False and stj["links"].get("earn") == "" and stj.get("update") is None, "one person, no Earn, no update notices")
try:
    urllib.request.urlopen(clipping.url("/earn")); ok(False, "Earn page is gone")
except urllib.error.HTTPError as e_:
    ok(e_.code == 404, f"Earn page is gone ({e_.code})")
_c = http.client.HTTPConnection("127.0.0.1", og.PORT, timeout=30); _c.request("GET", "/", headers=H); _r = _c.getresponse(); _r.read()
_fs = [p.strip() for p in (_r.getheader("Content-Security-Policy") or "").split(";") if p.strip().startswith("frame-src")]
ok(bool(_fs) and f"http://127.0.0.1:{clipping.state['port']}" in _fs[0].split(), "GrabHawk's page may show the clip studio")
# 5 convert task thumb
og.engine.add_convert([src], {"fmt": "MP3"}); time.sleep(3); ct_ = [x for x in og.engine.tasks if x.job == "convert"][-1]
ok(ct_.thumb.startswith("og:"), f"convert thumb {ct_.thumb}"); ok(ct_.to_dict()["post"] is None, "no post kit on converts")
for _ in range(60):
    if ct_.status in ("Done", "Error", "Cancelled"): break
    time.sleep(0.5)
ok(ct_.status == "Done" and ct_.files and ct_.files[0].endswith(".mp3"), f"convert to MP3 {ct_.status}")
# 5b every file with its own options, the quick tools, and the caption looks
from core import media as og_media
from convert import tools as og_tools
def og_wait(n):
    ts = og.engine.tasks[-n:]
    for _ in range(160):
        if all(x.status in ("Done", "Error", "Cancelled") for x in ts): break
        time.sleep(0.25)
    return ts
og.engine.add_convert_items([{"path": src, "opts": {"fmt": "MP4", "start": 0.2, "end": 1.2, "rotate": 90, "volume": 50}}, {"path": src, "opts": {"fmt": "MP3", "mono": True}}])
a_, b_ = og_wait(2); ok(a_.status == b_.status == "Done" and 0.8 < og_media.probe(a_.files[0])["duration"] < 1.5, f"two files with their own options ({a_.detail}, {b_.detail})")
og.engine.add_tool({"tool": "join_videos", "files": [src, a_.files[0]]}); j_ = og_wait(1)[0]; ok(j_.status == "Done", f"join videos ({j_.detail})")
og.engine.add_tool({"tool": "zip", "files": [src, b_.files[0]]}); z_ = og_wait(1)[0]; ok(z_.status == "Done" and z_.files[0].endswith(".zip"), f"make a ZIP ({z_.detail})")
ok(og_tools.parse_pages("1-2, 4, 6-", 7) == [0, 1, 3, 5, 6], "PDF pages like 1-2, 4, 6-")
for bad_ in ("file:///etc/passwd", "http://127.0.0.1/", "javascript:alert(1)"):
    try: og.engine.add_tool({"tool": "web_pdf", "url": bad_}); ok(False, f"website tool took {bad_}")
    except Exception: ok(True, f"website tool refuses {bad_}")
sg_ = [{"start": 0, "end": 1, "text": "like this", "words": [{"w": "like", "s": 0, "e": .5}, {"w": "this", "s": .5, "e": 1}]}]
ok(all("Dialogue" in og_media.build_ass(sg_, {"style": k_, "fx": f_, "font": "Bangers"}, 720, 1280) for k_ in og_media.STYLES for f_ in og_media.EFFECTS), "every caption look can be drawn")
ok(all(og_media.font_file(n_) for n_ in og_media.OWN_FONTS), "every caption font is there")
# 6 page served with the new modal
st, _, d = req("GET", "/"); s = d.decode(); ok(st == 200 and 'id="ck_frame"' in s and "st_url" not in s, "page has the clip studio frame")
st, _, d = req("POST", "/api/lang_pack", {"code": "hi"}); 
try: j = json.loads(d); ok("po.go" in json.dumps(j, ensure_ascii=False), f"hi pack has new keys ({st})")
except Exception as e: print("lang_pack check skipped", st, d[:200])
# 7 speech helpers (no model needed)
from subtitles import roman as og_roman, speech as og_speech
from posting import hashtags as og_hashtags
r = og_roman.words([{"w": "\u06cc\u0627\u0631", "s": 0, "e": 0.4}, {"w": "bro", "s": 0.4, "e": 0.8}])
ok(r[0]["w"].isascii() and r[0]["w"] and r[1]["w"] == "bro" and r[0]["s"] == 0, f"Urdu captions in Roman letters: {r[0]['w']!r}")
import numpy as np
seg = (np.sin(np.arange(16000 * 3) / 5) * 0.3).astype(np.float32)
sp = og_speech._spread("ye ye ye ye ye ye ye ye", seg, 0)
ok(len(sp) <= 3 and all(w["e"] > w["s"] for w in sp), f"repeat loop cut and words timed ({len(sp)} words)")
r = og_roman.to_roman("میں نے پاکستان میں محنت کیا اور لوگ کامیاب ہوئے")
ok(r == "main ne Pakistan mein mehnat kiya aur log kamyab hue", f"everyday Roman spelling: {r}")
ok(og_speech.best_for("ur") in ("turbo", "small") and og_speech.best_for("en") == "base" and og_speech.best_for("ur", "translate") == "base", "Urdu gets the strong speech model")
ok(og_speech.status("/nonexistent") == {"en": False, "tiny": False, "base": False, "small": False, "turbo": False}, "model status without models")
ok(og_hashtags.to_tag("don't") == "#Dont", "contraction hashtag")
# 9 one AI key for the whole app: "Another language" asks for the clip studio's key
st, _, d = req("POST", "/api/lang_make", {"name": "Klingon"}); ok("Clip settings" in json.loads(d).get("msg", ""), "making a language points to Clips > Clip settings > AI")
_c = http.client.HTTPConnection("127.0.0.1", og.PORT, timeout=30); _c.request("GET", "/", headers=H); _pg = _c.getresponse().read().decode()
ok('id="ck_settings"' in _pg and 'id="so_card"' not in _pg and 'id="as_prov"' not in _pg and 'id="postm"' not in _pg, "Settings: one Clip settings button, no second AI or accounts card")
ok("GrabHawk" in _pg, "GrabHawk's page")
# 10 loops, clear reasons, history without files, clip studio words
class _Ear:      # a stand-in for the speech model: remembers what it was given
    loud, langs = [], ["en", "ur", "ur"]
    def create_stream(self): return self
    def set_option(self, *_a): pass
    def accept_waveform(self, _r, x): self.loud.append((x.dtype.kind, float(abs(x).max())))
    def decode_stream(self, _s): self.result = type("R", (), {"text": "haan ji", "lang": self.langs.pop(0) if self.langs else ""})()
_keep = og_speech._recognizer, og_speech.ensure
og_speech._recognizer, og_speech.ensure = (lambda *_a: _Ear()), (lambda *_a: None)
_i16 = (np.sin(np.arange(16000 * 120) / 5) * 9000).astype(np.int16)
ok(og_speech.detect_language("", _i16) == "ur", "an English opening does not decide the language of an Urdu recording")
_wd, _ = og_speech.listen(_i16, "ur", "transcribe", "turbo", "")
ok(_wd and all(k == "f" and v <= 1 for k, v in _Ear.loud), "the speech model always gets sound between -1 and 1")
og_speech._recognizer, og_speech.ensure = _keep
ok(og_speech.calm("a b " * 12 + "c") == "a b c" and og_speech.calm("ghar chalo " * 3).split() == ["ghar", "chalo"] * 3, "a phrase written twelve times is written once, a chorus stays")
from core import media as og_media
ok("memory" in og_media.why("x: Cannot allocate memory") and "memory" in og_media.why("", -9) and "damaged" in og_media.why("moov atom not found") and og_media.why("odd words") == "odd words", "FFmpeg's reasons in plain words")
_g = og_media.build_convert("ffmpeg", "a.mp4", "a.gif", og_media.clean_convert_opts({"fmt": "GIF"}), {"duration": 90})
ok(_g.count("-i") == 2 and _g.count("60") == 2, "a GIF opens its file twice, so a minute of video fits in memory")
with og.engine.lock:
    og.engine.history = [{"time": "2026-01-01 10:00", "file": "/nowhere/a.mp4", "title": "a"}, {"time": "2026-01-01 09:00", "file": __file__, "title": "b"}]
st, _, d = req("POST", "/api/history_gone", {}); ok(json.loads(d)["files"] == ["/nowhere/a.mp4"], "history knows which files are gone")
st, _, d = req("GET", "/api/state"); _s = json.loads(d); st, _, d = req("GET", "/api/state?h=" + urllib.parse.quote(_s["hsig"])); ok(len(_s["history"]) == 2 and json.loads(d)["history"] is None, "the history is only sent when it changed")
st, _, d = req("POST", "/api/history_forget", {"time": "2026-01-01 10:00", "file": "/nowhere/a.mp4"}); st, _, d = req("GET", "/api/state?h=" + urllib.parse.quote(_s["hsig"])); ok(len(json.loads(d)["history"]) == 1, "one line can be taken off the history")
st, _, d = req("POST", "/api/history_undo", {}); ok(json.loads(d)["back"] == 1 and og.engine.history[0]["file"] == "/nowhere/a.mp4", "and put back where it was")
st, _, d = req("POST", "/api/history_forget_gone", {}); _n = [h["title"] for h in og.engine.history]; req("POST", "/api/history_undo", {})
ok(json.loads(d)["removed"] == 1 and _n == ["b"] and [h["title"] for h in og.engine.history] == ["a", "b"], "all missing files off the list at once, and back")
import tempfile as _tf
from core import app as _app
_fe = lambda t: _app.friendly_error(t)[0]
ok("cannot be reached" in _fe("[WinError 3] The system cannot find the path specified: 'E:\\\\Videos'") and "4 GB" in _fe("[Errno 27] File too large") and "too long" in _fe("[Errno 36] File name too long: 'x'")
   and "did not let" in _fe("[WinError 32] used by another process") and "drive is full" in _fe("[Errno 28] No space left on device"), "an unplugged drive, FAT32 and long names are explained")
_two = []                                                                       # the same name from two folders, at the same time
for _n in "ab":
    _p2 = os.path.join(_tf.mkdtemp(), "same.mp4"); __import__("shutil").copy(src, _p2); _two.append(_p2)
_o2 = _tf.mkdtemp(); og.engine.settings["parallel"] = 3
og.engine.add_convert_items([{"path": p, "opts": {"fmt": "MP4", "end": 6, "same_folder": False, "folder": _o2}} for p in _two])
_t2 = og.engine.tasks[-2:]; time.sleep(0.6); og.engine._sig = None; og.engine.persist(); _q = json.load(open(_app.QUEUE_FILE, encoding="utf-8"))
for _i in range(240):
    if all(x.status in ("Done", "Error") for x in _t2): break
    time.sleep(0.25)
ok(all(x.status == "Done" for x in _t2) and sorted(os.listdir(_o2)) == ["same (converted) (2).mp4", "same (converted).mp4"], f"two jobs with the same name never write into one file ({sorted(os.listdir(_o2))})")
_app.save_json(_app.QUEUE_FILE, _q); _w3 = [x for x in type(og.engine)().tasks if x.job == "convert" and x.status == "Waiting"]
ok(len([x for x in _q if x.get("again") == "convert"]) == 2 and len(_w3) == 2 and _w3[0].opts["fmt"] == "MP4" and _w3[0].opts["folder"] == _o2 and _w3[0].opts["conv"]["end"] == 6, "conversions that were waiting are still there after a restart")
og.engine._sig = None; og.engine.settings["parallel"] = 2
_e4 = type(og.engine)(); _e4.tasks = []                                       # an engine that does not run: what waits in it is only written down
_e4.add_tool({"tool": "join_videos", "files": _two, "folder": _o2}); _e4.add_burn(_two[0], [{"start": 0, "end": 1, "text": "Hi"}], {}, {"fmt": "MKV"}, _o2, {"speed": 2}); _e4.add_tool({"tool": "watermark", "files": [_two[1]], "text": "Me", "folder": _o2})
_e4._sig = None; _e4.persist(); _w4 = [x for x in type(og.engine)().tasks if x.job in ("tool", "burn")]
ok([x.job for x in _w4] == ["tool", "burn", "tool"] and all(x.status == "Waiting" and x.opts["folder"] == _o2 for x in _w4) and _w4[0].opts["tool"]["files"] == _two and _w4[1].opts["burn"]["segments"][0]["text"] == "Hi"
   and _w4[1].opts["burn"]["edit"]["speed"] == 2 and _w4[1].opts["burn"]["opts"]["fmt"] == "MKV" and _w4[2].opts["tool"]["text"] == "Me", "tools and caption videos are still there after a restart")
og.engine._sig = None
req("POST", "/api/hold", {"on": True}); og.engine.add_convert_items([{"path": src, "opts": {"fmt": f, "end": 1, "same_folder": False, "folder": _o2}} for f in ("MP3", "WAV", "FLAC")]); _h3 = og.engine.tasks[-3:]; time.sleep(1)
_still = [x.status for x in _h3]; req("POST", "/api/first", {"id": _h3[2].id}); _ord = [x.opts["fmt"] for x in og.engine.tasks if x in _h3]; req("POST", "/api/hold", {"on": False})
for _i in range(80):
    if all(x.status == "Done" for x in _h3): break
    time.sleep(0.25)
ok(_still == ["Queued"] * 3 and _ord == ["FLAC", "MP3", "WAV"] and all(x.status == "Done" for x in _h3), f"pause starts nothing new, and a waiting job can go first ({_still}, {_ord})")
_odd = os.path.join(_o2, "odd.mkv"); subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-t", "2", "-vf", "scale=641:359,format=yuv444p", "-c:v", "libx264", "-preset", "ultrafast", _odd], check=True)
_ot = og.engine.add_burn(_odd, [{"start": 0, "end": 1, "text": "Hi"}], {}, {"fmt": "MP4"}, _o2, queue=False)[0]; og.engine.run_local(_ot)
ok(_ot.status == "Done" and og.media.probe(_ot.files[0])["width"] == 640, f"captions on a picture with odd numbers ({_ot.detail})")
_full = os.path.join(_o2, "full.mp4"); subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-c", "copy", "-movflags", "+faststart", _full], check=True); _cut = os.path.join(_o2, "cut.mp4")
open(_cut, "wb").write(open(_full, "rb").read()[:os.path.getsize(_full) // 2]); _ct = og.engine.add_convert([_cut], {"fmt": "MKV", "copy": False, "same_folder": False, "folder": _o2}, queue=False)[0]; og.engine.run_local(_ct)
ok(_ct.status == "Done" and _ct.detail.startswith("Only 0:") or _ct.status == "Error" and "damaged" in _ct.detail, f"half a file is said to be damaged ({_ct.detail})")
_smp3 = os.path.join(_o2, "talk.mp3"); subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-vn", _smp3], check=True)
sys.path.insert(0, os.path.join(APP, "clipping", "engine"))
from pathlib import Path as _P
from studio import media as _sm
ok(_sm.film_of_sound(_P(_smp3), _P(_o2) / "wave.mkv") and _sm.probe(_P(_o2) / "wave.mkv")["width"] == 1280 and not _sm.film_of_sound(_P(src), _P(_o2) / "no.mkv"), "a podcast that is only sound gets a picture")
_cap = "1\r\n00:00:01,000 --> 00:00:02,000\r\n{}\r\n\r\n"; _got = []
for _tx, _en in (("یہ اردو ہے", "utf-16"), ("یہ اردو ہے", "utf-8"), ("السلام عليكم ورحمة الله", "cp1256"), ("Déjà vu à Noël, señor", "cp1252"), ("Plain words", "utf-16-le")):
    _sp = os.path.join(_o2, "cap.srt"); open(_sp, "wb").write(_cap.format(_tx).encode(_en)); _got.append(og.engine.sub_import(_sp)["segments"][0]["text"] == _tx)
ok(all(_got), f"caption files in old Windows encodings are read ({_got})")
from PIL import Image as _Im
_fr = [_Im.new("RGB", (60, 40), (i * 30, 10, 10)) for i in range(6)]; _wm, _tt = os.path.join(_o2, "m.webp"), os.path.join(_o2, "s.tiff"); _fr[0].save(_wm, save_all=True, append_images=_fr[1:], duration=120); _fr[0].save(_tt, save_all=True, append_images=_fr[1:])
from convert import formats as _fmt
_fmt.convert_image(_wm, _wm + ".gif", "GIF", {}); _fmt.convert_image(_wm + ".gif", _wm + "2.webp", "WEBP", {"max_side": 30}); _fmt.convert_image(_tt, _tt + ".pdf", "PDF", {})
ok(_Im.open(_wm + ".gif").n_frames == 6 and _Im.open(_wm + "2.webp").n_frames == 6 and _Im.open(_wm + "2.webp").size == (30, 20) and _fmt.pdf_pages(_tt + ".pdf") == 6, "a moving picture stays moving, a scan of many pages keeps them all")
_late, _lw = os.path.join(_o2, "late.mkv"), os.path.join(_o2, "late.wav"); subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-itsoffset", "2", "-i", src, "-map", "0:v", "-map", "1:a", "-c", "copy", "-t", "6", _late], check=True)
og.media.extract_audio("ffmpeg", _late, _lw, 6, lambda *a: None, lambda: False); _wf = og.media.waveform("ffmpeg", _late)
import wave as _wv, array as _ar
with _wv.open(_lw) as _w0: _pcm = _ar.array("h", _w0.readframes(16000 * 4))
_quiet, _loud = max(map(abs, _pcm[:16000 * 18 // 10])), max(map(abs, _pcm[16000 * 22 // 10:16000 * 3]))
ok(_quiet < 50 < _loud and max(_wf[:34]) < max(_wf[46:80]), f"captions and the timeline are in time when the sound starts two seconds late ({_quiet}, {_loud})")
try: _tl = __import__("convert.tools", fromlist=["x"]).parse_pages("12-10,1", 12)
except ValueError: _tl = None
ok(_tl == [11, 10, 9, 0], "pages can be written backwards")
_hm = _tf.mkdtemp(); _he = {**os.environ, "HOME": _hm, "USERPROFILE": _hm}
_hc = [sys.executable, "-c", "import sys; sys.argv = ['x']; sys.path.insert(0, '.'); import runpy, types; src = open('grabhawk.py', encoding='utf-8').read().split('from core.app import *')[0].replace('sys.exit(0)', 'print(1); sys.exit(0)'); exec(compile(src + 'print(0)', 'grabhawk.py', 'exec'), {'__name__': '__main__', '__file__': 'grabhawk.py'})"]
_ho = [subprocess.run(_hc, env=_he, capture_output=True, text=True).stdout.strip() for _ in range(3)]
ok(_ho == ["0", "1", "1"], f"the icon pressed three times quickly opens one GrabHawk ({_ho})")
from core.queue import Task as _Tk
_td = _tf.mkdtemp(); [open(os.path.join(_td, x), "w").write("x") for x in ("a.mp4.part", "a.mp4.ytdl", "a.mp4.part-Frag3.part", "a.mp4", "a.mp4.txt", "b.mp4.part")]
_tt1 = _Tk("https://x.com/a", {"kind": "Video", "fmt": "MP4", "quality": "", "folder": _td}); _tt1.saving = {os.path.join(_td, "a.mp4")}; _tt1.status = "Cancelled"; og.engine.tasks.append(_tt1); og.engine.remove(_tt1.id)
ok(sorted(os.listdir(_td)) == ["a.mp4", "a.mp4.txt", "b.mp4.part"], f"a stopped download that is taken off the list leaves nothing behind, and nothing else is touched ({sorted(os.listdir(_td))})")
_six = os.path.join(_o2, "six.mkv"); subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-t", "2", "-af", "pan=5.1|c0=c0|c1=c0|c2=c0|c3=c0|c4=c0|c5=c0", "-c:v", "copy", "-c:a", "ac3", _six], check=True)
_sx = []
for _f, _k in (("WEBM", 320), ("WMV", 192), ("OPUS", 320), ("WMA", 192), ("OGG", 320), ("MP4", 192)):
    _st = og.engine.add_convert([_six], {"fmt": _f, "audio_kbps": _k, "copy": False, "same_folder": False, "folder": _o2}, queue=False)[0]; og.engine.run_local(_st); _sx.append((_f, _st.status))
_st = og.engine.add_convert([src], {"fmt": "OGG", "audio_kbps": 320, "mono": True, "same_folder": False, "folder": _o2}, queue=False)[0]; og.engine.run_local(_st); _sx.append(("OGG mono", _st.status))
ok(all(x[1] == "Done" for x in _sx), f"films with 5.1 sound and voice recordings become every type ({_sx})")
_tu = og.sec.tidy_url
ok(_tu("https://youtu.be/dQw4w9WgXcQ?si=abc&t=5") == "https://youtu.be/dQw4w9WgXcQ?t=5" and _tu("https://www.youtube.com/watch?v=a&list=b&utm_source=x") == "https://www.youtube.com/watch?v=a&list=b" and _tu("https://a.com/v?si=1&feature=2") == "https://a.com/v?si=1&feature=2", "a link pasted twice with other sharing marks is one video")
_blk = os.path.join(_tf.mkdtemp(), "file"); open(_blk, "w").write("x")          # a folder that can never be made
_bad = og.engine.add_convert([src], {"fmt": "MP3", "same_folder": False, "folder": os.path.join(_blk, "in")}); _bt = [x for x in og.engine.tasks if x.job == "convert"][-1]
for _i in range(60):
    if _bt.status == "Error": break
    time.sleep(0.25)
_first = (_bt.status, _bt.fix); req("POST", "/api/retry", {"id": _bt.id, "folder": out})
for _i in range(120):
    if _bt.status in ("Done", "Error") and _bt.files or _bt.status == "Error": break
    time.sleep(0.25)
ok(_first == ("Error", "folder") and _bt.status == "Done" and _bt.files[0].startswith(out), f"a job whose folder is gone can be saved somewhere else ({_first}, {_bt.status}, {_bt.detail})")
from core import app as _app, awake as _aw
_sf = os.path.join(_tf.mkdtemp(), "s.json")
_app.save_json(_sf, {"a": 1})
_app.save_json(_sf, {"a": object()})      # cannot be written: what was there before stays whole
ok(_app.load_json(_sf, None) == {"a": 1} and not os.path.exists(_sf + ".tmp"), "a save that fails never damages the file from before")
_calls, _st = [], [False, 0.0]
for _busy, _want, _t in ((False, True, 0), (True, True, 10), (False, True, 40), (True, True, 50), (False, True, 100), (False, True, 120), (True, True, 130), (True, False, 135)):
    _aw.step(_st, _busy, _want, _t, _calls.append)
ok(_calls == [True, False, True, False], "the computer stays awake while something is made, and a minute longer")
if sys.platform == "win32":
    ok(_aw._windows(True) and _aw._windows(False), "Windows accepts the request to stay awake")
_dd = _tf.mkdtemp()
_keep = [os.path.join(_dd, n) for n in ("one.mp4", "two.mp4")]
for _f in _keep:
    open(_f, "wb").write(b"x")
    og.engine.sub_draft({"path": _f, "segs": [{"start": 0, "end": 1, "text": os.path.basename(_f)}]})
_r = og.engine.sub_draft(None, _keep[0])
_paths = [x["path"] for x in _r["drafts"]]
_first = _r["draft"]["segs"][0]["text"] == "one.mp4" if _r["draft"] else False
og.engine.sub_draft(None, _keep[0], True)
_left = [x["path"] for x in og.engine.sub_draft()["drafts"]]
ok(set(_keep) <= set(_paths) and _first and _keep[0] not in _left and _keep[1] in _left, "unfinished subtitles are kept for every video, and one can be forgotten")
og.engine.sub_draft(None, _keep[1], True)
st, _, d = req("POST", "/api/space", {}); _sp = [x["id"] for x in json.loads(d)["items"]]; ok("clips" in _sp and "small" in _sp, "settings show what takes room")
st, _, d = req("POST", "/api/space", {"free": "clips"}); ok(st == 400, f"clips can never be removed from there ({st})")
og.engine.settings.update(parallel=4, lang="ur"); st, _, d = req("POST", "/api/settings_reset", {}); ok(og.engine.settings["parallel"] == 2 and og.engine.settings["lang"] == "ur", "reset puts options back and keeps the language")
# a playlist as a list to choose from (yt-dlp is replaced: no internet needed)
from download import playlist as og_pl
class _YD:
    def __init__(self, o): self.o = o
    def __enter__(self): return self
    def __exit__(self, *_a): return False
    def extract_info(self, url, download=False):
        if url.endswith("@me"): return {"title": "Me", "entries": [{"url": "https://y.com/@me/videos"}, {"url": "https://y.com/@me/shorts"}]}
        return {"title": "L", "entries": [{"url": f"https://y.com/w?v={url[-6:]}{i}", "title": f"T{i}", "duration": 5.2, "thumbnails": [{"url": "https://y.com/a.jpg"}]} for i in range(4)] + [None, {"id": "x"}]}
_real, og_pl.yt_dlp = og_pl.yt_dlp, type("Y", (), {"YoutubeDL": _YD})
_l, _c = og_pl.read("https://y.com/list", most=3), og_pl.read("https://y.com/@me")
og_pl.yt_dlp = _real
ok(len(_l["items"]) == 3 and _l["more"] and _l["items"][0]["secs"] == 5 and len(_c["items"]) == 8, "a playlist and a channel become a list of videos")
_w = open(os.path.join(os.path.dirname(os.path.abspath(og.__file__)), "clipping", "engine", "web", "words.js"), encoding="utf-8").read(); ok(_w.count("\n[") > 600, "the clip studio's words in Roman Urdu and Urdu")
_lf = open(_app.LOG_FILE, encoding="utf-8").read() if os.path.isfile(_app.LOG_FILE) else ""
ok("failed:" in _lf and home not in __import__("core.helpers", fromlist=["x"]).problem_report("", "", _app.LOG_FILE, og.engine.settings, {}), "why a job failed is in the problem report, without the name of the user's folder")
print(f"\n{RES.count(True)}/{len(RES)} passed")
sys.exit(0 if all(RES) else 1)
