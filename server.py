"""
Local function server for one universal bookmarklet.

- http://127.0.0.1:8765 is the control panel: add, edit and delete functions,
  set custom order rules, and drag the bookmarklet to your bookmarks bar.
- Clicking the bookmarklet on any page opens a panel listing the functions
  for that page (most used first); clicking one runs it on the page.

Functions are stored as files in ./scripts (Tampermonkey-style header), usage
counts in stats.json, custom order rules in rules.json.

Uses only the Python standard library. Run:  python server.py  [--no-browser]
"""

import json
import re
import secrets
import sys
import threading
import urllib.error
import urllib.request
import webbrowser
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

HOST, PORT = "127.0.0.1", 8765
SERVER = f"http://{HOST}:{PORT}"
ALLOWED_HOSTS = (f"{HOST}:{PORT}", f"localhost:{PORT}")
ALLOWED_ORIGINS = (SERVER, f"http://localhost:{PORT}")

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
SCRIPTS_DIR = ROOT / "scripts"
OUTPUT_DIR = ROOT / "output"
STORAGE_FILE = ROOT / "storage.json"
STATS_FILE = ROOT / "stats.json"
RULES_FILE = ROOT / "rules.json"
TOKEN_FILE = ROOT / "token.txt"

HEADER_RE = re.compile(r"//\s*==UserScript==(.*?)//\s*==/UserScript==[^\n]*\n?", re.S)
META_RE = re.compile(r"^\s*//\s*@([\w-]+)(?:\s+(.*?))?\s*$", re.M)

_lock = threading.RLock()


def load_token():
    """Secret baked into your bookmarklet so other websites can't use the server."""
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(24)
    TOKEN_FILE.write_text(token, encoding="utf-8")
    return token


TOKEN = load_token()


def read_json(path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"[server] {path.name} is corrupt, starting empty")
    return default


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


# --------------------------------------------------------------- matching --

@lru_cache(maxsize=512)
def pattern_to_regex(pattern):
    """Turn a URL pattern typed by the user into a regex.

    Friendly forms:   linkedin.com           -> linkedin.com + subdomains, any page
                      linkedin.com/in/       -> pages starting with /in/
                      *.corp.local/app/*/edit
    Also accepted:    https://site.com/path*  (Tampermonkey @match style)
                      /regex/                  (raw regular expression)
    """
    p = pattern.strip()
    if len(p) > 2 and p.startswith("/") and p.endswith("/"):
        return re.compile(p[1:-1], re.I)
    if p in ("*", "<all_urls>"):
        return re.compile(r"^(https?|file)://", re.I)

    m = re.match(r"^(\*|https?|file)://(.*)$", p, re.I)
    scheme, rest = (m.group(1).lower(), m.group(2)) if m else ("*", p)
    host, _, path = rest.partition("/")
    path = "/" + path
    if not path.endswith("*"):
        path += "*"  # prefix match: "site.com/in/" covers everything under it

    if host in ("", "*"):
        host_re = r"[^/]*"
    else:
        if not m and not host.startswith("*."):
            host = "*." + host  # typed "site.com": include www. and other subdomains
        if host.startswith("*."):
            host_re = r"(?:[^/]*\.)?" + re.escape(host[2:]).replace(r"\*", r"[^/]*")
        else:
            host_re = re.escape(host).replace(r"\*", r"[^/]*")
    scheme_re = "https?" if scheme == "*" else re.escape(scheme)
    path_re = re.escape(path).replace(r"\*", ".*")
    return re.compile(f"^{scheme_re}://{host_re}(?::\\d+)?{path_re}$", re.I)


def url_matches(patterns, url):
    for p in patterns:
        try:
            if pattern_to_regex(p).search(url):
                return True
        except re.error as e:
            print(f"[server] bad URL pattern {p!r}: {e}")
    return False


# -------------------------------------------------------------- functions --

def clean_line(text):
    """Header values must stay on one line."""
    return " ".join(str(text or "").split())


def parse_function(path):
    text = path.read_text(encoding="utf-8")
    fid = path.name.removesuffix(".js").removesuffix(".user")
    f = {"id": fid, "name": fid, "description": "", "urls": [], "exclude": [], "body": text}
    header = HEADER_RE.search(text)
    if header:
        f["body"] = text[header.end():].lstrip("\n")
        for key, value in META_RE.findall(header.group(1)):
            value = (value or "").strip()
            if key in ("match", "include") and value:
                f["urls"].append(value)
            elif key == "exclude" and value:
                f["exclude"].append(value)
            elif key == "name":
                f["name"] = value
            elif key == "description":
                f["description"] = value
    return f


def load_functions():
    funcs = []
    for path in sorted(SCRIPTS_DIR.glob("*.js")):
        try:
            funcs.append(parse_function(path))
        except (OSError, UnicodeDecodeError) as e:
            print(f"[server] could not read {path.name}: {e}")
    return funcs


def function_path(fid):
    if not re.fullmatch(r"[\w-]+", fid or ""):
        raise ValueError("bad function id")
    return SCRIPTS_DIR / f"{fid}.user.js"


def applies(f, url):
    """No URLs = every site."""
    if f["exclude"] and url_matches(f["exclude"], url):
        return False
    return not f["urls"] or url_matches(f["urls"], url)


def build_file(name, description, urls, body):
    lines = ["// ==UserScript==", f"// @name        {clean_line(name)}"]
    if clean_line(description):
        lines.append(f"// @description {clean_line(description)}")
    lines += [f"// @match       {clean_line(u)}" for u in urls if clean_line(u)]
    lines.append("// ==/UserScript==")
    return "\n".join(lines) + "\n\n" + body.rstrip() + "\n"


# ------------------------------------------------------------- admin ops --
# Called only from the control panel page (same origin, checked in Handler).

def admin_list():
    stats = read_json(STATS_FILE, {})
    funcs = [{**f, "uses": stats.get(f["id"], 0)} for f in load_functions()]
    return {"functions": funcs, "rules": read_json(RULES_FILE, []),
            "bookmarklet": bookmarklet(), "scriptsDir": str(SCRIPTS_DIR)}


def admin_save(name, code, description="", urls=(), id=None):
    name = clean_line(name)
    if not name:
        raise ValueError("Title is required")
    if not code.strip():
        raise ValueError("Code is required")
    with _lock:
        if id:
            path = function_path(id)
            if not path.exists():
                raise ValueError("That function no longer exists")
        else:
            base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "function"
            fid, n = base, 2
            while function_path(fid).exists():
                fid, n = f"{base}_{n}", n + 1
            path = function_path(fid)
        path.write_text(build_file(name, description, list(urls), code), encoding="utf-8")
    return {"id": path.name.removesuffix(".user.js")}


def admin_delete(id):
    with _lock:
        function_path(id).unlink(missing_ok=True)
        stats = read_json(STATS_FILE, {})
        if stats.pop(id, None) is not None:
            write_json(STATS_FILE, stats)
        rules = read_json(RULES_FILE, [])
        for r in rules:
            r["order"] = [x for x in r.get("order", []) if x != id]
        write_json(RULES_FILE, rules)


def admin_saveRules(rules):
    clean = []
    for r in rules:
        url = clean_line(r.get("url"))
        order = [x for x in r.get("order", []) if isinstance(x, str)]
        if url:
            clean.append({"url": url, "order": order})
    with _lock:
        write_json(RULES_FILE, clean)


def admin_resetUses(id=None):
    with _lock:
        stats = read_json(STATS_FILE, {})
        if id:
            stats.pop(id, None)
        else:
            stats = {}
        write_json(STATS_FILE, stats)


ADMIN_OPS = {"list": admin_list, "save": admin_save, "delete": admin_delete,
             "saveRules": admin_saveRules, "resetUses": admin_resetUses}


# -------------------------------------------------------------- GM bridge --
# Called by functions running in web pages (GM.* API).

_storage = read_json(STORAGE_FILE, {})


def op_getValue(script, key, default=None):
    with _lock:
        return _storage.get(script, {}).get(key, default)


def op_setValue(script, key, value):
    with _lock:
        _storage.setdefault(script, {})[key] = value
        write_json(STORAGE_FILE, _storage)


def op_deleteValue(script, key):
    with _lock:
        _storage.get(script, {}).pop(key, None)
        write_json(STORAGE_FILE, _storage)


def op_listValues(script):
    with _lock:
        return list(_storage.get(script, {}).keys())


def op_fetch(url, method="GET", headers=None, body=None, timeout=30):
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("only http(s) URLs can be fetched")
    data = body.encode("utf-8") if isinstance(body, str) else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers or {"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {"status": resp.status, "headers": dict(resp.headers),
                    "text": resp.read().decode("utf-8", errors="replace")}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "headers": dict(e.headers),
                "text": e.read().decode("utf-8", errors="replace")}


def op_saveFile(name, text, append=False):
    OUTPUT_DIR.mkdir(exist_ok=True)
    target = OUTPUT_DIR / Path(name).name  # never write outside ./output
    with _lock, target.open("a" if append else "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return str(target)


def op_notify(script, message):
    print(f"[{script}] {message}")


OPS = {f.__name__[3:]: f for f in (op_getValue, op_setValue, op_deleteValue, op_listValues,
                                   op_fetch, op_saveFile, op_notify)}


# ----------------------------------------------------------------- bundle --

def web_file(name):
    return (WEB_DIR / name).read_text(encoding="utf-8")


def menu_items(url):
    """Functions for this page first (custom rule order, then most used),
    plus the rest for the 'show all' toggle."""
    stats = read_json(STATS_FILE, {})
    rule = next((r for r in read_json(RULES_FILE, []) if url_matches([r["url"]], url)), None)
    pinned = {fid: i for i, fid in enumerate(rule["order"])} if rule else {}

    def sort_key(f):
        return (pinned.get(f["id"], len(pinned)), -stats.get(f["id"], 0), f["name"].lower())

    here, others = [], []
    for f in sorted(load_functions(), key=sort_key):
        item = {"id": f["id"], "name": f["name"], "description": f["description"],
                "uses": stats.get(f["id"], 0), "pinned": f["id"] in pinned,
                "sites": ", ".join(f["urls"]) or "All sites"}
        (here if applies(f, url) else others).append(item)
    return here, others


def build_bundle(url=None, fid=None):
    if fid:
        f = next((f for f in load_functions() if f["id"] == fid), None)
        if not f:
            config = {"error": "That function was deleted. Click the bookmark again to refresh the list."}
        else:
            with _lock:
                stats = read_json(STATS_FILE, {})
                stats[fid] = stats.get(fid, 0) + 1
                write_json(STATS_FILE, stats)
            print(f"[server] run {f['name']!r} on {url}")
            config = {"run": {"name": f["name"], "code": f["body"]}}
    else:
        here, others = menu_items(url or "")
        config = {"menu": {"here": here, "others": others,
                           "panel": op_getValue("__panel", "state")}}
    return web_file("runtime.js").replace("__CONFIG__", json.dumps(config))


def bookmarklet():
    js = web_file("bookmarklet.js").replace("__SERVER__", SERVER).replace("__TOKEN__", TOKEN)
    js = "\n".join(line.strip() for line in js.splitlines() if line.strip())
    return "javascript:" + quote(js, safe="")


def control_page():
    return web_file("control.html").replace("__TOKEN_JSON__", json.dumps(TOKEN))


def relay_page():
    return web_file("relay.html").replace("__TOKEN_JSON__", json.dumps(TOKEN))


# ----------------------------------------------------------------- server --

class Handler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _send(self, status, body, ctype, cors=True):
        data = body.encode("utf-8")
        self.send_response(status)
        if cors:
            self._cors()
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _allowed(self, need_token=True, same_origin=False):
        # Host check blocks DNS-rebinding; token blocks random websites;
        # same_origin limits admin actions to the control panel page itself.
        if self.headers.get("Host") not in ALLOWED_HOSTS:
            self._send(403, "bad host", "text/plain", cors=False)
            return False
        if same_origin and self.headers.get("Origin") not in ALLOWED_ORIGINS:
            self._send(403, "admin actions are only allowed from the control panel", "text/plain", cors=False)
            return False
        if need_token and not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            self._send(403, "bad token", "text/plain", cors=not same_origin)
            return False
        return True

    def _json_body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        url = urlparse(self.path)
        # Pages carrying the token are sent without CORS headers, so other
        # websites can't read them.
        if url.path == "/":
            if self._allowed(need_token=False):
                self._send(200, control_page(), "text/html", cors=False)
        elif url.path == "/relay":
            if self._allowed(need_token=False):
                self._send(200, relay_page(), "text/html", cors=False)
        elif url.path == "/bundle":
            if self._allowed():
                q = parse_qs(url.query)
                self._send(200, build_bundle(q.get("url", [""])[0], q.get("id", [None])[0]),
                           "application/javascript")
        else:
            self._send(404, "not found", "text/plain", cors=False)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api":
            if self._allowed():
                self._dispatch(OPS, cors=True)
        elif path == "/admin":
            if self._allowed(same_origin=True):
                self._dispatch(ADMIN_OPS, cors=False)
        else:
            self._send(404, "not found", "text/plain", cors=False)

    def _dispatch(self, ops, cors):
        try:
            msg = self._json_body()
            result = ops[msg["op"]](**(msg.get("args") or {}))
            self._send(200, json.dumps({"result": result}), "application/json", cors=cors)
        except Exception as e:  # report to the page instead of crashing
            self._send(200, json.dumps({"error": f"{type(e).__name__}: {e}"}), "application/json", cors=cors)

    def log_message(self, *args):
        pass  # keep the window readable; runs and notify() print what matters


def main():
    SCRIPTS_DIR.mkdir(exist_ok=True)
    try:
        httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        raise SystemExit(f"Port {PORT} is busy - is the server already running? Open {SERVER}")
    print(f"[server] control panel: {SERVER}")
    print("[server] keep this window open while you use the bookmarklet. Ctrl+C to stop.")
    if "--no-browser" not in sys.argv:
        webbrowser.open(SERVER)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] stopped")


if __name__ == "__main__":
    main()
