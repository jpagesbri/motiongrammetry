// Real sizes for a part the app found (shapeedit.py): typed over the measured ones, previewed before anything is built. Part of the Shapes
// panel (shapes.js), whose Model tab it takes the place of meanwhile.
//
//   const edit = partEditor({ ask, len, unit, mm, size, choices, named, changed, preview, done });
//   edit.start(part) / edit.stop() / edit.html() / edit.input(e) / edit.click(e)
//   edit.parts, edit.details, edit.ring      what to draw: the model as it would be, and the end that stays (from POST …/shapes/part/try)

import { sizeRows, typedSize } from '/shapedetail.js';

export function partEditor({ ask, len, unit, mm, size, choices, named, changed, preview, done }) {
  let E = null, timer = 0, turn = 0;
  const part = () => E?.got?.parts.find((p) => p.id === E.id);

  function start(p) {
    E = { id: p.id, typed: { ...p.edit?.typed }, hold: Object.fromEntries(Object.entries(p.edit?.held || {}).filter(([k]) => p.edit.typed[k]).map(([k, h]) => [k, h.normal])), kept: !!p.edit, got: null, busy: true, error: '', want: false };
    request(); changed();
  }
  function stop() { clearTimeout(timer); turn++; E = null; }
  const body = () => ({ ...choices(), id: E.id, typed: E.typed, hold: E.hold });
  function request(wait = 0) {
    clearTimeout(timer);
    const now = ++turn; E.busy = true; E.error = '';
    timer = setTimeout(async () => {
      let got = null, error = '';
      try { got = await ask('/part/try', body()); } catch (e) { error = e.message; }
      if (now !== turn || !E) return;
      E.busy = false; E.error = error; if (got) E.got = got;
      preview();
      if (E.want && !error) keep(); else { E.want = false; changed(); }
    }, wait);
  }
  async function keep() {
    if (E.busy) { E.want = true; return; }  // a size was just typed: with it
    const now = ++turn, id = E.id; E.want = false; E.busy = true; changed();
    try {
      const d = await ask('/part', body());
      if (now === turn && E) done(d, id);
    } catch (e) { if (now === turn && E) { E.busy = false; E.error = e.message; changed(); } }
  }

  /** What would not hold together, in words; '' when all is well. */
  function trouble(j) {
    if (!j) return '';
    if (j.problem) return `<b>There would be no model:</b> ${j.problem}.`;
    const list = (ids) => ids.map(named).join(', ');
    return [j.pieces > 1 ? `<b>It would fall into ${j.pieces} separate pieces</b>${j.loose.length ? `: ${list(j.loose)} would not touch the rest` : ''}.` : '', j.idle.length ? `Cutting nothing: ${list(j.idle)}.` : ''].filter(Boolean).join(' ');
  }
  const stays = { rests: (on) => `The end on ${on} stays`, opens: () => 'The open end stays', shared: (on) => `The end that meets ${on} stays`, holes: () => 'The end with the holes stays', face: () => 'The end with a clear face stays', free: () => 'One end stays' };
  function html() {
    const p = part(), typed = Object.keys(E.typed).length > 0, bad = trouble(E.got?.joined);
    const held = (key) => {
      const h = p.edit.held[key]; if (!h || !E.typed[key]) return '';
      return `<small class="sh-held" data-held="${key}">${h.on || !['rests', 'shared'].includes(h.why) ? stays[h.why](h.on && named(h.on)) : 'The end on another part stays'} (white ring). <button type="button" class="sh-link" data-other="${key}">Keep the other end</button></small>`;
    };
    const along = E.got?.parts.filter((x) => x.with?.includes(E.id)).map((x) => named(x.id)) || [], lost = E.got?.details.filter((x) => x.why && x.use) || [];
    return `<h3 class="sh-first">Sizes of ${named(E.id)}</h3>
      ${!p ? '' : p.measures.length ? `<div class="pghint">Empty: as measured. Type what you know, by a caliper for example.</div>
      <div class="sh-sizes" id="shSizes">${sizeRows(p.measures, E.typed, p.op, { len, unit: unit(), mm: mm(), size: size() }, held)}</div>` : '<div class="sh-note" id="shNoSizes">This block has no plain length, width and thickness, so its sizes can\'t be typed.</div>'}
      ${typed && along.length ? `<div class="muted" id="shAlong">${along.join(', ')} ${along.length > 1 ? 'go' : 'goes'} along with it.</div>` : ''}
      ${bad ? `<div class="sh-note warn" id="shTrouble">${bad}</div>` : ''}
      ${typed && lost.length ? `<div class="sh-note warn">Your detail${lost.length > 1 ? 's' : ''} ${lost.map((x) => named(x.id)).join(', ')} would not be in it: ${lost[0].why.text}.</div>` : ''}
      <div class="muted" id="shBusy">${E.busy ? 'working it out…' : ''}</div>
      ${E.bad ? '<div class="sh-note warn">A size is a number above 0.</div>' : ''}
      ${E.error ? `<div class="sh-note warn">${E.error.replace(/</g, '&lt;')}</div>` : ''}
      <div class="btns or-save sh-stick"><button type="button" class="btn primary" data-part-do="keep" ${E.busy || !p?.measures.length || E.got?.joined.problem || (!typed && !E.kept) ? 'disabled' : ''}>${typed || !E.kept ? 'Keep these sizes' : 'Keep as measured'}</button><button type="button" class="btn" data-part-do="cancel">Cancel</button></div>`;
  }
  function click(e) {
    const what = e.target.closest('[data-part-do]')?.dataset.partDo, back = e.target.closest('[data-back]')?.dataset.back, other = e.target.closest('[data-other]')?.dataset.other;
    if (what === 'keep') keep();
    else if (what === 'cancel') done(null, E.id);
    else if (back) { E.bad = false; delete E.typed[back]; delete E.hold[back]; request(); changed(`[data-size=${back}]`); }
    else if (other) { E.hold[other] = part().edit.held[other].normal.map((x) => -x); request(); changed(); }
  }
  function input(e) {
    if (!e.target.dataset.size) return;
    const got = typedSize(e, E.typed, unit());
    E.bad = got === null;  // apart from `error`, which an answer on its way clears
    if (E.bad && e.type === 'change') changed();
    if (got) request(400);
  }
  return { start, stop, html, click, input, trouble, get on() { return !!E; }, get id() { return E?.id; }, get part() { return part(); }, get parts() { return E?.got?.parts; }, get details() { return E?.got?.details; },
    get ring() { const k = Object.keys(E?.typed || {}).find((x) => part()?.edit?.held[x]); return k && { ...part().edit.held[k], key: k }; } };
}
