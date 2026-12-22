/* The existing hash is the route. Only explicit view controls belong in the
 * query string. Reports, review notes and device storage are never serialized. */
(() => {
  'use strict';
  const isRecord = value => value && typeof value === 'object' && !Array.isArray(value);
  function decode() {
    try {
      const value = JSON.parse(new URLSearchParams(location.search).get('view'));
      if (isRecord(value) && value.v === 1) return value;
    } catch { /* An invalid view can still have a valid legacy tab hash. */ }
  }
  const initial = decode();
  const readers = new Map();
  let tab, syncTimer, feedbackTimer;
  // While a tab is loading, keep its incoming selections. Once mounted, use
  // its live state, including when a new data release rebuilds the controls.
  function read(name) {
    if (readers.has(name)) return readers.get(name)();
    if (isRecord(initial?.[name])) return initial[name];
  }
  function register(name, reader) {
    readers.set(name, reader);
    changed();
  }
  function sync() {
    clearTimeout(syncTimer);
    syncTimer = undefined;
    const view = {v:1};
    const names = tab === 'treatment-map' ? ['map','mapStudies'] : [tab];
    for (const name of ['options','advanced',...names]) {
      const value = read(name);
      if (name === 'mapStudies' && (view.map?.mode !== 'node' || view.map.network || value?.node !== view.map.node)) continue;
      if (isRecord(value) && Object.keys(value).length) view[name] = value;
    }
    const url = new URL(location.href);
    url.searchParams.set('view', JSON.stringify(view));
    if (url.href !== location.href) {
      try { history.replaceState(history.state, '', url.href); }
      catch { /* A browser can throttle history updates. Copy still uses the current snapshot. */ }
    }
    return url.href;
  }
  function changed() {
    // Coalesce the click, change and render events from a single interaction.
    if (tab && syncTimer === undefined) syncTimer = setTimeout(sync, 80);
  }

  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'copy-view-link';
  button.title = 'Copy a link with your current tab and selections';
  button.setAttribute('aria-label', 'Copy link to this view');
  button.innerHTML = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m10 13 4-4M8 10l-3 3a4.25 4.25 0 0 0 6 6l3-3M10 8l3-3a4.25 4.25 0 0 1 6 6l-3 3"/></svg><span aria-live="polite">Copy link</span>';
  const label = button.querySelector('span');
  function resetLabel() {
    clearTimeout(feedbackTimer);
    label.textContent = 'Copy link';
  }
  async function copy(url) {
    try {
      await navigator.clipboard.writeText(url);
      return true;
    } catch {
      // Non-secure HTTP hosts and some embedded browsers lack Clipboard API access.
      const field = document.createElement('textarea');
      field.className = 'copy-link-fallback';
      field.readOnly = true;
      field.value = url;
      document.body.append(field);
      field.select();
      try { return document.execCommand('copy'); }
      catch { return false; }
      finally { field.remove(); button.focus({preventScroll:true}); }
    }
  }
  button.addEventListener('click', async () => {
    const url = sync();
    if (!await copy(url)) {
      window.prompt('Copy this link to share the current view', url);
      return;
    }
    resetLabel();
    label.textContent = 'Link copied ✓';
    feedbackTimer = setTimeout(resetLabel, 1800);
  });
  function show(name) {
    if (tab !== name) resetLabel();
    tab = name;
    place();
    changed();
  }
  function place() {
    const heading = tab === 'articles' ? document.getElementById('study-link-tools') :
      tab === 'treatment-map' ? document.querySelector('#treatment-map-root .tm-heading') :
      document.querySelector('#analysis-' + tab + ' > .panel-heading, #view-' + tab + ' > .app-identity');
    if (heading && heading !== button.parentElement) heading.append(button);
  }
  for (const event of ['input','change','click','submit']) document.addEventListener(event, changed, true);
  globalThis.SharedView = {active:!!initial, read, register, changed, show, place};
})();
