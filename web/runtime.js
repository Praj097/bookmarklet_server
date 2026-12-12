// Sent to the page by the server and run by the bookmarklet as
// new Function('__gmT', code). __gmT is the bookmarklet's connection to the
// server ({bundle(query), api(op, args)}). __CONFIG__ is filled in by the
// server: either {menu: ...} to show the panel, or {run: ...} to run one function.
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

// ------------------------------------------------------------- GM API --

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

// ------------------------------------------------------- run a function --

if (CFG.error) alert(CFG.error);

if (CFG.run) {
  const f = CFG.run;
  // Wrapped in an async function so `await` works at the top of a function's code.
  const fail = 'alert(' + JSON.stringify('Function "' + f.name + '" failed: ') + ' + (e && e.message || e))';
  const wrapped = '(async () => {\n' + f.code + '\n})().catch((e) => { console.error(e); ' + fail + '; });'
    + '\n//# sourceURL=function:' + encodeURIComponent(f.name);
  try {
    runCode(wrapped, 'GM', makeGM(f.name));
  } catch (e) {
    console.error('[function ' + f.name + ']', e);
    alert('Function "' + f.name + '" failed: ' + e.message);
  }
}

// ---------------------------------------------------------------- panel --

if (CFG.menu) {
  const M = CFG.menu;
  const HOST_ID = 'gm-functions-panel';
  const WIDTH = 320;
  document.getElementById(HOST_ID)?.remove();
  window.__gmPanelCleanup?.();

  // Shadow DOM keeps the page's CSS from messing with the panel (and vice versa).
  const host = document.createElement('div');
  host.id = HOST_ID;
  host.style.cssText = 'all:initial;position:fixed;z-index:2147483647;top:0;left:0';
  const root = host.attachShadow({ mode: 'open' });
  root.innerHTML = `
<style>
  * { box-sizing: border-box; font-family: system-ui, -apple-system, 'Segoe UI', sans-serif; }
  .panel { width: ${WIDTH}px; background: #fff; color: #1f2328; border: 1px solid #d0d7de;
           border-radius: 10px; box-shadow: 0 8px 28px rgba(0,0,0,.22); overflow: hidden; font-size: 13px; }
  .head { display: flex; align-items: center; gap: 6px; padding: 8px 8px 8px 12px; background: #1f2328;
          color: #fff; cursor: grab; user-select: none; touch-action: none; }
  .head.dragging { cursor: grabbing; }
  .title { font-weight: 600; flex: 1; }
  .head button { all: unset; width: 24px; height: 24px; border-radius: 5px; text-align: center;
                 line-height: 24px; cursor: pointer; font-size: 15px; color: #fff; }
  .head button:hover { background: rgba(255,255,255,.18); }
  .body { padding: 8px; }
  .min .body { display: none; }
  .q { width: 100%; padding: 7px 9px; border: 1px solid #d0d7de; border-radius: 6px; font-size: 13px;
       outline: none; color: #1f2328; background: #fff; }
  .q:focus { border-color: #0969da; box-shadow: 0 0 0 3px rgba(9,105,218,.15); }
  .list { margin-top: 6px; max-height: min(55vh, 420px); overflow-y: auto; }
  .item { all: unset; display: block; width: 100%; box-sizing: border-box; padding: 7px 9px;
          border-radius: 6px; cursor: pointer; }
  .item:hover, .item:focus-visible { background: #f0f6ff; }
  .row { display: flex; align-items: center; gap: 6px; }
  .name { font-weight: 600; flex: 1; font-size: 13px; color: #1f2328; }
  .uses { font-size: 11px; color: #57606a; background: #eaeef2; border-radius: 10px; padding: 1px 7px; }
  .pin { font-size: 11px; }
  .desc { color: #57606a; font-size: 12px; margin-top: 2px; }
  .other .name { color: #57606a; }
  .sites { color: #8c959f; font-size: 11px; margin-top: 2px; }
  .sep { color: #8c959f; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; margin: 8px 9px 2px; }
  .empty { color: #57606a; padding: 10px 9px; }
  .foot { display: flex; align-items: center; justify-content: space-between; margin-top: 6px;
          padding: 6px 2px 0; border-top: 1px solid #eaeef2; color: #57606a; font-size: 12px; }
  .foot label { display: flex; align-items: center; gap: 5px; cursor: pointer; }
  .status { margin-top: 6px; font-size: 12px; color: #1a7f37; min-height: 0; }
  .status.err { color: #cf222e; }
</style>
<div class="panel">
  <div class="head" title="Drag to move">
    <span class="title">Functions</span>
    <button class="btn-min" title="Minimise">&#8211;</button>
    <button class="btn-close" title="Close">&#215;</button>
  </div>
  <div class="body">
    <input class="q" placeholder="Search functions..." spellcheck="false">
    <div class="list"></div>
    <div class="foot">
      <label><input type="checkbox" class="all"> Show other sites' functions</label>
      <span class="count"></span>
    </div>
    <div class="status"></div>
  </div>
</div>`;
  const $ = (sel) => root.querySelector(sel);
  const panel = $('.panel'), head = $('.head'), list = $('.list'), q = $('.q');
  const showAll = $('.all'), status = $('.status'), btnMin = $('.btn-min');
  $('.count').textContent = M.here.length + ' here';
  if (!M.others.length) $('.foot label').style.visibility = 'hidden';

  // --- position, minimise, persistence (shared across sites via the server)
  const saved = M.panel || {};
  let x = typeof saved.x === 'number' ? saved.x : window.innerWidth - WIDTH - 16;
  let y = typeof saved.y === 'number' ? saved.y : 16;
  let minimised = !!saved.min;
  const save = () => api('setValue', { script: '__panel', key: 'state', value: { x, y, min: minimised } }).catch(() => {});
  const clamp = () => {
    const r = panel.getBoundingClientRect();
    // Visible area without scrollbars. Old pages without a doctype ("quirks
    // mode", e.g. Hacker News) report it on <body> instead of <html>.
    const vp = document.compatMode === 'CSS1Compat' ? document.documentElement : document.body;
    const vw = vp.clientWidth || window.innerWidth;
    const vh = vp.clientHeight || window.innerHeight;
    x = Math.round(Math.min(Math.max(0, x), Math.max(0, vw - r.width)));
    y = Math.round(Math.min(Math.max(0, y), Math.max(0, vh - r.height)));
    host.style.left = x + 'px';
    host.style.top = y + 'px';
  };
  const setMin = (v) => {
    minimised = v;
    panel.classList.toggle('min', v);
    btnMin.innerHTML = v ? '&#9634;' : '&#8211;';
    btnMin.title = v ? 'Restore' : 'Minimise';
    clamp();
  };

  head.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || e.target.closest('button')) return;
    e.preventDefault();
    const dx = e.clientX - x, dy = e.clientY - y;
    head.setPointerCapture(e.pointerId);
    head.classList.add('dragging');
    const move = (ev) => { x = ev.clientX - dx; y = ev.clientY - dy; clamp(); };
    const up = () => {
      head.removeEventListener('pointermove', move);
      head.removeEventListener('pointerup', up);
      head.removeEventListener('pointercancel', up);
      head.classList.remove('dragging');
      save();
    };
    head.addEventListener('pointermove', move);
    head.addEventListener('pointerup', up);
    head.addEventListener('pointercancel', up);
  });
  head.addEventListener('dblclick', (e) => { if (!e.target.closest('button')) { setMin(!minimised); save(); } });
  btnMin.onclick = () => { setMin(!minimised); save(); };
  const close = () => { host.remove(); window.__gmPanelCleanup?.(); };
  $('.btn-close').onclick = close;
  window.addEventListener('resize', clamp);
  window.__gmPanelCleanup = () => { window.removeEventListener('resize', clamp); delete window.__gmPanelCleanup; };

  // Keep typing in the panel from triggering the page's keyboard shortcuts.
  for (const type of ['keydown', 'keyup', 'keypress']) host.addEventListener(type, (e) => e.stopPropagation());

  // --- list
  const setStatus = (text, err = false) => { status.textContent = text; status.classList.toggle('err', err); };
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };
  const visible = () => {
    const term = q.value.trim().toLowerCase();
    const hit = (f) => !term || (f.name + ' ' + f.description).toLowerCase().includes(term);
    return { here: M.here.filter(hit), others: showAll.checked ? M.others.filter(hit) : [] };
  };
  const runFunction = async (f, btn) => {
    setStatus('Running "' + f.name + '"...');
    try {
      const code = await __gmT.bundle('id=' + encodeURIComponent(f.id) + '&url=' + encodeURIComponent(location.href));
      runCode(code, '__gmT', __gmT);
      f.uses += 1;
      btn.querySelector('.uses').textContent = f.uses + '×';
      setStatus('Ran "' + f.name + '"');
    } catch (e) {
      setStatus('Failed: ' + e.message, true);
    }
  };
  const itemButton = (f, other) => {
    const b = el('button', 'item' + (other ? ' other' : ''));
    const row = el('div', 'row');
    if (f.pinned) row.append(el('span', 'pin', '📌'));
    row.append(el('span', 'name', f.name), el('span', 'uses', f.uses + '×'));
    b.append(row);
    if (f.description) b.append(el('div', 'desc', f.description));
    if (other) b.append(el('div', 'sites', 'For: ' + f.sites));
    b.title = 'Run "' + f.name + '" on this page';
    b.onclick = () => runFunction(f, b);
    return b;
  };
  const render = () => {
    const v = visible();
    list.replaceChildren();
    if (!v.here.length && !v.others.length) {
      list.append(el('div', 'empty', M.here.length || M.others.length
        ? 'No functions match your search.'
        : 'No functions yet. Add some on the control panel (http://127.0.0.1:8765).'));
    }
    v.here.forEach((f) => list.append(itemButton(f, false)));
    if (v.others.length) {
      list.append(el('div', 'sep', 'Other sites'));
      v.others.forEach((f) => list.append(itemButton(f, true)));
    }
    clamp();
  };
  q.addEventListener('input', render);
  q.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') list.querySelector('.item')?.click();
    if (e.key === 'Escape') close();
  });
  showAll.addEventListener('change', render);

  document.documentElement.appendChild(host);
  setMin(minimised);
  render();
  if (!minimised) q.focus({ preventScroll: true });
}
