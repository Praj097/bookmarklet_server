# Bookmarklet script server

Run your own scripts on any website in your **normal Chrome, using your normal (corporate) profile**,
without installing an extension. You need one bookmark and one small Python server. The server uses only
the Python standard library, so there's nothing to `pip install`.

```
scripts/        <- put your scripts here (any size, as many as you like)
server.py       <- serves them to the bookmark
run_server.bat  <- double-click to start
```

## Setup (once)

1. Double-click **`run_server.bat`**. Leave that window open. A page opens at http://127.0.0.1:8765.
2. Drag the blue **Run scripts** button from that page onto your bookmarks bar.

## Daily use

1. Start `run_server.bat`.
2. On any website, click **Run scripts**.
   - Scripts whose `@match` fits the page run immediately.
   - If nothing matches, a picker lists all your scripts so you can choose one.
3. Edit or add files in `scripts/`. Changes apply the next time you click the bookmark, so you don't need
   to restart anything.

**First click on a site:** Chrome may ask whether to *allow access to other apps and services on this
device*. If you allow it, the bookmark talks to the server directly. If you block it, or your company or
the site blocks it, the bookmark opens a small **helper window** and works through that instead. It
remembers this choice for each site. Keep the helper window open (minimised is fine) while scripts run.

## Writing a script

```js
// ==UserScript==
// @name     My script
// @match    *://*.mycompany.com/*        (repeatable; also @include, @exclude, /regex/)
// ==/UserScript==

(async () => {
  const rows = [...document.querySelectorAll('table tr')].map(tr => tr.innerText);
  await GM.saveFile('rows.txt', rows.join('\n'));
  alert('saved ' + rows.length);
})();
```

A script with no `@match` only runs when you choose it from the picker.

### What scripts can do (`GM.*`)

| | |
| --- | --- |
| `GM.getValue(k, def)` / `GM.setValue(k, v)` / `deleteValue` / `listValues` | Saved on the server, so values are **shared across all sites** and survive restarts. |
| `GM.saveFile(name, text, append)` | Writes `output/<name>`. |
| `GM.fetch(url, {method, headers, body})` | Fetches **any** URL through the server, with no cross-site limits. It does **not** send your browser's logins. |
| `GM.fetchDoc(url)` | Loads another page of the **same site**, with your login, as a document you can query without leaving the page. Good for pagination and detail pages. |
| `GM.openWindow(url)` / `GM.goto(win, url)` | Opens a second window on the same site and drives it across page loads: click, fill in, read. |
| `GM.waitFor(selector, {root, timeout})`, `GM.sleep(ms)`, `GM.addStyle(css)`, `GM.notify(msg)` | Helpers. `notify` prints in the server window. |

Examples in `scripts/`:
- `hello_example`: shows a badge on example.com and counts runs.
- `export_links`: available from the picker on any page; appends the page's links to `output/links.csv`.
- `hn_multipage`: on news.ycombinator.com, reads 3 pages in the background and saves all titles to a CSV.

## Limits

- **Bookmark-triggered:** scripts run when you click the bookmark, not automatically when a page loads.
  Navigating to another page ends the script. For multi-page work, use `GM.fetchDoc` or `GM.openWindow`
  so the script stays on the original page.
- **Other sites' pages, with your login:** a script can't read or control another site's pages using your
  login. That's a browser rule. `GM.fetch` can reach other sites, but without your login.
- **Very strict sites:** a few sites block both ways of reaching the server, and you get a clear error
  message. Scripts can't run there. Very strict sites can also forbid running downloaded code, although
  the loader handles the common case of this.
- **Your private key:** the bookmark contains a private key, stored in `token.txt`, so other websites
  can't use your server. Don't share the bookmark. To make a new key, delete `token.txt`, restart, and
  drag the button again.
- **Company rules:** check that automating work systems or saving their data is allowed where you work.
