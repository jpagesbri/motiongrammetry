// The phone layout: what every page shares. On a narrow screen, or a phone held sideways, the same
// pages adapt: phone.css restyles them, and this file adds what a stylesheet can't, the phone's top
// bar (back, title, ⋮) and the sheets that slide up from the bottom (menus, questions). The Scan page's
// phone screens are in phonescan.js.
//
// When it applies is said once per page, in the media attribute of its phone.css link: the styles and
// this file follow the same query, live (rotation, a resized window). Above it nothing here touches
// the page: no element is added until the layout is first used.
//
//   import { phone, onPhone, phoneBar, sheet } from '/phone.js';
//   phone.on                                       // is the phone layout in use now?
//   onPhone((on) => …)                             // now if it is on, and at every change
//   phoneBar({ title, back, menu })                // back: a function, or null for none; menu: () => items
//   sheet({ title, text, items, buttons })         // see below; returns { el, close }

import { icon, loadIcons, MARK } from '/icons.js';

const PHONE_ICONS = ['chevron-left', 'dots-vertical', 'plus', 'list-check', 'cube', 'photo', 'video', 'folder', 'pencil',
  'download', 'trash', 'copy', 'info-circle', 'check', 'camera', 'adjustments-horizontal'];
const media = matchMedia(document.getElementById('phoneCss').media);
const esc = (t) => String(t ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

export const phone = { get on() { return media.matches; } };
if (phone.on) await loadIcons(PHONE_ICONS);

const watchers = [];
/** Call `fn(on)` now if the phone layout is in use, and each time it starts or stops applying. */
export function onPhone(fn) {
  watchers.push(fn);
  if (phone.on) fn(true);
}
media.addEventListener('change', async () => {
  const on = media.matches;
  if (on) await loadIcons(PHONE_ICONS);
  if (on !== media.matches) return;  // turned back meanwhile: that change has its own call
  if (!on) closeSheet();
  watchers.forEach((fn) => fn(on));
});

// ---------------------------------------------------------------- the page never zooms
// phone.css's touch-action says so. Chrome's "Force enable zoom" (its accessibility settings) zooms anyway
// unless the page takes the touches, and Safari has a gesture event of its own. The viewport's limit brings
// back a page that the browser opens zoomed.
const still = (e) => { if (phone.on && e.cancelable && (e.type !== 'touchstart' || e.touches.length > 1)) e.preventDefault(); };
for (const type of ['touchstart', 'gesturestart']) document.addEventListener(type, still, { passive: false });
const viewport = document.querySelector('meta[name=viewport]'), asWritten = viewport.content;
onPhone((on) => { viewport.content = asWritten + (on ? ', maximum-scale=1, user-scalable=no' : ''); });

// ---------------------------------------------------------------- pull down to reload
// The browser's own needs a page that scrolls, and here the page is fixed (phone.css), so that its bars stay
// on the screen: this one works in the browser and from the home screen. It starts on the top bar, or on
// anything that is scrolled to its top; not where a finger does something else, nor with a window open.
const PULL = 90;  // px to pull before letting go reloads
const BUSY = '.view, .fv-stage, .mp-panel, .strip, input[type=range]';
let pull = null, ring = null;
const atTop = (el) => { for (; el; el = el.parentElement) if (el.scrollTop > 0) return false; return true; };
function pullEnd(go) {
  if (!pull) return;
  const ready = pull.on && pull.d >= PULL;
  pull = null;
  if (!ring) return;
  ring.classList.remove('drag');
  if (!(go && ready)) { ring.classList.remove('ready'); ring.style.setProperty('--pull', 0); return; }
  ring.classList.add('go');
  location.reload();
  setTimeout(() => { ring.classList.remove('go', 'ready'); ring.style.setProperty('--pull', 0); }, 3000);  // you chose to stay (an upload asks)
}
document.addEventListener('touchstart', (e) => {
  if (e.touches.length > 1) return pullEnd(false);
  const el = e.target instanceof Element ? e.target : null, t = e.touches[0];
  if (phone.on && el && !windowOpen() && !el.closest(BUSY) && atTop(el)) pull = { x: t.clientX, y: t.clientY, el, d: 0, on: false };
}, { passive: true });
document.addEventListener('touchmove', (e) => {
  if (!pull) return;
  const dx = e.touches[0].clientX - pull.x, dy = e.touches[0].clientY - pull.y;
  if (!pull.on) {
    if (Math.hypot(dx, dy) < 10) return;
    if (dy < 2 * Math.abs(dx) || !atTop(pull.el)) { pull = null; return; }  // up or sideways: a scroll or a swipe
    pull.on = true;
    ring ||= document.body.appendChild(Object.assign(document.createElement('div'), { className: 'mp-pull' }));
    ring.setAttribute('aria-hidden', 'true'); ring.classList.add('drag');
  }
  pull.d = Math.max(0, dy);
  ring.style.setProperty('--pull', Math.min(1.25, pull.d / PULL));
  ring.classList.toggle('ready', pull.d >= PULL);
}, { passive: true });
document.addEventListener('touchend', () => pullEnd(true), { passive: true });
document.addEventListener('touchcancel', () => pullEnd(false), { passive: true });

// ---------------------------------------------------------------- the top bar: back, or the app's logo on the first screen; title; menu
let bar = null, spec = { title: '', back: null, menu: () => [] };

/** What the phone's top bar shows. Any page can call it at any time; it is drawn only on a phone. */
export function phoneBar(s) {
  spec = { ...spec, ...s };
  if (phone.on) drawBar();
}
function drawBar() {
  if (!bar) {
    bar = Object.assign(document.createElement('div'), { className: 'mp-bar', innerHTML: `
      <button type="button" class="mp-ic" id="mpBack" aria-label="Back">${icon('chevron-left')}</button>${MARK}<h1 id="mpTitle"></h1>
      <button type="button" class="mp-ic" id="mpMenu" aria-label="Menu" aria-haspopup="dialog">${icon('dots-vertical')}</button>` });
    bar.querySelector('#mpBack').addEventListener('click', () => spec.back?.());
    bar.querySelector('#mpMenu').addEventListener('click', () => sheet({ label: 'Menu', items: spec.menu() }));
  }
  const head = document.querySelector('header.topbar');
  if (bar.parentElement !== head) head.append(bar);  // the page's own bar may have been drawn after it
  bar.hidden = false;
  bar.querySelector('#mpBack').hidden = !spec.back;
  bar.querySelector('#mpTitle').textContent = spec.title;
}
onPhone((on) => { if (on) drawBar(); else if (bar) bar.hidden = true; });

// ---------------------------------------------------------------- sheets
let open = null;

/** A sheet from the bottom of the screen: a menu, or a question. `text` is HTML (escape names in it),
 *  `items` are rows [{ label, icon, run, href, danger, disabled, note }], `buttons` the big buttons
 *  [{ label, run, kind: 'main' | 'danger' }]; a last button closes it (`close`: its label). */
export function sheet({ title = '', label = title, text = '', items = [], buttons = [], close = 'Close' }) {
  closeSheet();
  const el = Object.assign(document.createElement('div'), { className: 'mp-sheet' });
  el.setAttribute('role', 'dialog'); el.setAttribute('aria-modal', 'true'); el.setAttribute('aria-label', label);
  el.innerHTML = `<div class="mp-sheet-in">${title ? `<h2>${esc(title)}</h2>` : ''}${text ? `<p>${text}</p>` : ''}
    ${items.map((it, i) => `<${it.href ? `a href="${esc(it.href)}"${it.newTab ? ' target="_blank" rel="noopener"' : ''}` : 'button type="button"'} class="mp-item${it.danger ? ' danger' : ''}" data-item="${i}" ${it.disabled ? 'disabled' : ''}>
      ${icon(it.icon)}<span>${esc(it.label)}${it.note ? `<small>${esc(it.note)}</small>` : ''}</span></${it.href ? 'a' : 'button'}>`).join('')}
    ${buttons.map((b, i) => `<button type="button" class="mp-big ${b.kind || ''}" data-button="${i}">${esc(b.label)}</button>`).join('')}
    <button type="button" class="mp-big" data-close>${esc(close)}</button></div>`;
  const opener = document.activeElement;
  open = { el, close() { if (open?.el !== el) return; el.remove(); open = null; opener?.focus?.({ preventScroll: true }); } };
  const me = open;
  el.addEventListener('click', (e) => {
    const b = e.target.closest('[data-item], [data-button], [data-close]');
    if (e.target === el || b?.matches('[data-close]')) return me.close();
    if (!b) return;
    const it = b.dataset.item != null ? items[b.dataset.item] : buttons[b.dataset.button];
    me.close(); it.run?.();
  });
  el.addEventListener('keydown', (e) => {
    e.stopPropagation();  // the page's own shortcuts stay out
    if (e.key === 'Escape') me.close();
    if (e.key !== 'Tab') return;
    const all = [...el.querySelectorAll('a, button:not([disabled])')], end = e.shiftKey ? all[0] : all[all.length - 1];
    if (document.activeElement === end) { e.preventDefault(); (e.shiftKey ? all[all.length - 1] : all[0]).focus(); }
  });
  document.body.append(el);
  el.querySelector('a, button:not([disabled])').focus({ preventScroll: true });
  return me;
}
export function closeSheet() { open?.close(); }

// The app's other windows, each with its ✕, for the browser's Back button: it closes the top one.
const WINDOWS = [['.cpv-modal', '.cpv-x'], ['.sc-modal', '.sc-x'], ['.ph-modal', '.ph-x'], ['.ex-modal', '.ex-x'], ['.modal', '.x']];
const topWindow = () => WINDOWS.find(([w]) => document.querySelector(`${w}:not([hidden])`));
/** Is a sheet or a window open? */
export const windowOpen = () => !!open || !!topWindow();
/** Close the one on top. */
export function closeWindow() {
  if (open) return closeSheet();
  const w = topWindow();
  if (w) document.querySelector(`${w[0]}:not([hidden]) ${w[1]}`).click();
}

/** The menu's last rows, on every page. */
export const pageItems = (page, newTab = false) => [
  ...(page !== 'help' ? [{ label: 'Help', icon: 'help-circle', href: page === 'edit' ? '/help#edit' : '/help#phone', newTab }] : []),
  ...(page !== 'about' ? [{ label: 'About', icon: 'info-circle', href: '/about', newTab }] : [])];
