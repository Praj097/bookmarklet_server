// ==UserScript==
// @name        Export links
// @description Appends every link on this page to output/links.csv
// ==/UserScript==

const cell = (s) => '"' + String(s).replace(/"/g, '""').replace(/\s+/g, ' ').trim() + '"';
const rows = [...document.querySelectorAll('a[href]')]
  .filter((a) => a.href.startsWith('http'))
  .map((a) => [location.href, a.innerText, a.href].map(cell).join(','));

const saved = await GM.saveFile('links.csv', rows.join('\n') + '\n', true);
alert(`Saved ${rows.length} links to ${saved}`);
