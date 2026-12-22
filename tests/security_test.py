"""Attack checks against the GrabHawk local server: tokens, cookies, DNS rebinding, cross-site requests,
path traversal, file opening, and local-network links. Run: python tests/security_test.py ."""
import os, sys, json, threading, tempfile, time, http.client
home = tempfile.mkdtemp(); os.environ["HOME"] = home; os.environ["GRABCLIP_FETCH_MODEL"] = "0"   # no 480 MB download in tests
APP = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "app")); sys.path.insert(0, APP); os.chdir(APP)
import grabhawk as og
from http.server import ThreadingHTTPServer
srv = ThreadingHTTPServer(("127.0.0.1", 0), og.Handler); og.PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
og.engine.start()
GOOD = {"Host": f"127.0.0.1:{og.PORT}", "Cookie": f"og_session={og.SESSION}", "X-Token": og.TOKEN, "Content-Type": "application/json"}
def req(m, path, body=None, **over):
    h = dict(GOOD); 
    for k, v in over.items():
        k = k.replace("_", "-")
        if v is None: h.pop(k, None)
        else: h[k] = v
    c = http.client.HTTPConnection("127.0.0.1", og.PORT, timeout=20)
    c.request(m, path, body=json.dumps(body) if body is not None else None, headers=h); r = c.getresponse()
    return r.status, r.read(), dict(r.getheaders())
res = []
def check(name, cond): res.append(cond); print(("PASS " if cond else "FAIL ") + name)
st, _, _ = req("POST", "/api/sub_engine", {}); check(f"normal request works ({st})", st == 200)
st, _, _ = req("POST", "/api/sub_engine", {}, X_Token=None); check(f"no token rejected ({st})", st in (401, 403))
st, _, _ = req("POST", "/api/sub_engine", {}, X_Token="x" * 32); check(f"wrong token rejected ({st})", st in (401, 403))
st, _, _ = req("POST", "/api/sub_engine", {}, Cookie=None); check(f"no cookie rejected ({st})", st in (401, 403))
st, _, _ = req("POST", "/api/sub_engine", {}, Host="evil.example:80"); check(f"DNS-rebinding Host rejected ({st})", st in (400, 401, 403, 421))
st, _, _ = req("POST", "/api/sub_engine", {}, Origin="https://evil.example"); check(f"cross-site Origin rejected ({st})", st in (401, 403))
st, _, _ = req("POST", "/api/sub_engine", "x", Content_Type="text/plain"); check(f"non-JSON POST rejected ({st})", st in (400, 401, 403, 415))
st, _, h = req("GET", "/"); csp = h.get("Content-Security-Policy", ""); check("page has strict CSP (no unsafe-eval, nonce scripts)", "unsafe-eval" not in csp and "nonce-" in csp and "frame-ancestors 'none'" in csp)
check("X-Content-Type-Options nosniff", h.get("X-Content-Type-Options") == "nosniff")
for p in ["/api/media?k=../../etc/passwd", "/api/media?k=" + "a" * 64, "/api/lthumb?id=../../../etc/passwd", "/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd", "/ui.html/../grabhawk.py"]:
    st, body, _ = req("GET", p); check(f"traversal blocked {p[:40]} ({st})", st in (400, 401, 403, 404) and b"root:" not in body)
st, b, _ = req("POST", "/api/open", {"path": "/etc/passwd"}); check(f"open outside app folders refused ({b[:40]!r})", json.loads(b).get("ok") is False)
st, b, _ = req("POST", "/api/open", {"path": "C:\\Windows\\System32\\cmd.exe"}); check("open cmd.exe refused", json.loads(b).get("ok") is False)
st, b, _ = req("POST", "/api/media_info", {"path": "/etc/passwd"}); check(f"media_info refuses non-media ({st})", st >= 400 or "error" in b.decode().lower())
st, b, _ = req("POST", "/api/speech_prepare", {"model": "../../evil"}); check(f"speech_prepare ignores bad model names ({b[:60]!r})", st == 200)
st, b, _ = req("POST", "/api/add", {"urls": ["file:///etc/passwd", "http://127.0.0.1:22/", "http://192.168.1.1/x", "http://169.254.169.254/latest"], "opts": {}}); 
try: j = json.loads(b)
except Exception: j = {}
check(f"local/LAN/file links refused ({j})", (j.get("added", 0) == 0))
from core import security as s
for u in ["javascript:alert(1)", "http://[::1]/", "http://0x7f000001/", "http://localhost./", "https://user:pw@127.0.0.1/"]:
    try: v = s.clean_url(u); ok = not v
    except Exception: ok = True
    check(f"clean_url refuses {u}", ok)
# clip studio (the clip studio inside GrabHawk)
def raw(path, body, **h):
    hh = dict(GOOD); hh.update(h)
    for k in [k for k, v in hh.items() if v is None]: hh.pop(k)
    c = http.client.HTTPConnection("127.0.0.1", og.PORT, timeout=20); c.request("POST", path, body=body, headers=hh); r = c.getresponse()
    return r.status, r.read()
for old in ("/api/studio_upload", "/api/studio_make", "/api/add_clips", "/api/clip_analyze", "/api/hashtags", "/api/brand_logo"):
    st, b = raw(old, b"{}"); check(f"old clip route {old} is gone ({st})", st >= 400 or b"Unknown" in b)
st, b, _ = req("GET", "/api/font?f=poppins"); check(f"old font route is gone ({st})", st == 404)
st, _ = raw("/api/clipping", b"{}", **{"X-Token": None}); check(f"clip studio address needs the token ({st})", st in (401, 403))
import clipping
clipping.start(home, os.path.join(home, "models"), f"http://127.0.0.1:{og.PORT}", "", print)
for _ in range(120):
    if clipping.state["ready"] or clipping.state["error"]: break
    time.sleep(0.5)
CK = clipping.state["port"]
def ck(method, path, body=None, **h):
    hh = {"Host": f"127.0.0.1:{CK}", "Content-Type": "application/json"}; hh.update(h)
    for k in [k for k, v in hh.items() if v is None]: hh.pop(k)
    c = http.client.HTTPConnection("127.0.0.1", CK, timeout=20); c.request(method, path, body=body, headers=hh); r = c.getresponse()
    return r.status, r.read(), r
st, _, _r = ck("GET", "/app"); check(f"clip studio is up ({st})", st == 200 and clipping.state["ready"])
st, _, _ = ck("GET", "/api/status", Host="evil.example"); check(f"clip studio refuses other host names, no DNS rebinding ({st})", st == 403)
st, _, _ = ck("POST", "/api/jobs", b'{"url":"https://youtu.be/x"}', Origin="https://evil.example"); check(f"clip studio refuses cross-site posts ({st})", st == 403)
st, _, _ = ck("GET", "/api/earn/me"); check(f"Earn is not in the clip studio ({st})", st == 404)
check("clip studio only answers on 127.0.0.1", clipping.state["port"] and os.environ.get("GRABCLIP_HOST") == "127.0.0.1")
import webbrowser as _wb; _opened = []; _wb.open = lambda u: _opened.append(u) or True
for bad in ("javascript:alert(1)", "file:///C:/Windows/System32/calc.exe", "http://evil.example/", f"http://127.0.0.1:{CK}/api/jobs",
            "https://ok.example/\r\nx", "ms-settings:", f"http://127.0.0.1:{CK}/oauth/youtube/start/../../api"):
    st, b, _ = req("POST", "/api/clipping_open", {"url": bad}); check(f"clip studio links: refuses {bad[:40]!r}", json.loads(b).get("ok") is False)
st, b, _ = req("POST", "/api/clipping_open", {"url": f"http://127.0.0.1:{CK}/oauth/tiktok/start"}); st2, b2, _ = req("POST", "/api/clipping_open", {"url": "https://aistudio.google.com/apikey"})
check("clip studio links: its own sign-in start and https pages open in the browser", json.loads(b).get("ok") and json.loads(b2).get("ok") and len(_opened) == 2)
st, _, _ = ck("POST", "/api/handed", b'{"key":"/etc/passwd"}'); st2, _, _ = ck("POST", "/api/handed", b'{"path":"/etc/passwd"}'); check(f"clip studio takes a saved file only by its one-time key ({st}, {st2})", st == 404 and st2 == 404)
st, _, _ = req("POST", "/api/clip_from", {"path": __file__}); check(f"only videos can be handed to the clip studio ({st})", st == 400)
check("only GrabHawk's page may frame the clip studio", f"frame-ancestors http://127.0.0.1:{og.PORT}" in (_r.getheader("content-security-policy") or ""))
# the old second AI helper and accounts are gone (the clip studio has the only ones)
for old in ("/api/social_post", "/api/social_connect", "/api/social_ig", "/api/ai_test", "/api/post_open"):
    st, b = raw(old, b"{}"); check(f"old route {old} is gone ({st})", st >= 400 or b"Unknown" in b)
c = http.client.HTTPConnection("127.0.0.1", og.PORT, timeout=20); c.request("GET", "/oauth/youtube/callback/?code=x&state=y", headers={"Host": f"127.0.0.1:{og.PORT}"}); r = c.getresponse(); r.read()
check(f"the old sign-in return address is closed ({r.status})", r.status in (401, 403, 404))
st, b, _ = ck("GET", "/app"); check("the clip studio's page is GrabHawk's", b"GrabHawk" in b)
print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
