// Sending a video to the computer, for every place that uploads one: in pieces, going on from the last
// byte the computer has when the connection drops, the phone locks or the page is opened again. The
// server's side, and what the requests mean, is in uploads.py.
//
//   await uploadNewScan(name, file, { created, progress, waiting })   a new scan from a video file
//   await uploadVideo(name, file, { replace, add, instead, progress, waiting })   into a scan: starts, or continues
//   stoppedText(upload), sameVideo(upload)                            an unfinished one, in words
//
// `progress(f)`: how much the computer has, 0-1. `waiting(on)`: the connection is lost, and it tries again
// by itself. An error means that it stopped: with `refused` if the server said why, `code` 'taken' if another
// page went on with it, `unreadable` if the browser lost the file. Calling uploadVideo again continues.

const enc = encodeURIComponent;
// The computer keeps every byte that arrives, so a big piece loses nothing when it is cut; small ones only
// add a round trip or two each. Measured (#70) with 500 MB: as fast as one request on this computer, 4% slower at
// 60 MB/s with 30 ms of latency (8 MB: 42%), and less on a phone's slower connection.
const PIECE = 64 * 1024 * 1024;
const SAMPLES = 12, SAMPLE = 16384;          // as in uploads.py
// A network that is gone can go unnoticed for minutes, so a request is given up after this many ms: without anything
// sent (STALL), or while asking where the upload is (WHERE). Asking again is safe: the computer answers the same.
const STALL = 30000, WHERE = 15000, ANSWER = 120000;
const PATIENCE = 15 * 60000;                 // ms of pauses with nothing sent before it stops: Try again continues
const lost = (e) => !e.refused && !e.unreadable;

// ---------------------------------------------------------------- while something is being sent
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
async function ask(path, body, again = false) {  // again: whoever asks tries again by itself
  const stop = new AbortController(), gone = () => stop.abort(), from = Date.now();
  const t = setTimeout(gone, again ? WHERE : ANSWER), look = () => { if (Date.now() - from > 3000) gone(); };
  if (again) { wakers.add(look); addEventListener('offline', gone); }
  try {
    const r = await fetch(path, { method: 'POST', body: JSON.stringify(body), signal: stop.signal });
    return answer(r.status, await r.text());
  } finally { clearTimeout(t); wakers.delete(look); removeEventListener('offline', gone); }
}
function put(path, piece, moved) {
  return new Promise((ok, fail) => {
    const xhr = new XMLHttpRequest();
    let at = Date.now(), all = false;
    const end = (fn) => { clearInterval(t); wakers.delete(look); removeEventListener('offline', gone); fn(); };
    const gone = () => xhr.abort();  // said at once, not after the wait for an answer
    const stuck = (ms) => { if (Date.now() - at > ms) xhr.abort(); };
    const look = () => { if (!all) stuck(3000); };
    const t = setInterval(() => stuck(STALL), 1000);
    wakers.add(look); addEventListener('offline', gone);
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
async function describe(file) {
  const n = file.size, bits = n <= SAMPLES * SAMPLE ? [file]
    : Array.from({ length: SAMPLES }, (_, i) => { const a = Math.floor((n - SAMPLE) * i / (SAMPLES - 1)); return file.slice(a, a + SAMPLE); });
  const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('');
  return { key, name: file.name, size: n, sample: n ? await base64(new Blob(bits)) : '' };
}

// ---------------------------------------------------------------- sending
/** `first()` starts or continues the upload; then the pieces, for as long as it takes. */
async function send(name, file, key, first, { progress, waiting }) {
  const url = `/api/workspaces/${enc(name)}/upload`;
  let at = null, sure = false, paused = 0, pause = 1000, waits = false;  // sure: `at` is what the computer has
  const wait = (on) => { if (waits !== on) { waits = on; waiting?.(on); } };
  sending++;
  try {
    for (;;) {
      let moved = false;
      try {
        if (!sure) {
          const r = await (at == null ? first() : ask(url, { key }, true));
          if (r.done) { progress?.(1); return; }
          at = r.offset; sure = true;
        }
        wait(false); progress?.(at / file.size);
        const r = await put(`${url}?key=${key}&offset=${at}`, file.slice(at, at + PIECE), (n) => {
          moved = true; wait(false); progress?.(Math.min(1, (at + n) / file.size));
        });
        at = r.offset; paused = 0; pause = 1000;
        if (r.done) { progress?.(1); return; }
      } catch (e) {
        sure = false;
        if (e.refused && e.code !== 'offset') throw e;
        if (at != null) await file.slice(at, at + 1).arrayBuffer().catch(() => { throw unreadable(); });
        if (moved) { paused = 0; pause = 1000; }
        if (paused >= PATIENCE) throw new Error('The connection was lost, and did not come back.');
        wait(true);
        if (await rest(pause)) { paused = 0; pause = 1000; } else { paused += pause; pause = Math.min(30000, pause * 2); }
      }
    }
  } finally { sending--; wait(false); }
}

/** A video file into a scan. The same video as an upload that stopped there continues it; another one is refused
 *  (code 'other') unless `instead` is that upload's id. `replace`: the scan has a video already, and that is fine.
 *  `add`: beside the videos it has (web/videos.py).
 *  `then()`: the run that the computer starts by itself once the video is there ({ stages, options, check }), or nothing. */
export async function uploadVideo(name, file, { replace = false, add = false, instead, then, ...say } = {}) {
  const what = await describe(file);
  await send(name, file, what.key, () => ask(`/api/workspaces/${enc(name)}/upload`, { ...what, replace, add, instead, then: then?.() }, true), say);
}

/** A new scan from a video file: made together with its upload, so one that is refused creates nothing.
 *  `created()` runs once the scan exists. */
export async function uploadNewScan(name, file, { created, then, ...say } = {}) {
  await checkUpload(file);
  const what = await describe(file);
  let r;
  for (let pause = 1000; !r; pause *= 2) {  // the same key: asking again is answered as the first time
    try { r = await ask('/api/workspaces', { name, upload: { ...what, then: then?.() } }, true); } catch (e) {
      if (!lost(e) || pause > 4000) throw e.refused ? e : new Error('The connection was lost before anything was sent.');
      await rest(pause);
    }
  }
  created?.();
  let known = r;
  await send(name, file, what.key, async () => { const k = known; known = null; return k || ask(`/api/workspaces/${enc(name)}/upload`, { key: what.key }, true); }, say);
}

/** Ask the server whether a video would fit, before anything is sent (or asked): throws with the numbers if not. */
export async function checkUpload(file, scan = null) {
  const r = await fetch(`/api/upload-check?size=${file.size}${scan ? '&scan=' + enc(scan) : ''}`).then(async (a) => answer(a.status, await a.text()))
    .catch((e) => { throw e.refused ? e : new Error('The connection was lost before anything was sent.'); });
  if (!r.ok) throw Object.assign(new Error(r.error), { refused: true });
}

/** All the bytes of a stopped upload are there: only the end of it is missing (a run was using the scan). */
export const finishUpload = (name, up) => ask(`/api/workspaces/${enc(name)}/upload`, { id: up.id });
export const discardUpload = (name, up) => ask(`/api/workspaces/${enc(name)}/upload/discard`, { id: up.id });

// ---------------------------------------------------------------- an unfinished upload, in words
export const size = (b) => (b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? (b / 1e6).toFixed(0) + ' MB' : b >= 1e3 ? (b / 1e3).toFixed(0) + ' kB' : b + ' bytes');
const percent = (up) => Math.floor(100 * up.offset / up.size);
export const stoppedText = (up) => `${up.active ? 'Uploading' : 'Upload stopped at'} ${percent(up)}%`;
export const isWhole = (up) => up.offset === up.size;
export const sameVideo = (up) => `${up.name} (${size(up.size)})`;
export const keptUntil = (up) => { const d = Math.ceil((up.until * 1000 - Date.now()) / 86400000); return d > 1 ? `${d} days` : d === 1 ? '1 day' : 'a few hours'; };
export const removedText = (r) => `The upload of ${r.name} was never finished, so what had arrived was removed.`;
