"""
Local script server for bookmarklets.

Keep any number of userscripts in ./scripts. One small "loader" bookmarklet
asks this server which scripts match the current page, downloads them and
runs them. Scripts can be any size, are re-read on every click (edit and
click again), and get a GM.* API backed by this server:

    GM.getValue / setValue / deleteValue / listValues   shared across ALL sites
    GM.fetch(url, {method, headers, body})              any site, no CORS (no browser cookies)
    GM.saveFile(name, text, append=false)               writes ./output/<name>
    GM.notify(message)                                  prints in the server window
    GM.fetchDoc(url)                                    same-site page as a parsed document (with your login)
    GM.openWindow(url) / GM.goto(win, url)              drive a same-site window across page loads
    GM.waitFor(selector, {root, timeout}) / GM.sleep(ms) / GM.addStyle(css)

Uses only the Python standard library. Run:  python server.py  [--no-browser]
Then open http://127.0.0.1:8765 and drag the bookmarklet to your bookmarks bar.
"""

import json
import re
import secrets
import sys
import threading
import urllib.error
import urllib.request
import webbrowser
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

HOST, PORT = "127.0.0.1", 8765
SERVER = f"http://{HOST}:{PORT}"

ROOT = Path(__file__).resolve().parent
SCRIPTS_DIR = ROOT / "scripts"
OUTPUT_DIR = ROOT / "output"
STORAGE_FILE = ROOT / "storage.json"
TOKEN_FILE = ROOT / "token.txt"

HEADER_RE = re.compile(r"//\s*==UserScript==(.*?)//\s*==/UserScript==", re.S)
META_RE = re.compile(r"^\s*//\s*@([\w-]+)(?:\s+(.*?))?\s*$", re.M)


def load_token():
    """Secret baked into your bookmarklet so other websites can't use the server."""
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(24)
    TOKEN_FILE.write_text(token, encoding="utf-8")
    return token


TOKEN = load_token()


# ---------------------------------------------------------------- scripts --

def match_to_regex(pattern):
    """@match / @include pattern -> regex. Supports `*://*.site.com/*`, globs,
    `<all_urls>` and raw regexes written as `/.../`."""
    if pattern in ("<all_urls>", "*"):
        return re.compile(r"^(https?|file)://")
    if len(pattern) > 2 and pattern.startswith("/") and pattern.endswith("/"):
        return re.compile(pattern[1:-1])

    m = re.match(r"^(\*|https?|file)://([^/]*)(/.*)?$", pattern)
    if not m:
        return re.compile("^" + re.escape(pattern).replace(r"\*", ".*") + "$")

    scheme, host, path = m.group(1), m.group(2), m.group(3) or "/*"
    scheme_re = "https?" if scheme == "*" else re.escape(scheme)
    if host == "*":
        host_re = r"[^/]*"
    elif host.startswith("*."):
        host_re = r"(?:[^/]*\.)?" + re.escape(host[2:])  # site.com and its subdomains
    else:
        host_re = re.escape(host).replace(r"\*", r"[^/]*")
    host_re += r"(?::\d+)?"
    path_re = re.escape(path).replace(r"\*", ".*")
    return re.compile(f"^{scheme_re}://{host_re}{path_re}$")


def load_scripts():
    scripts = []
    for path in sorted(SCRIPTS_DIR.glob("*.js")):
        code = path.read_text(encoding="utf-8")
        s = {"name": path.stem.removesuffix(".user"), "file": path.name,
             "match": [], "exclude": [], "code": code}
        header = HEADER_RE.search(code)
        if header:
            for key, value in META_RE.findall(header.group(1)):
                value = (value or "").strip()
                if key in ("match", "include"):
                    s["match"].append(value)
                elif key == "exclude":
                    s["exclude"].append(value)
                elif key == "name":
                    s["name"] = value
        scripts.append(s)
    return scripts


def matches(script, url):
    try:
        return (any(match_to_regex(p).search(url) for p in script["match"])
                and not any(match_to_regex(p).search(url) for p in script["exclude"]))
    except re.error as e:
        print(f"[server] bad pattern in {script['file']}: {e}")
        return False


# --------------------------------------------------------------- GM bridge --

_lock = threading.Lock()


def _load_storage():
    if STORAGE_FILE.exists():
        try:
            return json.loads(STORAGE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print("[server] storage.json is corrupt, starting empty")
    return {}


_storage = _load_storage()


def _save_storage():
    STORAGE_FILE.write_text(json.dumps(_storage, indent=2), encoding="utf-8")


def op_getValue(script, key, default=None):
    with _lock:
        return _storage.get(script, {}).get(key, default)


def op_setValue(script, key, value):
    with _lock:
        _storage.setdefault(script, {})[key] = value
        _save_storage()


def op_deleteValue(script, key):
    with _lock:
        _storage.get(script, {}).pop(key, None)
        _save_storage()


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

# Sent to the page and run by the bookmarklet as new Function('__gmT', code).
# __gmT is the bookmarklet's transport ({bundle(query), api(op, args)}), either
# direct fetch or the relay window. __CONFIG__ is replaced with the scripts to run.
RUNTIME_JS = r"""
const CFG = __CONFIG__;
const api = (op, args) => __gmT.api(op, args);
// Run code with one argument. Sites whose security policy forbids eval but
// allows inline <script> (common) get the code as a script tag instead.
const runCode = (code, argName, arg) => {
  try { return new Function(argName, code)(arg); } catch (e) {
    if (!(e instanceof EvalError)) throw e;
    const key = '__gm_arg_' + Math.random().toString(36).slice(2);
    window[key] = arg;
    const s = document.createElement('script');
    s.textContent = '(function(' + argName + '){' + code + '\n})(window.' + key + ')';
    document.documentElement.appendChild(s);
    s.remove();
    delete window[key];
  }
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const waitFor = async (selector, { root = document, timeout = 15000 } = {}) => {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const el = root.querySelector(selector);
    if (el) return el;
    await sleep(200);
  }
  throw new Error('Timed out waiting for ' + selector);
};
const goto = async (win, url, timeout = 30000) => {
  const before = win.document;
  win.location.href = url;
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    await sleep(200);
    let doc;
    try { doc = win.document; } catch (e) {
      throw new Error('That window left this site - only same-site pages can be controlled');
    }
    if (doc !== before && doc.readyState === 'complete') return doc;
  }
  throw new Error('Timed out loading ' + url);
};
const makeGM = (script) => ({
  getValue: (key, def = null) => api('getValue', { script, key, default: def }),
  setValue: (key, value) => api('setValue', { script, key, value }),
  deleteValue: (key) => api('deleteValue', { script, key }),
  listValues: () => api('listValues', { script }),
  fetch: (url, o = {}) => api('fetch', { url, method: o.method || 'GET',
                                         headers: o.headers || null, body: o.body || null }),
  saveFile: (name, text, append = false) => api('saveFile', { name, text: String(text), append }),
  notify: (message) => api('notify', { script, message: String(message) }),
  fetchDoc: async (url) => {
    const r = await fetch(url, { credentials: 'include' });
    return new DOMParser().parseFromString(await r.text(), 'text/html');
  },
  openWindow: async (url) => {
    const w = window.open('', 'gm_' + Date.now());
    if (!w) throw new Error('Popup blocked - allow popups for this site');
    await goto(w, url);
    return w;
  },
  goto, waitFor, sleep,
  addStyle: (css) => {
    const el = document.createElement('style');
    el.textContent = css;
    (document.head || document.documentElement).appendChild(el);
    return el;
  },
});
const runOne = (s) => {
  try {
    runCode(s.code + '\n//# sourceURL=userscript:' + encodeURIComponent(s.name), 'GM', makeGM(s.name));
  } catch (e) {
    console.error('[userscript ' + s.name + ']', e);
    alert('Script "' + s.name + '" failed: ' + e.message);
  }
};
const loadAndRun = async (query) => {
  runCode(await __gmT.bundle(query), '__gmT', __gmT);
};
const showPicker = () => {
  document.getElementById('gm-picker')?.remove();
  const box = document.createElement('div');
  box.id = 'gm-picker';
  box.style.cssText = 'position:fixed;top:16px;right:16px;z-index:2147483647;background:#fff;color:#111;' +
    'border:1px solid #ccc;border-radius:8px;padding:10px;font:14px system-ui,sans-serif;' +
    'box-shadow:0 4px 16px rgba(0,0,0,.2);max-height:70vh;overflow:auto;min-width:220px';
  box.innerHTML = '<b>No script matches this page - pick one:</b>';
  for (const name of CFG.all) {
    const b = document.createElement('button');
    b.textContent = name;
    b.style.cssText = 'display:block;width:100%;margin-top:6px;padding:6px;cursor:pointer;text-align:left';
    b.onclick = () => { box.remove(); loadAndRun('name=' + encodeURIComponent(name)); };
    box.appendChild(b);
  }
  const close = document.createElement('button');
  close.textContent = 'Close';
  close.style.cssText = 'margin-top:10px;padding:4px 10px;cursor:pointer';
  close.onclick = () => box.remove();
  box.appendChild(close);
  document.body.appendChild(box);
};
if (CFG.scripts.length) CFG.scripts.forEach(runOne);
else if (CFG.all.length) showPicker();
else alert('The scripts folder is empty.');
"""


def build_bundle(url=None, name=None):
    scripts = load_scripts()
    if name:
        chosen = [s for s in scripts if s["name"] == name]
    else:
        chosen = [s for s in scripts if url and matches(s, url)]
    print(f"[server] {name or url} -> {', '.join(s['name'] for s in chosen) or '(picker)'}")
    config = {"scripts": [{"name": s["name"], "code": s["code"]} for s in chosen],
              "all": [s["name"] for s in scripts]}
    return RUNTIME_JS.replace("__CONFIG__", json.dumps(config))


# The bookmark itself. It talks to the server one of two ways:
#  - direct: fetch() to 127.0.0.1 (fast; Chrome may ask "allow access to local
#    network" once per site, and some sites / company policies block it)
#  - relay: opens a small window on the server and passes messages through it
#    (works where direct is blocked). Once direct fails on a site, that site
#    uses relay from then on.
BOOKMARKLET_JS = r"""(async()=>{
const S='__SERVER__',T='__TOKEN__',K='gm_relay_mode';
const direct={
 bundle:async q=>{const r=await fetch(S+'/bundle?'+q,{headers:{'X-Token':T}});if(!r.ok)throw new Error('HTTP '+r.status);return r.text()},
 api:async(op,args)=>{const r=await fetch(S+'/api',{method:'POST',headers:{'Content-Type':'application/json','X-Token':T},body:JSON.stringify({op,args})});const j=await r.json();if(j.error)throw new Error(j.error);return j.result}};
const relay=()=>new Promise((ok,fail)=>{
 const w=window.open(S+'/relay','gm_relay','width=380,height=170');
 if(!w)return fail(new Error('Popup blocked - allow popups for this site, then click again'));
 const pend={};let n=0;
 const send=m=>new Promise((res,rej)=>{const id=++n;pend[id]=[res,rej];w.postMessage({...m,id,token:T},S)});
 const t=setTimeout(()=>fail(new Error('Helper window did not answer. The security settings of this site block both ways of '+'reaching the script server, so scripts cannot run here. Close the helper window.')),8000);
 window.addEventListener('message',e=>{
  if(e.source!==w||e.origin!==S)return;const d=e.data||{};
  if(d.gmRelayReady){clearTimeout(t);ok({w,bundle:q=>send({kind:'bundle',query:q}),api:(op,args)=>send({kind:'api',op,args})})}
  else if(pend[d.gmReply]){const[res,rej]=pend[d.gmReply];delete pend[d.gmReply];d.error?rej(new Error(d.error)):res(d.result)}});
});
const run=(c,t)=>{try{new Function('__gmT',c)(t)}catch(e){if(!(e instanceof EvalError))throw e;
 const s=document.createElement('script');s.textContent='(function(__gmT){'+c+'\n})(window.__gmT)';
 document.documentElement.appendChild(s);s.remove()}};
const q='url='+encodeURIComponent(location.href);
let tr=window.__gmT,code;
try{
 if(tr&&tr.w&&tr.w.closed)tr=null;
 if(!tr&&!localStorage.getItem(K)){try{code=await direct.bundle(q);tr=direct}catch(e){localStorage.setItem(K,'1')}}
 if(!tr)tr=await relay();
 window.__gmT=tr;
 run(code||await tr.bundle(q),tr);
}catch(e){alert('Script server: '+e.message+'\n\nIs run_server.bat running?')}
})();void 0"""


def bookmarklet():
    js = BOOKMARKLET_JS.replace("__SERVER__", SERVER).replace("__TOKEN__", TOKEN)
    return "javascript:" + quote(js, safe="")


def relay_page():
    """Helper window used when a site can't call the server directly. Only the
    window that opened it may talk to it, and only with the right token."""
    return f"""<!doctype html><meta charset=utf-8><title>Script server helper</title>
<body style="font:14px system-ui,sans-serif;margin:16px;color:#333">
<b>Script server helper</b><p id=s>Connecting...</p>
<script>
const T = {json.dumps(TOKEN)}, opener = window.opener, s = document.getElementById('s');
if (!opener) s.textContent = 'Not connected: either this was opened directly, or the site you clicked the '
  + 'bookmark on blocks helper windows (its security settings). You can close this window.';
window.addEventListener('message', async (e) => {{
  const m = e.data;
  if (e.source !== opener || !m || m.token !== T) return;
  const reply = (d) => opener.postMessage({{ gmReply: m.id, ...d }}, e.origin);
  try {{
    if (m.kind === 'bundle') {{
      const r = await fetch('/bundle?' + m.query, {{ headers: {{ 'X-Token': T }} }});
      reply({{ result: await r.text() }});
    }} else {{
      const r = await fetch('/api', {{ method: 'POST', headers: {{ 'Content-Type': 'application/json', 'X-Token': T }},
                                      body: JSON.stringify({{ op: m.op, args: m.args }}) }});
      const j = await r.json();
      reply(j.error ? {{ error: j.error }} : {{ result: j.result }});
    }}
  }} catch (err) {{ reply({{ error: String(err.message || err) }}); }}
}});
if (opener) {{
  opener.postMessage({{ gmRelayReady: true }}, '*');
  s.textContent = 'Connected. Keep this small window open while scripts run (you can minimise it).';
}}
</script>"""


def home_page():
    rows = []
    for s in load_scripts():
        pats = escape(", ".join(s["match"])) or "<i>picker only</i>"
        rows.append(f"<tr><td>{escape(s['name'])}</td><td>{escape(s['file'])}</td><td>{pats}</td></tr>")
    return f"""<!doctype html><meta charset=utf-8><title>Script server</title>
<body style="font:15px system-ui,sans-serif;max-width:760px;margin:40px auto;line-height:1.5">
<h2>Script server is running</h2>
<p><b>1.</b> Drag this onto your bookmarks bar:
 <a href="{escape(bookmarklet())}" style="padding:6px 12px;background:#1a73e8;color:#fff;border-radius:6px;text-decoration:none">Run scripts</a></p>
<p><b>2.</b> On any page, click <b>Run scripts</b>. Scripts whose <code>@match</code> fits the page run;
if none match, a picker lists all scripts.</p>
<p><b>3.</b> Edit files in <code>{escape(str(SCRIPTS_DIR))}</code> - changes apply on the next click.</p>
<h3>Scripts</h3>
<table border=1 cellpadding=6 style="border-collapse:collapse">
<tr><th>Name</th><th>File</th><th>Runs on</th></tr>{''.join(rows) or '<tr><td colspan=3>none yet</td></tr>'}</table>
<p style="color:#666"><small>The bookmarklet contains a private key. Don't share it; delete token.txt and
re-drag the button to make a new one.</small></p>"""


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

    def _allowed(self, need_token=True):
        # Host check blocks DNS-rebinding; token blocks random websites.
        if self.headers.get("Host") not in (f"{HOST}:{PORT}", f"localhost:{PORT}"):
            self._send(403, "bad host", "text/plain", cors=False)
            return False
        if need_token and not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            self._send(403, "bad token", "text/plain")
            return False
        return True

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            # No CORS headers here, so other sites can't read the token off this page.
            if self._allowed(need_token=False):
                self._send(200, home_page(), "text/html", cors=False)
        elif url.path == "/relay":
            if self._allowed(need_token=False):
                self._send(200, relay_page(), "text/html", cors=False)
        elif url.path == "/bundle":
            if self._allowed():
                q = parse_qs(url.query)
                self._send(200, build_bundle(q.get("url", [None])[0], q.get("name", [None])[0]),
                           "application/javascript")
        else:
            self._send(404, "not found", "text/plain", cors=False)

    def do_POST(self):
        if urlparse(self.path).path != "/api":
            return self._send(404, "not found", "text/plain", cors=False)
        if not self._allowed():
            return
        try:
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            result = OPS[msg["op"]](**(msg.get("args") or {}))
            self._send(200, json.dumps({"result": result}), "application/json")
        except Exception as e:  # report to the page instead of crashing
            self._send(200, json.dumps({"error": f"{type(e).__name__}: {e}"}), "application/json")

    def log_message(self, *args):
        pass  # keep the window readable; build_bundle/notify print what matters


def main():
    SCRIPTS_DIR.mkdir(exist_ok=True)
    try:
        httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        raise SystemExit(f"Port {PORT} is busy - is the server already running? Open {SERVER}")
    print(f"[server] running at {SERVER}  (scripts: {SCRIPTS_DIR})")
    print("[server] keep this window open while you use the bookmarklet. Ctrl+C to stop.")
    if "--no-browser" not in sys.argv:
        webbrowser.open(SERVER)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] stopped")


if __name__ == "__main__":
    main()
