// Find shapes: the Preview's panel with the flat faces, cylinders and spheres found on the scan (shapes.py),
// their measurements, how much of the scan they cover and what is left over, and their colours on the model; and, in its Model
// tab, the clean model built from them (shapemodel.py): its parts, added or subtracted, and how far the scan is from it.
//
//   const shapes = shapesPanel({ THREE, home, api, root, render, scan, pick, look, openPhoto, setSize, onToggle });
//   shapes.open() / shapes.close() / shapes.on      the panel in `home`, and the colours in the 3D view
//   shapes.tap(e)       a click on the model: the shape, part or leftover there
//   shapes.refresh()    the scan changed (its mesh, its real size): read them again
//   shapes.esc()        one step back: the selection, then the panel
//   shapes.object       what it draws (hidden while a thumbnail is taken)
//   shapes.alone        the clean model is on show: the scan's layers are not drawn with it
//   shapes.marking      a detail is being marked on the scan
//
// The colours are drawn over the scan (the same triangles, a little nearer), so the layers stay as they were set.
// The clean model is drawn instead of the scan. The part chosen in the list is previewed see-through, in it or not (ghosts), and brought into view.
// The user's own details (shapedetail.js) are parts of the model too: marked on the scan, worked out by the server with the parts ticked now. So are
// real sizes typed for a found part (shapeedit.js), with what goes along with it.
// Lengths come in the reconstruction's units with mm_per_unit beside them, so a new real size only changes the text.

import { detailEditor, DETAIL, sizeName, said } from '/shapedetail.js';
import { partEditor } from '/shapeedit.js';

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const LEFT = 1000, BITS = 999;  // shapes.LABELS
const LEFT_COLOR = '#ff6a2b';
const KIND = { plane: 'Flat face', cylinder: 'Cylinder', sphere: 'Sphere' };
const TOLERANCES = [[0.25, 'Strict (0.25%)'], [0.4, 'Normal (0.4%)'], [0.8, 'Loose (0.8%)']];
const pct = (x) => (x > 0 && x < 0.001 ? '<0.1%' : `${(100 * x).toFixed(1)}%`);
const deg = (x) => `${x.toFixed(1)}°`;
// Apart from the leftovers' orange, and from the shapes before and after
const hue = (k) => Math.round(65 + ((k * 0.618 + 0.55) % 1) * 265);
const colour = (k, pale = false) => (pale ? `hsl(${hue(k)}, 38%, 80%)` : `hsl(${hue(k)}, 62%, ${k % 2 ? 62 : 48}%)`);

/** A length to show: in mm (m from 1 m on) at the real size, else in u, the object's size being 100 u. No more
 *  decimals than its error leaves room for. The same as shapes.length_text. */
export function lengthText(x, size, mm, err = 0) {
  const k = mm || 100 / size;
  let v = x * k, e = (err || 0) * k, unit = mm ? 'mm' : 'u';
  if (mm && v >= 1000) { v /= 1000; e /= 1000; unit = 'm'; }
  let places = v < 10 ? 2 : 1;
  if (e > 0) places = Math.min(Math.max(0, Math.ceil(-Math.log10(e))), unit === 'm' ? 3 : 2);
  return `${v.toFixed(places)} ${unit}`;
}

/** What a part looks like, as a small drawing in its colour: filled when it adds, only its dashed outline when it cuts. */
const DRAWING = { cylinder: '<path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/><ellipse cx="12" cy="6" rx="8" ry="3"/>', sphere: '<circle cx="12" cy="12" r="9"/>', block: '<path d="M12 2.5 20.5 7v10L12 21.5 3.5 17V7z"/><path d="M3.5 7 12 11.5 20.5 7M12 11.5v10" fill="none"/>' };
const drawing = (type, cuts, c) => `<svg class="sh-kind" viewBox="0 0 24 24" aria-hidden="true" stroke="${c}" stroke-width="2" stroke-linejoin="round" fill="${cuts ? 'none' : c}" fill-opacity=".45" ${cuts ? 'stroke-dasharray="3.5 2.5"' : ''}>${DRAWING[type]}</svg>`;

/** A part as triangles around `c`, in units of `size`. A cylinder is a block of many sides, so its ends can be slanted. */
function partGeometry(THREE, p, c, size) {
  if (p.drawn) {  // a detail: just what it adds to the model or takes away
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(p.drawn.f.flatMap((f) => f.flatMap((i) => p.drawn.v[i].map((x, k) => (x - c.getComponent(k)) / size))), 3)); g.computeVertexNormals();
    return g;
  }
  if (p.type === 'sphere') return new THREE.SphereGeometry(p.radius / size, 48, 24);
  const V = (x) => new THREE.Vector3(...x), planes = (p.ends || p.faces).map((f) => ({ n: V(f.normal), d: (f.offset - f.beyond - V(f.normal).dot(c)) / size }));
  if (p.type === 'cylinder') {
    const a = V(p.axis).normalize(), u = new THREE.Vector3(Math.abs(a.x) < 0.7 ? 1 : 0, Math.abs(a.x) < 0.7 ? 0 : 1, 0).cross(a).normalize(), w = a.clone().cross(u);
    for (let i = 0; i < 64; i++) { const t = i * Math.PI / 32; planes.push({ n: u.clone().multiplyScalar(Math.cos(t)).addScaledVector(w, Math.sin(t)), d: p.radius / size }); }
  }
  const xyz = [];
  for (const f of planes) {  // each side: a large square, cut by all the others
    const u = new THREE.Vector3(Math.abs(f.n.x) < 0.7 ? 1 : 0, Math.abs(f.n.x) < 0.7 ? 0 : 1, 0).cross(f.n).normalize(), w = f.n.clone().cross(u);
    let at = [[-4, -4], [4, -4], [4, 4], [-4, 4]].map(([x, y]) => f.n.clone().multiplyScalar(f.d).addScaledVector(u, x).addScaledVector(w, y));
    for (const g of planes) {
      if (g === f || !at.length) continue;
      const out = at.map((q) => g.n.dot(q) - g.d), next = [];
      at.forEach((q, i) => {
        const j = (i + 1) % at.length;
        if (out[i] <= 1e-9) next.push(q);
        if ((out[i] <= 1e-9) !== (out[j] <= 1e-9)) next.push(q.clone().lerp(at[j], out[i] / (out[i] - out[j])));
      });
      at = next;
    }
    for (let i = 2; i < at.length; i++) for (const q of [at[0], at[i - 1], at[i]]) xyz.push(q.x, q.y, q.z);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(xyz, 3)); g.computeVertexNormals();
  return g;
}

export function shapesPanel(P) {
  const { THREE } = P;
  const S = { on: false, tab: 'shapes', tidy: true, use: {}, show: 'parts', scan: null, data: null, sel: null, photo: 0, whole: false, timer: 0, msg: '', details: null, now: null, asked: '', asking: 0, removing: null, colours: true, mesh: null, drawn: null, tolerance: null, turn: 0 };
  const object = new THREE.Group(); object.visible = false; P.root.add(object);
  const ghosts = new THREE.Group(); object.add(ghosts);
  const home = P.home;
  home.innerHTML = `<div class="orient shapes" id="shapesPanel">
    <h2>Shapes</h2><div class="modes wide" id="shTabs" role="tablist" aria-label="Shapes or the model made of them" hidden><button type="button" role="tab" data-tab="shapes">Shapes</button><button type="button" role="tab" data-tab="model">Model</button></div>
    <div id="shBody"></div>
    <div id="shEnd"><div class="sh-note warn" id="shLoose" hidden></div><div class="sh-msg" id="shMsg" role="status"></div>
    <div class="btns or-save" id="shFoot"><label class="sh-tol">Tolerance <select id="shTol" title="how far from a shape the scan's surface may be, as a share of the object's size: less for a very smooth scan, more for a rough one">${TOLERANCES.map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}</select></label>
      <button type="button" class="btn primary" id="shBuild" hidden>Build the model</button><button type="button" class="btn primary" id="shFind">Find shapes</button><button type="button" class="btn" id="shClose">Close</button></div></div></div>`;
  $('shTol').value = '0.4';

  const res = () => S.data?.result, model = () => S.data?.model, plan = () => res()?.plans?.[S.tidy ? 'tidy' : 'measured'], running = () => S.data?.job?.status === 'running';
  const len = (x, err) => lengthText(x, res().size, S.data.mm_per_unit, err);
  const url = (rest = '') => `/api/workspaces/${S.scan}/shapes${rest}`;

  // ------------------------------------------------------------ the user's own details
  // `S.now`: the model as it would be built (POST …/details), with the sizes typed for its parts; while they are being typed, as they are then
  const found = () => (plan()?.parts || []).map((p) => (edit.on ? edit.parts : S.now?.parts)?.find((x) => x.id === p.id) || p);
  const parts = () => [...found(), ...((edit.on && edit.details) || S.details || []).filter((x) => x.part).map((x) => x.part)];
  const named = (id) => {
    const x = plan()?.parts.find((p) => p.id === id), p = x ? (S.now?.parts.find((y) => y.id === id) || x) : null, own = (S.data.details || []).find((y) => y.id === id);
    if (own) return `your ${naming(own.kind, own.said?.op).toLowerCase()}`;
    return !p ? id : p.type === 'block' ? (p.op === 'add' ? 'the block' : 'the pocket') + ` ${p.sizes.map((y) => len(y, at(p).error).split(' ')[0]).join(' × ')}` : `the ${p.op === 'add' ? KIND[p.type].toLowerCase() : 'hole'} ⌀ ${len(2 * p.radius, typedOf(p, 'diameter') ? 0 : at(p).plus_minus)}`;
  };
  const at = (p) => plan().surfaces.find((x) => x.id === p.on[0]), typedOf = (p, key) => p.measures?.find((m) => m.key === key)?.typed;
  const choices = () => ({ tidy: S.tidy, parts: Object.fromEntries(plan().parts.map((p) => [p.id, chosen(p) ? 'in' : 'out']).concat((S.data.details || []).map((x) => [x.id, (S.use[x.id] ?? x.use) ? 'in' : 'out']))) });
  const ask = (rest, body) => P.api(url(rest), { method: 'POST', body: JSON.stringify(body) });
  const mark = detailEditor({ THREE, P, object, ask, len: (x, e) => len(x, e), unit: () => (S.data.mm_per_unit ? 'mm' : 'u'), mm: () => S.data.mm_per_unit, size: () => res().size, colour, choices,
    changed: (focus) => redraw(focus),
    ghost: () => { haunt(); P.render(); },
    done(d) {  // kept (with what the server says now), or not
      const at = d?.saved; mark.stop(); delete home.dataset.marked;
      S.msg = at ? 'Kept. Build the model to have it in it.' : '';
      if (at) { S.asked = ''; delete S.use[at]; S.tab = 'model'; S.sel = `p${at}`; take(d); } else { draw(); paint(); }
      if (!reveal(at)) S.reveal = at;  // it is in the list once it is worked out
    } });
  const edit = partEditor({ ask, len: (x, e) => len(x, e), unit: () => (S.data.mm_per_unit ? 'mm' : 'u'), mm: () => S.data.mm_per_unit, size: () => res().size, choices, named,
    changed: (focus) => redraw(focus), preview: () => { paint(); if (!S.framed) { S.framed = true; frame(); } },
    done(d, id) {
      edit.stop(); S.sel = `p${id}`; S.msg = d ? 'Kept. Build the model to have it in it.' : '';
      if (d) { S.asked = ''; take(d); S.sel = `p${id}`; }
      draw(); paint();
      reveal(S.reveal = id);
    } });
  /** The panel at a part in the list, or at Add a detail. */
  function reveal(id) {
    const el = home.querySelector(id ? `[data-sel="p${id}"]` : '#shAdd'), side = home.closest('.pvside');
    if (el && side) side.scrollTop += el.getBoundingClientRect().top - side.getBoundingClientRect().top - 60;
    return !!el;
  }
  /** Draw it again, with what was being typed. */
  function redraw(focus) {
    if (!S.on) return;
    const a = document.activeElement, key = home.contains(a) && a.dataset.size, text = key && a.value, sel = key && [a.selectionStart, a.selectionEnd];
    draw(); paint();
    const el = home.querySelector(focus || (key ? `[data-size=${key}]` : null) || ':not(*)');
    el?.focus({ preventScroll: true });
    if (!focus && key && el) { el.value = text; el.setSelectionRange(...sel); }
  }
  function begin(what) {
    S.reveal = null;
    const x = S.details?.find((y) => y.id === what.id);
    S.sel = null; S.msg = '';
    mark.start(x ? { id: x.id, kind: x.kind, typed: x.typed, line: x.line, hand: !!x.by_hand, side: x.said?.op, colour: ownColour(x.id) } : { ...what, colour: ownColour() });
    home.closest('.pvside')?.scrollTo(0, 0);
  }
  function sizesOf(id) {
    S.sel = `p${id}`; S.msg = ''; S.framed = false;
    edit.start(found().find((x) => x.id === id));
    home.closest('.pvside')?.scrollTo(0, 0);
  }
  /** The model as it would be with the parts ticked now, its details and typed sizes: asked for again whenever those change. */
  async function settle() {
    if (!S.on || S.tab !== 'model' || !res()?.suits || S.data.outdated || running() || mark.on || edit.on) return;
    if (!S.data.details?.length && !S.data.edits?.length || !plan().parts.some((x) => chosen(x) && x.op === 'add')) {
      const had = S.now; S.details = []; S.now = null; S.asked = ''; S.asking++;
      if (had) { draw(); paint(); }
      return;
    }
    const body = choices(), key = JSON.stringify([body, S.data.details, S.data.edits, res().labels, S.data.mm_per_unit]);
    if (key === S.asked) return;
    const now = ++S.asking; S.asked = key;
    let d = null, error = '';
    try { d = await ask('/details', body); } catch (e) { error = e.message; }
    if (now !== S.asking || !S.on) return;
    S.details = d ? d.details : []; S.now = d && { ...d, tidy: S.tidy }; S.msg = error ? `Your details and sizes could not be worked out: ${error}` : S.msg;
    redraw(); if (S.sel?.startsWith('pu') && !mark.on && !edit.on) frame();
    if (S.reveal) { reveal(S.reveal); S.reveal = null; }
  }

  // ------------------------------------------------------------ reading
  async function load() {
    const turn = ++S.turn;
    clearTimeout(S.timer);
    const d = await P.api(url());
    if (turn !== S.turn || !S.on) return;
    take(d);
  }
  function take(d) {
    if (mark.on) mark.stop();
    if (edit.on) edit.stop();
    const before = res()?.labels, tidy = S.tidy, had = model()?.folder, first = !S.data;
    S.data = d;
    if (first || before !== res()?.labels || had !== model()?.folder) {  // the choices the model was built with, else those proposed
      const m = d.model_outdated ? null : model();
      S.tidy = m ? m.tidy : first ? true : S.tidy;
      S.use = useOf(m);
      if (!first && m && had !== m.folder) { S.tab = 'model'; S.show = 'parts'; S.sel = null; }
    }
    if (tidy !== S.tidy) S.now = null;  // worked out for other parts
    if (res()?.labels !== before) {
      S.sel = S.now = null;
      const t = TOLERANCES.find(([v]) => v === res()?.tolerance); if (t) $('shTol').value = String(t[0]);
    }
    draw(); paint(); watch(); settle();
  }
  function watch() {  // while it looks for them
    clearTimeout(S.timer);
    if (!S.on || !running()) return;
    const turn = S.turn;
    S.timer = setTimeout(async () => {
      let job;
      try { job = (await P.api(url('/job'))).job; } catch { if (turn === S.turn) watch(); return; }  // the connection comes back
      if (turn !== S.turn || !S.on) return;
      if (job?.status === 'running') { S.data.job = job; bar(); watch(); } else load().catch(fail);
    }, 600);
  }
  const fail = (e) => { S.msg = `Not possible now: ${e.message}`; draw(); };
  async function post(rest, body = {}) {
    const turn = ++S.turn;
    clearTimeout(S.timer); S.msg = '';
    try { const d = await P.api(url(rest), { method: 'POST', body: JSON.stringify(body) }); if (turn === S.turn && S.on) take(d); }
    catch (e) { if (turn === S.turn && S.on) fail(e); }
  }

  // ------------------------------------------------------------ the panel
  function draw() {
    const d = S.data, r = res(), job = d?.job, body = $('shBody');
    const tabs = !!(r?.suits && r.plans) && !running(), onModel = tabs && S.tab === 'model';
    home.classList.toggle('marking', mark.on); $('shEnd').classList.toggle('sh-stick', onModel); $('shLoose').hidden = true;
    if (mark.on || edit.on) { $('shTabs').hidden = $('shEnd').hidden = true; $('shMsg').textContent = ''; body.innerHTML = (mark.on ? mark : edit).html(); return; }
    $('shEnd').hidden = false;
    $('shTabs').hidden = !tabs;
    $('shTabs').querySelectorAll('button').forEach((b) => { b.setAttribute('aria-selected', (b.dataset.tab === 'model') === onModel); });
    $('shFoot').hidden = !d || running();
    $('shTol').closest('label').hidden = $('shFind').hidden = onModel; $('shBuild').hidden = !onModel;
    $('shFind').textContent = r ? 'Find again' : 'Find shapes';
    $('shFind').disabled = !d?.available;
    $('shMsg').textContent = S.msg || (job?.status === 'failed' ? `It stopped: ${job.error}` : '');
    if (!d) { body.innerHTML = '<div class="pghint">reading…</div>'; return; }
    if (running()) {
      body.innerHTML = `<div class="pghint">${job.what === 'build' ? 'Building the model' : 'Looking for shapes'}. You can close this panel: it goes on.</div>
        <div class="sh-bar" role="progressbar" aria-label="${job.what === 'build' ? 'building the model' : 'looking for shapes'}" aria-valuemin="0" aria-valuemax="100"><i></i></div><div class="muted" id="shStep"></div>
        <div class="btns"><button type="button" class="btn" data-do="stop">Stop</button></div>`;
      bar(); return;
    }
    if (!r) {
      body.innerHTML = d.available
        ? `<div class="pghint">Finds the <b>flat faces, cylinders and spheres</b> your ${d.source === 'edited' ? 'edited mesh' : 'scan'} is made of and measures them. For man-made objects; not for plants, faces or figures. The mesh is not changed. It takes up to a minute.</div>`
        : '<div class="pghint">There is no clean mesh yet: run <b>Isolate the subject</b> (Clean) first.</div>';
      return;
    }
    const old = d.outdated ? `<div class="sh-note warn"><b>Out of date:</b> ${esc(d.outdated)}. Find the shapes again; until then these are the earlier ones, not drawn on the model.</div>` : '';
    if (!r.suits) {
      body.innerHTML = `${old}<div class="sh-note warn" id="shUnsuited"><b>Simple shapes don't suit this scan.</b> Flat faces, cylinders and spheres would only cut it into many small bits
        that mean nothing, so none are shown. They suit man-made objects, not plants, faces or figures. If it is one, but rough, try a looser tolerance.</div>`;
      return;
    }
    if (onModel) { drawModel(old); photo(); return; }
    const c = r.coverage, mm = d.mm_per_unit;
    body.innerHTML = `${old}${mm
      ? '<div class="pghint" id="shUnits">In mm, at the real size you set. Measured on the scan, not with a caliper: the ± is what the scan\'s roughness leaves open, and the size you set adds its own error.</div>'
      : `<div class="sh-note" id="shUnits"><b>No real size${d.behind ? ' for this mesh: it was made before the cameras were re-run' : ' set'}.</b> Only angles and proportions mean something: lengths are in <b>u</b>, with the object's size taken as 100 u.
          ${d.behind ? '' : '<button type="button" class="btn" data-do="size">Set the real size…</button>'}</div>`}
      <div class="sh-cover" role="img" aria-label="${pct(c.matched)} matched, ${pct(c.absorbed)} absorbed, ${pct(c.left)} left over"><i style="flex:${c.matched};background:#5fbf8f"></i><i style="flex:${c.absorbed};background:#b9d8c8"></i><i style="flex:${c.left};background:${LEFT_COLOR}"></i></div>
      <dl class="sh-legend" id="shCover">
        <div><dt><i style="background:#5fbf8f"></i>Matched by a shape</dt><dd>${pct(c.matched)}</dd></div>
        <div><dt><i style="background:#b9d8c8"></i>Absorbed into one nearby${c.absorbed_off ? `<small>paler on the model, typically ${len(c.absorbed_off, c.absorbed_off)} off, ${len(c.absorbed_limit, c.absorbed_limit / 5)} at most</small>` : ''}</dt><dd>${pct(c.absorbed)}</dd></div>
        <div><dt><i style="background:${LEFT_COLOR}"></i>Left over</dt><dd>${pct(c.left)}</dd></div></dl>
      <label class="sh-show"><input type="checkbox" id="shColours" ${S.colours ? 'checked' : ''}> Colours on the model</label>
      <h3>${r.shapes.length} shape${r.shapes.length === 1 ? '' : 's'}</h3><ul class="sh-list" id="shList">${r.shapes.map(row).join('')}</ul>
      ${r.relations.length ? `<h3>Between them</h3><ul class="sh-rel" id="shRel">${r.relations.map((x) => `<li>${relation(x)}</li>`).join('')}</ul>` : ''}
      <h3>Left over</h3>${r.leftovers.length ? `<div class="pghint">Areas no shape explains: real parts, damage or noise. Choose one to see it in the photos.</div>
        <ul class="sh-list" id="shLeft">${r.leftovers.map(left).join('')}</ul>` : '<div class="pghint">No area worth listing.</div>'}
      ${r.bits > 0 ? `<div class="muted" id="shBits">${r.leftovers.length ? 'And ' : ''}${pct(r.bits)} in bits too small to list (dull orange on the model).</div>` : ''}`;
    photo();
  }
  // ------------------------------------------------------------ the model made of them
  // Which parts are in it is the user's choice; whether one adds or cuts is not: the scan shows which side of it is solid
  const chosen = (p) => S.use[p.id] ?? p.use;
  const useOf = (m) => (m ? Object.fromEntries(m.parts.map((p) => [p.id, p.use])) : {});
  const by = (n) => ('angle' in n ? deg(n.angle) : 'off' in n ? len(n.off, n.off / 5) : '');
  const note = (n) => ({ joined: 'joined into one', flat: 'taken as flat', coaxial: `put on the axis of ${n.to} (was ${by(n)} off)`, parallel: `made parallel to ${n.to} (was ${by(n)} off)`,
    square: `made square to ${n.to || 'the others'} (was ${by(n)} off)`, same: `given the radius of ${n.to} (was ${by(n)} off)`, level: `put level with ${n.to} (was ${by(n)} off)` })[n.what];
  const WHAT = { parallel: 'parallel to', square: 'square to', coaxial: 'the axis of' };
  const why = (w) => ({ unsteady: () => `${w.on.join(', ')} ${w.on.length > 1 ? 'have' : 'has'} no clear edges, so it may be only a bend`, arc: () => `only ${Math.round(w.value)}° of its turn is there`,
    open: () => 'the scan leaves its diameter quite open', out: () => `${Math.round(100 * w.value)}% of it would be outside the scan`, full: () => `${Math.round(100 * w.value)}% of it is solid in the scan`,
    within: () => 'it is inside the other parts already', nothing: () => 'it takes nothing away from the other parts' })[w.what]();
  const was = (x) => { const w = x.was.filter((y) => y.diameter); return x.diameter && w.length ? `measured ⌀ ${w.map((y) => len(y.diameter, y.plus_minus)).join(' and ')}, now ${len(x.diameter, x.plus_minus)}` : ''; };
  const form = (p) => JSON.stringify([p.radius, p.centre, p.ends, p.faces]);  // as it is built
  const built = (m, p) => { const q = m.parts.find((x) => x.id === p.id); return !!q && form(q) === form(p); };
  const same = (m) => !!m && m.tidy === S.tidy && plan().parts.every((p) => chosen(p) === useOf(m)[p.id]) && sameDetails(m)
    && (!S.now && S.data.edits?.length > 0 || found().every((p) => !chosen(p) || built(m, p)));
  const sameDetails = (m) => {  // each as it was built, and none missing
    if (!S.details) return true;  // not known yet
    const now = S.details.filter((x) => x.part && chosen(x.part)), was = m.parts.filter((p) => p.origin === 'user' && p.use);
    return now.length === was.length && now.every((x) => was.some((p) => p.id === x.id && p.rev === x.rev));
  };
  function drawModel(old) {
    const d = S.data, p = plan(), m = model();
    const parts = found().map((x) => {
      const s = at(x), on = chosen(x), e = s.plus_minus, key = `p${x.id}`, open = S.sel === key, byYou = (x.measures || []).filter((y) => y.typed), exact = (y) => len(y, 0).replace(/^[\d.]+/, (z) => Number(z));
      const name = x.type === 'block' ? `Block ${x.sizes.map((y) => (byYou.some((z) => Math.abs(z.value - y) < 1e-9 * res().size) ? exact(y) : len(y, s.error))).join(' × ')}` : `${KIND[x.type]} ⌀ ${typedOf(x, 'diameter') ? exact(2 * x.radius) : `${len(2 * x.radius, e)}${e ? ` ± ${len(e, e)}` : ''}`}`;
      const typed = byYou.length ? `<small class="sh-typed">${byYou.map((y) => `${sizeName(y.key, x.op).toLowerCase()} ${exact(y.value)} <b>typed</b>, measured ${len(y.measured, y.pm)}`).join('; ')}</small>` : '';
      const with_ = x.with?.length ? `<small>goes along with ${x.with.map(named).join(' and ')}</small>` : '', again = x.edit?.again ? '<small class="sh-why">your sizes are from an earlier search: this part was found again in the same place, so check it</small>' : '';
      const sizes = open && !d.outdated ? `<div class="btns sh-own"><button type="button" class="btn" data-sizes="${x.id}">Change sizes…</button>${x.edit ? `<button type="button" class="btn" data-remove="${x.edit.id}">As measured</button>` : ''}</div>` : '';
      const label = name.replace(/ (?=u\b|mm\b|m\b)/g, '\u00a0');
      const ends = (x.ends || x.faces || []), scan = ends.filter((f) => f.how === 'scan').length, faces = ends.filter((f) => f.by).map((f) => f.by);
      const more = [x.type === 'block' ? `between flat faces ${x.on.join(', ')}` : `from shape ${x.on[0]}${x.type === 'cylinder' ? `, length ${typedOf(x, 'length') ? exact(x.length) : len(x.length, s.error)}` : ''}`,
        x.type === 'cylinder' && faces.length ? `up to flat face${faces.length > 1 ? 's' : ''} ${faces.join(' and ')}` : '', scan ? `${scan > 1 ? 'both ends' : 'one end'} only where the scan stops: no face was found there` : ''].filter(Boolean).join('; ');
      const doubt = x.why.length ? `<small class="sh-why">${x.use ? '' : 'Proposed as left out: '}${x.why.map(why).join('; ')}</small>` : '';
      return `<li class="sh-part${on ? '' : ' out'}"><button type="button" class="sh-item" data-sel="p${x.id}" aria-pressed="${S.sel === `p${x.id}`}">${drawing(x.type, x.op !== 'add', partColour(x))}<span><b>${label}</b><small><em>${x.op === 'add' ? 'Adds' : 'Cuts'}</em> · ${more}</small>${typed}${with_}${again}${doubt}</span></button>
        <label class="sh-use"><input type="checkbox" data-part="${x.id}" aria-label="${esc(name)}: use it in the model" ${on ? 'checked' : ''}>Use</label>${sizes}</li>`;
    }).join('');
    const mine = S.details || [], brief = S.details ? [] : d.details || [];
    const own = mine.map(detail).join('') + (d.outdated ? brief.map((x) => `<li class="sh-part out"><div class="sh-item">${drawing(DRAWN[x.kind], x.said?.op !== 'add', ownColour(x.id))}<span><b>${naming(x.kind, x.said?.op)}</b><small>your detail: kept, and looked for again once the shapes are found</small></span></div></li>`).join('') : '');
    const lost = (d.outdated ? d.edits || [] : S.now?.lost || []).map((x) => `<li class="sh-part out" data-lost="${x.id}"><div class="sh-item">${drawing(x.type, x.op !== 'add', '#8b919c')}<span><b>Your sizes for a ${x.type}</b><small>${Object.entries(x.typed).map(([k, y]) => `${sizeName(k, x.op).toLowerCase()} ${y.value} ${y.unit}`).join(', ')}</small><small class="sh-why">${d.outdated ? '' : 'not used: '}${x.why.text}</small></span></div>${d.outdated ? '' : `<div class="btns sh-own"><button type="button" class="btn" data-remove="${x.id}">Remove</button></div>`}</li>`).join('');
    const inUse = new Set(p.parts.filter(chosen).flatMap((x) => [...x.on, ...(x.ends || x.faces || []).map((f) => f.by)]));
    const rest = p.surfaces.filter((x) => !inUse.has(x.id)), changed = p.surfaces.filter((x) => x.notes.length);
    const add = d.outdated || !p.parts.some((x) => chosen(x) && x.op === 'add') ? '' : `<div class="btns"><button type="button" class="btn" id="shAdd" data-do="mark">Add a detail…</button></div>
      <div class="muted">Something the shapes left out that matters: mark it on the scan and say what it is.</div>`;
    const lines = [...changed.map((x) => `<li><b>${x.id}</b>: ${x.notes.map(note).join(', ')}${was(x) ? `; ${was(x)}` : ''}</li>`),
      ...p.kept.map((k) => `<li><b>${k.shape}</b>: left as measured, ${by(k)} off ${WHAT[k.what]} ${k.to}: more than the scan's roughness</li>`)];
    const trouble = edit.trouble(S.now?.joined); $('shLoose').innerHTML = trouble; $('shLoose').hidden = !trouble || !!d.outdated;
    $('shBuild').textContent = m ? 'Build again' : 'Build the model';
    $('shBuild').disabled = !!d.outdated || !p.parts.some((x) => chosen(x) && x.op === 'add');
    $('shBody').innerHTML = `${old || (m && d.model_outdated ? `<div class="sh-note warn" id="shModelOld"><b>The model is out of date:</b> ${esc(d.model_outdated)}. Build it again; until then it is not drawn.</div>` : '')}
      <div class="pghint">A clean, closed model made of whole shapes, kept beside your scan, whose mesh is not changed. This is what the app proposes: anything uncertain is left out.</div>
      ${d.mm_per_unit ? '' : `<div class="sh-note" id="shUnits"><b>No real size${d.behind ? ' for this mesh' : ' set'}:</b> lengths are relative (u), here and in the STL (1 u = 1 mm).${d.behind ? '' : '<button type="button" class="btn" data-do="size">Set the real size…</button>'}</div>`}
      ${m ? result(m) : ''}
      <h3>Parts</h3><div class="pghint">Tick what is in the model. Choose a part to see it, and to type its real sizes. A dashed drawing cuts; whether a part adds or cuts comes from the scan.</div>${p.parts.length ? `<ul class="sh-list" id="shParts">${parts}${own}${lost}</ul>${!S.details && brief.length && !d.outdated ? '<div class="muted">working out your details…</div>' : ''}${add}` : '<div class="sh-note warn" id="shNoParts">These shapes make no closed part: there is no whole cylinder or ball, and no flat faces that close a block.</div>'}
      ${rest.length ? `<div class="muted" id="shRest">Not used: ${rest.map((x) => `${x.kind === 'plane' ? 'flat face' : KIND[x.kind].toLowerCase()} ${x.id}`).join(', ')}.</div>` : ''}
      <label class="sh-show"><input type="checkbox" id="shTidy" ${S.tidy ? 'checked' : ''}> Tidy the shapes up first</label>
      <div class="muted">${S.tidy ? 'What is nearly parallel, square, on one axis or equal is made so, only where the scan leaves it open.' : 'Off: every shape exactly as measured.'}</div>
      ${S.tidy && lines.length ? `<details class="sh-tidied" id="shTidied"><summary>${changed.length} shape${changed.length === 1 ? '' : 's'} changed${p.kept.length ? `, ${p.kept.length} near miss${p.kept.length === 1 ? '' : 'es'} left alone` : ''}</summary><ul class="sh-rel">${lines.join('')}</ul></details>` : ''}
      ${m ? numbers(m) : ''}`;
  }
  const DRAWN = { slot: 'cylinder', rectangle: 'block', circle: 'cylinder', cylinder: 'cylinder', sphere: 'sphere' }, naming = (kind, op) => DETAIL[kind][op === 'add' ? 1 : 2];
  const OWN = [312, 42, 272, 345, 62, 292];  // the hues of the user's details, by their place in the list; one that is being made is the next
  const ownColour = (id, pale) => {
    const list = S.data?.details || [], k = list.findIndex((x) => x.id === id);
    return `hsl(${OWN[(k < 0 ? list.length : k) % OWN.length]}, ${pale ? '45%, 80%' : '72%, 62%'})`;
  };
  function detail(x) {  // one the user marked, in the list of parts
    const p = x.part, on = !!p && chosen(p), key = `p${x.id}`, open = S.sel === key;
    const head = drawing(DRAWN[x.kind], (p || x.said)?.op !== 'add', ownColour(x.id)), name = naming(x.kind, (p || x.said)?.op);
    const sizes = p ? p.measures.map((m) => `${sizeName(m.key, p.op).toLowerCase()} ${m.typed ? `${len(m.value, 0).replace(/^[\d.]+/, (x) => Number(x))} (typed)` : `${len(m.value, m.pm)} ± ${len(m.pm, m.pm)}`}`).join(', ') : '';
    const doubt = [x.moved && p ? 'the mesh changed since you marked it: its area was found again there, so check it' : '', x.why ? `not in the model: ${x.why.text}` : '', ...(p?.warn || []).map((w) => w.text)].filter(Boolean);
    const buttons = S.removing === x.id ? `<div class="btns sh-own"><span>Remove it for good?</span><button type="button" class="btn" data-remove="${x.id}">Remove</button><button type="button" class="btn" data-do="keepit">No</button></div>`
      : `<div class="btns sh-own"><button type="button" class="btn" data-edit="${x.id}">Change…</button><button type="button" class="btn" data-ask="${x.id}">Remove…</button></div>`;
    return `<li class="sh-part${on ? '' : ' out'}"><button type="button" class="sh-item" data-sel="${key}" aria-pressed="${open}">${head}<span><b>${name}</b> <mark class="sh-yours">yours</mark>${x.by_hand ? '<small>typed, not measured from the scan</small>' : ''}<small>${p ? `<em>${p.op === 'add' ? 'Adds' : 'Cuts'}</em> · ${sizes}` : ''}</small>${
      open && p?.notes.length ? `<small>${p.notes.map((n) => said(n, len)).join(', ')}</small>` : ''}${doubt.length ? `<small class="sh-why">${doubt.join('; ')}</small>` : ''}</span></button>
      <label class="sh-use"><input type="checkbox" data-part="${x.id}" aria-label="${name}, yours: use it in the model" ${on ? 'checked' : ''} ${p ? '' : 'disabled'}>Use</label>${open ? buttons : ''}</li>`;
  }
  function result(m) {  // what was built, or the scan against it
    const v = m.deviation, l = (x) => len(x, x / 5);
    const drawn = !S.data.model_outdated;
    return `${same(m) || !drawn ? '' : '<div class="sh-note warn" id="shChanged"><b>You changed the parts.</b> The model shown is the one before: press <b>Build again</b>.</div>'}
      <div class="modes wide" id="shShow" role="group" aria-label="What to show"><button type="button" data-show="parts" aria-selected="${S.show === 'parts'}" ${drawn ? '' : 'disabled'}>The model</button><button type="button" data-show="far" aria-selected="${S.show === 'far'}" ${drawn ? '' : 'disabled'}>Scan against it</button></div>
      ${S.show === 'far' && drawn ? `<div class="sh-scale" aria-hidden="true"><i></i><span>${l(v.limit * 1.5)} inside the model</span><span>on it</span><span>${l(v.limit * 1.5)} outside</span></div>` : ''}
      ${m.solid.bodies > 1 ? `<div class="sh-note warn" id="shPieces"><b>It is in ${m.solid.bodies} separate pieces.</b> A part that joins them may be missing.</div>` : ''}`;
  }
  function numbers(m) {  // how near the scan it is, and the areas of the scan that it leaves out
    const v = m.deviation, l = (x) => len(x, x / 5), mm = S.data.mm_per_unit, k = (mm || 100 / m.size) ** 3, vol = m.solid.volume * k, drawn = !S.data.model_outdated;
    return `<h3>How near the scan it is</h3><dl class="sh-legend" id="shFar">
        <div><dt>The scan is typically</dt><dd>${l(v.typical)} from it</dd></div><div><dt>95% of the scan is within</dt><dd>${l(v.most)}</dd></div>
        <div><dt>Further than ${l(v.limit)}</dt><dd>${pct(v.far)}</dd></div>
        ${v.bare > 0.005 ? `<div><dt>Of the model, where the scan shows nothing</dt><dd>${pct(v.bare)}</dd></div>` : ''}
        <div><dt>Volume, closed solid</dt><dd>${mm ? `${(vol / 1000).toPrecision(3)} cm³` : `${Math.round(vol).toLocaleString('en')} u³`}</dd></div></dl>
      ${drawn ? `<div class="btns"><button type="button" class="btn" data-do="stl">Download STL</button></div>` : ''}
      <h3>Not in the model</h3>${m.areas.length ? `<div class="pghint">Areas of the scan further than ${l(v.limit)} from it: real parts, damage or noise.</div><ul class="sh-list" id="shAreas">${m.areas.map((x, j) =>
        item(`a${j}`, null, `Area ${j + 1}`, pct(x.share) + ' of the surface', `${len(x.across, x.across / 10)} across, ${l(Math.abs(x.off))} ${x.off > 0 ? 'outside' : 'inside'} the model`, S.sel === `a${j}` ? `<div class="sh-photo" id="shPhoto"></div>${same(m) && drawn ? offer('area', j) : ''}` : '')).join('')}</ul>` : '<div class="pghint">No area worth listing.</div>'}
      ${m.bits > 0 ? `<div class="muted">${m.areas.length ? 'And ' : ''}${pct(m.bits)} in bits too small to list.</div>` : ''}`;
  }
  const offer = (what, j) => (S.data.outdated || !plan()?.parts.some((x) => chosen(x) && x.op === 'add') ? '' : `<div class="btns sh-own"><button type="button" class="btn" data-from="${what}" data-at="${j}">Add it to the model…</button></div>`);
  const partColour = (x, pale = false) => (x.origin === 'user' ? ownColour(x.id, pale) : colour((parseInt(x.on[0], 10) || 1) - 1, pale));  // as its shape in the other tab
  async function stl(b) {
    b.disabled = true; S.msg = '';
    try {
      const r = await P.api(`/api/workspaces/${S.scan}/export`, { method: 'POST', body: JSON.stringify({ items: [{ content: 'shapes', format: 'stl' }], source: model().mesh.kind === 'edited' ? 'custom' : 'pipeline' }) });
      Object.assign(document.createElement('a'), { href: `/api/workspaces/${S.scan}/exports/${encodeURIComponent(r.file)}`, download: r.file }).click();
      S.msg = r.issues.length ? `Saved, ${r.issues.map((i) => i.message).join('; ')}.` : `Saved at the real size: ${r.info.size_mm.map((x) => x.toFixed(1)).join(' × ')} mm.`;
    } catch (e) { S.msg = `Not possible now: ${e.message}`; }
    b.disabled = false; $('shMsg').textContent = S.msg;
  }

  function bar() {
    const j = S.data.job, i = $('shBody').querySelector('.sh-bar i'); if (!i) return;
    i.style.width = `${100 * j.progress}%`; i.parentNode.setAttribute('aria-valuenow', Math.round(100 * j.progress));
    $('shStep').textContent = j.step;
  }
  const item = (key, k, name, what, more, inside = '') => `<li><button type="button" class="sh-item" data-sel="${key}" aria-pressed="${S.sel === key}">
    <i style="background:${k == null ? LEFT_COLOR : colour(k)}"></i><span><b>${name}</b> ${what}<small>${more}</small></span></button>${inside}</li>`;
  const made = (k) => {  // is that shape in a part that is used, or the face one ends at?
    const on = plan().surfaces.filter((x) => x.of.includes(k)).map((x) => x.id);
    return plan().parts.some((x) => chosen(x) && [...x.on, ...(x.ends || x.faces || []).map((f) => f.by)].some((i) => on.includes(i)));
  };
  function row(m, k) {
    const name = `${k + 1} · ${m.inside ? `Hollow ${KIND[m.kind].toLowerCase()}` : KIND[m.kind]}`;
    let what, unsure = '';
    if (m.kind === 'plane') what = `${len(m.length, m.error)} × ${len(m.width, m.error)}`;
    else {
      const e = m.plus_minus;
      what = `⌀ ${len(m.diameter, e)}${e ? ` ± ${len(e, e)}` : ''}`;
      if (m.kind === 'cylinder' ? m.arc < 200 : m.cap < 0.2) unsure = '. Only part of it is there, so the diameter is less certain';
      else if (e > 0.05 * m.diameter) unsure = '. The scan leaves its diameter quite open';
    }
    if (!m.steady) unsure += '. Less certain: its edges are not clear, so it may be only a bend';
    const extra = m.kind === 'cylinder' ? `length ${len(m.length, m.error)}, ${Math.round(m.arc)}° of its turn, ` : m.kind === 'sphere' ? `${Math.round(100 * m.cap)}% of the ball, ` : '';
    return item(`s${k}`, k, name, what, `${extra}fit error ${len(m.error, m.error)}, ${pct(m.share)} of the surface${m.absorbed >= 0.001 ? ` + ${pct(m.absorbed)} absorbed` : ''}${unsure}`, S.sel === `s${k}` && plan() && !made(k) ? offer('shape', k) : '');
  }
  function relation(r) {
    const n = (k) => `<b>${k + 1}</b>`, pair = `${n(r.a)} and ${n(r.b)}`, d = () => len(r.distance, res().coverage.absorbed_limit / 5);
    return { parallel: () => `${pair}: parallel within ${deg(r.angle)}, ${d()} apart`, angle: () => `${pair}: meet at ${deg(r.angle)}`,
      axes: () => `${pair}: axes at ${deg(r.angle)}`, coaxial: () => `${pair}: same axis, within ${deg(r.angle)} and ${d()}`,
      side: () => `${pair}: axes parallel within ${deg(r.angle)}, ${d()} apart`, square: () => `${pair}: square within ${deg(r.angle)}`,
      tilt: () => `${pair}: at ${deg(r.angle)}`, along: () => `${pair}: parallel within ${deg(r.angle)}` }[r.kind]();
  }
  function left(x, j) {
    const off = x.near != null && x.off != null ? `, ${len(Math.abs(x.off), Math.abs(x.off) / 5)} ${x.off > 0 ? 'out from' : 'into'} shape ${x.near + 1}` : '';
    return item(`l${j}`, null, `Area ${j + 1}`, pct(x.share) + ' of the surface', `${len(x.across, x.across / 10)} across${off}`, S.sel === `l${j}` ? `<div class="sh-photo" id="shPhoto"></div>${offer('left', j)}` : '');
  }

  const areas = () => (S.sel[0] === 'a' ? model().areas : res().leftovers);
  // The photos that see the leftover, close up with the area outlined
  function photo() {
    const el = $('shPhoto'); if (!el) return;
    const list = areas()[+S.sel.slice(1)].photos;
    if (!list.length) { el.innerHTML = '<div class="muted">No photo shows it clearly.</div>'; return; }
    S.photo = (S.photo + list.length) % list.length;
    const f = list[S.photo], src = `/api/workspaces/${S.scan}/image/frames/${encodeURIComponent(f.name)}`;
    el.innerHTML = `<button type="button" class="sh-pic" data-do="whole" aria-label="${S.whole ? 'Closer' : 'The whole photo'}" title="${S.whole ? 'closer' : 'the whole photo'}"></button>
      <div class="sh-nav"><button type="button" class="btn" data-do="prev" aria-label="Previous photo" ${list.length < 2 ? 'disabled' : ''}>‹</button><span id="shPhotoN">photo ${S.photo + 1} of ${list.length}</span>
      <button type="button" class="btn" data-do="next" aria-label="Next photo" ${list.length < 2 ? 'disabled' : ''}>›</button><button type="button" class="btn" data-do="open">Open it</button></div>
      <div class="muted sh-name">${esc(f.name)}</div>`;
    const im = new Image(), box = el.querySelector('.sh-pic');
    im.onerror = () => { if (box.isConnected) box.textContent = 'the photo is gone'; };
    im.onload = () => {
      if (!box.isConnected) return;
      const w = im.naturalWidth, h = im.naturalHeight, p = f.outline.map(([x, y]) => [x * w, y * h]), xs = p.map((q) => q[0]), ys = p.map((q) => q[1]);
      let vb = [0, 0, w, h];
      if (!S.whole) {  // the area and as much around it, in the panel's 4:3
        const side = Math.min(Math.max((Math.max(...xs) - Math.min(...xs)) * 2.4, (Math.max(...ys) - Math.min(...ys)) * 2.4 * 4 / 3, w * 0.12), w, h * 4 / 3);
        const at = (lo, hi, size, most) => Math.max(0, Math.min(most - size, (lo + hi) / 2 - size / 2));
        vb = [at(Math.min(...xs), Math.max(...xs), side, w), at(Math.min(...ys), Math.max(...ys), side * 3 / 4, h), side, side * 3 / 4];
      }
      box.innerHTML = `<svg viewBox="${vb.join(' ')}" aria-hidden="true"><image href="${src}" width="${w}" height="${h}"/><polygon points="${p.map((q) => q.join()).join(' ')}"/></svg>`;
    };
    im.src = src;
  }

  function select(key, look = true) {
    S.sel = S.sel === key ? null : key; S.photo = 0; S.whole = false;
    if (S.sel?.[0] === 'a' && !S.data.model_outdated) S.show = 'far';
    const keep = home.closest('.pvside')?.scrollTop;
    draw(); paint();
    if (keep != null) home.closest('.pvside').scrollTop = keep;
    const el = S.sel && home.querySelector(`[data-sel="${S.sel}"]`);
    if (!el) return;
    if (!look) el.scrollIntoView({ block: 'nearest' }); else el.focus({ preventScroll: true });
    S.removing = null;
    if (S.sel[0] === 'p') { if (look) frame(); return; }
    const x = S.sel[0] === 's' ? res().shapes[+S.sel.slice(1)] : areas()[+S.sel.slice(1)];
    if (look && !S.data.outdated) P.look(x.at, x.facing, res().size);
  }

  // ------------------------------------------------------------ the colours on the model
  const partOf = (k) => {  // the part that a shape found is in, one in use first
    const p = plan(), on = p.surfaces.filter((x) => x.of.includes(k)).map((x) => x.id), of = p.parts.filter((x) => x.on.some((i) => on.includes(i)));
    return of.find(chosen) || of[0];
  };
  function haunt() {  // see-through: the part chosen, and those ticked that the model on show doesn't have yet
    ghosts.children.slice().forEach((g) => { ghosts.remove(g); g.geometry.dispose(); g.material.dispose(); });
    const all = mark.on || edit.on && !edit.parts ? [] : S.tab === 'model' && wanted() ? parts() : [], made = kind() !== 'surface' && model()?.tidy === S.tidy ? useOf(model()) : null;
    const show = mark.on ? [mark.part].filter(Boolean) : all.filter((p) => S.sel === `p${p.id}` || made && chosen(p) && (!made[p.id] || (p.origin === 'user' ? model().parts.find((x) => x.id === p.id).rev !== p.rev || !built(model(), p) : !built(model(), p)))), size = res()?.size;
    for (const p of show) {
      const c = new THREE.Vector3(...(p.centre || p.drawn?.v[0] || plan().surfaces.find((x) => x.id === p.on[0]).at)), g = partGeometry(THREE, p, c, size), color = mark.on ? mark.colour : partColour(p);
      const seen = { color, transparent: true, depthTest: false, depthWrite: false };  // through whatever is before it
      const body = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ ...seen, opacity: 0.45, roughness: .85, metalness: 0 }));
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(g, 20), new THREE.LineBasicMaterial({ ...seen, opacity: 0.95 }));
      for (const o of [body, edges]) { o.position.copy(c); o.scale.setScalar(size); o.renderOrder = 10; o.userData.part = p.id; ghosts.add(o); }
    }
    const ring = edit.on && edit.ring, p = ring && edit.part;
    if (ring) {  // the end that stays where it is
      const r = p.radius && ring.key === 'length' ? p.radius : 0.3 * Math.min(...p.measures.map((x) => x.value)), n = new THREE.Vector3(...ring.normal);
      const o = new THREE.Mesh(new THREE.TorusGeometry(r, Math.max(0.0025 * size, 0.02 * r), 8, 64), new THREE.MeshBasicMaterial({ color: '#ffffff', transparent: true, depthTest: false }));
      o.position.set(...ring.at); o.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n); o.renderOrder = 12; ghosts.add(o);
    }
    home.dataset.ghosts = show.map((p) => p.id).join(' ');  // for the browser tests
  }
  function frame() {  // the part chosen, all of it in view
    const g = ghosts.children.find((o) => `p${o.userData.part}` === S.sel); if (!g) return;
    g.updateWorldMatrix(true, false); g.geometry.computeBoundingSphere();
    const ball = g.geometry.boundingSphere.clone();
    ball.radius = Math.max(1.3 * ball.radius, 0.25);  // with enough of the object around a small one to see where it is
    P.frame(ball.applyMatrix4(g.matrixWorld), parts().find((p) => `p${p.id}` === S.sel)?.way);
  }
  function clear() {
    if (S.mesh) { object.remove(S.mesh); S.mesh.geometry.dispose(); [S.mesh.material].flat().forEach((m) => m.dispose()); }
    if (kind() === 'mark') mark.drop();
    S.mesh = S.drawn = null;
  }
  const kind = () => S.drawn?.split(' ')[0];
  function wanted() {  // what to draw, and of which result
    const r = res();
    if (!S.on || !r || !r.suits || running()) return null;
    if (mark.on) return `mark ${r.labels}`;
    if (S.tab === 'model' && model() && !S.data.model_outdated) return `${S.show === 'far' ? 'deviation' : 'solid'} ${model().folder}`;
    return S.data.outdated ? null : `surface ${r.labels}`;
  }
  async function paint() {
    const want = wanted();
    haunt();
    if (!want) { clear(); object.visible = false; P.render(); return; }
    if (S.drawn !== want) {
      clear(); S.drawn = want;
      let buf;
      try { buf = await P.api(url(`/${kind() === 'mark' ? 'surface' : kind()}`)); }
      catch (e) { if (S.drawn === want && S.on) { S.drawn = null; fail(e); } return; }
      if (S.drawn !== want || !S.on || wanted() !== want) return;
      if (kind() === 'mark') mark.build(buf); else if (kind() === 'deviation') buildFar(buf); else build(buf);
    }
    if (kind() === 'mark') { object.visible = true; home.dataset.painted = 'mark/'; haunt(); P.render(); return; }
    if (!S.mesh) return;  // on its way
    haunt();
    object.visible = kind() !== 'surface' || S.colours || S.tab === 'model';
    if (kind() === 'surface') colourShapes();
    else if (kind() === 'solid') { const now = parts(); S.mesh.material.forEach((m) => {
      const p = model().parts[m.userData.label], next = now.find((x) => x.id === p.id), other = !!next && !built(model(), next);
      m.color.set(partColour(p));
      if (other || S.sel && S.sel !== `p${p.id}`) m.color.lerp(new THREE.Color('#8b919c'), 0.8);
      const gone = model().tidy === S.tidy && (S.use[p.id] === false || other);  // taken out since, or of other sizes: fades until it is built again
      Object.assign(m, { transparent: gone, opacity: gone ? 0.25 : 1, depthWrite: !gone, needsUpdate: true });
    }); }
    home.dataset.painted = kind() === 'surface' ? `${S.mesh.material.length}/${S.sel || ''}` : `${kind()}/${S.sel || ''}`;  // for the browser tests
    P.render();
  }
  function colourShapes() {
    const c = new THREE.Color(), grey = new THREE.Color('#4a515d');
    S.mesh.material.forEach((m) => {
      const l = m.userData.label;
      if (S.tab === 'model') {  // in the colours of the parts, as in the list; grey: what no part in use has
        const p = l < BITS && partOf(l >> 1);
        if (p && (chosen(p) || S.sel === `p${p.id}`)) { c.set(partColour(p, !!(l & 1))); if (S.sel && S.sel !== `p${p.id}`) c.lerp(grey, 0.88); } else c.set('#8b919c');
        m.color.copy(c); return;
      }
      const mine = l < BITS ? `s${l >> 1}` : l >= LEFT ? `l${l - LEFT}` : 'bits';
      c.set(l < BITS ? colour(l >> 1, !!(l & 1)) : l >= LEFT ? LEFT_COLOR : '#a5623f');
      if (S.sel && S.sel !== mine) c.lerp(grey, 0.88);
      m.color.copy(c);
    });
  }
  const over = { roughness: .85, metalness: 0, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 };
  function build(buf) {  // the triangles, grouped by what they belong to: a colour, and an answer to a click, per group
    const [nv, nf] = new Uint32Array(buf, 0, 2), faces = new Uint32Array(buf, 8 + 12 * nv, 3 * nf), labels = new Uint16Array(buf, 8 + 12 * nv + 12 * nf, nf);
    const count = new Map(); for (const l of labels) count.set(l, (count.get(l) || 0) + 1);
    const keys = [...count.keys()].sort((a, b) => a - b), at = new Map(), solid = kind() === 'solid';
    let g = new THREE.BufferGeometry(), n = 0;
    const groups = keys.map((l, i) => { const x = [3 * n, 3 * count.get(l), i]; at.set(l, n); n += count.get(l); return x; });
    const index = new Uint32Array(3 * nf);
    for (let f = 0; f < nf; f++) { const k = at.get(labels[f]); at.set(labels[f], k + 1); index[3 * k] = faces[3 * f]; index[3 * k + 1] = faces[3 * f + 1]; index[3 * k + 2] = faces[3 * f + 2]; }
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(buf, 8, 3 * nv), 3));
    g.setIndex(new THREE.BufferAttribute(index, 1));
    if (solid) { const flat = g.toNonIndexed(); g.dispose(); g = flat; }  // its edges are sharp
    groups.forEach((x) => g.addGroup(...x));
    g.computeVertexNormals();
    S.mesh = new THREE.Mesh(g, keys.map((label) => {
      const m = new THREE.MeshStandardMaterial(solid ? { ...over, polygonOffset: false } : over);
      m.userData.label = label; return m;
    }));
    object.add(S.mesh);
  }
  function buildFar(buf) {  // the scan coloured by its distance from the model: blue inside it, red outside, pale on it
    const [nv, nf] = new Uint32Array(buf, 0, 2), at = new Float32Array(buf, 8, 3 * nv), faces = new Uint32Array(buf, 8 + 12 * nv, 3 * nf), far = new Float32Array(buf, 8 + 12 * nv + 12 * nf, nf);
    const xyz = new Float32Array(9 * nf), rgb = new Float32Array(9 * nf), most = 1.5 * model().deviation.limit;
    const on = new THREE.Color('#e8e6e1'), out = new THREE.Color('#c8372d'), inn = new THREE.Color('#2f6fd0'), c = new THREE.Color();
    for (let f = 0; f < nf; f++) {
      const x = Math.max(-1, Math.min(1, far[f] / most));
      c.copy(on).lerp(x > 0 ? out : inn, Math.abs(x));
      for (let k = 0; k < 3; k++) {
        const v = 3 * faces[3 * f + k], i = 9 * f + 3 * k;
        xyz[i] = at[v]; xyz[i + 1] = at[v + 1]; xyz[i + 2] = at[v + 2]; rgb[i] = c.r; rgb[i + 1] = c.g; rgb[i + 2] = c.b;
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(xyz, 3)); g.setAttribute('color', new THREE.BufferAttribute(rgb, 3));
    g.computeVertexNormals();
    S.mesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ ...over, vertexColors: true }));
    S.mesh.userData.far = far;
    object.add(S.mesh);
  }
  function tap(e) {
    if (mark.on || edit.on || !S.mesh || !object.visible) return;
    const hit = P.pick(e, [S.mesh]); if (!hit) return;
    if (kind() === 'deviation') {
      const x = S.mesh.userData.far[hit.faceIndex];
      S.msg = `Here the scan is ${len(Math.abs(x), Math.abs(x) / 5)} ${x > 0 ? 'outside' : 'inside'} the model.`; $('shMsg').textContent = S.msg; return;
    }
    if (kind() === 'solid') {
      const key = `p${model().parts[S.mesh.material[hit.face.materialIndex].userData.label].id}`;
      S.msg = ''; if (key !== S.sel) select(key, false); return;
    }
    const l = S.mesh.material[hit.face.materialIndex].userData.label;
    if (S.tab === 'model') {
      const p = l < BITS && partOf(l >> 1);
      if (!p) { S.msg = 'No part is made of this place.'; $('shMsg').textContent = S.msg; } else if (S.sel !== `p${p.id}`) { S.msg = ''; select(`p${p.id}`, false); }
      return;
    }
    if (l === BITS) { S.msg = 'A bit too small to list.'; $('shMsg').textContent = S.msg; return; }
    const key = l < BITS ? `s${l >> 1}` : `l${l - LEFT}`;
    S.msg = ''; if (key !== S.sel) select(key, false);
  }

  // ------------------------------------------------------------ opening and closing
  function open() {
    if (S.on) return;
    Object.assign(S, { on: true, scan: P.scan(), data: null, sel: null, msg: '', colours: true, tab: 'shapes', show: 'parts', tidy: true, use: {}, details: null, now: null, asked: '', removing: null });
    home.hidden = false; P.onToggle(); draw();
    load().catch(fail);
  }
  function close() {
    if (!S.on) return;
    mark.stop(); edit.stop(); delete home.dataset.marked;
    S.on = false; S.turn++; S.asking++; clearTimeout(S.timer);
    clear(); object.visible = false; S.data = null; delete home.dataset.painted; delete home.dataset.ghosts;
    home.hidden = true; P.onToggle(); P.render();
  }
  home.addEventListener('input', (e) => { if (mark.on) mark.input(e); else if (edit.on) edit.input(e); });
  home.addEventListener('click', (e) => {
    if (mark.on) return mark.click(e);
    if (edit.on) return edit.click(e);
    const of = (k) => e.target.closest(`[data-${k}]`)?.dataset[k], from = of('from');
    if (from) return begin({ from: { [from]: Number(of('at')) } });
    if (of('sizes')) return sizesOf(of('sizes'));
    if (of('edit')) return begin({ id: of('edit') });
    if (of('ask')) { S.removing = of('ask'); draw(); home.querySelector('[data-remove]')?.focus({ preventScroll: true }); return; }
    if (of('remove')) { S.removing = S.sel = null; S.asked = ''; delete S.use[of('remove')]; S.details = S.now = null; return post('/detail/remove', { id: of('remove') }); }
    const tab = e.target.closest('[data-tab]')?.dataset.tab, show = e.target.closest('[data-show]')?.dataset.show;
    if (tab || show) {
      if (tab) S.tab = tab; else S.show = show;
      S.sel = null; S.msg = ''; draw(); paint(); settle(); home.querySelector(tab ? `[data-tab=${tab}]` : `[data-show=${show}]`)?.focus({ preventScroll: true }); return;
    }
    const pickd = e.target.closest('[data-sel]'); if (pickd) return select(pickd.dataset.sel);
    const what = e.target.closest('[data-do]')?.dataset.do; if (!what) return;
    if (what === 'mark') begin({});
    else if (what === 'keepit') { S.removing = null; draw(); }
    else if (what === 'stop') post('/cancel');
    else if (what === 'stl') stl(e.target.closest('button'));
    else if (what === 'size') { close(); P.setSize(); }
    else if (what === 'prev' || what === 'next') { S.photo += what === 'next' ? 1 : -1; photo(); home.querySelector(`[data-do=${what}]`)?.focus({ preventScroll: true }); }
    else if (what === 'whole') { S.whole = !S.whole; photo(); }
    else if (what === 'open') P.openPhoto(areas()[+S.sel.slice(1)].photos[S.photo].name);
  });
  home.addEventListener('change', (e) => {
    if (mark.on) return mark.input(e);
    if (edit.on) return edit.input(e);
    if (e.target.id === 'shColours') { S.colours = e.target.checked; paint(); }
    const part = e.target.dataset.part;
    if (!part && e.target.id !== 'shTidy') return;
    if (part) { S.use[part] = e.target.checked; S.sel = e.target.checked ? `p${part}` : null; } else { S.tidy = e.target.checked; S.use = useOf(!S.data.model_outdated && model()?.tidy === S.tidy && model()); S.sel = S.now = null; }  // other parts
    const side = home.closest('.pvside'), keep = side?.scrollTop;
    S.msg = ''; draw(); paint(); settle(); if (part && S.sel) frame(); if (side) side.scrollTop = keep;
    home.querySelector(part ? `[data-part="${part}"]` : '#shTidy')?.focus({ preventScroll: true });
  });
  $('shBuild').addEventListener('click', () => post('/build', choices()));
  $('shFind').addEventListener('click', () => post('', { tolerance: Number($('shTol').value) }));
  $('shClose').addEventListener('click', close);

  return { open, close, tap, object, get on() { return S.on; }, get alone() { return S.on && object.visible && kind() === 'solid' && !!S.mesh; }, get marking() { return mark.on; },
    refresh: () => { if (S.on) load().catch(fail); },
    esc: () => { if (mark.on) { mark.stop(); delete home.dataset.marked; draw(); paint(); } else if (edit.on) { edit.stop(); draw(); paint(); } else if (S.sel) select(S.sel); else close(); } };
}
