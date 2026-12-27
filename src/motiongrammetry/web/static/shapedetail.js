// A detail of the clean model (shapemarks.py): an area of the scan is marked, by hand or taken from a list, said to be a basic shape, and
// becomes a clean part. Part of the Shapes panel (shapes.js), whose Model tab it takes the place of meanwhile.
//
//   const mark = detailEditor({ THREE, P, object, ask, len, unit, mm, size, colour, choices, changed, ghost, done });
//   mark.start({ from: { left: 0 } | { area: 0 } | { shape: 0 } })     what is there becomes the marked area, out to its edges
//   mark.start({ id, kind, typed, line, colour })                      a detail that is kept: change it
//   mark.start({})                                                     nothing yet: brush over it
//   mark.html() / mark.build(buffer) / mark.input(e) / mark.click(e)   the panel's body; the scan to mark on (GET …/shapes/surface); its events
//   mark.stop()                                                        without keeping anything
//
// On the model a press marks or erases; beside it, it turns the view, as in the editor. On a phone two fingers always move and zoom.
// Whether the detail adds or cuts, and how well each shape fits, comes from the server with every change (POST …/shapes/detail/try).

import { spaceHeld } from '/navigation.js';

export const DETAIL = {  // what each kind is called while it is chosen, and as a part that adds or cuts
  rectangle: ['Flat, rectangular', 'Block', 'Rectangular pocket'], circle: ['Flat, round', 'Round peg', 'Round hole'],
  cylinder: ['Part of a cylinder', 'Cylinder', 'Hollow cylinder'], sphere: ['Part of a sphere', 'Sphere', 'Hollow sphere'],
};
const LOOK = {
  rectangle: '<path d="M3 9 14 5l7 4-11 5z"/><path d="M3 9v6l7 5v-6M21 9v5l-11 6" fill="none"/>', circle: '<ellipse cx="12" cy="8" rx="8" ry="4"/><path d="M4 8v7c0 2.2 3.6 4 8 4s8-1.8 8-4V8" fill="none"/>',
  cylinder: '<path d="M3 17a9 9 0 0 1 14-9l4 3a9 9 0 0 0-14 9z"/>', sphere: '<path d="M3 16a9 9 0 0 1 18 0z"/><path d="M3 16c4 3 14 3 18 0" fill="none"/>',
};
export const sizeName = (key, op) => (key === 'height' ? (op === 'add' ? 'Stands out' : 'Depth') : { length: 'Length', width: 'Width', diameter: 'Diameter' }[key]);
const packed = (faces) => { const b = new Uint8Array(Uint32Array.from(faces).buffer); let s = ''; for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode(...b.subarray(i, i + 8192)); return btoa(s); };
const unpacked = (text) => new Uint32Array(Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer);

export function detailEditor({ THREE, P, object, ask, len, unit, mm, size, colour, choices, changed, ghost, done }) {
  const canvas = P.canvas, GREY = new THREE.Color('#8b919c');
  let M = null;  // what is being worked on; null: nothing
  let mesh = null, mid = null, way = null, ring = null, press = null, timer = 0, turn = 0, drawn = false;
  const paintable = () => !!(M && mesh && M.tool !== 'turn');

  function start({ from, id, kind = null, typed = {}, line = null, colour: c }) {
    stop();
    M = { id, from, kind, typed: { ...typed }, line, colour: c, tool: 'add', wide: 0.03, faces: new Set(), got: null, busy: false, error: '', framed: false, undo: [] };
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
      const body = { ...choices(), id: M.id, kind: M.kind, typed: M.typed, line: M.line, ...more };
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
    const g = M.got, p = g?.part, any = M.faces.size > 0, touch = P.onPhone();
    const tool = (k, l) => `<button type="button" data-tool="${k}" aria-selected="${M.tool === k}">${l}</button>`;
    const kinds = Object.entries(DETAIL).map(([k, [name]]) => {
      const x = g?.kinds[k];
      return `<button type="button" class="sh-shape" data-kind="${k}" aria-pressed="${g?.kind === k}" ${x?.score ? '' : 'disabled'}><svg viewBox="0 0 24 24" aria-hidden="true">${LOOK[k]}</svg><span>${name}<small>${
        !x ? '' : x.score ? `${g.suggested === k ? '<b>best match</b>, ' : ''}explains ${Math.round(100 * x.score)}% of it` : x.why.text}</small></span></button>`;
    }).join('');
    return `<h3 class="sh-first">${M.id ? 'Change a detail' : 'Add a detail'}</h3>
      <div class="pghint">${any ? 'The marked area is coloured on your scan. Correct it if it takes in too much or too little.' : `${touch ? 'Draw with one finger' : 'Brush'} over what matters on the scan: one face or bump at a time. ${touch ? 'Two fingers move the view.' : 'Beside the model, a drag turns the view.'}`}</div>
      <div class="modes wide" id="shTool" role="group" aria-label="Brush">${tool('add', 'Mark')}${tool('take', 'Erase')}${tool('turn', 'Turn the view')}</div>
      <label class="sh-wide">Brush <input type="range" id="shWide" min="0.008" max="0.1" step="0.002" value="${M.wide}" aria-label="Brush size"></label>
      <div class="btns sh-tools"><button type="button" class="btn" data-mark="fill" ${any ? '' : 'disabled'} title="take in the rest of the detail the marked area is on">Fill to its edges</button>
        <button type="button" class="btn" data-mark="undo" ${M.undo.length ? '' : 'disabled'}>Undo</button><button type="button" class="btn" data-mark="clear" ${any ? '' : 'disabled'}>Clear</button></div>
      <h3>What is it?</h3>
      ${g?.why ? `<div class="sh-note warn" id="shNoFit"><b>${g.why.what === 'none' ? 'No clean shape fits this area.' : 'Nothing to add yet:'}</b> ${g.why.what === 'none' ? 'Mark a simpler part of it, or leave it out.' : `${g.why.text}.`}</div>` : ''}
      <div class="sh-shapes" id="shKinds">${kinds}</div>
      ${p ? result(p) : ''}
      <div class="muted" id="shBusy">${M.busy ? 'measuring…' : ''}</div>
      ${M.error ? `<div class="sh-note warn">${M.error.replace(/</g, '&lt;')}</div>` : ''}
      <div class="btns or-save"><button type="button" class="btn primary" data-mark="keep" ${p && !M.busy ? '' : 'disabled'}>${M.id ? 'Keep the change' : 'Add to the model'}</button><button type="button" class="btn" data-mark="cancel">Cancel</button></div>`;
  }
  function result(p) {
    const out = p.op === 'add', side = p.notes.find((n) => ['parallel', 'square', 'turned', 'kept'].includes(n.what)), off = p.notes.find((n) => n.what === 'kept');
    const shown = (x) => (x * (mm() || 100 / size())).toFixed(2).replace(/\.?0+$/, '');
    const value = (x) => { const t = M.typed[x.key]; return !t ? '' : t.unit === unit() ? t.value : shown(x.value); };
    const rows = p.measures.map((x) => `<label class="sh-size"><span>${sizeName(x.key, p.op)}</span><input type="text" inputmode="decimal" autocomplete="off" data-size="${x.key}" value="${value(x)}" placeholder="${len(x.measured, x.pm).split(' ')[0]}"><i>${unit()}</i>
      <small>${x.typed ? '<b>typed</b>, ' : ''}measured ${len(x.measured, x.pm)} ± ${len(x.pm, x.pm)}</small></label>`).join('');
    return `<div class="sh-fact" id="shSide"><b>${out ? 'Adds' : 'Cuts'}</b> · in your scan it ${out ? 'stands out of the model' : 'goes into the model'}, up to ${len(p.high, p.rough)}</div>
      <div class="sh-sizes" id="shSizes">${rows}</div>
      <div class="muted">Empty: as measured. Type what you know, by a caliper for example${out ? '' : '; deeper than the wall makes a hole right through'}.${p.measures.some((x) => x.key === 'height') && out ? ' How far it stands out is taken at its middle.' : ''}</div>
      ${side || M.line != null ? `<label class="sh-show"><input type="checkbox" id="shLine" ${off || M.line === false ? '' : 'checked'}> Line it up with the model</label>
      <div class="muted" id="shLined">${off ? `It is ${off.angle.toFixed(1)}° off in the scan, more than its roughness explains, so it stays as measured. Tick this if you know it is straight.` : p.notes.map((n) => said(n, len)).join(', ')}</div>` : ''}
      ${p.warn.map((w) => `<div class="sh-note warn" data-warn="${w.what}">${w.text}</div>`).join('')}`;
  }

  function click(e) {
    const kind = e.target.closest('[data-kind]')?.dataset.kind, tool = e.target.closest('[data-tool]')?.dataset.tool, what = e.target.closest('[data-mark]')?.dataset.mark;
    if (tool) { M.tool = tool; show(null); if (tool === 'turn') hold(false); changed(`[data-tool=${tool}]`); }
    else if (kind) { M.kind = kind; request(); changed(`[data-kind=${kind}]`); }
    else if (what === 'fill') { undoable(); request({ fill: true }); changed(); }
    else if (what === 'undo') { M.faces = M.undo.pop(); tint(); M.got = null; ghost(null); request(); changed('[data-mark=undo]'); }
    else if (what === 'clear') { undoable(); M.faces = new Set(); M.got = null; ghost(null); tint(); changed(); }
    else if (what === 'cancel') done(null);
    else if (what === 'keep') keep();
  }
  function input(e) {
    const key = e.target.dataset.size;
    if (e.target.id === 'shWide') { M.wide = Number(e.target.value); return; }
    if (key) {
      const text = e.target.value.trim().replace(',', '.'), value = Number(text), was = M.typed[key]?.value;
      if (text && !(value > 0)) { if (e.type === 'change') { M.error = 'A size is a number above 0.'; changed(); } return; }
      if (text ? value === was : was === undefined) return;
      if (text) M.typed[key] = { value, unit: unit() }; else delete M.typed[key];
      request({}, 400);  // as it is typed; nothing is drawn again until the answer, so a click on a button meanwhile is not lost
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
      const d = await ask('/detail', { ...choices(), id: M.id, kind: g.kind, typed, line: M.line, faces: packed(M.faces) });
      if (now === turn && M) done(d);
    } catch (e) { if (now === turn && M) { M.busy = false; M.error = e.message; changed(); } }
  }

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
