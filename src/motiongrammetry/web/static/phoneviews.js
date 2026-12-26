// The phone's 3D and Photos (phonescan.js has its screens and tabs): the Preview's two views, by touch.
//
// - 3D: the fingers turn, move and zoom through the view's own controls (navigation.js); here is the panel at
//   the bottom, one layer at a time, with the look behind its button, and the cameras, whose photo a tap opens.
// - Photos: the frame viewer's canvas, with the swipe to the next, pinch and drag, and the 3D view's strip
//   of thumbnails lent to it.
//
//   const views = phoneViews(P, { add, lend });   // P: the page's state and functions; add, lend: phonescan.js's
//   views.build()        once
//   views.enter() / views.leave()      the phone layout starts / stops applying
//   views.layers() / views.photos()    what is on the model / the photo or what is known of it changed
//   views.shown(tab)     '3d', 'photos', or null: which one is on screen, with something in it
//   views.fold()         close the panel

import { icon } from '/icons.js';
import { sheet } from '/phone.js';
import { touch, touchHint, endHint } from '/touch.js';

const $ = (id) => document.getElementById(id);
const LAYERS = [['custom', 'Edited'], ['textured', 'Colour'], ['clean', 'Plain'], ['raw', 'Raw'], ['dense', 'Points'], ['sparse', 'Points']];
const LOOKS = [['textured', 'Colours'], ['solid', 'Grey'], ['wire', 'Wireframe']];
const HINTS = { '3d': ['pv3d', 'One finger turns · two fingers move and zoom'], photos: ['pvFrames', 'Swipe for the next · pinch to zoom'] };

export function phoneViews(P, { add, lend }) {
  let chips = '', centred = '';

  function build() {
    add($('pv3d'), `<section class="mp-panel" id="mpPanel" aria-label="Layers and look">
      <div class="mp-pop" id="mpPanelIn" hidden>
        <div class="seg" id="mpLook" role="group" aria-label="Look">${LOOKS.map(([k, l]) => `<button type="button" data-look="${k}">${l}</button>`).join('')}</div>
        <div id="mpOpts"></div>
        <button type="button" class="mp-item" id="mpUp">${icon('rotate-3d')}<span>Which way is up</span></button>
        <button type="button" class="mp-item" id="mpSize">${icon('ruler-measure')}<span>Real size<small id="mpSizeText"></small></span></button>
        <button type="button" class="mp-item" id="mpShapes">${icon('cube')}<span>Find shapes</span></button></div>
      <p id="mpOld" hidden></p>
      <div class="mp-dock"><div class="seg" id="mpLayers" role="group" aria-label="Layer"></div>
        <button type="button" class="mp-round" id="mpGrab" aria-label="Look and options" aria-expanded="false" aria-controls="mpPanelIn">${icon('adjustments-horizontal')}</button></div></section>`);
    add($('pv3d'), `<button type="button" class="mp-round" id="mpCams" aria-label="Show where you filmed from" aria-pressed="false">${icon('camera')}</button>`);
    add($('orientHome'), '<div class="mp-orhead" id="mpOrHead"><b>Which way is up</b><button type="button" class="mp-ic" id="mpOrClose" aria-label="Close">✕</button></div>', true);
    add($('sizeHome'), '<div class="mp-orhead" id="mpSzHead"><b>Real size</b><button type="button" class="mp-ic" id="mpSzClose" aria-label="Close">✕</button></div>', true);
    add($('shapesHome'), '<div class="mp-orhead" id="mpShHead"><b>Shapes</b><button type="button" class="mp-ic" id="mpShClose" aria-label="Close">✕</button></div>', true);
    $('mpGrab').addEventListener('click', () => unfold($('mpPanelIn').hidden));
    $('mpLayers').addEventListener('click', (e) => { const b = e.target.closest('[data-layer]'); if (b) P.showLayer(b.dataset.layer); });
    $('mpCams').addEventListener('click', () => P.switchLayer('cameras', !P.layerOn.cameras));
    $('mpLook').addEventListener('click', (e) => { const b = e.target.closest('[data-look]'); if (b) P.setDisplay(b.dataset.look); });
    $('mpUp').addEventListener('click', () => { unfold(false); P.orient(); });
    $('mpSize').addEventListener('click', () => { unfold(false); P.size(); });
    $('mpSzClose').addEventListener('click', P.size);
    $('mpShapes').addEventListener('click', () => { unfold(false); P.shapes(); });
    $('mpShClose').addEventListener('click', P.shapes);
    $('mpOrClose').addEventListener('click', () => {
      if (!P.orientDirty) return P.orient();
      sheet({ title: 'Save which way is up?', text: 'You turned the model. Every export uses it once it is saved.', close: 'Go on turning it',
        buttons: [{ label: 'Save', kind: 'main', run: () => $('orSave').click() }, { label: 'Don\'t save', run: P.orient }] });
    });
    touch($('view').querySelector('canvas'), { when: P.onPhone, tap: (e) => { if (!$('mpPanelIn').hidden) unfold(false); else P.tapModel(e); } });  // a tap beside the open options closes them
    swipes();
  }
  const unfold = (on) => { if (on) { $('mpSizeText').textContent = P.sizeText(); $('mpShapes').hidden = !P.canShapes; } $('mpPanelIn').hidden = !on; $('mpGrab').setAttribute('aria-expanded', on); };

  function enter() {
    lend($('viewOpts'), $('mpOpts')); lend($('strip'), $('pvFrames'));
    $('fvSeg').querySelector('[data-fv=overlay]').textContent = 'Subject';
    for (const id of ['mpPanel', 'mpOrHead', 'mpSzHead', 'mpShHead']) $(id).hidden = false;
    layers();
    centred = '';
  }
  function leave() {
    $('fvSeg').querySelector('[data-fv=overlay]').textContent = 'Overlay';
    for (const id of ['mpPanel', 'mpCams', 'mpOrHead', 'mpSzHead', 'mpShHead']) $(id).hidden = true;
    shown(null);
  }

  // ---------------------------------------------------------------- 3D: the panel
  function layers() {
    const L = P.state?.layers || {}, old = P.state?.layers_outdated || {};
    const have = LAYERS.filter(([k]) => L[k] && !(k === 'sparse' && L.dense)), now = have.find(([k]) => P.layerOn[k]);
    const html = have.map(([k, l]) => `<button type="button" data-layer="${k}" aria-pressed="${k === now?.[0]}">${l}${old[k] ? icon('clock-exclamation') : ''}</button>`).join('');
    if (html !== chips) $('mpLayers').innerHTML = chips = html;
    const why = now && old[now[0]];
    $('mpLayers').hidden = !have.length;
    $('mpOld').hidden = !why;
    $('mpOld').textContent = why ? `Out of date: ${why}.` : '';
    $('mpCams').hidden = !L.cameras; $('mpCams').setAttribute('aria-pressed', P.layerOn.cameras);
    for (const b of $('mpLook').children) {
      const on = b.dataset.look === P.display;
      b.classList.toggle('on', on); b.setAttribute('aria-pressed', on);
      b.disabled = !now || ['dense', 'sparse'].includes(now[0]);  // points have one look
    }
  }

  // ---------------------------------------------------------------- Photos
  function photos() {  // the strip: which photo is shown, the flagged ones marked, or alone
    const { FV, flags } = P.photo, strip = $('strip'), only = FV.filter === 'flagged';
    let here = null;
    [...strip.querySelectorAll('[data-frame]')].forEach((t, i) => {
      const f = flags(i), on = i === FV.i;
      t.classList.toggle('sel', on);
      t.classList.toggle('flag', !!f.length); t.classList.toggle('bad', f.some(([k]) => k === 'bad'));
      t.hidden = only && !f.length;
      t.setAttribute('role', 'button'); t.setAttribute('aria-label', `photo ${i + 1}${f.length ? ', flagged' : ''}`); t.toggleAttribute('aria-current', on);
      if (on) here = t;
    });
    const key = [P.current, FV.i, FV.filter, strip.clientWidth, strip.clientHeight].join();
    if (!here || !strip.clientWidth || key === centred) return;  // a strip you are looking through stays where it is
    centred = key;
    const s = strip.getBoundingClientRect(), r = here.getBoundingClientRect();
    strip.scrollLeft += r.left - s.left - (s.width - r.width) / 2;
    strip.scrollTop += r.top - s.top - (s.height - r.height) / 2;
  }
  function swipes() {
    const { FV, draw, step, beside, geom, zoomAt } = P.photo;
    const inside = () => {  // an edge of the photo never leaves its edge of the screen
      const G = geom(); if (!G) return;
      const x = Math.max(0, (G.iw * G.s - G.W) / 2), y = Math.max(0, (G.ih * G.s - G.H) / 2);
      FV.ox = Math.max(-x, Math.min(x, FV.ox)); FV.oy = Math.max(-y, Math.min(y, FV.oy));
    };
    touch($('fvCanvas'), {
      when: P.onPhone,
      one(dx, dy, multi) {
        if (FV.zoom > 1) { FV.ox += dx; FV.oy += dy; inside(); }
        else if (!multi) FV.slide += beside(FV.slide + dx < 0 ? 1 : -1) == null ? dx / 4 : dx;  // the last one gives a little
        draw();
      },
      two(dx, dy, k, x, y) {
        const G = geom(); if (!G) return;
        FV.slide = 0; FV.ox += dx; FV.oy += dy;
        zoomAt(x - G.W / 2, y - G.H / 2, k); inside(); draw();
      },
      end({ dx, dy, ms, multi }) {
        const next = FV.zoom === 1 && !multi && Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > (ms < 250 ? 25 : 70);
        FV.slide = 0;
        if (next) step(dx < 0 ? 1 : -1); else draw();
      },
    });
  }

  function shown(tab) {
    for (const [id, [host, text]] of Object.entries(HINTS)) if (id === tab) touchHint($(host), id, text); else endHint(id);
  }

  return { build, enter, leave, layers, photos, shown, fold: () => unfold(false) };
}
