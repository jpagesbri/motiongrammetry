// A detail of the clean model (shapemarks.py): an area of the scan is marked, by hand or taken from a list, said to be a basic shape, and
// becomes a clean part. Part of the Shapes panel (shapes.js), whose Model tab it takes the place of meanwhile.
//
//   const mark = detailEditor({ THREE, P, object, ask, len, unit, mm, size, colour, choices, changed, ghost, done });
//   mark.start({ from: { left: 0 } | { area: 0 } | { shape: 0 } })     what is there becomes the marked area, out to its edges
//   mark.start({ id, kind, typed, line, colour, hand, side })          a detail that is kept: change it
//   mark.start({})                                                     nothing yet: brush over it
//   mark.html() / mark.build(buffer) / mark.input(e) / mark.click(e)   the panel's body; the scan to mark on (GET …/shapes/surface); its events
//   mark.stop()                                                        without keeping anything
//
// On the model a press marks or erases; beside it, it turns the view, as in the editor. On a phone two fingers always move and zoom.
// Whether the detail adds or cuts, and how well each shape fits, comes from the server with every change (POST …/shapes/detail/try).
// Where the scan is too weak for any of them, a second step (`hand`) makes it from sizes that are all typed. On a phone, where and what are two pages.

import { spaceHeld } from '/navigation.js';

export const DETAIL = {  // what each kind is called while it is chosen, and as a part that adds or cuts
  rectangle: ['Flat, rectangular', 'Block', 'Rectangular pocket'], circle: ['Flat, round', 'Round peg', 'Round hole'],
  cylinder: ['Part of a cylinder', 'Cylinder', 'Hollow cylinder'], sphere: ['Part of a sphere', 'Sphere', 'Hollow sphere'],
  slot: ['Slot, round ends', 'Bar with round ends', 'Slot with round ends'],
};
const HAND = { circle: ['Round', ['diameter', 'height']], rectangle: ['Rectangular', ['length', 'width', 'height']], slot: ['Slot', ['length', 'width', 'height']] };  // what can be given by its sizes alone
const LOOK = {
  rectangle: '<path d="M3 9 14 5l7 4-11 5z"/><path d="M3 9v6l7 5v-6M21 9v5l-11 6" fill="none"/>', circle: '<ellipse cx="12" cy="8" rx="8" ry="4"/><path d="M4 8v7c0 2.2 3.6 4 8 4s8-1.8 8-4V8" fill="none"/>',
  cylinder: '<path d="M3 17a9 9 0 0 1 14-9l4 3a9 9 0 0 0-14 9z"/>', sphere: '<path d="M3 16a9 9 0 0 1 18 0z"/><path d="M3 16c4 3 14 3 18 0" fill="none"/>',
};
export const sizeName = (key, op) => (key === 'height' ? (op === 'add' ? 'Stands out' : op ? 'Depth' : 'Depth or height') : { length: 'Length', width: 'Width', diameter: 'Diameter', thickness: 'Thickness', depth: 'Depth' }[key]);
/** A line per size: what is typed, or empty, what was measured, and a step back to that. `typed`: {key: {value, unit}}; `extra(key)`: more under it. */
export function sizeRows(measures, typed, op, { len, unit, mm, size }, extra = () => '') {
  const shown = (x) => (x * (mm || 100 / size)).toFixed(2).replace(/\.?0+$/, '');
  return measures.map((x) => {
    const t = typed[x.key], value = !t ? '' : t.unit === unit ? t.value : shown(x.value), was = x.pm ? `measured ${len(x.measured, x.pm)} ± ${len(x.pm, x.pm)}` : '';
    return `<div class="sh-size"><label for="sz-${x.key}">${sizeName(x.key, op)}</label><input type="text" id="sz-${x.key}" inputmode="decimal" autocomplete="off" data-size="${x.key}" value="${value}" placeholder="${was ? len(x.measured, x.pm).split(' ')[0] : 'type it'}"><i>${unit}</i>
      <small>${x.typed && t && was ? '<b>typed</b>, ' : ''}${was}${x.typed && t && was ? ` <button type="button" class="sh-link" data-back="${x.key}">put it back</button>` : ''}</small>${extra(x.key)}</div>`;
  }).join('');
}
/** A size typed into one of those lines: true when it changed, null when it is no number. */
export function typedSize(e, typed, unit) {
  const key = e.target.dataset.size, text = e.target.value.trim().replace(',', '.'), value = Number(text), was = typed[key]?.value;
  if (text && !(value > 0)) return null;
  if (text ? value === was : was === undefined) return false;
  if (text) typed[key] = { value, unit }; else delete typed[key];
  return true;
}
const packed = (faces) => { const b = new Uint8Array(Uint32Array.from(faces).buffer); let s = ''; for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode(...b.subarray(i, i + 8192)); return btoa(s); };
const unpacked = (text) => new Uint32Array(Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer);

export function detailEditor({ THREE, P, object, ask, len, unit, mm, size, colour, choices, changed, ghost, done }) {
  const canvas = P.canvas, GREY = new THREE.Color('#8b919c');
  let M = null;  // what is being worked on; null: nothing
  let mesh = null, mid = null, way = null, ring = null, press = null, timer = 0, turn = 0, drawn = false;
  const paged = () => P.onPhone(), paintable = () => !!(M && mesh && M.tool !== 'turn' && !(paged() && M.page === 'what'));

  function start({ from, id, kind = null, typed = {}, line = null, colour: c, hand = false, side = null }) {
    stop();
    M = { id, from, kind, hand, side, page: from || id ? 'what' : 'where', others: false, typed: { ...typed }, line, colour: c, tool: 'add', wide: 0.03, faces: new Set(), got: null, busy: false, error: '', framed: false, undo: [] };
    if (from || id) request({ from });
    changed();
  }
  function stop() {
    clearTimeout(timer); turn++; M = null; press = null;
    drop(); hold(false);
  }
  function drop() {
    for (const o of [mesh, ring]) if (o) { object.remove(o); o.geometry.dispose(); o.material.dispose(); }
    mesh = mid = way = ring = null;
  }

  // ------------------------------------------------------------ what the scan says of the area
  function request(more = {}, wait = 0) {
    clearTimeout(timer);
    const now = ++turn; M.busy = true; M.error = '';
    timer = setTimeout(async () => {
      const own = more.from || more.fill || !M.faces.size;  // the server then says which faces it is
      const body = { ...choices(), id: M.id, kind: M.kind, typed: M.typed, line: M.line, by_hand: M.hand, side: M.side, ...more };
      if (M.faces.size && !more.from) body.faces = packed(M.faces);
      if (!body.from && !body.faces && (M.asked || !M.id)) {  // nothing is marked, or no longer
        M.busy = false; M.got = null; ghost(null); changed(); return;
      }
      M.asked = true;
      let got, error = '';
      try { got = await ask('/detail/try', body); } catch (e) { error = e.message; }
      if (now !== turn || !M) return;
      M.busy = false; M.error = error; const keepNow = M.want && got?.part; M.want = false;
      if (got) {
        M.got = got;
        if (own) { M.faces = new Set(unpacked(got.faces)); tint(); }
        ghost(got.part);
        if (got.part && !M.framed) { M.framed = true; P.frame(around(got.part), got.part.way); }
      }
      if (keepNow) keep(); else changed();
    }, wait);
  }
  function around(part) {  // all of it, and enough of the object to see where it is
    const box = new THREE.Box3().setFromPoints(part.drawn.v.map((v) => new THREE.Vector3(...v))), ball = box.getBoundingSphere(new THREE.Sphere());
    ball.radius = Math.max(1.3 * ball.radius, 0.25 * size());
    P.root.updateMatrixWorld(true);
    return ball.applyMatrix4(P.root.matrixWorld);
  }

  // ------------------------------------------------------------ the scan, with the area marked on it
  async function build(buf) {
    drop();
    const [nv, nf] = new Uint32Array(buf, 0, 2), at = new Float32Array(buf, 8, 3 * nv), f = new Uint32Array(buf, 8 + 12 * nv, 3 * nf), xyz = new Float32Array(9 * nf);
    mid = new Float32Array(3 * nf); way = new Float32Array(3 * nf);
    for (let i = 0; i < 3 * nf; i++) for (let k = 0; k < 3; k++) xyz[3 * i + k] = at[3 * f[i] + k];
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(xyz, 3)); g.computeVertexNormals();  // of each face: none is shared
    for (let i = 0; i < nf; i++) for (let k = 0; k < 3; k++) { mid[3 * i + k] = (xyz[9 * i + k] + xyz[9 * i + 3 + k] + xyz[9 * i + 6 + k]) / 3; way[3 * i + k] = g.attributes.normal.array[9 * i + k]; }
    const shared = new THREE.BufferGeometry();  // and smooth, to look at, as the other colours are
    shared.setAttribute('position', new THREE.BufferAttribute(at.slice(), 3)); shared.setIndex(new THREE.BufferAttribute(f.slice(), 1)); shared.computeVertexNormals();
    const n = shared.attributes.normal.array, soft = new Float32Array(9 * nf);
    for (let i = 0; i < 3 * nf; i++) for (let k = 0; k < 3; k++) soft[3 * i + k] = n[3 * f[i] + k];
    shared.dispose();
    g.setAttribute('normal', new THREE.BufferAttribute(soft, 3)); g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(12 * nf), 4));
    mesh = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, transparent: true, depthWrite: false, roughness: .85, metalness: 0, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }));
    ring = new THREE.Mesh(new THREE.RingGeometry(0.93, 1, 48), new THREE.MeshBasicMaterial({ color: M.colour, side: THREE.DoubleSide, depthTest: false, transparent: true, opacity: .9 }));
    ring.visible = false; ring.renderOrder = 11; object.add(mesh, ring);
    tint();
    const mine = mesh, { MeshBVH, acceleratedRaycast } = await import('/vendor/three-mesh-bvh/build/index.module.js');  // so the brush keeps up on a large mesh
    if (mesh === mine) { g.boundsTree = new MeshBVH(g, { indirect: true }); mesh.raycast = acceleratedRaycast; }
  }
  function tint(faces) {  // all of them, or only these
    if (!mesh || !M) return;
    const a = mesh.geometry.attributes.color, on = new THREE.Color(M.colour);
    const scan = P.scanShown();  // the scan as it looks, with the marked area over it: what matters is often in its colours. Without one of its meshes, a grey one
    mesh.material.transparent = scan; mesh.material.depthWrite = !scan; mesh.material.needsUpdate = true;
    const put = (i) => { const c = M.faces.has(i) ? on : GREY, seen = !scan ? 1 : c === on ? 0.8 : 0; for (let k = 12 * i; k < 12 * i + 12; k += 4) { a.array[k] = c.r; a.array[k + 1] = c.g; a.array[k + 2] = c.b; a.array[k + 3] = seen; } };
    if (faces) faces.forEach(put); else for (let i = 0; i < a.count / 3; i++) put(i);
    a.needsUpdate = true;
    P.home.dataset.marked = M.faces.size;  // for the browser tests
    P.render();
  }
  function dab(hit) {
    const p = hit.point.clone(); P.root.worldToLocal(p);
    const r = (M.wide * size()) ** 2, h = 3 * hit.faceIndex, add = M.tool === 'add', now = [];
    const near = (i) => (mid[i] - p.x) ** 2 + (mid[i + 1] - p.y) ** 2 + (mid[i + 2] - p.z) ** 2 < r && way[i] * way[h] + way[i + 1] * way[h + 1] + way[i + 2] * way[h + 2] > -0.2;
    for (let i = 0; i < mid.length; i += 3) if ((i === h || near(i)) && M.faces.has(i / 3) !== add) { now.push(i / 3); if (add) M.faces.add(i / 3); else M.faces.delete(i / 3); }
    if (now.length) tint(now);
  }
  function show(hit) {  // how wide the brush is, on the model
    if (!ring) return;
    const on = !!hit && paintable();
    if (on) {
      const i = 3 * hit.faceIndex, n = new THREE.Vector3(way[i], way[i + 1], way[i + 2]);
      ring.position.copy(P.root.worldToLocal(hit.point.clone())); ring.scale.setScalar(M.wide * size());
      ring.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
    }
    if (on || ring.visible) { ring.visible = on; P.render(); }
  }

  // ------------------------------------------------------------ the brush
  const ROTATE = P.controls.touches.ONE;
  const hold = (on) => { P.controls.touches.ONE = on ? null : ROTATE; };  // the view's own one-finger turn
  function undoable() { M.undo.push(new Set(M.faces)); if (M.undo.length > 30) M.undo.shift(); }
  canvas.addEventListener('pointerdown', (e) => {
    if (!paintable()) return;
    if (press) {  // another finger: it was the start of a move or a zoom, not a stroke
      if (e.pointerType === 'touch' && !press.gone) { M.faces = press.before; M.undo.pop(); press.gone = true; tint(); }
      return;
    }
    if (e.button || spaceHeld()) return;
    const hit = P.pick(e, [mesh]);
    if (e.pointerType === 'touch') hold(!!hit);
    if (!hit) return;  // beside the model: turn
    if (e.pointerType !== 'touch') { e.stopImmediatePropagation(); canvas.setPointerCapture(e.pointerId); }
    undoable();
    press = { id: e.pointerId, before: new Set(M.faces), gone: false };
    dab(hit); show(hit);
  }, true);
  canvas.addEventListener('pointermove', (e) => {
    if (!paintable() || press && (press.id !== e.pointerId || press.gone) || !press && (e.buttons || e.pointerType === 'touch')) return;
    if (press) e.stopImmediatePropagation();
    press && (press.last = e);
    if (drawn) return;  // once per frame
    drawn = true;
    requestAnimationFrame(() => { drawn = false; if (!paintable()) return; const hit = P.pick(press?.last || e, [mesh]); if (press && !press.gone && hit) dab(hit); show(hit); });
  }, true);
  const up = (e) => {
    if (!press || press.id !== e.pointerId) return;
    const { gone, before } = press; press = null;
    if (e.pointerType === 'touch') show(null);
    if (!M || gone) return;
    if (e.pointerType !== 'touch') e.stopImmediatePropagation();
    if (before.size === M.faces.size) { M.undo.pop(); return; }
    request({}, 250); changed();
  };
  canvas.addEventListener('pointerup', up, true);
  canvas.addEventListener('pointercancel', up, true);
  canvas.addEventListener('pointerleave', () => { if (!press) show(null); });

  // ------------------------------------------------------------ the panel
  function html() {
    const g = M.got, any = M.faces.size > 0, touch = P.onPhone(), where = !paged() || M.page === 'where', what = !paged() || M.page === 'what';
    const tool = (k, l) => `<button type="button" data-tool="${k}" aria-selected="${M.tool === k}">${l}</button>`;
    return `<h3 class="sh-first">${M.id ? 'Change a detail' : 'Add a detail'}</h3>
      ${paged() ? `<div class="modes wide" id="shPage" role="group" aria-label="Where it is, or what it is"><button type="button" data-page="where" aria-selected="${where}">1. Where</button><button type="button" data-page="what" aria-selected="${what}" ${any || g?.why || M.from || M.id ? '' : 'disabled'}>2. What</button></div>` : ''}
      ${!where ? '' : `<div class="pghint">${any ? 'The marked area is coloured on your scan. Correct it if it takes in too much or too little.' : `${touch ? 'Draw with one finger' : 'Brush'} over what matters on the scan: one face or bump at a time. ${touch ? 'Two fingers move the view.' : 'Beside the model, a drag turns the view.'}`}</div>
      <div class="modes wide" id="shTool" role="group" aria-label="Brush">${tool('add', 'Mark')}${tool('take', 'Erase')}${tool('turn', 'Turn the view')}</div>
      <label class="sh-wide">Brush <input type="range" id="shWide" min="0.008" max="0.1" step="0.002" value="${M.wide}" aria-label="Brush size"></label>
      <div class="btns sh-tools"><button type="button" class="btn" data-mark="fill" ${any ? '' : 'disabled'} title="take in the rest of the detail the marked area is on">Fill to its edges</button>
        <button type="button" class="btn" data-mark="undo" ${M.undo.length ? '' : 'disabled'}>Undo</button><button type="button" class="btn" data-mark="clear" ${any ? '' : 'disabled'}>Clear</button></div>`}
      ${!what ? '' : `${paged() ? '' : '<h3>What is it?</h3>'}${M.hand ? byHand(g) : measured(g, any)}`}
      <div class="muted" id="shBusy">${M.busy ? 'measuring…' : ''}</div>
      ${M.bad ? '<div class="sh-note warn">A size is a number above 0.</div>' : ''}
      ${M.error ? `<div class="sh-note warn">${M.error.replace(/</g, '&lt;')}</div>` : ''}
      <div class="btns or-save sh-stick">${what ? `<button type="button" class="btn primary" data-mark="keep" ${g?.part && !M.busy ? '' : 'disabled'}>${M.id ? 'Keep the change' : 'Add to the model'}</button>` : `<button type="button" class="btn primary" data-page="what" ${any ? '' : 'disabled'}>Next: what is it?</button>`}<button type="button" class="btn" data-mark="cancel">Cancel</button></div>`;
  }
  function measured(g, any) {  // the usual way: what the scan shows, and whether each shape fits it
    const row = ([k, [name]]) => {
      const x = g?.kinds[k];
      return `<button type="button" class="sh-shape" data-kind="${k}" aria-pressed="${g?.kind === k}" ${x?.score ? '' : 'disabled'}><svg viewBox="0 0 24 24" aria-hidden="true">${LOOK[k]}</svg><span>${name}<small>${
        !x ? '' : x.score ? `${g.suggested === k ? '<b>best match</b>, ' : ''}explains ${Math.round(100 * x.score)}% of it` : x.why.text}</small></span></button>`;
    };
    const all = Object.entries(DETAIL).filter(([k]) => k !== 'slot'), none = g?.why?.what === 'none', fold = paged() && g && (g.part || none);
    const first = fold ? all.filter(([k]) => g.part && k === g.kind) : all, rest = fold ? all.filter((x) => !first.includes(x)) : [];
    return `${g?.why ? `<div class="sh-note warn" id="shNoFit"><b>${none ? 'No clean shape fits this area.' : 'Nothing to add yet:'}</b> ${none ? 'Mark a simpler part of it, leave it out, or give its sizes yourself.' : `${g.why.text}.`}</div>` : ''}
      <div class="sh-shapes" id="shKinds">${g?.why && !Object.keys(g.kinds).length ? '' : first.map(row).join('')}${rest.length ? `<details id="shOthers" ${M.others ? 'open' : ''}><summary>${none ? 'Why each shape does not fit' : 'Other shapes'}</summary>${rest.map(row).join('')}</details>` : ''}</div>
      ${g?.part ? result(g.part) : ''}
      ${any && g && !M.busy ? `<div class="sh-given">${g.part ? '<span class="muted">None of these?</span> ' : ''}<button type="button" class="btn" data-mark="hand">Type all its sizes…</button></div>` : ''}`;
  }
  function byHand(g) {  // the second step: the scan only says where, and which side if it shows one
    const x = g?.given, kind = g?.kind || M.kind, side = x ? x.side : M.side, now = Object.fromEntries((g?.part?.measures || []).map((m) => [m.key, m]));
    const rows = HAND[kind][1].map((key) => now[key] || { key, value: 0, pm: 0, typed: !!M.typed[key] });
    return `<div class="sh-note" id="shHand"><b>Not measured from the scan:</b> exactly what you type, where you marked it. <button type="button" class="sh-link" data-mark="measure">Measure it instead</button></div>
      ${g?.why ? `<div class="sh-note warn" id="shNoFit"><b>Nothing to add yet:</b> ${g.why.text}.</div>` : ''}
      <div class="modes wide" id="shHandKinds" role="group" aria-label="What it is">${Object.entries(HAND).map(([k, [name]]) => `<button type="button" data-kind="${k}" aria-selected="${kind === k}">${name}</button>`).join('')}</div>${kind === 'slot' ? '<div class="muted">With round ends. Its length is from end to end.</div>' : ''}
      ${!x ? '' : x.shown ? `<div class="sh-fact" id="shSide"><b>${side === 'add' ? 'Adds' : 'Cuts'}</b> · your scan ${side === 'add' ? 'stands out' : 'goes in'} a little here</div>`
        : `<div class="sh-fact" id="shSide">Your scan shows no clear dent or bump here, so say which it is:</div><div class="modes wide" id="shWhich" role="group" aria-label="Does it go in or stand out"><button type="button" data-side="subtract" aria-selected="${side === 'subtract'}">It goes in</button><button type="button" data-side="add" aria-selected="${side === 'add'}">It stands out</button></div>`}
      <div class="sh-sizes" id="shSizes">${sizeRows(rows, M.typed, side, units())}</div>
      ${x ? `<div class="muted" id="shAcross">${x.need.length ? 'Type all of them. ' : side ? '' : '<b>Choose above whether it goes in or stands out.</b> '}Your mark is about ${len(x.across[0], x.across[0] / 5)} × ${len(x.across[1], x.across[1] / 5)}, as a rough guide.${side === 'subtract' ? ' Deeper than the wall makes a hole right through.' : ''}</div>` : ''}
      ${g?.part && (M.line != null || g.part.notes.length) ? lineUp(g.part) : ''}`;
  }
  const units = () => ({ len, unit: unit(), mm: mm(), size: size() });
  const lineUp = (p, off) => `<label class="sh-show"><input type="checkbox" id="shLine" ${off || M.line === false ? '' : 'checked'}> Line it up with the model</label>
      <div class="muted" id="shLined">${off ? `It is ${off.angle.toFixed(1)}° off in the scan, more than its roughness explains, so it stays as measured. Tick this if you know it is straight.` : p.notes.map((n) => said(n, len)).join(', ')}</div>`;
  function result(p) {
    const out = p.op === 'add', side = p.notes.find((n) => ['parallel', 'square', 'turned', 'kept'].includes(n.what)), off = p.notes.find((n) => n.what === 'kept');
    return `<div class="sh-fact" id="shSide"><b>${out ? 'Adds' : 'Cuts'}</b> · in your scan it ${out ? 'stands out of the model' : 'goes into the model'}, up to ${len(p.high, p.rough)}</div>
      <div class="sh-sizes" id="shSizes">${sizeRows(p.measures, M.typed, p.op, units())}</div>
      <div class="muted">Empty: as measured. Type what you know, by a caliper for example${out ? '' : '; deeper than the wall makes a hole right through'}.${p.measures.some((x) => x.key === 'height') && out ? ' How far it stands out is taken at its middle.' : ''}</div>
      ${side || M.line != null ? lineUp(p, off) : ''}
      ${p.warn.map((w) => `<div class="sh-note warn" data-warn="${w.what}">${w.text}</div>`).join('')}`;
  }

  function click(e) {
    if (M) M.bad = false;
    const kind = e.target.closest('[data-kind]')?.dataset.kind, tool = e.target.closest('[data-tool]')?.dataset.tool, what = e.target.closest('[data-mark]')?.dataset.mark;
    const page = e.target.closest('[data-page]')?.dataset.page, side = e.target.closest('[data-side]')?.dataset.side, back = e.target.closest('[data-back]')?.dataset.back;
    if (page) { M.page = page; show(null); hold(false); changed(`#shPage [data-page=${page}]`); P.home.closest('.pvside')?.scrollTo(0, 0); return; }
    if (side) { M.side = side; request(); changed(`[data-side=${side}]`); return; }
    if (back) { delete M.typed[back]; request(); changed(`[data-size=${back}]`); return; }
    if (tool) { M.tool = tool; show(null); if (tool === 'turn') hold(false); changed(`[data-tool=${tool}]`); }
    else if (kind) { M.kind = kind; request(); changed(`[data-kind=${kind}]`); }
    else if (what === 'hand' || what === 'measure') { M.hand = what === 'hand'; M.kind = M.hand ? 'circle' : null; M.line = null; M.got = null; ghost(null); request(); changed('#shHandKinds button'); if (paged()) P.home.closest('.pvside')?.scrollTo(0, 0); }
    else if (what === 'fill') { undoable(); request({ fill: true }); changed(); }
    else if (what === 'undo') { M.faces = M.undo.pop(); tint(); M.got = null; ghost(null); request(); changed('[data-mark=undo]'); }
    else if (what === 'clear') { undoable(); M.faces = new Set(); M.got = null; ghost(null); tint(); changed(); }
    else if (what === 'cancel') done(null);
    else if (what === 'keep') keep();
  }
  function input(e) {
    if (e.target.id === 'shWide') { M.wide = Number(e.target.value); return; }
    if (e.target.dataset.size) {
      const got = typedSize(e, M.typed, unit());
      M.bad = got === null;  // apart from `error`, which an answer on its way clears
      if (M.bad && e.type === 'change') changed();
      if (got) request({}, 400);  // as it is typed; nothing is drawn again until the answer, so a click on a button meanwhile is not lost
      return;
    }
    if (e.type !== 'change') return;
    if (e.target.id === 'shLine') { M.line = e.target.checked; request(); changed('#shLine'); }
  }
  async function keep() {
    if (M.busy) { M.want = true; return; }  // a size was just typed: with it
    const now = ++turn; M.busy = true; changed();
    const g = M.got, typed = Object.fromEntries(g.part.measures.filter((x) => x.typed && M.typed[x.key]).map((x) => [x.key, M.typed[x.key]]));
    try {
      const d = await ask('/detail', { ...choices(), id: M.id, kind: g.kind, typed, line: M.line, by_hand: M.hand, side: g.given?.side ?? null, faces: packed(M.faces) });
      if (now === turn && M) done(d);
    } catch (e) { if (now === turn && M) { M.busy = false; M.error = e.message; changed(); } }
  }

  P.home.addEventListener('toggle', (e) => { if (M && e.target.id === 'shOthers') M.others = e.target.open; }, true);
  return { start, stop, html, build, click, input, drop, get on() { return !!M; }, get colour() { return M?.colour; }, get part() { return M?.got?.part; } };
}

/** What was changed to line a detail up, in words. */
export function said(n, len) {
  const to = /^\d+$/.test(n.to || '') ? `shape ${n.to}` : n.to || 'the model', was = n.angle != null ? `${n.angle.toFixed(1)}°` : n.off != null ? len(n.off, n.off / 5) : '';
  return {
    parallel: `made parallel to ${to} (was ${was} off)`, square: `made square to ${to} (was ${was} off)`, turned: `its sides turned ${was} to follow ${to}`,
    coaxial: `put on the axis of ${to} (was ${was} off)`, level: `put level with ${to} (was ${was} off)`, kept: `${was} off the model's own directions, as measured`,
  }[n.what];
}
