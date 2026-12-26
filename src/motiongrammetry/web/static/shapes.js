// Find shapes: the Preview's panel with the flat faces, cylinders and spheres found on the scan (shapes.py),
// their measurements, how much of the scan they cover and what is left over, and their colours on the model.
//
//   const shapes = shapesPanel({ THREE, home, api, root, render, scan, pick, look, openPhoto, setSize, onToggle });
//   shapes.open() / shapes.close() / shapes.on      the panel in `home`, and the colours in the 3D view
//   shapes.tap(e)       a click on the model: the shape or leftover there
//   shapes.refresh()    the scan changed (its mesh, its real size): read them again
//   shapes.esc()        one step back: the selection, then the panel
//   shapes.object       what it draws (hidden while a thumbnail is taken)
//
// The colours are drawn over the scan (the same triangles, a little nearer), so the layers stay as they were set.
// Lengths come in the reconstruction's units with mm_per_unit beside them, so a new real size only changes the text.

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

export function shapesPanel(P) {
  const { THREE } = P;
  const S = { on: false, scan: null, data: null, sel: null, photo: 0, whole: false, timer: 0, msg: '', colours: true, mesh: null, drawn: null, tolerance: null, turn: 0 };
  const object = new THREE.Group(); object.visible = false; P.root.add(object);
  const home = P.home;
  home.innerHTML = `<div class="orient shapes" id="shapesPanel">
    <h2>Shapes</h2><div id="shBody"></div>
    <div class="btns or-save" id="shFoot"><label class="sh-tol">Tolerance <select id="shTol" title="how far from a shape the scan's surface may be, as a share of the object's size: less for a very smooth scan, more for a rough one">${TOLERANCES.map(([v, l]) => `<option value="${v}">${l}</option>`).join('')}</select></label>
      <button type="button" class="btn primary" id="shFind">Find shapes</button><button type="button" class="btn" id="shClose">Close</button></div>
    <div class="sh-msg" id="shMsg" role="status"></div></div>`;
  $('shTol').value = '0.4';

  const res = () => S.data?.result, running = () => S.data?.job?.status === 'running';
  const len = (x, err) => lengthText(x, res().size, S.data.mm_per_unit, err);
  const url = (rest = '') => `/api/workspaces/${S.scan}/shapes${rest}`;

  // ------------------------------------------------------------ reading
  async function load() {
    const turn = ++S.turn;
    clearTimeout(S.timer);
    const d = await P.api(url());
    if (turn !== S.turn || !S.on) return;
    take(d);
  }
  function take(d) {
    const before = res()?.labels;
    S.data = d;
    if (res()?.labels !== before) {
      S.sel = null;
      const t = TOLERANCES.find(([v]) => v === res()?.tolerance); if (t) $('shTol').value = String(t[0]);
    }
    draw(); paint(); watch();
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
    $('shFoot').hidden = !d || running();
    $('shFind').textContent = r ? 'Find again' : 'Find shapes';
    $('shFind').disabled = !d?.available;
    $('shMsg').textContent = S.msg || (job?.status === 'failed' ? `It stopped: ${job.error}` : '');
    if (!d) { body.innerHTML = '<div class="pghint">reading…</div>'; return; }
    if (running()) {
      body.innerHTML = `<div class="pghint">Looking for shapes. You can close this panel: it goes on.</div>
        <div class="sh-bar" role="progressbar" aria-label="looking for shapes" aria-valuemin="0" aria-valuemax="100"><i></i></div><div class="muted" id="shStep"></div>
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
  function bar() {
    const j = S.data.job, i = $('shBody').querySelector('.sh-bar i'); if (!i) return;
    i.style.width = `${100 * j.progress}%`; i.parentNode.setAttribute('aria-valuenow', Math.round(100 * j.progress));
    $('shStep').textContent = j.step;
  }
  const item = (key, k, name, what, more, inside = '') => `<li><button type="button" class="sh-item" data-sel="${key}" aria-pressed="${S.sel === key}">
    <i style="background:${k == null ? LEFT_COLOR : colour(k)}"></i><span><b>${name}</b> ${what}<small>${more}</small></span></button>${inside}</li>`;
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
    return item(`s${k}`, k, name, what, `${extra}fit error ${len(m.error, m.error)}, ${pct(m.share)} of the surface${m.absorbed >= 0.001 ? ` + ${pct(m.absorbed)} absorbed` : ''}${unsure}`);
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
    return item(`l${j}`, null, `Area ${j + 1}`, pct(x.share) + ' of the surface', `${len(x.across, x.across / 10)} across${off}`, S.sel === `l${j}` ? '<div class="sh-photo" id="shPhoto"></div>' : '');
  }

  // The photos that see the leftover, close up with the area outlined
  function photo() {
    const el = $('shPhoto'); if (!el) return;
    const list = res().leftovers[+S.sel.slice(1)].photos;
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
    const keep = home.closest('.pvside')?.scrollTop;
    draw(); paint();
    if (keep != null) home.closest('.pvside').scrollTop = keep;
    const el = S.sel && home.querySelector(`[data-sel="${S.sel}"]`);
    if (!el) return;
    if (!look) el.scrollIntoView({ block: 'nearest' }); else el.focus({ preventScroll: true });
    const x = S.sel[0] === 's' ? res().shapes[+S.sel.slice(1)] : res().leftovers[+S.sel.slice(1)];
    if (look && !S.data.outdated) P.look(x.at, x.facing, res().size);
  }

  // ------------------------------------------------------------ the colours on the model
  function clear() {
    if (S.mesh) { object.remove(S.mesh); S.mesh.geometry.dispose(); S.mesh.material.forEach((m) => m.dispose()); }
    S.mesh = S.drawn = null;
  }
  async function paint() {
    const r = res(), want = S.on && r && r.suits && !S.data.outdated && !running() ? r.labels : null;
    if (!want) { clear(); object.visible = false; P.render(); return; }
    if (S.drawn !== want) {
      clear(); S.drawn = want;
      const turn = S.turn;
      let buf;
      try { buf = await P.api(url('/surface')); }
      catch (e) { if (S.drawn === want && S.on) { S.drawn = null; fail(e); } return; }
      if (S.drawn !== want || !S.on || turn !== S.turn && res()?.labels !== want) return;
      build(buf);
    }
    if (!S.mesh) return;  // on its way
    object.visible = S.colours;
    const c = new THREE.Color();
    S.mesh.material.forEach((m) => {
      const l = m.userData.label, mine = l < BITS ? `s${l >> 1}` : l >= LEFT ? `l${l - LEFT}` : 'bits';
      c.set(l < BITS ? colour(l >> 1, !!(l & 1)) : l >= LEFT ? LEFT_COLOR : '#a5623f');
      if (S.sel && S.sel !== mine) c.lerp(new THREE.Color('#4a515d'), 0.88);
      m.color.copy(c);
    });
    home.dataset.painted = `${S.mesh.material.length}/${S.sel || ''}`;  // for the browser tests
    P.render();
  }
  function build(buf) {  // the triangles, grouped by what they belong to: a colour, and an answer to a click, per group
    const [nv, nf] = new Uint32Array(buf, 0, 2), faces = new Uint32Array(buf, 8 + 12 * nv, 3 * nf), labels = new Uint16Array(buf, 8 + 12 * nv + 12 * nf, nf);
    const count = new Map(); for (const l of labels) count.set(l, (count.get(l) || 0) + 1);
    const keys = [...count.keys()].sort((a, b) => a - b), at = new Map(), g = new THREE.BufferGeometry();
    let n = 0; keys.forEach((l, i) => { g.addGroup(3 * n, 3 * count.get(l), i); at.set(l, n); n += count.get(l); });
    const index = new Uint32Array(3 * nf);
    for (let f = 0; f < nf; f++) { const k = at.get(labels[f]); at.set(labels[f], k + 1); index[3 * k] = faces[3 * f]; index[3 * k + 1] = faces[3 * f + 1]; index[3 * k + 2] = faces[3 * f + 2]; }
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(buf, 8, 3 * nv), 3));
    g.setIndex(new THREE.BufferAttribute(index, 1));
    g.computeVertexNormals();
    S.mesh = new THREE.Mesh(g, keys.map((label) => {
      const m = new THREE.MeshStandardMaterial({ roughness: .85, metalness: 0, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
      m.userData.label = label; return m;
    }));
    object.add(S.mesh);
  }
  function tap(e) {
    if (!S.mesh || !object.visible) return;
    const hit = P.pick(e, [S.mesh]); if (!hit) return;
    const l = S.mesh.material[hit.face.materialIndex].userData.label;
    if (l === BITS) { S.msg = 'A bit too small to list.'; $('shMsg').textContent = S.msg; return; }
    const key = l < BITS ? `s${l >> 1}` : `l${l - LEFT}`;
    S.msg = ''; if (key !== S.sel) select(key, false);
  }

  // ------------------------------------------------------------ opening and closing
  function open() {
    if (S.on) return;
    Object.assign(S, { on: true, scan: P.scan(), data: null, sel: null, msg: '', colours: true });
    home.hidden = false; P.onToggle(); draw();
    load().catch(fail);
  }
  function close() {
    if (!S.on) return;
    S.on = false; S.turn++; clearTimeout(S.timer);
    clear(); object.visible = false; S.data = null; delete home.dataset.painted;
    home.hidden = true; P.onToggle(); P.render();
  }
  home.addEventListener('click', (e) => {
    const pickd = e.target.closest('[data-sel]'); if (pickd) return select(pickd.dataset.sel);
    const what = e.target.closest('[data-do]')?.dataset.do; if (!what) return;
    if (what === 'stop') post('/cancel');
    else if (what === 'size') { close(); P.setSize(); }
    else if (what === 'prev' || what === 'next') { S.photo += what === 'next' ? 1 : -1; photo(); home.querySelector(`[data-do=${what}]`)?.focus({ preventScroll: true }); }
    else if (what === 'whole') { S.whole = !S.whole; photo(); }
    else if (what === 'open') P.openPhoto(res().leftovers[+S.sel.slice(1)].photos[S.photo].name);
  });
  home.addEventListener('change', (e) => { if (e.target.id === 'shColours') { S.colours = e.target.checked; paint(); } });
  $('shFind').addEventListener('click', () => post('', { tolerance: Number($('shTol').value) }));
  $('shClose').addEventListener('click', close);

  return { open, close, tap, object, get on() { return S.on; },
    refresh: () => { if (S.on) load().catch(fail); },
    esc: () => { if (S.sel) select(S.sel); else close(); } };
}
