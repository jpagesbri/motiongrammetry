"""Keyframe selection from a hand-held orbit video.

Taking every Nth frame wastes budget on the moments where the operator stops and
starves the fast parts of the orbit. Instead we:

1. sample the video at ``sample_fps`` and, on a downscaled grey copy, measure
   - sharpness: variance of the Laplacian (motion blur / defocus drops it sharply)
   - motion: median sparse optical-flow displacement against the previous sample,
     as a fraction of image width (a proxy for viewpoint change / parallax);
2. integrate motion into a cumulative "distance travelled" curve;
3. split that curve into ``num_frames`` equal-motion segments and keep the sharpest
   frame of each segment, dropping segments whose best frame is still blurry
   relative to its neighbourhood.

Pauses then collapse into a single segment, fast sweeps get more frames, and the
selected set is evenly spaced in viewpoint rather than in time.

A scan can have more than one video, each filling a side the others miss. The file names say which one a
keyframe comes from: ``frame_00012.jpg`` is the first video's, ``video02_00012.jpg`` the second's (:func:`video_of`),
so names in order are the videos one after the other, each in the order it was filmed.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

ANALYSIS_WIDTH = 480
FIRST = "frame"            # the first video's keyframes are frame_00000.jpg, ...
ADDED = "video{:02d}"      # the ones of the second: video02_00000.jpg, ...
ADDED_RE = re.compile(r"(video(\d\d))_\d+\.")
MOST_VIDEOS = 9            # of one scan
ADDED_LEAST = 30           # keyframes of an added video, however little it moves


def video_of(name: str) -> int:
    """Which of the scan's videos a keyframe is from, by its file name: 1 is the first."""
    m = ADDED_RE.match(name)
    return int(m[2]) if m else 1


def by_video(names: list[str]) -> dict[int, list[str]]:
    """The keyframes of each video, in order."""
    out: dict[int, list[str]] = {}
    for n in sorted(names):
        out.setdefault(video_of(n), []).append(n)
    return dict(sorted(out.items()))


@dataclass
class FrameStats:
    index: int  # frame index in the source video
    sharpness: float
    motion: float  # median flow vs. previous sample, fraction of width


def _sharpness(gray: np.ndarray) -> float:
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _motion(prev: np.ndarray, cur: np.ndarray) -> float:
    pts = cv2.goodFeaturesToTrack(prev, maxCorners=400, qualityLevel=0.01, minDistance=8)
    if pts is None or len(pts) < 10:
        # Texture-poor frame: fall back to global phase correlation.
        (dx, dy), _ = cv2.phaseCorrelate(prev.astype(np.float32), cur.astype(np.float32))
        return float(np.hypot(dx, dy)) / prev.shape[1]
    nxt, status, _ = cv2.calcOpticalFlowPyrLK(prev, cur, pts, None, winSize=(21, 21), maxLevel=3)
    ok = status.ravel() == 1
    if ok.sum() < 10:
        return 0.0
    disp = np.linalg.norm((nxt - pts).reshape(-1, 2)[ok], axis=1)
    return float(np.median(disp)) / prev.shape[1]


def analyze_video(video: Path, sample_fps: float = 10.0) -> tuple[list[FrameStats], float]:
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError(f"cannot open video {video}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, round(fps / sample_fps))
    stats: list[FrameStats] = []
    prev = None
    idx = 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        if idx % step == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            small = cv2.resize(frame, (ANALYSIS_WIDTH, round(h * ANALYSIS_WIDTH / w)), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            motion = _motion(prev, gray) if prev is not None else 0.0
            stats.append(FrameStats(idx, _sharpness(gray), motion))
            prev = gray
        idx += 1
    cap.release()
    if not stats:
        raise RuntimeError(f"no frames decoded from {video}")
    return stats, fps


def choose_keyframes(stats: list[FrameStats], num_frames: int, blur_reject: float = 0.35,
                     report: dict | None = None) -> list[FrameStats]:
    """Pick the sharpest frame in each of ``num_frames`` equal-motion segments.

    ``report`` (if given) receives the number of segments and of segments dropped as blurry.
    """
    if len(stats) <= num_frames:
        if report is not None:
            report.update(segments=len(stats), blur_rejected=0)
        return list(stats)
    motion = np.array([s.motion for s in stats])
    sharp = np.array([s.sharpness for s in stats])
    cum = np.cumsum(motion)
    total = cum[-1]
    if total <= 1e-9:
        # Static camera (e.g. turntable footage): fall back to uniform time spacing.
        bins = np.linspace(0, len(stats), num_frames + 1).astype(int)
        segments = [np.arange(a, b) for a, b in zip(bins[:-1], bins[1:]) if b > a]
    else:
        edges = np.linspace(0.0, total, num_frames + 1)
        seg_id = np.clip(np.searchsorted(edges, cum, side="right") - 1, 0, num_frames - 1)
        segments = [np.flatnonzero(seg_id == k) for k in range(num_frames)]
        segments = [s for s in segments if len(s)]

    # Local sharpness reference: lighting and texture change around an orbit, so a
    # global threshold would reject whole sides of the subject.
    win = max(5, len(stats) // 20)
    kernel = np.ones(win) / win
    local_ref = np.convolve(np.pad(sharp, win // 2, mode="edge"), kernel, mode="same")[win // 2 : win // 2 + len(sharp)]

    chosen: list[FrameStats] = []
    for seg in segments:
        # Among nearly-sharpest frames prefer the segment's motion-centre, so picks
        # from neighbouring segments don't bunch up at a shared boundary.
        good = seg[sharp[seg] >= 0.8 * sharp[seg].max()]
        centre = 0.5 * (cum[seg[0]] + cum[seg[-1]])
        best = good[np.argmin(np.abs(cum[good] - centre))]
        if sharp[best] < blur_reject * local_ref[best]:
            continue
        chosen.append(stats[best])
    if report is not None:
        report.update(segments=len(segments), blur_rejected=len(segments) - len(chosen))
    return chosen


def extract_keyframes(
    video: Path,
    out_dir: Path,
    num_frames: int = 150,
    sample_fps: float = 10.0,
    max_side: int = 2000,
    blur_reject: float = 0.35,
    number: int = 1,
    pace: float | None = None,
    replaces: list[Path] | None = None,
) -> dict:
    """Pick the keyframes of ``video`` and write them. ``number``: which of the scan's videos it is, for the file
    names. ``replaces``: the keyframes that go, all there are when not given. ``pace``: the picture widths moved from one keyframe
    to the next in the first video; an added one gets as many as keep that pace, up to ``num_frames``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = FIRST if number == 1 else ADDED.format(number)
    for old in out_dir.glob("*.jpg") if replaces is None else replaces:
        old.unlink(missing_ok=True)
    stats, fps = analyze_video(video, sample_fps)
    if pace:
        num_frames = min(num_frames, max(ADDED_LEAST, round(sum(s.motion for s in stats) / pace)))
    report: dict = {}
    chosen = choose_keyframes(stats, num_frames, blur_reject, report)
    if not chosen:
        raise RuntimeError("no usable keyframes (every candidate was rejected as blurry)")
    wanted = {s.index for s in chosen}
    log.info("analyzed %d samples, keeping %d keyframes", len(stats), len(chosen))

    cap = cv2.VideoCapture(str(video))
    idx = 0
    written = 0
    last = max(wanted)
    while idx <= last:
        ok = cap.grab()
        if not ok:
            break
        if idx in wanted:
            ok, frame = cap.retrieve()
            if ok:
                h, w = frame.shape[:2]
                scale = min(1.0, max_side / max(h, w))
                if scale < 1.0:
                    frame = cv2.resize(frame, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
                cv2.imwrite(str(out_dir / f"{prefix}_{written:05d}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
                written += 1
        idx += 1
    cap.release()

    sharp = np.array([s.sharpness for s in stats])
    return {
        "video": str(video),
        "fps": fps,
        "samples": len(stats),
        "keyframes": written,
        "source_indices": sorted(wanted),
        "total_motion_widths": float(sum(s.motion for s in stats)),
        "median_sharpness": float(np.median(sharp)),
        **report,
    }


def extract_videos(videos: dict[int, Path | None], out_dir: Path, before: dict | None, num_frames: int, sample_fps: float,
                   max_side: int, blur_reject: float) -> dict:
    """The keyframes of a scan with several videos, {number: file}. None instead of a file keeps the keyframes there are
    from that video, for one that is not on the computer any more or did not change. ``before``: the "frames" entry of the
    manifest until now. Returns the new one: the sums, as for one video, and ``videos``, what each gave."""
    old = {v["number"]: v for v in per_video(before)}
    kept = by_video([p.name for p in out_dir.glob("*.jpg")])
    parts: list[dict] = []
    for number, video in sorted(videos.items()):
        if video is None:
            if not kept.get(number):
                raise RuntimeError(f"there are no keyframes of video {number} to keep")
            parts.append({**old.get(number, {"video": None}), "number": number, "keyframes": len(kept[number])})
            continue
        first = parts[0] if parts else {}
        pace = first["total_motion_widths"] / first["keyframes"] if number > 1 and first.get("total_motion_widths") else None
        info = extract_keyframes(video, out_dir, num_frames, sample_fps, max_side, blur_reject, number, pace, [out_dir / n for n in kept.get(number, [])])
        parts.append({**info, "number": number})
    for number in set(kept) - set(videos):  # of a video that was taken out
        for n in kept[number]:
            (out_dir / n).unlink(missing_ok=True)
    return summed(parts)


def per_video(info: dict | None) -> list[dict]:
    """What each video gave, from the manifest's "frames" entry: one for a scan with one video."""
    return [] if not info else info["videos"] if info.get("videos") else [{**info, "number": 1}]


def summed(parts: list[dict]) -> dict:
    """The manifest's "frames" entry for these videos: exactly as always for the first one alone."""
    if len(parts) == 1 and parts[0]["number"] == 1:
        return {k: v for k, v in parts[0].items() if k != "number"}
    total = {k: sum(p.get(k) or 0 for p in parts) for k in ("samples", "keyframes", "total_motion_widths", "segments", "blur_rejected")}
    first = {k: v for k, v in parts[0].items() if k not in ("number", "source_indices")}
    return {**first, **total, "videos": parts}
