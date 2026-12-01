import {addFontFamilies, fontFamilies, fontAvailable, fontFamilyName, primaryFontFamily, refreshFontAvailability} from './font-catalog.mjs';

export function createFontPicker({capture, release, apply, notify}) {
  const controller = new AbortController();
  const listen = (node, type, action, options = {}) => node.addEventListener(type, action, {...options, signal: controller.signal});
  const input = document.createElement('input');
  input.id = 'folioFont'; input.type = 'text'; input.autocomplete = 'off'; input.spellcheck = false; input.maxLength = 100;
  input.setAttribute('aria-label', 'Font family'); input.setAttribute('role', 'combobox');
  input.setAttribute('aria-autocomplete', 'list'); input.setAttribute('aria-expanded', 'false');
  input.setAttribute('aria-controls', 'folioFontList');
  const popup = document.createElement('div'); popup.className = 'folio-font-popup'; popup.hidden = true;
  const list = document.createElement('div'); list.id = 'folioFontList'; list.className = 'folio-font-list';
  list.setAttribute('role', 'listbox'); list.setAttribute('aria-label', 'Fonts');
  const status = document.createElement('p'); status.className = 'folio-font-status'; status.setAttribute('role', 'status');
  const local = document.createElement('button'); local.type = 'button'; local.className = 'folio-font-local';
  local.textContent = 'Find fonts on this computer';
  local.hidden = typeof window.queryLocalFonts !== 'function';
  popup.append(list, status, local);
  let current = 'Arial', query = '', saved = null, active = -1, rows = [], disposed = false, loading = false;
  const open = () => !popup.hidden;
  function position() {
    if (!open()) return;
    const rect = input.getBoundingClientRect();
    const width = Math.min(320, window.innerWidth - 16);
    popup.style.width = `${width}px`;
    popup.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - width - 8))}px`;
    const below = window.innerHeight - rect.bottom - 12;
    const above = rect.top - 12;
    const useBelow = below >= Math.min(250, above);
    const height = Math.min(400, useBelow ? below : above);
    popup.style.maxHeight = `${Math.max(120, height)}px`;
    popup.style.top = `${useBelow ? rect.bottom + 4 : Math.max(8, rect.top - Math.min(popup.scrollHeight, height) - 4)}px`;
  }
  function close() {
    popup.hidden = true; popup.remove();
    input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant');
    input.value = current; query = ''; active = -1; rows = [];
    if (saved) release(saved);
    saved = null;
  }
  function highlight(index) {
    active = index;
    for (const [i, row] of rows.entries()) row.setAttribute('aria-selected', String(i === index));
    if (rows[index]) {
      input.setAttribute('aria-activedescendant', rows[index].id);
      rows[index].scrollIntoView({block: 'nearest'});
    } else input.removeAttribute('aria-activedescendant');
  }
  function choose(candidate) {
    const name = fontFamilyName(candidate);
    if (!name) { status.textContent = 'Enter a font family name, without CSS or a font list.'; return; }
    try {
      const canonical = fontFamilies().find(item => item.toLowerCase() === name.toLowerCase()) || name;
      apply(canonical, saved);
      addFontFamilies([canonical]); current = canonical;
      const available = fontAvailable(canonical);
      close();
      notify(available ? '' : `${canonical} was not detected in this browser. Its name is saved; a fallback font is shown.`);
    } catch (error) { status.textContent = error.message; }
  }
  function render() {
    const term = query.trim().toLowerCase();
    let names = fontFamilies().filter(name => name.toLowerCase().includes(term));
    if (term && !names.length && fontFamilyName(query)) names = [query.trim()];
    list.replaceChildren(); rows = []; active = -1; input.removeAttribute('aria-activedescendant');
    for (const [i, name] of names.entries()) {
      const row = document.createElement('div'); row.setAttribute('role', 'option');
      row.id = `folioFontOption${i}`; row.dataset.family = name; row.setAttribute('aria-label', name); row.setAttribute('aria-selected', 'false');
      const label = document.createElement('span'); label.textContent = name; label.className = 'folio-font-name';
      const sample = document.createElement('span'); sample.textContent = 'AaBb'; sample.className = 'folio-font-sample';
      sample.setAttribute('aria-hidden', 'true'); sample.style.fontFamily = JSON.stringify(name);
      row.append(label, sample);
      if (!fontAvailable(name)) {
        const hint = document.createElement('small'); hint.textContent = 'Not detected here'; row.append(hint);
      }
      row.title = name + (fontAvailable(name) ? ' · Available here' : ' · Install this font on your computer to display it');
      row.onmousedown = event => event.preventDefault();
      row.onclick = () => choose(name);
      list.append(row); rows.push(row);
    }
    status.textContent = loading ? 'Reading local font names…' : names.length ? `${names.length} font${names.length === 1 ? '' : 's'} · Type to filter or enter a name` : 'No matching fonts. Enter a font family name.';
    if (!term) highlight(names.indexOf(current));
    list.scrollTop = term ? 0 : list.scrollTop;
    position();
  }
  function show() {
    if (open()) return;
    saved = capture(); popup.hidden = false; document.body.append(popup);
    input.setAttribute('aria-expanded', 'true'); query = ''; render();
  }
  listen(input, 'click', () => { show(); input.select(); });
  listen(input, 'input', () => { show(); query = input.value; render(); });
  listen(input, 'keydown', event => {
    if (event.isComposing) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault(); event.stopPropagation(); show();
      highlight(Math.max(0, Math.min(rows.length - 1, active < 0 ? 0 : active + (event.key === 'ArrowDown' ? 1 : -1))));
    } else if (event.key === 'Enter') {
      event.preventDefault(); event.stopPropagation();
      if (!open()) { show(); return; }
      choose(rows[Math.max(0, active)]?.dataset.family || input.value);
    } else if (event.key === 'Escape' && open()) {
      event.preventDefault(); event.stopPropagation(); close(); input.focus();
    } else if (event.key === 'Tab') close();
  });
  listen(document, 'pointerdown', event => { if (open() && event.target !== input && !popup.contains(event.target)) close(); });
  listen(document, 'focusin', event => { if (open() && event.target !== input && !popup.contains(event.target)) close(); });
  listen(window, 'resize', position);
  listen(document, 'scroll', event => { if (!popup.contains(event.target)) position(); }, {capture: true, passive: true});
  listen(local, 'click', async () => {
    if (loading) return;
    loading = true; local.disabled = true; status.textContent = 'Reading local font names…';
    try {
      const fonts = await window.queryLocalFonts();
      if (disposed) return;
      addFontFamilies(fonts.map(font => font.family)); refreshFontAvailability();
      loading = false;
      if (open()) render();
    } catch (error) {
      if (!disposed && open()) status.textContent = error?.name === 'NotAllowedError'
        ? 'Font access was not allowed. You can still enter an installed font name.'
        : 'This browser could not list local fonts. You can still enter an installed font name.';
    } finally { loading = false; local.disabled = false; }
  });
  return {
    input,
    sync(value) {
      current = primaryFontFamily(value) || 'Arial'; addFontFamilies([current]);
      if (!open() && document.activeElement !== input) input.value = current;
      input.title = current + ' — choose or type a font';
    },
    destroy() { disposed = true; close(); controller.abort(); },
  };
}
