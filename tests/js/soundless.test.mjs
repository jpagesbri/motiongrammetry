// The sound left out of an uploaded video (static/soundless.js): only the sound's bytes change, to zeros, and any file
// that is unusual in some way goes as it is.
import test from 'node:test';
import assert from 'node:assert/strict';
import { withoutSound, soundParts } from '../../src/motiongrammetry/web/static/soundless.js';

const u32 = (...n) => Buffer.concat(n.map((x) => { const b = Buffer.alloc(4); b.writeUInt32BE(x); return b; }));
const box = (type, ...parts) => { const b = Buffer.concat(parts); return Buffer.concat([u32(b.length + 8), Buffer.from(type), b]); };
const PICTURE = 0x50, SOUND = 0x53;

/** An MP4 with two chunks of pictures and two of sound, in turns. `change` alters its parts. */
function movie(change = {}) {
  const o = { sizes: { vide: [30, 20, 25], soun: [5, 6, 7, 8] }, stsc: { vide: [[1, 2, 1], [2, 1, 1]], soun: [[1, 2, 1]] }, order: ['vide', 'soun', 'vide', 'soun'],
    shift: 0, top: [], inTrak: [], inMoov: [], entry: 'mp4a', self: 1, same: 0, wide: false, first: false, sound: true, ...change };
  const per = (k, c) => o.stsc[k].findLast(([from]) => from <= c)[1];
  const ftyp = box('ftyp', Buffer.from('isom'), u32(0));
  const layout = (start) => {
    const at = { vide: [], soun: [] }, n = { vide: 0, soun: 0 }, data = [];
    let pos = start;
    for (const k of o.order) {
      at[k].push(pos);
      const count = per(k, at[k].length), bytes = o.sizes[k].slice(n[k], n[k] + count).reduce((a, b) => a + b, 0);
      n[k] += count; data.push(Buffer.alloc(bytes, k === 'vide' ? PICTURE : SOUND)); pos += bytes;
    }
    return { at, data: Buffer.concat(data) };
  };
  const trak = (k, at) => box('trak', box('tkhd', u32(0)), ...(k === 'soun' ? o.inTrak : []), box('mdia', box('mdhd', u32(0)), box('hdlr', u32(0, 0), Buffer.from(k), u32(0, 0, 0)),
    box('minf', box('dinf', box('dref', u32(0, 1), box('url ', u32(o.self)))), box('stbl', box('stsd', u32(0, 1), box(k === 'vide' ? 'avc1' : o.entry, u32(0, 1))), box('stts', u32(0, 0)),
      box('stsc', u32(0, o.stsc[k].length, ...o.stsc[k].flat())), k === 'soun' && o.same ? box('stsz', u32(0, o.same, o.sizes[k].length)) : box('stsz', u32(0, 0, o.sizes[k].length, ...o.sizes[k])),
      o.wide ? box('co64', u32(0, at.length, ...at.flatMap((x) => [0, x]))) : box('stco', u32(0, at.length, ...at))))));
  const moov = (at) => box('moov', box('mvhd', u32(0)), trak('vide', at.vide), ...(o.sound ? [trak('soun', at.soun.map((x) => x + o.shift))] : []), ...o.inMoov);
  const size = moov(layout(0).at).length, start = ftyp.length + (o.first ? size : 0) + 8, { at, data } = layout(start);
  return Buffer.concat(o.first ? [ftyp, moov(at), box('mdat', data), ...o.top] : [ftyp, box('mdat', data), moov(at), ...o.top]);
}
const bytes = async (blob) => Buffer.from(await blob.arrayBuffer());

for (const [what, change] of Object.entries({ 'tables at the end': {}, 'tables first': { first: true }, '64-bit places': { wide: true }, 'a free box after it': { top: [box('free', u32(1, 2))] } })) {
  test(`only the sound becomes zeros: ${what}`, async () => {
    const before = movie(change), { file, silent } = await withoutSound(new Blob([before], { type: 'video/mp4' })), after = await bytes(file);
    assert.equal(silent, true);
    assert.equal(file.type, 'video/mp4');
    const data = before.indexOf('mdat') + 4, sound = (b) => b.subarray(data, data + 101).filter((x) => x === SOUND).length;
    assert.equal(sound(before), 26); assert.equal(sound(after), 0);
    assert.equal(after.length, before.length);
    for (let i = 0; i < before.length; i++) assert.equal(after[i], i >= data && i < data + 101 && before[i] === SOUND ? 0 : before[i]);
    assert.deepEqual(await bytes((await withoutSound(new Blob([before]))).file), after);  // the same each time: an upload can go on
  });
}

const WHY = {
  'empty': /plain MP4/,
  'cut short': /longer than the file/,
  'in fragments': /box mvex/,
  'with a fragment': /box moof/,
  'an unknown box at the top': /box abcd/,
  'an unknown box in a track': /box abcd in trak/,
  'encrypted': /encrypted/,
  'data in another file': /another file/,
  'sound of one size': /one size/,
  'sound over the pictures': /same bytes/,
  'sound outside its box': /outside/,
  'more samples in the chunks than there are': /more samples/,
  'fewer samples in the chunks than there are': /fewer samples/,
};
const cut = movie().subarray(0, -3);
for (const [what, data] of Object.entries({
  'not a video': Buffer.from('not really a video'.repeat(100)), 'empty': Buffer.alloc(0), 'cut short': cut,
  'no sound': movie({ sound: false, order: ['vide', 'vide'] }),
  'in fragments': movie({ inMoov: [box('mvex', u32(0))] }), 'with a fragment': movie({ top: [box('moof', u32(0))] }),
  'an unknown box at the top': movie({ top: [box('abcd', u32(0))] }), 'an unknown box in a track': movie({ inTrak: [box('abcd', u32(0))] }),
  'encrypted': movie({ entry: 'enca' }), 'data in another file': movie({ self: 0 }), 'sound of one size': movie({ same: 5 }),
  'sound over the pictures': movie({ shift: -10 }), 'sound outside its box': movie({ shift: 5000 }),
  'more samples in the chunks than there are': movie({ sizes: { vide: [30, 20, 25], soun: [5, 6, 7] } }),
  'fewer samples in the chunks than there are': movie({ stsc: { vide: [[1, 2, 1], [2, 1, 1]], soun: [[1, 1, 1]] } }),
})) test(`goes as it is: ${what}`, async () => {
  const file = new Blob([data]), made = await withoutSound(file);
  assert.equal(made.silent, false);
  assert.equal(made.file, file);
  if (WHY[what]) await assert.rejects(soundParts(file), WHY[what]);  // for this reason, not for another fault of the test's file
});
