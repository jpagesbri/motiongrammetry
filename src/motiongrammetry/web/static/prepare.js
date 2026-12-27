// Fast: a smaller version of a video, made on this device before it is uploaded (upload.js). And the choice itself, which is
// on every place that takes a video: Original, always the one selected at first, or Fast.
//
//   const way = wayChoice(element)              the two choices; way.fast(), way.set(fast), way.sizes(file)
//   await prepare(file, { signal, room, progress })   { file, name, prepared }, or { note }: why the original goes instead
//   isOriginal(prepared, file), forget(id)      is it made from this video; its smaller version is not needed any more
//
// The smaller file is kept on the device, in the browser's private storage, until it is on the computer: made again it
// could have other bytes, and an upload that stopped goes on only with the same ones. It is found again by the
// original's name, size and sample, and removed when its upload is done or discarded, or after the server's 7 days.
// smaller.js does the work, loaded when it is needed.

const PRESET = 'fast1';                      // in the kept file's name: another preset never goes on with this one's file
const KEEP = 7 * 86400000;                   // ms, as KEEP in uploads.py
const SAMPLES = 12, SAMPLE = 16384;          // as in uploads.py
const STUCK = 30000, TRIES = 3;              // ms on a visible page without a step forward; starts, when it was hidden meanwhile
export const FAST_NAME = 'Fast version';
const BITS = 5_000_000;                      // a second, as in smaller.js
export const size = (b) => (b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? (b / 1e6).toFixed(0) + ' MB' : b >= 1e3 ? (b / 1e3).toFixed(0) + ' kB' : b + ' bytes');

// ---------------------------------------------------------------- can this browser do it?
let asked = null;
/** Why Fast is not possible here, or ''. */
export const whyNot = () => (asked ??= (async () => {
  if (!isSecureContext) return 'Not at this address: it needs one that starts with https.';
  const no = "This browser can't make a video smaller.";
  if (!globalThis.VideoEncoder || !globalThis.VideoDecoder || !navigator.storage?.getDirectory || !globalThis.FileSystemFileHandle?.prototype.createWritable) return no;
  const can = (codec) => VideoEncoder.isConfigSupported({ codec, width: 1280, height: 720, bitrate: BITS, framerate: 30 }).then((r) => r.supported, () => false);
  return (await can('avc1.64001f')) || (await can('avc1.42401f')) ? '' : no;  // High; Constrained Baseline, as Safari gets it
})().catch(() => "This browser can't make a video smaller."));

// ---------------------------------------------------------------- the choice
let groups = 0;
export function wayChoice(el) {
  const name = `way${++groups}`, line = { original: 'All the detail. Takes longer to send and to build.', fast: 'Quicker to send and to build, less detail.' };
  el.innerHTML = `<fieldset class="way"><legend>How to send it</legend>${[['original', 'Original'], ['fast', 'Fast']].map(([v, label]) =>
    `<label><input type="radio" name="${name}" value="${v}" ${v === 'fast' ? 'disabled' : 'checked'}><span><b>${label}</b><small>${line[v]}</small></span></label>`).join('')}</fieldset>`;
  const [original, fast] = el.querySelectorAll('input'), says = (input, text) => { input.nextElementSibling.lastElementChild.textContent = text; };
  whyNot().then((why) => { fast.disabled = !!why; if (why) says(fast, why); if (wanted && !why) fast.checked = true; });
  let wanted = false;  // set before it was known whether it can be
  return {
    fast: () => fast.checked && !fast.disabled,
    set(on) { wanted = on; if (on && !fast.disabled) fast.checked = true; else original.checked = true; },
    /** The file is known: how big each one is. */
    async sizes(file) {
      says(original, `${size(file.size)}. ${line.original}`);
      const s = await seconds(file);
      if (s && !(await whyNot()) && s * BITS / 8 < file.size) says(fast, `About ${size(s * BITS / 8)}. ${line.fast}`);
    },
  };
}
function seconds(file) {  // how long a video is, or 0 when the browser can't tell
  return new Promise((ok) => {
    const v = document.createElement('video'), url = URL.createObjectURL(file);
    const done = (s) => { clearTimeout(t); v.removeAttribute('src'); URL.revokeObjectURL(url); ok(Number.isFinite(s) ? s : 0); };
    const t = setTimeout(done, 5000, 0);
    v.preload = 'metadata'; v.onloadedmetadata = () => done(v.duration); v.onerror = () => done(0); v.src = url;
  });
}

// ---------------------------------------------------------------- which video it is
/** Bits from all over a file, that tell it from another one: see uploads.py. */
export function sampleOf(file) {
  const n = file.size;
  return new Blob(n <= SAMPLES * SAMPLE ? [file]
    : Array.from({ length: SAMPLES }, (_, i) => { const a = Math.floor((n - SAMPLE) * i / (SAMPLES - 1)); return file.slice(a, a + SAMPLE); }));
}
async function identity(file) {
  const said = new Blob([`${file.name}\n${file.size}\n`, sampleOf(file)]);
  const id = new Uint8Array(await crypto.subtle.digest('SHA-256', await said.arrayBuffer()));
  return { name: file.name, size: file.size, id: Array.from(id, (b) => b.toString(16).padStart(2, '0')).join('') };
}

/** Is this the original that `prepared` (as uploads.py keeps it) was made from? */
export const isOriginal = async (prepared, file) => (crypto.subtle ? prepared?.id === (await identity(file)).id : prepared?.size === file.size);  // no hashes over plain http

// ---------------------------------------------------------------- what is kept on the device
const folder = async () => (await navigator.storage.getDirectory()).getDirectoryHandle('uploads', { create: true });
const keptName = (id) => `${id}.${PRESET}.mp4`;
async function kept(id) {
  try { const f = await (await (await folder()).getFileHandle(keptName(id))).getFile(); return f.size ? f : null; } catch { return null; }
}
export async function forget(id) { try { await (await folder()).removeEntry(keptName(id)); } catch { /* it is not there */ } }
/** Remove what no upload can go on with any more. */
async function sweep() {
  try {
    const dir = await folder();
    for await (const [name, h] of dir.entries()) if (h.kind === 'file' && Date.now() - (await h.getFile()).lastModified > KEEP) await dir.removeEntry(name).catch(() => {});
  } catch { /* no such storage here */ }
}
if (isSecureContext && navigator.storage?.getDirectory) setTimeout(sweep, 3000);  // not while the page loads

/** A place for the smaller file. It is there only once `save` was called: a page that closes halfway leaves nothing. */
async function place(id, bytes) {
  const full = (e) => Object.assign(new Error('no space on this device'), { why: 'space', cause: e });
  const { quota = Infinity, usage = 0 } = await navigator.storage.estimate().catch(() => ({}));
  if (quota - usage < 1.3 * bytes) throw full();
  const h = await (await folder()).getFileHandle(keptName(id), { create: true }), w = await h.createWritable();
  const never = (e) => { throw e?.name === 'QuotaExceededError' ? full(e) : e; };
  return {
    stream: new WritableStream({ write: (chunk) => w.write(chunk).catch(never) }),  // closing it saves nothing: Mediabunny closes it when it gives up, too
    save: async () => { await w.close().catch(never); return h.getFile(); },
    drop: async () => { await w.abort().catch(() => {}); await forget(id); },
  };
}

// ---------------------------------------------------------------- making it
const NOTES = {
  hdr: 'This is an HDR video, whose colours may not come out right in the Fast version.',
  small: 'This video is small already.',
  space: 'There is not enough free space on this device for the Fast version.',
};
const visible = () => (document.hidden ? new Promise((ok) => {
  const look = () => { if (!document.hidden) { document.removeEventListener('visibilitychange', look); ok(); } };
  document.addEventListener('visibilitychange', look);
}) : Promise.resolve());

/** One go. Ends also when the browser's decoder or encoder just stops answering, which a hidden page can bring about. */
async function go(file, id, { signal, room, progress }) {
  const { makeSmaller } = await import('/smaller.js');
  const stop = new AbortController(), cancel = () => stop.abort(signal.reason);
  let at = Date.now(), out = null, hid = document.hidden, idle = false;  // idle: waiting for the computer's answer, not for the video
  const seen = () => { at = Date.now(); hid ||= document.hidden; };
  const t = setInterval(() => { if (document.hidden || idle) at = Date.now(); else if (Date.now() - at > STUCK) stop.abort(new Error('it stopped going forward')); }, 1000);
  document.addEventListener('visibilitychange', seen);
  signal?.addEventListener('abort', cancel);
  if (signal?.aborted) cancel();
  try {
    let bytes = 0, last = -1;
    const work = makeSmaller(file, async () => (out = await place(id, bytes)).stream, { signal: stop.signal,
      ready: async (x) => { bytes = x.bytes; idle = true; try { await room?.(bytes); } catch (e) { throw Object.assign(e, { room: true }); } finally { idle = false; at = Date.now(); } progress?.(0, bytes); },
      progress: (f) => { at = Date.now(); if (f - last >= 0.002) { last = f; progress?.(f, bytes); } } });
    work.catch(() => {});
    await Promise.race([work, new Promise((_, fail) => stop.signal.addEventListener('abort', () => fail(stop.signal.reason)))]);
    const made = await out.save();
    if (!made.size) throw new Error('nothing was made');
    out = null;
    return made;
  } catch (e) {
    if (!stop.signal.aborted) stop.abort(e);
    throw Object.assign(e instanceof Error ? e : new Error(String(e)), { hid: hid || document.hidden });
  } finally {
    clearInterval(t); document.removeEventListener('visibilitychange', seen); signal?.removeEventListener('abort', cancel);
    if (out) await out.drop();
  }
}

/** The smaller version, made now or kept from before. `room(bytes)` is asked before the work: it throws if the computer
 *  has no room. `progress(f, bytes)`: 0-1, and about how big it will be. Throws when it was cancelled, or refused by `room`. */
export async function prepare(file, { signal, room, progress } = {}) {
  const why = await whyNot();
  if (why) return { note: why };
  const who = await identity(file), stem = file.name.replace(/\.[^.]*$/, '') || 'video';
  const done = (made) => ({ file: made, name: `${stem}.mp4`, prepared: { version: 'fast', ...who } });
  const before = await kept(who.id);
  if (before) { await room?.(before.size); return done(before); }
  for (let n = 1; ; n++) {
    try { return done(await go(file, who.id, { signal, room, progress })); } catch (e) {
      if (signal?.aborted || e.room) throw e;
      if (e.hid && !e.why && n < TRIES) { await visible(); if (signal?.aborted) throw e; continue; }  // the phone took the decoder away: again
      console.info('the Fast version could not be made:', e);
      return { note: NOTES[e.why] || "This device couldn't make the video smaller." };
    }
  }
}
