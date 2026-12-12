// ==UserScript==
// @name     Hello example
// @match    *://example.com/*
// @match    *://www.example.com/*
// ==/UserScript==

// Minimal demo: shows a badge and counts runs in server-side storage.
(async () => {
  const runs = (await GM.getValue('runs', 0)) + 1;
  await GM.setValue('runs', runs);

  GM.addStyle(`
    #gm-badge { position: fixed; bottom: 16px; right: 16px; z-index: 2147483647;
                background: #111; color: #fff; padding: 8px 12px; border-radius: 8px;
                font: 13px system-ui, sans-serif; }
  `);
  document.getElementById('gm-badge')?.remove();
  const badge = document.createElement('div');
  badge.id = 'gm-badge';
  badge.textContent = `Script server works - run #${runs}`;
  document.body.appendChild(badge);

  GM.notify(`example.com run #${runs}`);
})();
