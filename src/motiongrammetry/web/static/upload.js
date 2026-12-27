// Sending a video to the computer, for every place that uploads one: in pieces, going on from the last
// byte the computer has when the connection drops, the phone locks or the page is opened again. The
// server's side, and what the requests mean, is in uploads.py.
//
//   await uploadNewScan(name, file, { fast, signal, created, ...say })   a new scan from a video file
//   await uploadVideo(name, file, { fast, signal, replace, add, instead, up, ...say })   into a scan: starts, or continues
//   stoppedText(upload), sameVideo(upload)                            an unfinished one, in words
//
// `say` is what the page shows: `progress(f)`: how much the computer has, 0-1. `waiting(on)`: the connection is lost, and
// it tries again by itself. `preparing(f, bytes)`: the video is being made smaller, to about that many bytes.
// `sends({ size, fast, silent, note })`: what is going to be sent, just before it is. `following` puts them together.
// An error means that it stopped: with `refused` if the server said why, `code` 'taken' if another page went on with it,
// `unreadable` if the browser lost the file, `cancelled` if `signal` ended it (`scanGone`: the scan went with it;
// `left`: the computer could not be told, so what had arrived is there). Calling uploadVideo again continues.
//
// What is sent: the original, without its sound where that is safe (soundless.js), or with `fast` a smaller version
// made here first (prepare.js). When that can't be, the original goes, and `note` says why.

import { prepare, isOriginal, forget, sampleOf, size, FAST_NAME } from '/prepare.js';
import { withoutSound } from '/soundless.js';
export { size };

const enc = encodeURIComponent;
// The computer keeps every byte that arrives, so a big piece loses nothing when it is cut; small ones only
// add a round trip or two each. Measured (#70) with 500 MB: as fast as one request on this computer, 4% slower at
// 60 MB/s with 30 ms of latency (8 MB: 42%), and less on a phone's slower connection.
const PIECE = 64 * 1024 * 1024;
// A network that is gone can go unnoticed for minutes, so a request is given up after this many ms: without anything
// sent (STALL), or while asking where the upload is (WHERE). Asking again is safe: the computer answers the same.
const STALL = 30000, WHERE = 15000, ANSWER = 120000;
const PATIENCE = 15 * 60000;                 // ms of pauses with nothing sent before it stops: Try again continues
const lost = (e) => !e.refused && !e.unreadable && !e.cancelled;

// ---------------------------------------------------------------- while something is being prepared or sent
let sending = 0;
addEventListener('beforeunload', (e) => { if (sending) { e.preventDefault(); e.returnValue = ''; } });

/** The phone is back online, or the page visible again: now is the time to try. */
const wakers = new Set();
const wake = () => { if (!document.hidden) for (const fn of [...wakers]) fn(); };
addEventListener('online', wake);
document.addEventListener('visibilitychange', wake);
const rest = (ms) => new Promise((ok) => {  // true: woken before the time
  const done = (woken) => { clearTimeout(t); wakers.delete(up); ok(woken); }, up = () => done(true), t = setTimeout(() => done(false), ms);
  wakers.add(up);
});

// ---------------------------------------------------------------- requests
/** What the server answered, or why not. A proxy on the way that can't reach the app (502-504) is a lost connection. */
function answer(status, text) {
  let body = null; try { body = JSON.parse(text); } catch { /* not the app's */ }
  if (status >= 200 && status < 300 && body) return body;
  if (!status || (status >= 502 && status <= 504)) throw new Error('the connection was lost');
  throw Object.assign(new Error(status === 404 && !body?.code ? 'the scan is not on the computer any more' : body?.error || `the computer answered ${status}`),
    { refused: true, code: body?.code, offset: body?.offset, upload: body?.upload });
}
async function ask(path, body, again = false, signal = null) {  // again: whoever asks tries again by itself
  const stop = new AbortController(), gone = () => stop.abort(), from = Date.now();
  const t = setTimeout(gone, again ? WHERE : ANSWER), look = () => { if (Date.now() - from > 3000) gone(); };
  if (again) { wakers.add(look); addEventListener('offline', gone); }
  signal?.addEventListener('abort', gone);
  try {
    const r = await fetch(path, { method: 'POST', body: JSON.stringify(body), signal: stop.signal });
    return answer(r.status, await r.text());
  } finally { clearTimeout(t); wakers.delete(look); removeEventListener('offline', gone); signal?.removeEventListener('abort', gone); }
}
function put(path, piece, moved, signal) {
  return new Promise((ok, fail) => {
    const xhr = new XMLHttpRequest();
    let at = Date.now(), all = false;
    const end = (fn) => { clearInterval(t); wakers.delete(look); removeEventListener('offline', gone); signal?.removeEventListener('abort', gone); fn(); };
    const gone = () => xhr.abort();  // said at once, not after the wait for an answer
    const stuck = (ms) => { if (Date.now() - at > ms) xhr.abort(); };
    const look = () => { if (!all) stuck(3000); };
    const t = setInterval(() => stuck(STALL), 1000);
    wakers.add(look); addEventListener('offline', gone); signal?.addEventListener('abort', gone);
    xhr.open('PUT', path);
    xhr.upload.onprogress = (e) => { at = Date.now(); moved(e.loaded); };
    xhr.upload.onload = () => { at = Date.now(); all = true; };
    xhr.onload = () => end(() => { try { ok(answer(xhr.status, xhr.responseText)); } catch (e) { fail(e); } });
    xhr.onerror = xhr.onabort = () => end(() => fail(new Error('the connection was lost')));
    xhr.send(piece);
  });
}

// ---------------------------------------------------------------- the file
const unreadable = () => Object.assign(new Error('the browser can no longer read the video: choose it again to continue'), { unreadable: true });
const base64 = (blob) => new Promise((ok, fail) => {
  const r = new FileReader();
  r.onload = () => ok(r.result.slice(r.result.indexOf(',') + 1)); r.onerror = () => fail(unreadable());
  r.readAsDataURL(blob);
});
/** What tells this video from another one: its name, its size and bits from all over it. */
async function describe(file, name) {
  const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('');
  return { key, name, size: file.size, sample: file.size ? await base64(sampleOf(file)) : '' };
}

/** What goes to the computer for this video: { file, what, prepared, original }. A smaller one is made first, if asked for. */
async function pack(original, { fast, signal, scan = null, preparing, sends }) {
  let made = null, note = null;
  if (fast) {
    made = await prepare(original, { signal, progress: preparing, room: (bytes) => checkUpload({ size: bytes }, scan) });
    if (made.note) { note = `${made.note} The original is sent instead.`; made = null; await checkUpload(original, scan); }
  }
  const plain = made ? { file: made.file, silent: true } : await withoutSound(original);
  const what = await describe(plain.file, made ? made.name : original.name);
  if (made) what.prepared = made.prepared;
  sends?.({ size: plain.file.size, fast: !!made, silent: plain.silent, note });
  return { file: plain.file, what, original };
}

// ---------------------------------------------------------------- sending
const cancelled = (more) => Object.assign(new Error('Cancelled.'), { cancelled: true, ...more });
/** `first()` starts or continues the upload of `job.file`; then the pieces, for as long as it takes. */
async function send(name, job, first, { progress, waiting, signal }) {
  const url = `/api/workspaces/${enc(name)}/upload`, key = job.what.key;
  let at = null, sure = false, paused = 0, pause = 1000, waits = false;  // sure: `at` is what the computer has
  const wait = (on) => { if (waits !== on) { waits = on; waiting?.(on); } };
  try {
    for (;;) {
      let moved = false;
      try {
        if (!sure) {
          const r = await (at == null ? first() : ask(url, { key }, true, signal));
          job.id = r.id || job.id;
          if (r.done) { progress?.(1); return; }
          at = r.offset; sure = true;
        }
        if (signal?.aborted) return await discardNow(name, job, key);
        wait(false); progress?.(at / job.file.size);
        const r = await put(`${url}?key=${key}&offset=${at}`, job.file.slice(at, at + PIECE), (n) => {
          moved = true; wait(false); progress?.(Math.min(1, (at + n) / job.file.size));
        }, signal);
        at = r.offset; paused = 0; pause = 1000;
        if (r.done) { progress?.(1); return; }
      } catch (e) {
        if (e.cancelled) throw e;
        if (signal?.aborted) return await discardNow(name, job, key);
        sure = false;
        if (e.refused && e.code !== 'offset') throw e;
        if (at != null) await job.file.slice(at, at + 1).arrayBuffer().catch(() => { throw unreadable(); });
        if (moved) { paused = 0; pause = 1000; }
        if (paused >= PATIENCE) throw new Error('The connection was lost, and did not come back.');
        wait(true);
        if (await rest(pause)) { paused = 0; pause = 1000; } else { paused += pause; pause = Math.min(30000, pause * 2); }
      }
    }
  } finally { wait(false); }
}
/** You cancelled it: what has arrived goes, and the scan if it was made for it. Returns if it was too late: all of it is there. */
async function discardNow(name, job, key) {
  const url = `/api/workspaces/${enc(name)}/upload`;
  try {
    if (!job.id) job.id = (await ask(url, { key }, true)).id;  // the answer that had it was lost
    if (job.id) {
      const r = await ask(`${url}/discard`, { id: job.id }, true);
      await finished(job);
      throw cancelled({ scanGone: r.scan_deleted });
    }
  } catch (e) {
    if (e.cancelled) throw e;
    if (e.code !== 'gone') throw cancelled({ left: true });
    if ((await ask(url, { key }, true).catch(() => null))?.done) return;
    await finished(job);
    throw cancelled();
  }
}
/** While `work` goes on, the page asks before it closes, and rests can be cut short by cancelling. */
async function busy(signal, work) {
  const wakeUp = () => { for (const fn of [...wakers]) fn(); };
  sending++; signal?.addEventListener('abort', wakeUp);
  try { return await work(); } catch (e) { throw signal?.aborted && !e.cancelled ? cancelled() : e; } finally { sending--; signal?.removeEventListener('abort', wakeUp); }
}
/** No upload goes on with its smaller file any more. */
const finished = (job) => (job.what.prepared ? forget(job.what.prepared.id) : null);

/** A video file into a scan. The same video as an upload that stopped there continues it; another one is refused
 *  (code 'other') unless `instead` is that upload's id. `replace`: the scan has a video already, and that is fine.
 *  `add`: beside the videos it has (web/videos.py). `up`: the upload that stopped there, as far as the page knows.
 *  `then()`: the run that the computer starts by itself once the video is there ({ stages, options, check }), or nothing. */
export const uploadVideo = (name, original, { replace = false, add = false, instead, then, fast = false, up = null, signal, ...say } = {}) => busy(signal, async () => {
  if (fast && up && !instead && !(await isOriginal(up.prepared, original))) throw other(up);  // said before a minute is spent on it
  const job = await pack(original, { fast, signal, scan: name, ...say });
  const start = (more) => ask(`/api/workspaces/${enc(name)}/upload`, { ...job.what, replace, add, instead, then: then?.(), ...more }, true, signal);
  await send(name, job, async () => {
    try { return await start(); } catch (e) {
      if (e.code !== 'other') throw e;
      // The same video, whose smaller version was made again, or can't be any more: it starts over, for what the first was.
      if (e.upload?.prepared && await isOriginal(e.upload.prepared, original)) return start({ instead: e.upload.id, restart: true });
      if (job.file === original || job.what.prepared) throw e;
      const whole = await describe(original, original.name);  // begun before the sound was left out
      const was = job.what; job.what = { ...whole, key: was.key };
      try { const r = await start(); job.file = original; say.sends?.({ size: original.size, fast: false, silent: false, note: null }); return r; } catch (x) { job.what = was; throw x; }
    }
  }, { ...say, signal });
  await finished(job);
});
const other = (up) => Object.assign(new Error(`This is not the video whose upload stopped here: that one is ${sameVideo(up)}.`), { refused: true, code: 'other', upload: up });

/** A new scan from a video file: made together with its upload, so one that is refused creates nothing, and neither does
 *  one that is still being made smaller. `created()` runs once the scan exists. */
export const uploadNewScan = (name, original, { created, then, fast = false, signal, ...say } = {}) => busy(signal, async () => {
  if (!fast) await checkUpload(original);
  const job = await pack(original, { fast, signal, ...say });
  let r;
  for (let pause = 1000; !r; pause *= 2) {  // the same key: asking again is answered as the first time
    if (signal?.aborted) throw cancelled();
    try { r = await ask('/api/workspaces', { name, upload: { ...job.what, then: then?.() } }, true); } catch (e) {
      if (!lost(e) || pause > 4000) throw e.refused ? e : new Error('The connection was lost before anything was sent.');
      await rest(pause);
    }
  }
  created?.();
  let known = r;
  await send(name, job, async () => { const k = known; known = null; return k || ask(`/api/workspaces/${enc(name)}/upload`, { key: job.what.key }, true, signal); }, { ...say, signal });
  await finished(job);
});

/** An upload as a page shows it: `s` is how it is now, the rest are its callbacks; `show(s)` runs at each change. */
export function following(show) {
  const s = { phase: 'sending', f: 0, waiting: false, bytes: 0, info: null }, set = (more) => { Object.assign(s, more); show(s); };
  return { s, preparing: (f, bytes) => set({ phase: 'preparing', f, bytes }), sends: (info) => set({ phase: 'sending', f: 0, info }), progress: (f) => set({ f }), waiting: (waiting) => set({ waiting }) };
}
export const KEEP_OPEN = 'Keep this page open until the upload ends.';
/** What a wide page says under the bar. `file`: the original. */
export const followText = (s, file) => (s.phase === 'preparing' ? `Making the video smaller: ${smallerText(s.bytes, file)}. Keep this page open.`
  : [s.info?.note, s.waiting ? 'Waiting for the connection: it goes on by itself. Keep this page open.' : KEEP_OPEN, s.info?.silent && !s.info.fast ? NO_SOUND : ''].filter(Boolean).join(' '));
export const smallerText = (bytes, file) => `about ${size(bytes)} instead of ${size(file.size)}`;
export const NO_SOUND = 'Its sound is not sent.';

/** Ask the server whether a video would fit, before anything is sent (or asked): throws with the numbers if not. */
export async function checkUpload(file, scan = null) {
  const r = await fetch(`/api/upload-check?size=${file.size}${scan ? '&scan=' + enc(scan) : ''}`).then(async (a) => answer(a.status, await a.text()))
    .catch((e) => { throw e.refused ? e : new Error('The connection was lost before anything was sent.'); });
  if (!r.ok) throw Object.assign(new Error(r.error), { refused: true });
}

/** All the bytes of a stopped upload are there: only the end of it is missing (a run was using the scan). */
export const finishUpload = (name, up) => ask(`/api/workspaces/${enc(name)}/upload`, { id: up.id });
export async function discardUpload(name, up) {
  const r = await ask(`/api/workspaces/${enc(name)}/upload/discard`, { id: up.id });
  if (up.prepared) await forget(up.prepared.id);
  return r;
}

// ---------------------------------------------------------------- an unfinished upload, in words
const percent = (up) => Math.floor(100 * up.offset / up.size);
export const stoppedText = (up) => `${up.active ? 'Uploading' : 'Upload stopped at'} ${percent(up)}%`;
export const isWhole = (up) => up.offset === up.size;
export const sameVideo = (up) => (up.prepared ? `${up.prepared.name} (${FAST_NAME}, ${size(up.size)})` : `${up.name} (${size(up.size)})`);
export const keptUntil = (up) => { const d = Math.ceil((up.until * 1000 - Date.now()) / 86400000); return d > 1 ? `${d} days` : d === 1 ? '1 day' : 'a few hours'; };
export const removedText = (r) => `The upload of ${r.name} was never finished, so what had arrived was removed.`;
