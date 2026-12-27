// The Scan page on a phone (phone.js says when): the list of scans, New scan with the camera, the
// upload, and one scan with three tabs, Progress / 3D / Photos. They are the page's own views, not
// copies: 3D and Photos are the Preview's two views, and Progress holds the Run tab's parts (each
// step's page, the notes with their choices, the log), moved into its layout while on a phone and put
// back when the window gets wide. What a step is, runs and says stays in index.html, which passes its
// functions and state in `P`; this file is only how a phone shows them. phone.css styles it.
//
//   const mobile = phoneScan(P);
//   mobile.boot(name)                  the first screen; open(name), home(): go there
//   mobile.changed() / .tick()         a step started or ended, the page was redrawn / every second of a run
//   mobile.tabs()                      Run / Preview or its view changed
//   mobile.layers() / .photos()        what the 3D view / the frame viewer shows changed
//
// Screens are entries of the browser's history, so its Back button does what the back arrow does:
// the list is /, a scan /#name, New scan /?screen=new (with #name: another video for that scan, in the place of
// its own; /?screen=add#name: beside them).

import { icon } from '/icons.js';
import { phone, onPhone, phoneBar, sheet, pageItems, windowOpen, closeWindow, closeSheet } from '/phone.js';
import { scanItems, thumbUrl, videoLocked, removeVideo, removeVideoText, discardText, forget, waitingVideo, addLocked, aVideo, takeOut, takeOutText } from '/scanchooser.js';
import { checkUpload, uploadVideo, uploadNewScan, finishUpload, discardUpload, stoppedText, sameVideo, keptUntil, isWhole, removedText, smallerText, NO_SOUND,
  size as bytes } from '/upload.js';
import { wayChoice, FAST_NAME } from '/prepare.js';
import { openExport } from '/export.js';
import { phoneViews } from '/phoneviews.js';
import { verdictHtml, ring } from '/capture.js';

const enc = encodeURIComponent;
const esc = (t) => String(t ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const $ = (id) => document.getElementById(id);

const SAYS = {  // what a step does, in one sentence, while it runs
  frames: 'Keeping the sharpest pictures from your video.',
  mask: 'Outlining the object in every picture.',
  sfm: 'Working out where you stood for each picture.',
  mvs: 'Turning the pictures into a shape. This is the slow one.',
  vggt: 'Working out the shape with an AI model.',
  clean: 'Removing the table and the background.',
  texture: 'Adding the colours from your pictures.',
};
const SUBJECT = { object: 'An object', figure: 'A figure or statue', person: 'A person', drone: 'Something big', other: 'Something else' };
const COVERAGE = { around: 'All the way around', partial: 'Only one side', turntable: 'The object turned' };
const ROW_LABEL = { overview: 'Results and general options' };  // Manual's "All steps" page, inside All steps
const CHECK = ['frames', 'mask', 'sfm'];  // the capture check: what its verdict needs
const FAILED = ['failed', 'gate-failed', 'preflight-failed'];
const TIPS = [  // the filming tips and their drawings
  ['<circle cx="32" cy="32" r="9" fill="var(--accent)"/><path d="M32 10a22 22 0 1 1-20 13" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"/><path d="M8 28l4-7 6 5" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>',
    '<b>Walk all the way around,</b> slowly. 20 to 60 seconds is plenty.'],
  ['<rect x="18" y="8" width="28" height="48" rx="5" fill="none" stroke="currentColor" stroke-width="3"/><circle cx="32" cy="32" r="8" fill="var(--accent)"/>',
    '<b>Keep all of it in the picture,</b> in the middle.'],
  ['<circle cx="32" cy="32" r="9" fill="var(--warn)"/><path d="M32 10v6M32 48v6M10 32h6M48 32h6M17 17l4 4M43 43l4 4M47 17l-4 4M21 43l-4 4" stroke="var(--warn)" stroke-width="3" stroke-linecap="round"/>',
    '<b>Even light, nothing moving.</b> Leave the object where it is.'],
];
const ADD_TIPS = [  // the same for a video that fills a side
  ['<circle cx="32" cy="32" r="8" fill="var(--accent)"/><path d="M12 24a22 22 0 0 0 10 28" fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" stroke-dasharray="1 7"/><path d="M42 52a22 22 0 0 0 10-28" fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" stroke-dasharray="1 7"/><path d="M10 34a22 22 0 0 0 44 0" fill="none" stroke="var(--warn)" stroke-width="3" stroke-linecap="round"/>',
    '<b>Start and end where you already filmed,</b> and pass the missing side in between. That is how the two videos join.'],
  ['<path d="M8 44h48M8 44l7-6M8 44l7 6M56 44l-7-6M56 44l-7 6" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"/><circle cx="14" cy="22" r="8" fill="var(--accent)"/><rect x="42" y="10" width="13" height="23" rx="3" fill="none" stroke="currentColor" stroke-width="3"/>',
    '<b>Same distance, same light.</b> Walk slowly, without zoom.'],
  TIPS[2]];
const size = (b) => (b >= 1e9 ? [b / 1e9, 'GB'] : [b / 1e6, 'MB']);
const sent = (a, b) => { const [n, u] = size(b), d = n < 10 ? 1 : 0, k = u === 'GB' ? 1e9 : 1e6; return `${(a / k).toFixed(d)} of ${n.toFixed(d)} ${u}`; };

export function phoneScan(P) {
  let screen = null, built = false, redo = null, adding = false,  // adding: the video for `redo` goes beside its others
     upload = null, way = null, follow = 0, askedTab = null, undoing = false;
  let row = null, nowKey = '', stopping = null;   // the step unfolded in All steps; what mpNow shows; the run being stopped
  let begun = null, owed = 0;                     // a scan whose run starts with its upload's end; answers not told yet
  let said = null;                                // why the original went, though Fast was chosen: { name, note }
  const watch = {};                               // the list's running scans: { since, tracks, state, job }
  const label = (st) => P.info[st]?.[0] || st || '';

  // ---------------------------------------------------------------- the page's parts, moved and put back
  const homes = new Map();
  function lend(node, slot) {
    if (!homes.has(node)) { const mark = document.createComment('on the phone'); node.before(mark); homes.set(node, mark); }
    if (node.parentElement !== slot) slot.append(node);
  }
  function giveBack() { for (const [node, mark] of homes) mark.replaceWith(node); homes.clear(); }

  const add = (parent, html, first = false) => { const t = document.createElement('template'); t.innerHTML = html.trim(); const el = t.content.firstChild; first ? parent.prepend(el) : parent.append(el); return el; };
  const views = phoneViews(P, { add, lend });

  function build() {
    if (built) return;
    built = true;
    const app = $('work').parentElement;
    add(app, `<main class="mp-screen" id="mpHome" hidden><div class="mp-scroll" id="mpCards"></div>
      <div class="mp-foot"><button type="button" class="mp-big main" id="mpNewBtn">${icon('plus')}New scan</button></div></main>`);
    add(app, `<main class="mp-screen" id="mpNew" hidden><div class="mp-scroll"><p id="mpRedo" hidden></p>
      <div id="mpMaking" hidden></div><div id="mpTips"></div>
      <div id="mpNameBox"><label for="mpName">Name</label><input type="text" id="mpName" maxlength="60" placeholder="my-bottle" autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="done"></div>
      <div id="mpWay"></div>
      <div class="mp-note-box bad" id="mpNewErr" role="alert" hidden></div></div>
      <div class="mp-foot" id="mpPick"><label class="mp-big main">${icon('video')}Film it now<input type="file" id="mpFilm" accept="video/*" capture="environment"></label>
        <label class="mp-big">${icon('folder')}Choose a video<input type="file" id="mpFile" accept="video/*"></label></div></main>`);
    add($('work'), `<nav id="mpTabs" class="mp-tabs" aria-label="This scan">${[['progress', 'Progress', 'list-check'], ['3d', '3D', 'cube'], ['photos', 'Photos', 'photo']]
      .map(([t, l, i]) => `<button type="button" data-tab="${t}">${icon(i)}<span>${l}</span></button>`).join('')}</nav>`);
    add($('paneRun'), `<div class="mp-scroll" id="mpProgress"><div class="mp-note-box warn" id="mpSaid" role="status" hidden></div><div id="mpNow"></div><div id="mpMsg"></div>
      <details class="mp-fold" id="mpAll"><summary>All steps</summary><div id="mpManual"></div><div id="mpSteps"></div></details>
      <div id="mpLog"></div>
      <div class="mp-row" id="mpModeRow"><span class="muted">Options</span></div>
      <div class="mp-row" id="mpVideoRow" hidden><span class="muted">Video</span><span id="mpVideoIs"></span></div>
      <div id="mpStopBox"></div><div id="mpPark" hidden></div></div>`, true);
    add($('panePreview'), '<div class="mp-empty" id="mpEmpty" hidden><h2></h2><p class="muted"></p></div>');
    views.build();
    way = wayChoice($('mpWay'));
    $('mpMaking').addEventListener('click', (e) => { if (e.target.closest('[data-cancel-up]')) cancelUpload(); });

    $('mpNewBtn').addEventListener('click', () => newScan());
    $('mpTabs').addEventListener('click', (e) => { const b = e.target.closest('[data-tab]'); if (b) P.showTab(b.dataset.tab); });
    $('mpCards').addEventListener('click', (e) => { const b = e.target.closest('[data-open]'); if (b) open(b.dataset.open); else if (e.target.closest('[data-making]')) newScan(null, false, true); });
    for (const id of ['mpFilm', 'mpFile']) $(id).addEventListener('change', () => { const f = $(id).files[0]; $(id).value = ''; if (f) chosen(f); });
    $('mpName').addEventListener('keydown', (e) => { if (e.key === 'Enter') e.target.blur(); });  // Done closes the keyboard
    $('mpNewErr').addEventListener('click', (e) => { if (e.target.closest('[data-again]')) chosen(upload.file) });
    $('mpNow').addEventListener('click', onNow);
    $('mpNow').addEventListener('change', (e) => {  // the same video again, to continue its upload
      const f = e.target.id === 'mpAgain' && e.target.files[0];
      if (f && sending()) sheet({ title: 'Not yet', text: `Wait until the upload into ${esc(upload.name)} ends.`, close: 'OK' });
      else if (f) send({ name: P.current, file: f, fresh: false, replace: false, fast: !!P.state?.upload?.prepared, up: P.state?.upload });
    });
    $('mpStopBox').addEventListener('click', askStop);
    $('mpSteps').addEventListener('click', (e) => { const b = e.target.closest('[data-unfold]'); if (b) unfold(b.dataset.unfold); });
    $('mpSteps').addEventListener('change', (e) => { if (e.target.dataset.tick) P.tickStage(e.target.dataset.tick, e.target.checked); });
  }

  onPhone((on) => {
    if (on) {
      build(); views.enter();
      lend($('modeTabs'), $('mpModeRow')); lend($('runMsg'), $('mpMsg')); lend($('drawer'), $('mpLog')); lend($('stepPage'), $('mpPark'));
      for (const n of [$('preset').closest('label'), $('checkBtn'), $('runBtn')]) lend(n, $('mpManual'));
      if (screen) {  // back from a wide window, or the first time in one that was wide: the scan open there
        if (P.current || screen === 'scan') enter(P.current);
        show(P.current ? 'scan' : screen === 'new' ? 'new' : 'home');
        nowKey = ''; changed(); P.relayout();
      }
    } else {
      giveBack(); views.leave();
      for (const id of ['mpHome', 'mpNew', 'mpTabs', 'mpProgress', 'mpEmpty']) $(id).hidden = true;
      $('work').hidden = false; $('pv3d').classList.remove('mp-none'); $('pvFrames').classList.remove('mp-none');
      P.relayout();
    }
  });

  // ---------------------------------------------------------------- screens and history
  const url = (name) => '/' + (name ? '#' + enc(name) : '');
  const depth = () => history.state?.n || 0;
  function enter(name) {  // a scan opened from outside the list: the list goes under it, for Back
    if (history.state?.mp) return;
    const here = location.pathname + location.search + location.hash;
    history.replaceState({ mp: 1, n: 0 }, '', '/');
    if (name) history.pushState({ mp: 1, n: 1 }, '', here);
  }
  function show(s) {
    screen = s;
    if (!phone.on) return;
    closeSheet();
    $('mpHome').hidden = s !== 'home'; $('mpNew').hidden = s !== 'new'; $('work').hidden = s !== 'scan';
    for (const id of ['mpTabs', 'mpProgress']) $(id).hidden = s !== 'scan';
    if (s !== 'scan') views.shown(null);
    if (s === 'home') {
      phoneBar({ title: 'motiongrammetry', back: null, menu: () => pageItems('scan', !!sending()) });
      cards(); watchList();
    } else if (s === 'new') {
      const gap = adding && P.current === redo && P.state?.capture?.reason === 'side' && P.state.capture;
      $('mpTips').innerHTML = (gap ? `<div class="mp-box">${ring(gap)}</div>` : '')
        + (adding ? ADD_TIPS : TIPS).map(([g, t]) => `<div class="mp-tip"><svg viewBox="0 0 64 64" aria-hidden="true">${g}</svg><span>${t}</span></div>`).join('');
      phoneBar({ title: adding ? (gap ? 'Film this side' : 'Add a video') : redo ? (hasVideo(redo) ? 'Film again' : 'Film it') : 'New scan', back, menu: () => pageItems('scan', !!sending()) });
      $('mpNameBox').hidden = !!redo; $('mpRedo').hidden = !redo;
      making();
      if (redo) $('mpRedo').innerHTML = adding ? `The new video is added to <b>${esc(redo)}</b>. What you have stays as it is until the two join.` : hasVideo(redo) ? `The new video replaces the one in <b>${esc(redo)}</b> when its upload is complete.` : `The video goes into <b>${esc(redo)}</b>.`;
    } else { phoneBar({ title: P.current, back, menu: scanMenu }); tabs(); }
  }
  const back = () => (depth() ? history.back() : goHome());
  function goHome() {
    if (depth()) return history.go(-depth());
    history.replaceState({ mp: 1, n: 0 }, '', '/'); showHome();
  }
  function showHome() { P.deselect(); row = null; nowKey = ''; show('home'); }
  /** Open a scan: a finished one in 3D, any other on its progress. */
  async function open(name, { tab, move = true } = {}) {
    if (move) {
      const from = screen === 'home' ? 'pushState' : 'replaceState';
      history[from]({ mp: 1, n: from === 'pushState' ? depth() + 1 : depth() }, '', url(name));
    }
    if (P.current !== name) { row = null; nowKey = ''; stopping = null; $('mpAll').open = false; if (P.current) P.deselect(); }
    views.fold();
    const w = P.scans.find((x) => x.name === name);
    const loaded = P.current === name ? null : P.select(name);
    P.showTab(tab || (w && status(w)[0] === 'ok' ? '3d' : 'progress'));
    show('scan'); changed();
    $('mpProgress').scrollTop = 0;
    try { await loaded; } catch (e) {
      if (P.current !== name) return;
      goHome(); sheet({ title: `Could not open ${name}`, text: esc(e.message) });
    }
  }
  function newScan(name = null, add = false, back = false) {  // back: to a video that is being made smaller there
    redo = name; adding = add; $('mpNewErr').hidden = true;
    if (!back) way.set(false);  // Original each time: Fast is never remembered
    history.pushState({ mp: 1, n: depth() + 1 }, '', `/?screen=${add ? 'add' : 'new'}` + (name ? '#' + enc(name) : ''));
    show('new');
  }
  function route() {  // what the address says, after Back or Forward
    const name = decodeURIComponent(location.hash.slice(1)), tab = askedTab || history.state?.tab;
    askedTab = null;
    const which = new URLSearchParams(location.search).get('screen');
    if (which === 'new' || (which === 'add' && name)) { redo = name || null; adding = which === 'add'; show('new'); }
    else if (!name) showHome();
    else if (name === P.current) { show('scan'); if (tab) P.showTab(tab); }
    else open(name, { tab, move: false });
  }
  addEventListener('popstate', () => {
    if (undoing) { undoing = false; return; }
    if (!phone.on) {  // entries made on a phone, gone through in a window that is wide now
      const name = decodeURIComponent(location.hash.slice(1));
      if (history.state?.mp && name && name !== P.current) P.select(name);
      return;
    }
    if (windowOpen()) { closeWindow(); undoing = true; history.forward(); return; }  // Back closes the window, and stays
    route();
  });
  /** The first screen: the scan in the address, or the list. `keep`: the address says which view to show. */
  async function boot(name, keep) {
    if (name && !P.scans.some((w) => w.name === name)) { history.replaceState(null, '', '/'); name = ''; }
    const which = new URLSearchParams(location.search).get('screen'), filming = which === 'new' || (which === 'add' && !!name);
    enter(name || filming);
    if (filming) { redo = name || null; adding = which === 'add'; if (name) await P.select(name); show('new'); return; }
    if (!name) return showHome();
    await open(name, { tab: history.state?.tab || (keep ? P.tab : null), move: false });
  }

  // ---------------------------------------------------------------- the scans
  // The steps still to run: from the first that is out of date or was never made. One missing before a
  // result that is there is not missed (its files were removed to free disk, or the scan was copied so).
  function missing(p, done, stale) {
    const last = p.findLastIndex((st) => done[st]), at = p.findIndex((st, i) => stale.includes(st) || (i > last && !done[st]));
    return at < 0 ? [] : p.slice(at);
  }
  const pathOf = (w) => (w.stages.vggt && !w.stages.mvs ? P.paths.vggt : P.paths.mvs);
  const undecided = (c) => !!c && c.verdict !== 'good' && !c.choice;  // the capture check waits for you
  const hasVideo = (name) => !!P.scans.find((w) => w.name === name)?.video;
  const hasScan = (name) => P.scans.some((w) => w.name === name);
  function status(w) {  // [kind, words, progress 0-1 or null]
    if (upload?.name === w.name && upload.state === 'preparing') return ['run', `Making the video smaller · ${Math.floor(upload.f * 100)}%`, upload.f];
    if (upload?.name === w.name && upload.state === 'sending') return ['run', upload.waiting ? `Waiting for the connection · ${Math.floor(upload.f * 100)}%` : `Uploading ${Math.floor(upload.f * 100)}%`, upload.f];
    if (w.upload?.active && !upload) return ['run', stoppedText(w.upload), w.upload.offset / w.upload.size];
    if (w.job === 'running') {
      const j = watch[w.name]?.job, f = j?.current ? within(watch[w.name].tracks[j.current]) : null;
      if (w.checking) { const all = (Math.max(0, CHECK.indexOf(j?.current)) + (f || 0)) / 3; return ['run', `Checking the capture · ${Math.round(100 * all)}%`, all]; }
      return ['run', j?.current ? label(j.current) + (f != null ? ` · ${Math.round(f * 100)}%` : '') : 'Running', f ?? 0];
    }
    if (w.upload) return ['warn', `Upload stopped at ${Math.floor(100 * w.upload.offset / w.upload.size)}%`];
    if (upload?.name === w.name) return ['bad', 'The upload failed'];
    const extra = waitingVideo(w);
    if (extra) return ['warn', extra.state === 'apart' ? "Needs you: the new video doesn't join" : 'New video: not added yet'];
    if (w.new_video && !(w.tried && [...FAILED, 'cancelled'].includes(w.last_status))) return ['mute', 'New video: not started yet'];
    if (undecided(w.capture)) return [w.capture.verdict === 'gap' ? 'warn' : 'bad', `${w.capture.verdict === 'gap' ? 'Needs you' : 'Film again'}: ${w.capture.card}`];
    if (w.job === 'paused') return ['warn', 'Needs you: it stopped to ask something'];
    if (w.last_status === 'cancelled') return ['warn', 'Stopped'];
    if (FAILED.includes(w.last_status)) return ['bad', `${label(w.last_stage)}: did not finish`];
    const path = pathOf(w), n = path.length - missing(path, w.stages, w.stale).length;
    if (n === path.length) return ['ok', 'Ready'];
    if (w.stages[path.at(-1)]) return ['warn', 'Out of date: an earlier step ran again'];
    if (w.last_status === 'warning' && path.indexOf(w.last_stage) === n - 1) return ['warn', `${label(w.last_stage)}: needs a look`];
    if (n) return ['warn', `${n} of ${path.length} steps done`];
    return ['mute', w.video ? 'Not started yet' : w.upload_removed ? 'No video: its upload was never finished' : 'No video yet'];
  }
  function cards() {  // in place, so nothing jumps under a finger
    if (screen !== 'home' || !phone.on) return;
    makingCard();
    const box = $('mpCards'), names = P.scans.map((w) => w.name), old = new Map([...box.querySelectorAll('[data-open]')].map((c) => [c.dataset.open, c]));
    if (!names.length) { for (const c of old.values()) c.remove(); if (!box.querySelector('.mp-none-yet, [data-making]')) box.innerHTML = '<div class="mp-none-yet"><h2>No scans yet</h2><p class="muted">Film something small to start.</p></div>'; return; }
    box.querySelector('.mp-none-yet')?.remove();
    for (const [n, c] of old) if (!names.includes(n)) c.remove();
    P.scans.forEach((w, i) => {
      let c = old.get(w.name);
      if (!c) {
        c = Object.assign(document.createElement('button'), { type: 'button', className: 'mp-card',
          innerHTML: '<span class="pic"></span><span class="txt"><b></b><span class="st"></span><span class="mp-bar-line" hidden><i></i></span></span>' });
        c.dataset.open = w.name; c.querySelector('b').textContent = w.name;
      }
      const k = i + !!box.querySelector('[data-making]');
      if (box.children[k] !== c) box.insertBefore(c, box.children[k] || null);
      const src = w.preview != null ? thumbUrl(w) : '', [kind, words, f] = status(w), st = c.querySelector('.st'), bar = c.querySelector('.mp-bar-line');
      if (c.dataset.src !== src) { c.dataset.src = src; c.querySelector('.pic').innerHTML = src ? `<img src="${esc(src)}" alt="">` : icon('video'); }
      st.className = 'st ' + kind; if (st.textContent !== words) st.textContent = words;
      bar.hidden = f == null; bar.firstChild.style.width = 100 * (f || 0) + '%';
    });
  }
  /** A new scan whose video is being made smaller: there is no scan yet, so the list shows it by itself. */
  function makingCard() {
    const up = upload?.state === 'preparing' && upload.fresh ? upload : null, box = $('mpCards');
    let c = box.querySelector('[data-making]');
    if (!up) return c?.remove();
    if (!c) {
      box.querySelector('.mp-none-yet')?.remove();
      c = add(box, `<button type="button" class="mp-card" data-making><span class="pic">${icon('video')}</span><span class="txt"><b></b><span class="st run"></span><span class="mp-bar-line"><i></i></span></span></button>`, true);
      c.querySelector('b').textContent = up.name;
    }
    c.querySelector('.st').textContent = `Making the video smaller · ${Math.floor(up.f * 100)}%`; c.querySelector('i').style.width = 100 * up.f + '%';
  }
  let listTimer = 0;
  async function watchList() {  // while the list shows: the scans, and how far the running ones are
    clearTimeout(listTimer);
    if (screen !== 'home' || !phone.on) return;
    if (!document.hidden) try {
      await P.refreshList();
      if (upload?.state === 'failed' && upload.name && !hasScan(upload.name)) upload = null;  // deleted since
      await Promise.all(P.scans.filter((w) => w.job === 'running').map(async (w) => {
        let me = watch[w.name] ||= { since: 0, tracks: {}, state: { stage: null } };
        const j = await P.api(`/api/workspaces/${enc(w.name)}/job?since=${me.since}`);
        if (j.next < me.since) { delete watch[w.name]; return; }  // another run: from its start next time
        P.trackLines(j.log, me.tracks, me.state); me.since = j.next; me.job = j;
      }));
      for (const n of Object.keys(watch)) if (P.scans.find((w) => w.name === n)?.job !== 'running') delete watch[n];
      cards();
    } catch { /* no signal for a moment: the next round tries again */ }
    clearTimeout(listTimer); listTimer = setTimeout(watchList, 2000);
  }

  // ---------------------------------------------------------------- the scan's menu
  function scanMenu() {
    const w = P.scans.find((x) => x.name === P.current), busy = !!sending();
    if (!w) return pageItems('scan', busy);
    const own = Object.fromEntries(scanItems(w).filter((i) => i.id).map((i) => [i.id, i]));
    const locked = w.job === 'running' || P.job?.status === 'running' ? 'Stop the run first' : busy ? 'After the upload' : '';
    return [
      { label: 'Export', icon: 'download', run: () => openExport(w.name) },
      { label: 'Choose the thumbnail', icon: 'photo', disabled: own.thumbnail.disabled || busy, note: own.thumbnail.disabled ? 'After the cameras are placed' : busy ? 'After the upload' : '', run: own.thumbnail.run },
      { label: 'Edit the model', icon: 'pencil', run: () => sheet({ title: 'Edit on your computer', close: 'OK',
        text: 'Sculpting and painting need a bigger screen. Open this scan on your computer to edit it.' }) },
      { label: w.video ? 'Film again' : 'Film it', icon: 'video', disabled: !!locked, note: locked, run: () => filmAgain(w) },
      { label: 'Duplicate', icon: 'copy', disabled: own.duplicate.disabled, note: own.duplicate.disabled ? 'After the first step' : '', run: own.duplicate.run },
      ...(w.video || w.stages?.sfm ? [{ label: 'Add a video', icon: 'plus', disabled: !!(locked || addLocked(w)), run: () => newScan(w.name, true),
        note: locked || (addLocked(w) && (w.upload ? 'After the upload' : 'After the first three steps')) || '' }] : []),
      ...(w.videos?.length > 1 ? [{ label: 'Videos', icon: 'list-check', note: `${w.videos.length} in this scan`, run: () => askVideos(w) }] : []),
      ...(w.upload && !busy ? [{ label: 'Discard the upload', icon: 'trash', disabled: w.upload.active, note: w.upload.active ? 'It is arriving now' : stoppedText(w.upload), run: () => askDiscard(w) }] : []),
      ...(w.video_size ? [{ label: (w.videos || []).filter((v) => v.size && v.state === 'in').length > 1 ? 'Remove the videos' : 'Remove the video', icon: 'video', disabled: !!(locked || videoLocked(w)), run: () => askRemoveVideo(w),
        note: [bytes(w.video_size), w.videos?.some((v) => v.version === 'fast' && v.state === 'in') && FAST_NAME, locked || (videoLocked(w) && (w.upload ? 'After the upload' : 'After the first step'))].filter(Boolean).join(' · ') }] : []),
      { label: 'Delete', icon: 'trash', danger: true, disabled: !!locked, note: locked, run: own.delete.run },
      { label: 'Help on this screen', icon: 'help-circle', run: () => $('topHelp').click() },
      ...pageItems('scan', busy)];
  }
  function filmAgain(w) {
    if (!w.video || w.upload) return newScan(w.name);
    sheet({ title: `Film ${w.name} again?`, close: 'Cancel',
      text: `The new video replaces ${w.videos?.length > 1 ? `the ${w.videos.length} there are` : 'the current one'} when its upload is complete. Until then, nothing changes.`,
      buttons: [{ label: 'Film again', kind: 'main', run: () => newScan(w.name) }] });
  }

  function askVideos(w) {
    const locked = w.job === 'running' || P.job?.status === 'running' || !!sending();
    sheet({ title: 'Videos', close: 'Close', items: w.videos.map((v) => ({ label: v.name, note: aVideo(v), icon: 'video', disabled: v.number === 1 || locked, run: () => askTakeOut(w, v) })),
      text: locked ? 'They can be changed when nothing is running.' : 'Tap one that you added to take it out.' });
  }
  function askTakeOut(w, v) {
    sheet({ title: 'Take this video out?', text: takeOutText(v), close: 'Keep it', buttons: [{ label: 'Take it out', kind: 'danger',
      run: () => takeOut(w.name, v.number).then(() => reread(w.name)).catch((e) => { sheet({ title: 'The video was not taken out', text: esc(e.message), close: 'OK' }); reread(w.name).catch(() => {}); }) }] });
  }
  async function askRemoveVideo(w) {
    const failed = (e) => sheet({ title: 'The video was not removed', text: esc(e.message), close: 'OK' });
    let z; try { z = await P.api(`/api/workspaces/${enc(w.name)}/size`); } catch (e) { return failed(e); }
    if (!z.video) return failed(new Error('This scan has no uploaded video any more.'));
    sheet({ title: 'Remove the video?', text: removeVideoText(z), close: 'Keep it', buttons: [{ label: 'Remove the video', kind: 'danger',
      run: () => removeVideo(w.name, z.video.name).then(() => reread(w.name)).catch(failed) }] });
  }
  function askDiscard(w) {
    sheet({ title: 'Discard this upload?', text: discardText(w), close: 'Keep it', buttons: [{ label: 'Discard', kind: 'danger', run: async () => {
      try {
        const gone = (await discardUpload(w.name, w.upload)).scan_deleted;
        if (upload?.name === w.name) upload = null;
        if (gone) { forget(w.name); await P.refreshList(); goHome(); } else await reread(w.name);
      } catch (e) { sheet({ title: 'The upload was not discarded', text: esc(e.message), close: 'OK' }); reread(w.name).catch(() => {}); }
    } }] });
  }
  async function reread(name) {  // what the computer has now
    await P.refreshList();
    if (P.current === name) await P.refreshState();
    changed(); cards();
  }

  // ---------------------------------------------------------------- uploads
  const sending = () => (['preparing', 'sending'].includes(upload?.state) ? upload : null);  // or being made smaller for it
  let lock = null;
  async function awake() {  // the screen stays on during an upload, where the browser can (https)
    if (!sending() || document.hidden || lock) return;
    try {
      const l = await navigator.wakeLock?.request('screen');
      if (!l) return;
      if (!sending()) return l.release();
      lock = l; l.addEventListener('release', () => { if (lock === l) lock = null; });
    } catch { /* not allowed (battery saver): the page says to keep it open */ }
  }
  document.addEventListener('visibilitychange', () => { awake(); if (!document.hidden && screen === 'home') watchList(); });

  async function chosen(file) {
    if (sending()) return failNew(`Wait until the upload into ${upload.name} ends, then send this one.`);
    $('mpNewErr').hidden = true;
    let name = redo;
    if (!name) {
      const d = new Date(), today = `scan-${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      const base = $('mpName').value.trim().replace(/[^A-Za-z0-9._-]+/g, '-').slice(0, 60).replace(/^-+|-+$/g, '') || today;
      await P.refreshList().catch(() => {});
      const taken = new Set(P.scans.map((w) => w.name));
      name = base;
      for (let i = 2; taken.has(name); i++) name = `${base}-${i}`;
    }
    send({ name, file, fresh: !redo, add: !!redo && adding, replace: !!redo && !adding && hasVideo(redo), fast: way.fast(), up: P.scans.find((w) => w.name === redo)?.upload });
  }
  /** Cancelling: at once while the video is made smaller, asked first once it is being sent. */
  function cancelUpload() {
    const up = sending();
    if (!up) return;
    if (up.state === 'preparing') return up.stop.abort();
    up.sheet = sheet({ title: 'Cancel this upload?', close: 'Keep sending', buttons: [{ label: 'Cancel the upload', kind: 'danger', run: () => { up.cancelling = true; uploadTick(); up.stop.abort(); } }],
      text: `What has arrived is deleted from the computer. ${up.fresh ? `<b>${esc(up.name)}</b> was made for this video, so it goes too.` : `Everything else in <b>${esc(up.name)}</b> stays.`} Your video stays on this phone.` });
  }
  async function send(u) {
    const up = upload = { ...u, f: 0, state: u.fast ? 'preparing' : 'sending', waiting: false, marks: [], moved: Date.now(), there: false, size: u.file.size, about: 0, stop: new AbortController() };  // there: past the first check, the scan exists
    const waiting = (on) => { up.waiting = on; up.marks = []; uploadTick(); };
    const progress = (f) => { if (f < up.f) up.marks = []; up.f = f; up.moved = Date.now(); up.marks.push([up.moved, f * up.size]); while (up.marks.length > 2 && up.moved - up.marks[0][0] > 10000) up.marks.shift(); uploadTick(); };
    const preparing = (f, about) => { up.f = f; up.about = about; uploadTick(); };
    const sends = ({ size: n, note, silent, fast }) => { Object.assign(up, { state: 'sending', f: 0, marks: [], moved: Date.now(), size: n, silent: silent && !fast }); if (note) said = { name: up.name, note }; making(); changed(); };
    const say = { fast: !!up.fast, signal: up.stop.signal, progress, waiting, preparing, sends };
    // The computer checks the capture as soon as the video is there, whatever happens to this page. Not in Manual: you run the steps.
    const then = () => (P.modeOf(up.name) === 'manual' && !up.add ? undefined : { stages: P.paths.mvs, ...answers(up.name) });
    const onNew = screen === 'new';
    if (said?.name === up.name) said = null;
    if (onNew) busyNew(true);
    making(); changed(); awake();
    const timer = setInterval(uploadTick, 1000);
    try {
      if (up.fresh) {
        await uploadNewScan(up.name, up.file, { ...say, then, created: () => {
          up.there = true; $('mpName').value = '';
          P.refreshList().catch(() => {});
          if (screen === 'new' || !up.fast) open(up.name, { tab: 'progress' });  // you may have gone elsewhere while it was made smaller
        } });
      } else {
        if (onNew && !up.instead && !up.fast) await checkUpload(up.file, up.name);
        up.there = true;
        if (onNew) { askedTab = 'progress'; if (depth() > 1) { const there = new Promise((ok) => addEventListener('popstate', ok, { once: true })); history.back(); await there; } else open(up.name, { tab: 'progress' }); }
        changed();
        await uploadVideo(up.name, up.file, { ...say, replace: up.replace, add: up.add, instead: up.instead, up: up.up, then });
      }
      if (then()) { begun = up.name; setTimeout(() => { if (begun === up.name) { begun = null; changed(); } }, 8000); }
      await P.refreshList().then(() => P.current === up.name && P.refreshState()).catch(() => {});  // lost just now: Progress asks again
      if (upload === up) upload = null;
    } catch (e) {
      if (e.cancelled) {
        upload = said = null; way.set(false);
        await P.refreshList().catch(() => {});
        if (e.scanGone) { forget(up.name); if (P.current === up.name) goHome(); }
        else if (P.current === up.name) await P.refreshState().catch(() => {});
        else if (up.fresh && screen === 'new') $('mpName').value = up.name;
        if (e.left && phone.on) sheet({ title: 'The computer did not answer', text: `This phone stopped sending. What had arrived is still on the computer: discard it from the menu of <b>${esc(up.name)}</b>.`, close: 'OK' });
      } else if (upload === up) {
        up.state = 'failed'; up.error = e.message; up.unreadable = !!e.unreadable;
        const gone = up.fresh && !up.there;  // nothing was created
        if (up.there) await P.refreshList().catch(() => {});  // what the computer has of it
        if (up.there && P.current === up.name) await P.refreshState().catch(() => {});
        if (up.there && ['other', 'taken', 'gone'].includes(e.code)) {  // the scan says how it is now; this page has nothing to go on with
          if (upload === up) upload = null;
          if (!phone.on) { /* said below */ } else if (e.code !== 'other') sheet({ title: 'This page stopped sending', text: esc(e.message), close: 'OK' });
          else sheet({ title: 'That is another video', text: `The upload that stopped here is of <b>${esc(sameVideo(e.upload))}</b>. Choose that one to continue it, or send this one instead: what had arrived of the other is deleted.`,
            close: 'Go back', buttons: [{ label: 'Send this one instead', kind: 'main', run: () => send({ ...u, replace: !u.add && hasVideo(u.name), instead: e.upload.id }) }] });
        }
        if (gone && P.current === up.name) {
          P.deselect(); redo = null; $('mpName').value = up.name;
          history.replaceState(history.state, '', '/?screen=new'); show('new'); way.set(up.fast);
        }
        if (gone || (onNew && !up.there)) {
          if (screen === 'new') failNew(up.error, true);
          else if (phone.on) sheet({ title: 'The upload failed', text: esc(up.error), close: 'OK' });
          up.name = null;  // New scan has the file, to try again: no scan of the list does
        }
      }
    } finally {
      up.sheet?.close();  // it ended while you were asked whether to cancel
      clearInterval(timer); busyNew(false); making(); lock?.release(); lock = null;
      if (!phone.on && !up.stop.signal.aborted) P.say(up.error ? `The upload stopped: ${esc(up.error)}` : `Uploaded into <b>${esc(up.name)}</b>`);
      changed(); cards();
    }
  }
  /** What was filmed and how, as far as it was said, and the options that follow from it. */
  const answers = (name) => (name === P.current ? { options: P.options(), check: { subject: P.assist.subject, coverage: P.assist.coverage } }
    : { options: {}, check: { subject: null, coverage: null } });
  /** The computer has to know them before it uses them: told at each change, and again until it answered. */
  async function tell(name = P.current, again = 0) {
    const me = again || ++owed;
    if (me !== owed || name !== P.current || !(upload?.name === name || P.job?.checking)) return;
    try {
      const r = await P.api(`/api/workspaces/${enc(name)}/answers`, { method: 'POST', body: JSON.stringify(answers(name)) });
      if (r.used || !sending()) return;  // the upload may not have begun on the computer yet
    } catch { /* no signal: again */ }
    setTimeout(() => tell(name, me), 2000);
  }
  function busyNew(on) { document.querySelectorAll('#mpNew .mp-foot label').forEach((l) => { l.classList.toggle('off', on); l.querySelector('input').disabled = on; }); }
  /** New scan while its video is made smaller: how far it is, in the place of the form. */
  function making() {
    const up = sending()?.fast && (upload.fresh ? !redo && !upload.there : upload.state === 'preparing' && upload.name === redo) ? upload : null, box = $('mpMaking');
    box.hidden = !up; $('mpTips').hidden = $('mpWay').hidden = $('mpPick').hidden = !!up; $('mpNameBox').hidden = !!redo || !!up;
    if (!up) box.innerHTML = '';
    else if (!box.firstChild) { box.innerHTML = makingBox(); uploadTick(); }
  }
  const makingBox = () => `<h2>Making the video smaller</h2><p class="muted" data-t>reading the video…</p><div class="mp-bar-line big"><i></i></div>
    <div class="mp-note-box warn">Keep this page open and the screen on. The upload starts by itself after this.</div><button type="button" class="mp-big" data-cancel-up data-act="cancelup">Cancel</button>`;
  function makingTick(up) {
    for (const t of document.querySelectorAll('#mpMaking [data-t], #mpNow [data-t]')) {
      t.textContent = up.about ? `${Math.floor(up.f * 100)}% · ${smallerText(up.about, up.file)}` : 'reading the video…';
      t.nextElementSibling.firstChild.style.width = 100 * up.f + '%';
    }
  }
  function failNew(text, again = false) {
    $('mpNewErr').hidden = false;
    $('mpNewErr').innerHTML = `<b>${again ? 'The upload failed' : 'Not yet'}</b><p>${esc(text)}</p>${again ? '<button type="button" class="mp-big" data-again>Try again</button>' : ''}`;
    $('mpNewErr').scrollIntoView({ block: 'nearest' });
  }
  function timeToGo(up) {  // from the speed of the last 10 seconds
    const [a, b] = [up.marks[0], up.marks[up.marks.length - 1]];
    if (!a || b[0] - a[0] < 1500 || b[1] <= a[1]) return '';
    const s = (up.size - b[1]) / ((b[1] - a[1]) / (b[0] - a[0])) / 1000;
    return s < 5 ? ' · a few seconds left' : s < 90 ? ` · about ${Math.round(s / 5) * 5} s left` : ` · about ${Math.round(s / 60)} min left`;
  }
  function uploadTick() {
    const up = sending(); if (!up) return;
    if (!phone.on) return P.say(up.state === 'preparing' ? `Making the video for <b>${esc(up.name)}</b> smaller… ${Math.floor(up.f * 100)}%` : `${up.waiting ? 'Waiting for the connection to go on uploading' : 'Uploading'} into <b>${esc(up.name)}</b>… ${Math.floor(up.f * 100)}%`);
    cards();
    if (up.state === 'preparing') return makingTick(up);
    if (!$('mpUpT') || P.current !== up.name) return;
    const quiet = Date.now() - up.moved > 20000, all = up.f >= 1;
    $('mpUpH').textContent = up.cancelling ? 'Cancelling…' : up.waiting ? 'Waiting for the connection' : 'Uploading your video';
    $('mpUpT').textContent = up.waiting ? `${sent(up.f * up.size, up.size)} is on the computer` : all ? 'All sent: the computer is saving it…' : sent(up.f * up.size, up.size) + (quiet ? '' : timeToGo(up));
    $('mpUpBar').style.width = 100 * up.f + '%';
    $('mpUpN').textContent = up.waiting ? 'It goes on by itself, from where it stopped, when the phone reaches the computer again. Keep this page open.' : quiet && !all ? 'Nothing has been sent for a while: check the signal. Keep this page open.' : 'Keep this page open until the upload ends.' + (up.silent ? ' ' + NO_SOUND : '');
  }

  // ---------------------------------------------------------------- Progress
  function within(tr) {  // how far a running step is, from its own sub-steps (as the desktop's bar)
    const s = tr ? P.viewSteps(tr, true) : [], k = s.findIndex((x) => x.st === 'run');
    return k < 0 ? null : (k + (s[k].p ? s[k].p.f : 0)) / s.length;
  }
  const path = () => { const j = P.job, s = P.state; return (j?.status === 'running' ? j.stages.vggt : s?.raw_source === 'vggt' || (s?.done?.vggt && !s.done.mvs)) ? P.paths.vggt : P.paths.mvs; };
  function remaining() {  // the steps still to run, in order: from the first not done, out of date or failed
    const s = P.state, p = path(), f = P.failure?.stage;
    if (s.new_video) return p;
    const left = missing(p, s.done, s.stale), at = f ? p.indexOf(f) : -1;
    return at >= 0 && at < p.length - left.length ? p.slice(at) : left;
  }
  function timeLeft() {  // from this scan's last runs, else the steps' usual ranges; nothing once it takes longer
    const j = P.job, run = (j.checking ? CHECK : path()).filter((st) => ['running', 'queued'].includes(j.stages[st]?.status));
    let lo = 0, hi = 0;
    for (const st of run) {
      const el = st === j.current ? P.elapsed(st) / 60 : 0, own = P.lastDur[st];
      const [a, b] = own ? [own / 60, own / 60] : P.minutes[st];
      if (b <= el) return '';
      lo += Math.max(0, a - el); hi += b - el;
    }
    const r = (x) => Math.max(1, Math.round(x));
    return hi < 0.75 ? ' · less than a minute left' : r(lo) === r(hi) ? ` · about ${r(hi)} min left` : ` · about ${r(lo)}–${r(hi)} min left`;
  }
  function needs() {  // what the top of Progress shows, and the step it is about
    const s = P.state, j = P.job, f = P.failure;
    if (upload?.name === P.current) return { kind: upload.state === 'preparing' ? 'making' : upload.state === 'sending' ? 'upload' : 'lost' };
    if (!s) return { kind: 'loading' };
    if (j?.status === 'running') { begun = null; return j.checking ? { kind: 'check', join: !!j.joining } : { kind: 'run', st: j.current, good: j.capture?.verdict === 'good' }; }
    if (s.upload) return { kind: s.upload.active ? 'elsewhere' : 'lost' };
    const any = P.paths.mvs.some((st) => s.done[st]) || s.done.vggt;
    if (!s.meta?.video && !any) return { kind: 'novideo' };
    if (begun === P.current) return { kind: 'begin' };
    const extra = waitingVideo(s);
    if (extra) return { kind: extra.state === 'apart' ? 'apart' : 'added' };
    if (s.new_video && !(s.tried && f)) return { kind: 'start' };
    if (undecided(s.capture)) return { kind: s.capture.verdict };
    if (j?.paused) return { kind: 'ask', st: j.paused.stage };
    if (f) return { kind: f.status === 'cancelled' ? 'stopped' : 'failed', st: f.stage };
    if (!any) return { kind: 'start' };
    if (!remaining().length) return { kind: 'ready' };
    const last = path().filter((st) => s.done[st] && !s.stale.includes(st)).pop();  // e.g. it asked, and the app was restarted; a capture check's verdict stands for the cameras' own warnings
    if (last && !(s.capture && CHECK.includes(last)) && P.stageAdvice(last, true).tips.some((a) => a.plain || a.level === 'fix')) return { kind: 'ask', st: last };
    return { kind: s.done[path().at(-1)] ? 'old' : 'part' };
  }
  const big = (act, text, { kind = '', ico = '' } = {}) => `<button type="button" class="mp-big ${kind}" data-act="${act}">${ico ? icon(ico) : ''}${text}</button>`;
  const chips = (key, labels) => `<div class="mp-chips" role="group">${Object.entries(P.choices?.[key === 'subject' ? 'subjects' : 'coverage'] || {}).map(([k, v]) =>
    `<button type="button" data-key="${key}" data-choice="${k}" aria-pressed="${P.assist[key] === k}">${esc(labels[k] || v.label)}</button>`).join('')}</div>`;
  const questions = (lead = '') => `<h3>${lead}${lead ? 'what' : 'What'} did you film?</h3>${chips('subject', SUBJECT)}<h3>How did you film it?</h3>${chips('coverage', COVERAGE)}`;
  function nowHtml({ kind, st, good, join }) {
    const w = P.scans.find((x) => x.name === P.current), pic = w?.preview != null ? `<img class="mp-pic" src="${esc(thumbUrl(w))}" alt="">` : '';
    const model = P.state?.layers && ['textured', 'clean', 'raw', 'custom'].some((k) => P.state.layers[k]);
    const see = model ? big('3d', 'See it in 3D', { ico: 'cube' }) : '';
    const n = P.state ? remaining().length : 0, all = path().length;
    switch (kind) {
      case 'making': return makingBox();
      case 'upload': return `<h2 id="mpUpH">Uploading your video</h2><p class="muted" id="mpUpT">starting…</p><div class="mp-bar-line big"><i id="mpUpBar"></i></div>
        <div class="mp-note-box warn" id="mpUpN">Keep this page open until the upload ends.</div>${upload?.add ? '' : questions('Meanwhile: ')}<div class="mp-row"></div>${big('cancelup', 'Cancel the upload')}`;  // about the whole scan, not this side
      case 'elsewhere': return `<h2>${stoppedText(P.state.upload)}</h2><p>${esc(sameVideo(P.state.upload))}</p><div class="mp-bar-line big"><i style="width:${100 * P.state.upload.offset / P.state.upload.size}%"></i></div>
        <p class="muted">It is coming from another page or device: keep that one open.</p>`;
      case 'lost': {  // stopped: in this page (upload), or before it was opened
        const up = P.state?.upload, mine = upload && !upload.unreadable, had = P.state?.meta?.video;
        return `<h2 class="${up ? 'warn' : 'bad'}">${up ? stoppedText(up) : 'The upload failed'}</h2>${upload ? `<p>${esc(upload.error)}</p>` : ''}
          ${up ? `<p class="muted">${esc(sameVideo(up))}. ${mine || isWhole(up) ? 'What has arrived is kept.' : `Choose the same video again and it goes on from there. What has arrived is kept for ${keptUntil(up)}.`}</p>` : ''}
          ${had ? '<p class="muted">The video it had is still there.</p>' : ''}
          ${mine ? big('again', 'Try again', { kind: 'main' }) : up && isWhole(up) ? big('finish', 'Continue', { kind: 'main' })
            : up ? `<label class="mp-big main">${icon('video')}Choose it to continue<input type="file" id="mpAgain" accept="video/*"></label>` : ''}
          ${big('film', 'Use another video', { ico: 'video' })}${up ? big('discard', 'Discard the upload', { ico: 'trash' }) : ''}`;
      }
      case 'novideo': return `<h2>No video yet</h2>${P.state.upload_removed ? `<p>${esc(removedText(P.state.upload_removed))}</p>` : ''}<p class="muted">Film something, or choose a video from your phone.</p>${big('film', 'Add a video', { kind: 'main', ico: 'video' })}`;
      case 'begin': return '<h2>Checking your capture</h2><p class="muted">Your video is on the computer. It is starting…</p>';
      case 'apart': return `<h2 class="warn">The new video doesn't join</h2><p>It has too little in common with what you filmed before, so the computer can't tell where it belongs. <b>Your scan is as it was.</b></p>
        <div class="mp-note-box">Film it again: start and end where you already filmed, from the same distance and in the same light. Don't move the object in between.</div>
        ${big('fill', 'Film that side again', { kind: 'main', ico: 'video' })}${big('leave', 'Go on without it')}`;
      case 'added': return `<h2 class="warn">Your new video is not added yet</h2><p>It is on the computer. Your scan is as it was.</p>${P.failure ? '<div id="mpJoinErr" class="mp-note-box bad"></div>' : ''}
        ${big('join', 'Add it to the scan', { kind: 'main' })}${big('leave', 'Go on without it')}`;
      case 'check': return `<h2>${join ? 'Checking your new video' : 'Checking your capture'}</h2><p class="muted">${join ? "Stay near the object: you'll know in a few minutes whether it joins what you had." : "Stay near the object: you'll know in a few minutes whether to film it again."}</p>
        <div class="mp-box"><b id="mpRunT"></b><p class="muted" id="mpRunD"></p><div class="mp-bar-line big" id="mpRunBar"><i></i></div><span class="muted" id="mpRunL"></span></div>
        <div class="mp-note-box ok">You can lock your phone now. Your computer does the rest.</div>
        <details class="mp-fold" ${join || (P.assist.subject && P.assist.coverage) ? '' : 'open'}><summary>What you filmed</summary>${questions()}</details>`;
      case 'gap': case 'again': return verdictHtml(P.state.capture, big);
      case 'run': return `${good ? '<div class="mp-note-box ok"><b>Good capture.</b> Building the full model now. You can put your phone away.</div>' : ''}<h2 id="mpRunT">${esc(label(st))}</h2><p class="muted" id="mpRunD">${SAYS[st] || ''}</p><div class="mp-bar-line big" id="mpRunBar"><i></i></div><p class="muted" id="mpRunL"></p>${good && P.job.capture.cams?.length ? `<div class="mp-box">${ring(P.job.capture)}</div>` : ''}`;
      case 'start': return `<h2>Ready to start</h2><p class="muted">Your video is on the computer. It makes the model in ${all} steps, usually ${esc(P.timeFor(path()).replace('~', 'about '))}. After the first three it tells you whether the video is good enough. You can lock your phone while it works.</p>
        ${big('go', 'Start', { kind: 'main' })}${questions()}`;
      case 'ask': return `<h2 class="warn">It needs your answer</h2><p>${esc(label(st))} finished, but something looks wrong. Choose how to go on.</p><div id="mpResult"></div>`;
      case 'failed': return `<h2 class="bad">${esc(label(st))} did not finish</h2><div id="mpResult"></div>${big('go', 'Try again', { kind: 'main' })}${big('step', 'Change its options')}${see}`;
      case 'stopped': return `<h2>Stopped</h2><p class="muted">Finished steps are kept.</p>${big('go', 'Carry on', { kind: 'main' })}${see}`;
      case 'part': return `<h2>${all - n} of ${all} steps done</h2><p class="muted">Next: ${esc(label(remaining()[0]))}.</p>${big('go', 'Carry on', { kind: 'main' })}${see}`;
      case 'old': return `<h2>The model is out of date</h2><p class="muted">An earlier step ran again. Run the steps after it to bring the model up to date.</p>${big('go', 'Update the model', { kind: 'main' })}${see}`;
      case 'ready': {
        const tips = P.assist.advice.filter((a) => a.level !== 'ok');
        return `<h2>Your model is ready</h2>${pic}${big('3d', 'See it in 3D', { kind: 'main', ico: 'cube' })}${big('export', 'Export', { ico: 'download' })}
          ${P.pageState('place') !== 'done' ? big('place', 'Check which way is up') : ''}
          ${tips.length ? `<details class="mp-fold"><summary>${tips.length} suggestion${tips.length === 1 ? '' : 's'}</summary>${tips.map((a) => P.noteHtml({ level: a.level, title: a.short, line: a.line, details: `${esc(a.title)}: ${esc(a.detail)}` })).join('')}</details>` : ''}`;
      }
    }
    return '<p class="muted">loading…</p>';
  }
  function onNow(e) {
    const c = e.target.closest('[data-choice]');
    if (c) { P.choose(c.dataset.key, P.assist[c.dataset.key] === c.dataset.choice ? null : c.dataset.choice); return void tell(); }
    const act = e.target.closest('[data-act]')?.dataset.act;
    if (!act) return;
    const now = needs();
    if (act === 'go') {
      e.target.closest('button').disabled = true;
      P.runStages(remaining()).catch((err) => { nowKey = ''; changed(); $('runErr').textContent = err.message; });
    } else if (act === 'build') {
      e.target.closest('button').disabled = true;
      P.runStages(P.paths.mvs.slice(CHECK.length)).catch((err) => { nowKey = ''; changed(); $('runErr').textContent = err.message; });
    } else if (act === 'turned') {  // the cameras again, placed by the object alone; then the verdict again
      if (P.assist.coverage !== 'turntable') P.choose('coverage', 'turntable');
      e.target.closest('button').disabled = true;
      P.runStages(P.paths.mvs.slice(CHECK.indexOf('sfm'))).catch((err) => { nowKey = ''; changed(); $('runErr').textContent = err.message; });
    } else if (act === 'join') {
      e.target.closest('button').disabled = true;
      P.runStages(P.paths.mvs, true).catch((err) => { nowKey = ''; changed(); $('runErr').textContent = err.message; });
    } else if (act === 'fill') newScan(P.current, true);
    else if (act === 'leave') { const v = waitingVideo(P.state); if (v) askTakeOut(P.scans.find((w) => w.name === P.current) || { name: P.current }, v); }
    else if (act === 'refilm') filmAgain(P.scans.find((w) => w.name === P.current) || { name: P.current, video: true });
    else if (act === 'photos') P.showTab('photos');
    else if (act === 'cancelup') cancelUpload();
    else if (act === 'again') send({ name: upload.name, file: upload.file, fresh: false, add: upload.add, replace: upload.replace, fast: upload.fast });
    else if (act === 'finish') finishUpload(P.current, P.state.upload).then(() => reread(P.current)).catch((err) => sheet({ title: 'Not yet', text: esc(err.message), close: 'OK' }));
    else if (act === 'discard') askDiscard({ name: P.current, upload: P.state.upload });
    else if (act === 'film') { if (upload?.state === 'failed') upload = null; newScan(P.current); }
    else if (act === '3d') P.showTab('3d');
    else if (act === 'export') openExport(P.current);
    else if (act === 'place' || act === 'step') { $('mpAll').open = true; row = null; unfold(act === 'place' ? 'place' : now.st); }
  }
  function askStop(e) {
    if (!e.target.closest('button')) return;
    sheet({ title: 'Stop this run?', text: 'Finished steps are kept. You can carry on later.', close: 'Keep going',
      buttons: [{ label: 'Stop', kind: 'danger', run: () => {
        stopping = P.current; drawStop();
        P.api(`/api/workspaces/${enc(P.current)}/cancel`, { method: 'POST' }).catch((err) => { stopping = null; drawStop(); $('runErr').textContent = err.message; });
      } }] });
  }
  function drawStop() {
    const on = P.job?.status === 'running' && !upload;
    if (!on) stopping = null;
    const html = !on ? '' : `<button type="button" class="mp-big" ${stopping ? 'disabled' : ''}>${stopping ? 'Stopping…' : 'Stop'}</button>`;
    if ($('mpStopBox').innerHTML !== html) $('mpStopBox').innerHTML = html;
  }

  /** The page was redrawn, or a step started or ended. */
  function changed() {
    if (!phone.on || screen !== 'scan' || !P.current) return;
    const now = needs(), s = P.state;
    if (['check', 'gap', 'again'].includes(now.kind) && $('mpProgress').dataset.now !== now.kind) $('mpProgress').scrollTop = 0;  // its news is at the top
    $('mpProgress').dataset.now = now.kind;  // for phone.css and the browser tests
    const key = JSON.stringify([P.current, now, s?.version, s?.done, s?.stale, s?.orientation, P.assist.subject, P.assist.coverage, P.assist.placed, P.assist.advice, !!P.choices, upload?.error, s?.upload, s?.upload_removed, s?.meta?.video, s?.videos, P.failure?.log, s?.capture?.made, P.scans.find((w) => w.name === P.current)?.preview]);
    if (key !== nowKey) {
      nowKey = key;
      $('mpNow').innerHTML = nowHtml(now);
      if ($('mpResult')) P.stageResult($('mpResult'), now.st, true);
      if ($('mpJoinErr')) $('mpJoinErr').textContent = P.failure.status === 'cancelled' ? 'You stopped it before it was added.' : `${label(P.failure.stage)} did not finish: ${P.failure.diagnostics?.[0]?.message || 'see the log below'}`;
    }
    for (const id of ['mpAll', 'mpLog', 'mpModeRow']) $(id).hidden = ['making', 'upload', 'novideo', 'loading'].includes(now.kind) || (['lost', 'elsewhere'].includes(now.kind) && !s?.done?.frames);
    const about = said?.name === P.current ? said.note : '';
    $('mpSaid').hidden = !about || now.kind === 'lost'; if ($('mpSaid').textContent !== about) $('mpSaid').textContent = about;
    const mine = (s?.videos || []).filter((v) => v.state === 'in'), line = mine.map((v) => `${v.name}${v.version === 'fast' ? ` · ${FAST_NAME}` : ''}`).join(', ');
    $('mpVideoRow').hidden = !line || ['making', 'upload'].includes(now.kind); if ($('mpVideoIs').textContent !== line) $('mpVideoIs').textContent = line;
    clearTimeout(follow);
    if (now.kind === 'elsewhere') { const name = P.current; follow = setTimeout(() => { if (P.current === name) reread(name).catch(() => changed()); }, 2000); }
    drawStop(); steps(); tick(); uploadTick(); empties();
  }
  /** Every second of a run: the live parts only. */
  function tick() {
    if (!phone.on || screen !== 'scan') return;
    marks();
    const j = P.job;
    if (j?.status !== 'running' || !$('mpRunT') || !j.current) return;
    const p = path(), f = within(P.tracks[j.current]), bar = $('mpRunBar');
    $('mpRunT').textContent = label(j.current); $('mpRunD').textContent = SAYS[j.current] || '';
    bar.classList.toggle('indet', f == null); bar.firstElementChild.style.width = f == null ? '' : 100 * f + '%';
    $('mpRunL').textContent = `Step ${p.indexOf(j.current) + 1} of ${j.checking ? CHECK.length : p.length}${timeLeft()}`;
  }

  // All steps: a row per page of the Run tab; the one unfolded holds that page.
  const rows = () => P.pages().filter((p) => p !== 'start' && p !== 'done');
  let rowsKey = '';
  function steps() {
    const manual = P.mode === 'manual', list = rows(), key = P.mode + list.join();
    $('mpManual').hidden = !manual;
    if (key !== rowsKey) {
      lend($('stepPage'), $('mpPark'));
      if (rowsKey && manual && !rowsKey.startsWith('manual')) $('mpAll').open = true;  // switched to Manual: its options are there
      rowsKey = key;
      $('mpSteps').innerHTML = list.map((p) => `<div class="mp-step" data-step="${p}"><div class="mp-step-h">
        ${manual && P.info[p] ? `<input type="checkbox" data-tick="${p}" aria-label="run ${esc(label(p))} with Run selected">` : ''}
        <button type="button" data-unfold="${p}" aria-expanded="false"><span class="dot">${icon('check')}</span><span class="t">${esc(ROW_LABEL[p] || P.pageLabel(p))}</span><span class="w" hidden>⚠</span><span class="tm"></span><span class="caret"></span></button></div>
        <div class="slot"></div></div>`).join('');
    }
    if (row && row !== P.curPage()) row = list.includes(P.curPage()) ? P.curPage() : null;  // "Continue" went on to the next one
    for (const s of $('mpSteps').children) {
      const on = s.dataset.step === row;
      s.classList.toggle('open', on); s.querySelector('[data-unfold]').setAttribute('aria-expanded', on);
      if (on) lend($('stepPage'), s.querySelector('.slot'));
    }
    if (!row) lend($('stepPage'), $('mpPark'));
    marks();
  }
  function marks() {
    for (const s of $('mpSteps').children) {
      const p = s.dataset.step, st = P.pageState(p), t = P.info[p] && st !== 'queued' ? (st === 'run' ? P.elapsed(p) : P.lastDur[p]) : null;
      s.dataset.state = st; s.querySelector('.tm').textContent = t != null ? P.dur(t) : '';
      s.querySelector('.w').hidden = !P.info[p] || st === 'run' || !P.warns(p);
      const box = s.querySelector('[data-tick]'); if (box) box.checked = P.sel.includes(p);
    }
  }
  function unfold(p) {
    row = row === p ? null : p;
    if (row && P.curPage() !== p) P.goPage(p); else changed();
    if (row) $('mpSteps').querySelector(`[data-step="${p}"]`).scrollIntoView({ block: 'start' });
  }

  // ---------------------------------------------------------------- 3D and Photos: the Preview's views
  function tabs() {
    if (!phone.on || screen !== 'scan') return;
    const t = P.tab;
    for (const b of $('mpTabs').children) b.toggleAttribute('aria-current', b.dataset.tab === t);
    if (history.state?.mp && history.state.tab !== t && P.current) history.replaceState({ ...history.state, tab: t }, '');
    empties();
  }
  function empties() {
    const s = P.state, photos = P.tab === 'photos';
    const none = !!s && (photos ? !s.frames.length : !s.layers.cameras);
    $('mpEmpty').hidden = !none;
    $('pv3d').classList.toggle('mp-none', none); $('pvFrames').classList.toggle('mp-none', none);
    $('mpEmpty').querySelector('h2').textContent = photos ? 'No pictures yet' : 'Nothing in 3D yet';
    $('mpEmpty').querySelector('p').textContent = photos ? 'They appear once the first step is done.' : 'It appears once the cameras are placed.';
    views.shown(s && !none && P.tab !== 'progress' ? P.tab : null);
  }

  screen ??= P.current ? 'scan' : 'home';
  const ifOn = (fn) => () => { if (phone.on && built) fn(); };
  return { boot, open, home: goHome, changed, tick, tabs, layers: ifOn(views.layers), photos: ifOn(views.photos) };
}
