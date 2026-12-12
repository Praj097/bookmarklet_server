// ==UserScript==
// @name        Hacker News - top 3 pages
// @description Reads pages 1-3 in the background and saves all titles to a CSV
// @match       news.ycombinator.com
// ==/UserScript==

const cell = (s) => '"' + String(s).replace(/"/g, '""').trim() + '"';
const rows = ['page,rank,title,url'];
for (let p = 1; p <= 3; p++) {
  const doc = await GM.fetchDoc(`/news?p=${p}`);
  doc.querySelectorAll('tr.athing').forEach((tr) => {
    const a = tr.querySelector('.titleline > a');
    const rank = tr.querySelector('.rank')?.textContent.replace('.', '');
    if (a) rows.push([p, rank, a.textContent, a.href].map(cell).join(','));
  });
  await GM.sleep(500); // be polite between requests
}
const saved = await GM.saveFile('hn_top.csv', rows.join('\n') + '\n');
alert(`Saved ${rows.length - 1} stories to ${saved}`);
