// The Fast version of a video: smaller pictures, fewer of them, H.264 and no sound, made in the browser with its own
// decoder and encoder (WebCodecs) through Mediabunny (vendor/mediabunny). Only prepare.js loads it, when it is needed.
//
//   await makeSmaller(file, open, { signal, ready, progress })
//
// `ready({ seconds, bytes })` is awaited before the work starts: how long the video is and about how big the smaller one
// will be. `open()` gives the stream to write into. `progress(f)`: 0-1. It throws with `why` when this browser can't do
// it with this video ('codec', 'hdr'), or when there is nothing to gain ('small').
//
// The pictures keep their own times: some are left out where there are more than 30 a second, none is added or moved. The
// rotation a phone writes beside the pictures is drawn into them.

import { Input, Output, ALL_FORMATS, BlobSource, Mp4OutputFormat, StreamTarget, VideoSampleSink, VideoSampleSource, Quality } from '/vendor/mediabunny/mediabunny.min.mjs';

export const FAST = { side: 1280, rate: 30, bits: 5_000_000 };

const HDR = ['pq', 'hlg'];  // no way to check here that a phone turns these into the right plain colours, so they are left alone
const cannot = (why, text) => Object.assign(new Error(text), { why });

/** Which pictures stay, by their times in s: at most `rate` a second, spread as evenly as the original's allow. */
export function thinned(rate) {
  const step = 1 / rate, slack = step / 4;  // a phone's 30 a second come some ms early or late: none of those goes
  let due = null;
  return (t) => { if (due != null && t < due - slack) return false; due = Math.max(due ?? t, t - step / 2) + step; return true; };
}

export async function makeSmaller(file, open, { signal, ready, progress } = {}) {
  const input = new Input({ formats: ALL_FORMATS, source: new BlobSource(file) });
  let output = null;
  try {
    const video = await input.getPrimaryVideoTrack().catch(() => null);
    if (!video || !(await video.canDecode())) throw cannot('codec', 'this browser cannot read the video');
    if (await video.hasHighDynamicRange()) throw cannot('hdr', 'an HDR video');
    const seconds = await input.computeDuration(), bytes = Math.round(seconds * FAST.bits / 8);
    const w = await video.getDisplayWidth(), h = await video.getDisplayHeight(), k = Math.min(1, FAST.side / Math.max(w, h));
    const even = (x) => Math.max(2, 2 * Math.round(x * k / 2));
    if (bytes >= file.size) throw cannot('small', 'the video is as small already');
    await ready?.({ seconds, bytes });
    signal?.throwIfAborted();

    output = new Output({ format: new Mp4OutputFormat({ fastStart: false }), target: new StreamTarget(await open(), { chunked: true, chunkSize: 4 << 20 }) });
    const source = new VideoSampleSource({ codec: 'avc', quality: new Quality({ bitrate: FAST.bits }), keyFrameInterval: 2, sizeChangeBehavior: 'fill',
      transform: { width: even(w), height: even(h), force: true, alpha: 'discard' } });
    output.addVideoTrack(source);
    await output.start();
    const stays = thinned(FAST.rate);
    let any = false;
    for await (const sample of new VideoSampleSink(video).samples()) {
      try {
        signal?.throwIfAborted();
        if (HDR.includes(sample.colorSpace.transfer)) throw cannot('hdr', 'an HDR video');  // only its pictures say so
        const t = sample.timestamp;  // below 0: before the beginning, by the file's own edit list
        if (t >= 0 && stays(t)) { await source.add(sample); any = true; }
        progress?.(Math.max(0, Math.min(1, t / seconds)));
      } finally { sample.close(); }
    }
    if (!any) throw cannot('codec', 'no pictures came out of the video');
    source.close();
    await output.finalize();
    output = null;
    signal?.throwIfAborted();
  } finally {
    if (output) await output.cancel().catch(() => {});
    input.dispose?.();
  }
}
