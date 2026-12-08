"""R&D hub server — serves the landing page + both labs' deliverables behind a
simple branded sign-in. Standard library only (no dependencies), so it runs
anywhere, including Railway with `web: python server.py`.

Credentials default to the two team accounts (alhanof, amjad — see USERS
below); extra or replacement accounts can be injected on Railway with the
AUTH_USERS env var ("user:pass,user:pass") or the legacy AUTH_USER/AUTH_PASS
pair. The server binds the PORT env var (Railway sets it) or 8000 locally.
Only the landing page and the four deliverable HTMLs are served; every other
path 404s even once signed in.
"""
from __future__ import annotations
import base64
import json
import os
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pipeline_bridge as pb
import pesticide_bridge as pest

ROOT = Path(__file__).resolve().parent
USERS = {"alhanof": "alhanouf112", "amjad": "amjad112"}
# env overrides: AUTH_USERS="u1:p1,u2:p2" replaces the defaults entirely;
# AUTH_USER/AUTH_PASS (legacy) adds one more account
if os.environ.get("AUTH_USERS"):
    USERS = dict(pair.split(":", 1) for pair in os.environ["AUTH_USERS"].split(",") if ":" in pair)
if os.environ.get("AUTH_USER"):
    USERS[os.environ["AUTH_USER"]] = os.environ.get("AUTH_PASS", "")
# username AND password are matched case-insensitively + space-trimmed, so phone
# keyboards that auto-capitalise either field still sign in (LAN lab gate).
USERS = {u.strip().lower(): p.strip().lower() for u, p in USERS.items()}
COOKIE = "rnd_auth"
TOKEN = "ok"  # demo gate — the credentials above are the only secret

ALLOW_PREFIX = ("departments/microbiology/reports/", "departments/chemistry/reports/", "departments/genome/reports/",
                "departments/risk/reports/",
                "departments/microbiology/app/", "data/retrieved-data/explorer.html",
                "departments/microbiology/index.html", "departments/chemistry/index.html", "departments/genome/index.html",
                "departments/genome/run.html")
# Deliverable HTML (dashboards, sunbursts, reports) has no built-in nav — the
# server injects a floating Hub/Sign-out control so viewers are never stranded.
# The lab hub + lab index pages have their own nav, so they are excluded.
DELIVERABLE_PREFIX = ("departments/microbiology/reports/", "departments/chemistry/reports/",
                      "departments/genome/reports/", "departments/microbiology/app/")
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css",
        ".js": "application/javascript", ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml",
        ".json": "application/json", ".ico": "image/x-icon"}

# Self-contained floating nav injected before </body> on deliverable pages.
# Absolute links (/ and /logout) resolve from any folder depth when served.
NAV_HTML = """
<style>
#rnd-nav{position:fixed;top:10px;right:10px;z-index:2147483647;display:flex;gap:6px;
  font-family:'Space Grotesk',system-ui,-apple-system,'Segoe UI',sans-serif}
#rnd-nav a{display:inline-flex;align-items:center;gap:6px;padding:7px 12px;border-radius:999px;
  font-size:12.5px;font-weight:600;letter-spacing:.2px;text-decoration:none;color:#fff;
  background:rgba(0,77,51,.92);border:1px solid rgba(255,255,255,.24);
  box-shadow:0 4px 14px -4px rgba(0,50,34,.55);-webkit-backdrop-filter:blur(4px);
  backdrop-filter:blur(4px);opacity:.85;transition:background .15s,opacity .15s,transform .12s}
#rnd-nav a:hover,#rnd-nav a:focus-visible{opacity:1;transform:translateY(-1px);outline:none}
#rnd-nav a:focus-visible{box-shadow:0 0 0 3px rgba(255,255,255,.6)}
#rnd-nav a.hub:hover,#rnd-nav a.hub:focus-visible{background:#004d33}
#rnd-nav a.out{background:rgba(122,38,22,.92)}
#rnd-nav a.out:hover,#rnd-nav a.out:focus-visible{background:#7a2616}
@media print{#rnd-nav{display:none}}
@media(max-width:520px){#rnd-nav{top:8px;right:8px}#rnd-nav a{padding:6px 10px;font-size:11.5px}}
@media(prefers-reduced-motion:reduce){#rnd-nav a{transition:none}}
</style>
<nav id="rnd-nav" aria-label="R&amp;D navigation">
  <a class="hub" href="/" title="Back to the R&amp;D hub">⌂ Hub</a>
</nav>
"""
NAV_BYTES = NAV_HTML.encode("utf-8")


def _inject_nav(data: bytes) -> bytes:
    """Splice the floating nav in before the last </body> (bytes-level, no full decode)."""
    i = data.rfind(b"</body>")
    return data + NAV_BYTES if i == -1 else data[:i] + NAV_BYTES + data[i:]


def _b64(rel: str) -> str:
    f = ROOT / rel
    return base64.b64encode(f.read_bytes()).decode() if f.exists() else ""


_ff = ROOT / "departments" / "microbiology" / "vendor" / "fonts_inline.css"
FONTS = "<style>%s</style>" % _ff.read_text(encoding="utf-8") if _ff.exists() else ""
LOGO = "data:image/jpeg;base64," + _b64("departments/microbiology/assets/riyadh_emblem.jpg")


def login_page(error: str = "") -> str:
    err = f'<div class="err">{error}</div>' if error else ""
    return (LOGIN_HTML.replace("__FONTS__", FONTS)
                      .replace("__LOGO__", LOGO)
                      .replace("__ERROR__", err))


class Handler(BaseHTTPRequestHandler):
    server_version = "RnDHub/1.0"

    def _authed(self) -> bool:
        return f"{COOKIE}={TOKEN}" in (self.headers.get("Cookie") or "")

    def _json(self, code, obj):
        self._send(code, json.dumps(obj), "application/json")

    def _send(self, code, body, ctype="text/html; charset=utf-8", headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        # Open LAN dashboard — no sign-in. Old /login and /logout links just
        # bounce to the hub so any bookmarked auth URLs still land somewhere.
        if path in ("/login", "/logout"):
            return self._send(302, b"", headers={"Location": "/"})
        if path in ("/healthz", "/health"):
            return self._send(200, b"ok", "text/plain")

        # --- bacterial-WGS pipeline runner (reuses the analysis-repo launcher) ---
        if path == "/api/pipeline/folders":
            return self._json(200, pb.folders())
        if path == "/api/pipeline/status":
            return self._json(200, pb.status())
        if path == "/genome/pipeline-report":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            rp = pb.report_path((qs.get("batch") or [""])[0])
            if not rp:
                return self._send(404, b"Report not found", "text/plain")
            return self._send(200, Path(rp).read_bytes(), "text/html; charset=utf-8")

        rel = "index.html" if path == "/" else urllib.parse.unquote(path.lstrip("/"))
        if rel != "index.html" and not rel.startswith(ALLOW_PREFIX):
            return self._send(404, b"Not found", "text/plain")
        target = (ROOT / rel).resolve()
        if ROOT not in target.parents or not target.is_file():
            return self._send(404, b"Not found", "text/plain")
        ctype = MIME.get(target.suffix.lower(), "application/octet-stream")
        data = target.read_bytes()
        if ctype.startswith("text/html") and rel.startswith(DELIVERABLE_PREFIX):
            data = _inject_nav(data)
        return self._send(200, data, ctype)

    do_HEAD = do_GET

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/login":
            n = int(self.headers.get("Content-Length", "0") or 0)
            form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8"))
            # Username is case-insensitive and both fields are trimmed, so phone
            # keyboards that auto-capitalise or add a trailing space still work.
            u = form.get("u", [""])[0].strip().lower()
            p = form.get("p", [""])[0].strip().lower()
            ok = p != "" and USERS.get(u) == p
            print(f"LOGIN attempt u={u!r} p={p!r} ok={ok}", flush=True)
            if ok:
                return self._send(302, b"", headers={
                    "Location": "/",
                    "Set-Cookie": f"{COOKIE}={TOKEN}; Path=/; HttpOnly; SameSite=Lax"})
            return self._send(401, login_page("Wrong username or password."))
        if path == "/api/pipeline/run":
            n = int(self.headers.get("Content-Length", "0") or 0)
            try:
                data = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._json(400, {"error": "invalid JSON"})
            code, payload = pb.submit_run(data.get("folder"), data.get("batch"),
                                          data.get("threads"))
            return self._json(code, payload)
        if path in ("/api/pesticide/check", "/api/pesticide/learn"):
            n = int(self.headers.get("Content-Length", "0") or 0)
            if n > 25 * 1024 * 1024:                       # bound upload size (~25 MB)
                return self._json(413, {"error": "file too large (max 25 MB)"})
            try:
                data = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._json(400, {"error": "invalid JSON"})
            if path.endswith("/check"):
                try:
                    raw = base64.b64decode(data.get("xlsx_base64", ""))
                except Exception:
                    return self._json(400, {"error": "invalid base64 payload"})
                code, payload = pest.check(raw, data.get("filename", "upload.xlsx"))
            else:
                code, payload = pest.learn(data)
            return self._json(code, payload)
        return self._send(404, b"Not found", "text/plain")

    def log_message(self, *args):
        pass  # quiet


LOGIN_HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in · R&amp;D — أمانة منطقة الرياض</title>
__FONTS__
<style>
:root{--green:#006040;--green-2:#004d33;--gold:#b08a2e;--field:#e7e8e0;
  --panel:#fbfcfa;--ink:#1b2320;--muted:#6a736d;--hair:#d5dbd2;--peri:#5f70a2}
*{box-sizing:border-box}
html,body{margin:0;height:100%}
body{min-height:100vh;display:grid;place-items:center;background:var(--field);
  color:var(--ink);font-family:'IBM Plex Sans Arabic','Space Grotesk',system-ui,sans-serif;
  background-image:radial-gradient(120% 80% at 50% -10%,#eef1ea,var(--field) 60%),
    radial-gradient(50% 50% at 100% 100%,rgba(95,112,162,.07),transparent 60%);
  -webkit-font-smoothing:antialiased;padding:24px}
.card{width:100%;max-width:388px;background:var(--panel);border:1px solid var(--hair);
  border-radius:20px;padding:30px 30px 26px;position:relative;overflow:hidden;
  box-shadow:0 30px 60px -40px rgba(0,50,34,.5)}
.card::before{content:"";position:absolute;inset:0 0 auto 0;height:3px;
  background:linear-gradient(90deg,var(--green),var(--gold) 70%,transparent)}
.top{display:flex;align-items:center;gap:14px;margin-bottom:22px}
.emblem{width:52px;height:52px;border-radius:50%;flex:0 0 auto;background:#fff center/90% no-repeat;
  box-shadow:0 3px 10px -4px rgba(0,60,40,.45),inset 0 0 0 1px #bcd3c7}
.top .ar{font-family:'Tajawal',sans-serif;font-weight:700;font-size:14px;color:var(--green);
  direction:rtl;line-height:1.3}
.top .ar small{display:block;font-weight:500;color:var(--muted);font-size:11px}
h1{font-family:'Space Grotesk',sans-serif;font-weight:700;font-size:30px;letter-spacing:-1px;
  margin:0 0 2px}h1 .amp{color:var(--gold)}
.sub{color:var(--muted);font-size:12.5px;margin:0 0 20px}
label{display:block;font-family:'IBM Plex Mono',monospace;font-size:10px;letter-spacing:1.5px;
  text-transform:uppercase;color:var(--muted);margin:0 0 6px}
input{width:100%;padding:11px 13px;border:1px solid var(--hair);border-radius:11px;
  background:#fff;font-size:14px;font-family:inherit;color:var(--ink);margin-bottom:14px;
  transition:border-color .15s,box-shadow .15s}
input:focus{outline:none;border-color:var(--green);box-shadow:0 0 0 3px rgba(0,96,64,.12)}
button{width:100%;padding:12px;border:0;border-radius:11px;background:var(--green);color:#fff;
  font-family:'Space Grotesk',sans-serif;font-weight:600;font-size:14px;letter-spacing:.3px;
  cursor:pointer;transition:background .15s,transform .1s}
button:hover{background:var(--green-2)}button:active{transform:translateY(1px)}
.hint{margin-top:16px;padding:9px 12px;border:1px dashed var(--hair);border-radius:10px;
  font-family:'IBM Plex Mono',monospace;font-size:11px;color:var(--muted);text-align:center}
.hint b{color:var(--ink)}
.err{background:#fdeceb;border:1px solid #e7b9b4;color:#a5352b;font-size:12.5px;
  border-radius:10px;padding:9px 12px;margin-bottom:14px}
</style></head>
<body>
<form class="card" method="post" action="/login">
  <div class="top">
    <div class="emblem" style="background-image:url('__LOGO__')"></div>
    <div class="ar">أمانة منطقة الرياض<small>البحث والتطوير · مختبرات أمانة منطقة الرياض</small></div>
  </div>
  <h1>R<span class="amp">&amp;</span>D</h1>
  <div class="sub">Sign in to open the food-safety lab analytics.</div>
  __ERROR__
  <label for="u">Username</label>
  <input id="u" name="u" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" autofocus required>
  <label for="p">Password</label>
  <input id="p" name="p" type="password" autocomplete="current-password" autocapitalize="none" autocorrect="off" spellcheck="false" required>
  <button type="submit">Sign in</button>
  <div class="hint">Authorised accounts only — ask the R&amp;D team for access.</div>
</form>
</body></html>"""


def main():
    port = int(os.environ.get("PORT", "8000"))
    pb.start()  # launch the pipeline worker thread (no-op if pipeline absent)
    httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"R&D hub serving on 0.0.0.0:{port}  (accounts: {', '.join(USERS)})")
    print(f"  pipeline runner: {'ready' if pb.AVAILABLE else 'unavailable'}"
          f"{'  [DRY-RUN]' if pb.DRYRUN else ''}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
