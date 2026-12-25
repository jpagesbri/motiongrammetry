// Fingers on a canvas or a drawing: what the phone's 3D view and photos (phoneviews.js) and the camera
// path (camerapath.js) share. The mouse keeps the views' own handlers.
//
//   touch(el, {
//     when: (e) => …,                  // take this press? (a pointerdown event)
//     one: (dx, dy, multi) => …,       // one finger moved; multi: another one was down before
//     two: (dx, dy, k, x, y) => …,     // two fingers moved: their middle by dx, dy, their distance by k; x, y: the middle, in el
//     tap: (e) => …,                   // one finger, down and up on the same spot: never after a turn or a pinch
//     end: ({ dx, dy, ms, multi }) => …,   // the last finger is up, and it was not a tap
//   });
//   touchHint(host, '3d', 'One finger turns');   // once per browser, gone at the first touch of host
//
// The view that uses it says touch-action: none in its CSS, so the page neither scrolls nor zooms.

const SLOP = 8;  // px a finger can slip and still tap

export function touch(el, { when = () => true, one, two, tap, end }) {
  const at = new Map();  // the fingers down: id -> [x, y]
  let from = null, moved = false, multi = false;
  const pair = () => {
    const [a, b] = [...at.values()];
    return { x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2, d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1 };
  };
  el.addEventListener('pointerdown', (e) => {
    if (e.button || !when(e)) return;
    if (e.isPrimary) at.clear();  // the first finger: whatever was left of a gesture cut short is gone
    if (!at.size) { from = { x: e.clientX, y: e.clientY, t: e.timeStamp }; moved = multi = false; } else multi = true;
    at.set(e.pointerId, [e.clientX, e.clientY]);
    el.setPointerCapture(e.pointerId);
  });
  el.addEventListener('pointermove', (e) => {
    const p = at.get(e.pointerId); if (!p) return;
    if (!moved && !multi && Math.hypot(e.clientX - from.x, e.clientY - from.y) < SLOP) return;
    moved = true;
    const before = at.size > 1 && pair();
    at.set(e.pointerId, [e.clientX, e.clientY]);
    if (!before) return one?.(e.clientX - p[0], e.clientY - p[1], multi);
    const now = pair(), r = el.getBoundingClientRect();
    two?.(now.x - before.x, now.y - before.y, now.d / before.d, now.x - r.left, now.y - r.top);
  });
  const up = (e) => {
    if (!at.delete(e.pointerId) || at.size) return;
    if (e.type === 'pointerup' && !moved && !multi) tap?.(e);
    else end?.({ dx: e.clientX - from.x, dy: e.clientY - from.y, ms: e.timeStamp - from.t, multi: multi || e.type !== 'pointerup' });
  };
  el.addEventListener('pointerup', up);
  el.addEventListener('pointercancel', up);
  // no click after a tap: what it opened may be under the finger by then
  let mine = false;
  el.addEventListener('touchstart', () => { mine = at.size > 0; }, { passive: true });
  el.addEventListener('touchend', (e) => { if (mine && e.cancelable) e.preventDefault(); });
  // nor a glide after a quick swipe: the browser takes the next tap, anywhere, as the one that stops it
  el.addEventListener('touchmove', (e) => { if (mine && e.cancelable) e.preventDefault(); }, { passive: false });
}

const SEEN = 'mg.touch.hints';  // browser storage: the views whose hint was shown
const seen = () => { try { return JSON.parse(localStorage.getItem(SEEN) || '[]'); } catch { return []; } };
const shown = {};

/** One line on what the fingers do in a view, the first time it opens; it goes at the first touch of `host`. */
export function touchHint(host, id, text) {
  if (shown[id] || seen().includes(id)) return;
  const el = shown[id] = Object.assign(document.createElement('div'), { className: 'mp-hint', textContent: text });
  host.append(el);
  host.addEventListener('pointerdown', () => endHint(id), { capture: true, once: true });
}
/** Its view was touched, or left. */
export function endHint(id) {
  if (!shown[id]) return;
  shown[id].remove(); delete shown[id];
  try { localStorage.setItem(SEEN, JSON.stringify([...new Set([...seen(), id])])); } catch {}
}
