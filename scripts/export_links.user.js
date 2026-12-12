// ==UserScript==
// @name     Export links
// No @match: this one is chosen from the picker on any page.
// ==/UserScript==

// Appends every link on the current page to output/links.csv
// (page_url, link_text, href).
(async () => {
  const cell = (s) => '"' + String(s).replace(/"/g, '""').replace(/\s+/g, ' ').trim() + '"';
  const rows = [...document.querySelectorAll('a[href]')]
    .filter((a) => a.href.startsWith('http'))
    .map((a) => [location.href, a.innerText, a.href].map(cell).join(','));

  const saved = await GM.saveFile('links.csv', rows.join('\n') + '\n', true);
  GM.notify(`saved ${rows.length} links from ${location.href}`);
  alert(`Saved ${rows.length} links to ${saved}`);
})();
