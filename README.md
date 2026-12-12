# Functions: one bookmark for all your page tools

Save JavaScript "functions" on a small local server, then run any of them on any website from **one
bookmark**. It works in your normal Chrome and your normal (corporate) profile, and needs no extension.
The server uses only the Python standard library, so there's nothing to `pip install`.

## Setup (once)

1. Double-click **`run_server.bat`** and leave that window open. The **control panel** opens at
   http://127.0.0.1:8765.
2. Drag the blue **⚡ Functions** button at the top of the control panel onto your bookmarks bar.
   If the bookmarks bar is hidden, press Ctrl+Shift+B.

You never need another bookmark. New and edited functions show up in it automatically.

## Adding a function (control panel)

Fill in the form and click **Save function** (or press Ctrl+S):

| Field | |
| --- | --- |
| **Title** | Name shown in the panel. |
| **Description** | Optional one-line note shown under the title. |
| **Runs on** | One site per line. **Leave it empty to show the function on all sites.** `linkedin.com` means that site and its subdomains, any page. `linkedin.com/in/` means pages under that path. `*` is a wildcard. |
| **Code** | JavaScript that runs on the page. `await` works directly. |

Each saved function has **Edit** and **Delete** buttons and a usage count.

## Using it on a website

Click **⚡ Functions** in the bookmarks bar. A panel opens on the page:

- It lists the functions for this site, **most used first**. Click one to run it.
- **Search** box: type to filter, then press **Enter** to run the first match or **Esc** to close.
- **Show other sites' functions** also lists functions made for other sites.
- **Drag** the dark title bar to move the panel. It can't leave the screen.
- **–** minimises the panel to its title bar, and double-clicking the title bar does the same.
  **×** closes it.
- The panel remembers its position and whether it was minimised, on every site.

The first time you use it on a site, Chrome may ask to *allow access to apps on this device*. Allow it.
If you block it, or your company or the site blocks it, a small **helper window** opens instead. Keep
the helper window open (minimised is fine) while you work. A few very strict sites block both
methods; those show a clear message saying the functions can't run there.

## Custom order for specific sites

Normally the order is **most used across all sites**. In **Custom order for specific sites** you can
add a site, such as `mycompany.com/reports/`, and pin chosen functions to the top in your own order
(📌). The rest follow by usage. Click **Save rules** when you're done.

## Helpers inside your code (`GM.*`)

| | |
| --- | --- |
| `await GM.saveFile(name, text, append)` | Writes a file into `output/`. |
| `await GM.getValue(key, def)` / `GM.setValue(key, v)` | Remembers values, shared across all sites. |
| `await GM.fetch(url, {method, headers, body})` | Fetches **any** site through the server and returns `{status, text}`. It does not send your browser's logins. |
| `await GM.fetchDoc(url)` | Loads another page of **this** site, with your login, as a document. Good for pagination. |
| `await GM.openWindow(url)` / `GM.goto(win, url)` | Drives a second window on this site through page loads. |
| `await GM.waitFor(selector)`, `GM.sleep(ms)` | Waits for an element, or pauses. |
| `GM.addStyle(css)`, `GM.notify(msg)` | Adds CSS to the page, or prints in the server window. |

## Files

```
run_server.bat    start here
server.py         the server
web/              control panel, in-page panel, bookmark and helper window code
scripts/          your functions, one .js file each (safe to back up or copy to another PC)
output/           files written by GM.saveFile
stats.json        usage counts      rules.json   custom order rules
token.txt         private key inside your bookmark. Don't share it. Delete it and re-drag the bookmark to change it.
```

Before automating work systems or saving their data, check that it's allowed where you work.
