// A video file without its sound, for the uploads (upload.js): the app never uses the sound. Nothing is written or
// encoded: in an MP4 or MOV, the tables say which bytes are sound, and the file that is sent is made of the original's
// pieces with zeros in their place. So it has the same size, the same bytes each time (an upload can go on), and the
// pictures are untouched.
//
//   const { file, silent } = await withoutSound(original);   silent: false: it is the original, sound and all
//
// It never risks the picture: it reads only files whose every part it knows. Anything else (fragmented, encrypted, a box
// it doesn't know, a table that doesn't add up, sound and pictures in the same bytes) goes as it is.

const MOST_TABLES = 64 * 1024 * 1024, MOST_PIECES = 20000;  // of the moov box; of the file that is sent
const TOP = new Set(['ftyp', 'moov', 'mdat', 'free', 'skip', 'wide']);
const IN = {  // the boxes that may be in each one
  moov: ['mvhd', 'trak', 'udta', 'meta', 'iods', 'free', 'skip'],
  trak: ['tkhd', 'mdia', 'edts', 'tref', 'udta', 'meta', 'tapt', 'load', 'free', 'skip'],
  mdia: ['mdhd', 'hdlr', 'minf', 'elng', 'free', 'skip'],
  minf: ['vmhd', 'smhd', 'nmhd', 'gmhd', 'sthd', 'hdlr', 'dinf', 'stbl', 'free', 'skip'],
  dinf: ['dref'],
  stbl: ['stsd', 'stts', 'ctts', 'cslg', 'stss', 'stps', 'sdtp', 'sgpd', 'sbgp', 'stsc', 'stsz', 'stco', 'co64', 'free', 'skip'],
};
const odd = (why) => { throw new Error(why); };
const word = (v, at) => String.fromCharCode(v.getUint8(at), v.getUint8(at + 1), v.getUint8(at + 2), v.getUint8(at + 3));
const long = (v, at) => { const n = v.getUint32(at) * 2 ** 32 + v.getUint32(at + 4); return Number.isSafeInteger(n) ? n : odd('a number too big'); };
const view = async (file, from, to) => new DataView(await file.slice(from, to).arrayBuffer());

/** The boxes at the top of the file: { type, from, to } of what each holds. */
async function topBoxes(file) {
  const out = [];
  for (let at = 0; at < file.size;) {
    const v = await view(file, at, at + 16);
    if (v.byteLength < 8 || out.length > 200) odd('no boxes');
    let size = v.getUint32(0), head = 8;
    const type = word(v, 4);
    if (!TOP.has(type)) odd(`a box ${type}`);
    if (size === 1) { if (v.byteLength < 16) odd('cut'); size = long(v, 8); head = 16; } else if (size === 0) size = file.size - at;
    if (size < head || at + size > file.size) odd('a box longer than the file');
    out.push({ type, from: at + head, to: at + size });
    at += size;
  }
  return out;
}
/** The boxes in `box`, all of them known. */
function boxes(v, box) {
  const out = [];
  for (let at = box.from; at < box.to;) {
    if (at + 8 > box.to) odd('a box cut short');
    const size = v.getUint32(at), type = word(v, at + 4);
    if (size < 8 || at + size > box.to || !IN[box.type].includes(type)) odd(`a box ${type} in ${box.type}`);
    out.push({ type, from: at + 8, to: at + size });
    at += size;
  }
  return out;
}
const one = (v, box, ...types) => { const l = boxes(v, box).filter((b) => types.includes(b.type)); return l.length === 1 ? l[0] : odd(`${l.length} of ${types}`); };
/** A table's rows: `n` numbers of `bytes` bytes that follow `at`, all of them inside the box. */
const rows = (box, at, n, bytes) => (at + n * bytes <= box.to ? n : odd('a table cut short'));

/** A track: whether it is sound, and where its bytes are: [from, to] of each chunk. */
function track(v, trak) {
  const mdia = one(v, trak, 'mdia'), hdlr = one(v, mdia, 'hdlr'), minf = one(v, mdia, 'minf'), stbl = one(v, minf, 'stbl');
  const kind = word(v, hdlr.from + 8), dref = one(v, one(v, minf, 'dinf'), 'dref');
  for (let i = 0, at = dref.from + 8, n = v.getUint32(dref.from + 4); i < n; i++) {
    if (at + 12 > dref.to || !(v.getUint32(at + 8) & 1)) odd('its data is in another file');
    at += Math.max(12, v.getUint32(at));
  }
  const stsd = one(v, stbl, 'stsd');
  for (let i = 0, at = stsd.from + 8, n = v.getUint32(stsd.from + 4); i < n; i++) {
    if (at + 8 > stsd.to || v.getUint32(at) < 8) odd('a table cut short');
    if (/^enc|^drm/.test(word(v, at + 4))) odd('encrypted');
    at += v.getUint32(at);
  }
  const stsz = one(v, stbl, 'stsz'), stsc = one(v, stbl, 'stsc'), stco = one(v, stbl, 'stco', 'co64'), wide = stco.type === 'co64';
  const same = v.getUint32(stsz.from + 4), samples = v.getUint32(stsz.from + 8), chunks = rows(stco, stco.from + 8, v.getUint32(stco.from + 4), wide ? 8 : 4);
  if (same && kind === 'soun') odd('sound of one size: old files mean something else by it');
  if (!same) rows(stsz, stsz.from + 12, samples, 4);
  const runs = rows(stsc, stsc.from + 8, v.getUint32(stsc.from + 4), 12), first = (r) => v.getUint32(stsc.from + 8 + 12 * r);
  if (chunks && (!runs || first(0) !== 1)) odd('chunks without samples');
  const parts = [];
  let k = 0;
  for (let c = 0, r = 0; c < chunks; c++) {
    while (r + 1 < runs && first(r + 1) <= c + 1) r++;
    const n = v.getUint32(stsc.from + 12 + 12 * r), from = wide ? long(v, stco.from + 8 + 8 * c) : v.getUint32(stco.from + 8 + 4 * c);
    if (k + n > samples) odd('more samples than there are');
    let bytes = 0;
    if (same) { bytes = n * same; k += n; } else for (const end = k + n; k < end; k++) bytes += v.getUint32(stsz.from + 12 + 4 * k);
    if (bytes) parts.push([from, from + bytes]);
  }
  if (k !== samples) odd('fewer samples than there are');
  return { kind, parts };
}

/** Where the sound is: [from, to], in order, joined where they touch. Throws if anything about the file is unusual. */
export async function soundParts(file) {
  const top = await topBoxes(file), moov = top.filter((b) => b.type === 'moov'), data = top.filter((b) => b.type === 'mdat');
  if (top[0]?.type !== 'ftyp' || moov.length !== 1 || !data.length) odd('not a plain MP4 or MOV');
  if (moov[0].to - moov[0].from > MOST_TABLES) odd('tables too big');
  const v = await view(file, moov[0].from, moov[0].to), all = { type: 'moov', from: 0, to: v.byteLength };
  const tracks = boxes(v, all).filter((b) => b.type === 'trak').map((b) => track(v, b));
  if (!tracks.some((t) => t.kind === 'vide' && t.parts.length)) odd('no pictures');
  const parts = tracks.flatMap((t) => t.parts.map(([from, to]) => ({ from, to, sound: t.kind === 'soun' }))).sort((a, b) => a.from - b.from);
  const out = [];
  let end = 0, d = 0;
  for (const p of parts) {
    if (p.from < end) odd('two tracks in the same bytes');
    end = p.to;
    while (d < data.length && data[d].to < p.to) d++;
    if (d === data.length || p.from < data[d].from) odd('data outside its box');
    if (!p.sound) continue;
    const last = out[out.length - 1];
    if (last && last[1] === p.from) last[1] = p.to; else out.push([p.from, p.to]);
  }
  return out;
}

/** The file with zeros where its sound is, or the file itself. */
export async function withoutSound(file) {
  try {
    const parts = await soundParts(file);
    if (!parts.length || 2 * parts.length > MOST_PIECES) return { file, silent: false };
    const zeros = new Blob([new Uint8Array(parts.reduce((m, [a, b]) => Math.max(m, b - a), 0))]), pieces = [];
    let at = 0;
    for (const [a, b] of parts) { if (a > at) pieces.push(file.slice(at, a)); pieces.push(zeros.slice(0, b - a)); at = b; }
    if (at < file.size) pieces.push(file.slice(at));
    const made = new Blob(pieces, { type: file.type });
    return made.size === file.size ? { file: made, silent: true } : { file, silent: false };
  } catch { return { file, silent: false }; }
}
