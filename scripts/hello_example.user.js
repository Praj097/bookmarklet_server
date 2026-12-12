// ==UserScript==
// @name        Hello example
// @description Shows a badge and counts how many times it ran
// @match       example.com
// ==/UserScript==

const runs = (await GM.getValue('runs', 0)) + 1;
await GM.setValue('runs', runs);

document.getElementById('gm-badge')?.remove();
const badge = document.createElement('div');
badge.id = 'gm-badge';
badge.textContent = `Function works - run #${runs}`;
badge.style.cssText = 'position:fixed;bottom:16px;left:16px;z-index:2147483647;background:#111;color:#fff;' +
  'padding:8px 12px;border-radius:8px;font:13px system-ui,sans-serif';
document.body.appendChild(badge);
GM.notify(`example.com run #${runs}`);
