"""Camera poses with COLMAP 4 (pycolmap): SIFT -> sequential + loop pairs -> GLOMAP / incremental.

Video frames come in order, so sequential matching covers most of the overlap
cheaply. An orbit, however, returns to its start; without matching the end to
the beginning the trajectory drifts and the model does not close. Rather than
needing a vocabulary tree, we additionally match a sparse all-pairs subset
(every ``loop_stride``-th frame against each other), which is cheap for the
100-300 keyframes a capture produces and reliably closes the loop.

With several videos of the object (frames.py), each is matched like that within itself, has a lens of its own
(another phone, zoom or orientation), and every ``ACROSS_STRIDE``-th frame of one is matched with every
``ACROSS_STRIDE``-th of the others: that is what joins them. Whether it did: :func:`links_across`, checks.apart_diag.
"""

from __future__ import annotations

import logging
import shutil
from itertools import combinations
from pathlib import Path

import numpy as np
import pycolmap

from .checks import JOIN_LINKS, apart_diag
from .frames import by_video, video_of
from .workspace import Workspace

log = logging.getLogger(__name__)

# The camera-path check (issue #49). A model can place every frame at sub-pixel reprojection error
# and still be wrong as a whole: where neighbouring views share too little (a fast pan through a
# doorway), SfM may put the next stretch of the walk somewhere else, or build a room twice. Video
# keyframes are close together in time, so the camera moves by similar amounts from one to the
# next; a step many times the usual one, or cameras far from all the others, mean a break.
# Normal object scans peak at x2-x5 the median step (uneven walking pace) and x1-x2 the usual
# distance; the broken flat walk of issue #49 at x10-x712, its misplaced entrance cameras at x19-x23.
PATH_JUMP_FACTOR = 10.0  # a step this many times the median step between keyframes is a break
PATH_FAR_FACTOR = 5.0    # a camera this many times farther from the median centre than most (p75) is misplaced
PATH_MIN_CAMERAS = 8     # fewer placed cameras: no meaningful median, no check
PATH_MAX_LISTED = 20     # entries of each kind kept in the manifest
# A collapse is the opposite failure: SfM puts many cameras on top of each other (seen with mask_sfm
# on an orbit video and the global mapper: 60 cameras at 23-26 positions, at a normal 0.4-0.6 px
# reprojection error). A step under PATH_STILL_FRACTION times the usual distance from the centre is
# "no motion": keyframes a few video frames apart never come that close. On real models the smallest
# steps are 2e-3 to 2e-2 of that distance (orbits, plant, face, the flat walk), the "still" steps of
# a collapsed orbit 1e-6 to 1.3e-4: 5e-4 sits between, with a margin of ~4 either side. When at least
# PATH_COLLAPSED_SHARE of the steps are still, the motion was not recovered: the median step is then
# ~0, so step ratios are meaningless and no jumps or far cameras are reported.
PATH_STILL_FRACTION = 5e-4
PATH_COLLAPSED_SHARE = 0.25


# Several videos of the object: every 3rd picture of one against every 3rd of the others.
ACROSS_STRIDE = 3
LINK_LEAST = 15        # matches, for two pictures of different videos to count as seeing the same thing
LINK_NEAR = 6.0        # px: a match this near to where the placed cameras say it should be agrees with them


def _loop_pairs(names: list[str], stride: int, overlap: int) -> list[tuple[str, str]]:
    picked = list(range(0, len(names), stride))
    return [(names[i], names[j]) for i, j in combinations(picked, 2) if j - i > overlap]


def _pairs_across(videos: dict[int, list[str]], stride: int = ACROSS_STRIDE) -> list[tuple[str, str]]:
    """Pictures of different videos to compare: nothing says which of them show the same side."""
    return [(a, b) for x, y in combinations(videos.values(), 2) for a in x[::stride] for b in y[::stride]]


def links_across(db: Path, recon: pycolmap.Reconstruction) -> dict[int, dict]:
    """For each video, how well the model agrees with what ties it to the others: ``links``, the pictures of another video that
    one of its own has matches with, and ``agree``, those where most of the matches fit the cameras as they were placed.

    A model can hold every picture of two videos and still have one in the wrong place: where they share little,
    a few false matches (the other side of a symmetric object, a repeated pattern) are enough to put it somewhere, at a
    normal reprojection error. The true links then contradict the false ones, and not all can agree with the model."""
    placed = {i.name: i for i in recon.images.values() if i.has_pose}
    out = {n: {"links": 0, "agree": 0} for n in by_video(list(placed))}
    with pycolmap.Database.open(str(db)) as d:
        names = {i.image_id: i.name for i in d.read_all_images()}
        points: dict[int, np.ndarray] = {}

        def rays(image_id: int, rows: np.ndarray) -> np.ndarray:
            if image_id not in points:
                points[image_id] = d.read_keypoints(image_id)[:, :2].astype(float)
            xy = placed[names[image_id]].camera.cam_from_img(points[image_id][rows])
            return np.c_[xy, np.ones(len(xy))]

        for pair, geometry in zip(*d.read_two_view_geometries()):
            a, b = _both(pair)
            va, vb, m = video_of(names[a]), video_of(names[b]), geometry.inlier_matches
            if va == vb or len(m) < LINK_LEAST or names[a] not in placed or names[b] not in placed:
                continue
            rel = placed[names[b]].cam_from_world() * placed[names[a]].cam_from_world().inverse()
            x, y, z = rel.translation / (np.linalg.norm(rel.translation) or 1.0)
            E = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]]) @ rel.rotation.matrix()
            p, q = rays(a, m[:, 0]), rays(b, m[:, 1])
            lq, lp = p @ E.T, q @ E
            off = np.abs((q * lq).sum(1)) / np.sqrt(lq[:, 0] ** 2 + lq[:, 1] ** 2 + lp[:, 0] ** 2 + lp[:, 1] ** 2)
            fits = float(np.mean(off * placed[names[b]].camera.focal_length_x < LINK_NEAR)) >= 0.5
            for v in (va, vb):
                out[v]["links"] += 1
                out[v]["agree"] += fits
    return out


def run_sfm(
    ws: Workspace,
    mapper: str = "global",
    use_masks: bool = False,
    # One focal length: with separate fx/fy (OPENCV) short video orbits can converge to a
    # stretched solution (fx/fy off by >10%) that still reprojects well but is wrong.
    camera_model: str = "RADIAL",
    max_image_size: int = 1600,
    # COLMAP's default (0.0067) finds only ~200-300 keypoints on a dark object on a plain
    # desk; 0.0015 gives ~5k and keeps consecutive frames connected. Costs a few seconds.
    peak_threshold: float = 0.0015,
    overlap: int = 12,
    loop_stride: int = 5,
    num_threads: int = -1,
    max_features: int = 8192,
    matcher: str = "sequential",
) -> dict:
    frames = ws.frame_paths()
    if len(frames) < 3:
        raise RuntimeError(f"need at least 3 frames in {ws.frames}, found {len(frames)}")
    names = [f.name for f in frames]

    before = _centres(load_reconstruction(ws)) if len(by_video(names)) > 1 and (ws.sparse / "images.bin").exists() else {}
    if ws.colmap.exists():
        shutil.rmtree(ws.colmap)
    ws.colmap.mkdir(parents=True)
    db = ws.colmap / "database.db"

    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = camera_model
    if use_masks:
        if not ws.has_masks():
            raise RuntimeError("--mask-sfm given but no masks found; run `mg mask` first")
        reader.mask_path = str(ws.masks)

    extraction = pycolmap.FeatureExtractionOptions()
    extraction.max_image_size = max_image_size
    extraction.num_threads = num_threads
    extraction.sift.peak_threshold = peak_threshold
    extraction.sift.max_num_features = max_features
    # The CUDA build of pycolmap stops with "num_cuda_devices > 0" on Device.auto when no GPU is
    # passed in (e.g. the Docker image started without one): choose explicitly.
    gpu = bool(getattr(pycolmap, "has_cuda", False)) and getattr(pycolmap, "get_num_cuda_devices", lambda: 0)() > 0
    device = pycolmap.Device.cuda if gpu else pycolmap.Device.cpu
    # Hand-held video: one physical camera, so share intrinsics across all frames.
    log.info("extracting SIFT features from %d frames (%s)", len(frames), "GPU" if gpu else "CPU")
    # Each video is one, though: another phone, another zoom, or held the other way.
    videos = by_video(names)
    for of_video in videos.values():
        pycolmap.extract_features(
            db, ws.frames, image_names=of_video, camera_mode=pycolmap.CameraMode.SINGLE,
            reader_options=reader, extraction_options=extraction, device=device,
        )

    if matcher == "exhaustive":
        log.info("exhaustive matching (%d pairs)", len(names) * (len(names) - 1) // 2)
        pycolmap.match_exhaustive(db, device=device)
        pairs = []
    else:
        log.info("sequential matching (overlap=%d)", overlap)
        seq = pycolmap.SequentialPairingOptions()
        seq.overlap = overlap
        seq.quadratic_overlap = True
        pycolmap.match_sequential(db, pairing_options=seq, device=device)
        pairs = [p for of_video in videos.values() for p in _loop_pairs(of_video, loop_stride, overlap)] + _pairs_across(videos)
    if pairs:
        pair_file = ws.colmap / "loop_pairs.txt"
        pair_file.write_text("".join(f"{a} {b}\n" for a, b in pairs))
        imported = pycolmap.ImportedPairingOptions()
        imported.match_list_path = str(pair_file)
        log.info("loop-closure matching on %d sparse pairs", len(pairs))
        pycolmap.match_image_pairs(db, pairing_options=imported, device=device)

    sparse_root = ws.colmap / "sparse"
    sparse_root.mkdir(exist_ok=True)
    recon, n_models = _map(db, ws.frames, sparse_root, mapper)
    joined, few = _videos_in(db, recon, videos, before), recon.num_reg_images() < 0.6 * len(frames)
    apart = _disagree(joined)
    # Without anything in common there is nothing the slower mapper could find
    if mapper == "global" and (few or apart) and (not joined or _ties(db) >= JOIN_LINKS):
        # The global mapper weighs all the ties at once, and a few false ones can bend it where videos share little. The
        # incremental one adds a picture at a time and drops what does not fit: slower, but it can get these right.
        log.warning("global mapper registered %d/%d frames%s, trying incremental too", recon.num_reg_images(), len(frames),
                    " and the videos don't join" if apart else "")
        try:
            alt, alt_models = _map(db, ws.frames, ws.colmap / "sparse_incremental", "incremental")
        except RuntimeError:
            alt = None
        theirs = _videos_in(db, alt, videos, before) if alt is not None else []
        if alt is not None and (not _disagree(theirs) if joined else alt.num_reg_images() > recon.num_reg_images()):
            recon, mapper, n_models, joined = alt, "incremental", alt_models, theirs
        log.info("keeping %s model with %d frames", mapper, recon.num_reg_images())

    ws.sparse.mkdir(parents=True, exist_ok=True)
    recon.write(ws.sparse)
    recon.export_PLY(str(ws.colmap / "sparse_points.ply"))

    log.info("undistorting images for dense reconstruction")
    if ws.dense.exists():
        shutil.rmtree(ws.dense)
    pycolmap.undistort_images(ws.dense, ws.sparse, ws.frames)

    cam = min(recon.images.values(), key=lambda i: i.name).camera  # the first video's
    fx, fy = cam.focal_length_x, cam.focal_length_y
    info = {
        "mapper": mapper,
        "matcher": matcher,
        "models": n_models,
        "image_width": cam.width,
        "fx_fy_ratio": fx / fy,
        "camera": {"model": cam.model_name, "params": [round(p, 5) for p in cam.params]},
        "frames": len(frames),
        "registered": recon.num_reg_images(),
        "points3D": recon.num_points3D(),
        "mean_reproj_error_px": recon.compute_mean_reprojection_error(),
        "mean_track_length": recon.compute_mean_track_length(),
        "masked_features": use_masks,
        "unregistered": sorted(set(names) - {img.name for img in recon.images.values() if img.has_pose}),
        "camera_path": camera_path_from_reconstruction(recon, names),
    }
    if joined:
        info["videos"] = joined
    log.info("SfM: %s", info)
    return info


def _ties(db: Path) -> int:
    """How many pairs of pictures of different videos have enough matches."""
    with pycolmap.Database.open(str(db)) as d:
        names = {i.image_id: i.name for i in d.read_all_images()}
        found = [(_both(p), len(g.inlier_matches)) for p, g in zip(*d.read_two_view_geometries())]
    return sum(n >= LINK_LEAST and video_of(names[a]) != video_of(names[b]) for (a, b), n in found)


def _both(pair) -> tuple[int, int]:
    """The two pictures of a pair, however this version of pycolmap gives it."""
    return pycolmap.pair_id_to_image_pair(pair) if isinstance(pair, (int, np.integer)) else pair


def _centres(recon: pycolmap.Reconstruction) -> dict[str, np.ndarray]:
    return {i.name: i.projection_center() for i in recon.images.values() if i.has_pose}


def bent(before: dict[str, np.ndarray], now: dict[str, np.ndarray]) -> float | None:
    """How far the cameras are from where an earlier model had them, once one is laid on the other: what three quarters of
    them stay within, over the usual distance between them (0 to 1 and more). None if too few are in both."""
    names = sorted(set(before) & set(now))
    if len(names) < PATH_MIN_CAMERAS:
        return None
    X, Y = np.array([now[n] for n in names]), np.array([before[n] for n in names])
    size = float(np.median(np.linalg.norm(Y - np.median(Y, axis=0), axis=1)))
    if not size > 0:
        return None
    options = pycolmap.RANSACOptions()
    options.max_error, options.random_seed = 0.05 * size, 0
    found = pycolmap.estimate_sim3d_robust(X, Y, options)
    if not found:
        return 1.0  # no half of them agrees on any way to lay it
    T = found if isinstance(found, pycolmap.Sim3d) else found["tgt_from_src"]  # by version
    return float(np.percentile(np.linalg.norm(np.array([T * x for x in X]) - Y, axis=1), 75) / size)


def _videos_in(db: Path, recon: pycolmap.Reconstruction, videos: dict[int, list[str]], before: dict[str, np.ndarray]) -> list[dict]:
    """How each of several videos sits in the model (the manifest's "videos"); nothing for a scan with one. ``before``: the
    cameras of the model there was; ``bent``: how far the new one moved those of a video that was in it."""
    if len(videos) < 2:
        return []
    now, ties, out = _centres(recon), links_across(db, recon), []
    for n, own in videos.items():
        moved = bent({k: c for k, c in before.items() if k in own}, now)
        out.append({"number": n, "frames": len(own), "registered": sum(x in now for x in own), **ties.get(n, {"links": 0, "agree": 0}),
                    **({} if moved is None else {"bent": round(moved, 3)})})
    return out


def _disagree(videos: list[dict]) -> bool:
    return apart_diag({"videos": videos}) is not None


def _map(db: Path, image_dir: Path, out: Path, mapper: str) -> pycolmap.Reconstruction:
    out.mkdir(parents=True, exist_ok=True)
    if mapper == "global":
        recs = pycolmap.global_mapping(db, image_dir, out)
    elif mapper == "incremental":
        recs = pycolmap.incremental_mapping(db, image_dir, out)
    else:
        raise ValueError(f"unknown mapper {mapper!r}")
    if not recs:
        from .diagnostics import EXIT_GATE, StageError, error

        raise StageError(error("sfm-no-model", "SfM could not build any model (too little overlap or texture)",
                               "try the low-texture preset, matcher exhaustive, or more keyframes"), EXIT_GATE)
    # Several disconnected models can come out; the biggest is the subject orbit.
    best = max(recs.values(), key=lambda r: r.num_reg_images())
    significant = sum(r.num_reg_images() >= 0.1 * best.num_reg_images() for r in recs.values())
    return best, significant


def load_reconstruction(ws: Workspace) -> pycolmap.Reconstruction:
    if not (ws.sparse / "images.bin").exists() and not (ws.sparse / "images.txt").exists():
        raise RuntimeError(f"no SfM model at {ws.sparse}; run `mg sfm` (or `mg vggt`) first")
    return pycolmap.Reconstruction(ws.sparse)


def camera_path_from_reconstruction(recon: pycolmap.Reconstruction, names: list[str] | None = None) -> dict:
    """:func:`camera_path_check` on a model: ``names`` are all keyframes in order (unplaced ones
    included); by default the model's own images, sorted by name."""
    centres = {img.name: img.projection_center() for img in recon.images.values() if img.has_pose}
    names = names if names is not None else sorted(centres)
    starts = [i for i in range(1, len(names)) if video_of(names[i]) != video_of(names[i - 1])]
    return camera_path_check([centres.get(n) for n in names], names, starts=starts)


def camera_path_check(centres: list, names: list[str] | None = None, jump_factor: float = PATH_JUMP_FACTOR,
                      far_factor: float = PATH_FAR_FACTOR, starts: list[int] = ()) -> dict:
    """Breaks in the camera path: a pure function of the camera centres, one per keyframe in keyframe
    order (``None`` for a keyframe SfM could not place).

    - **jumps**: consecutive placed keyframes whose distance is over ``jump_factor`` times the median
      step. Across unplaced keyframes the distance is divided by the number of steps it spans (a
      lower bound on the motion per keyframe), so a gap alone is never a jump, but a part placed
      far off after one still is.
    - **far**: cameras over ``far_factor`` times farther from the median centre than the 75th
      percentile of those distances (robust to up to a quarter of the cameras being off).
    - **collapsed**: at least ``PATH_COLLAPSED_SHARE`` of the steps are under ``PATH_STILL_FRACTION``
      times that usual distance: cameras on top of each other, the motion not recovered. Then
      ``collapsed_cameras`` (cameras sharing their position with another) and ``distinct_positions``
      are given, and no jumps or far cameras (their ratios would be against a median step of ~0).

    Keyframes are given by their position in the list (``frame_00062.jpg`` is 62). Ratios are
    rounded; ``ok`` is False when anything was flagged. ``starts``: the keyframes where another video begins: between
    those and the ones before, the camera was carried from one place to another, which is no step."""
    idx = [i for i, c in enumerate(centres) if c is not None]
    out = {"cameras": len(idx), "checked": False, "ok": True, "median_step": None, "max_step_ratio": None,
           "usual_distance": None, "max_far_ratio": None, "jump_factor": jump_factor, "far_factor": far_factor,
           "jumps": [], "far": [], "jump_count": 0, "far_count": 0, "collapsed": False}
    if len(idx) < PATH_MIN_CAMERAS:
        return out
    C = np.asarray([centres[i] for i in idx], dtype=float)
    within = [k for k in range(len(idx) - 1) if not any(idx[k] < s <= idx[k + 1] for s in starts)]
    span = np.diff(idx)[within]
    steps = np.linalg.norm(np.diff(C, axis=0), axis=1)[within] / span
    median = float(np.median(steps))
    dist = np.linalg.norm(C - np.median(C, axis=0), axis=1)
    usual = float(np.percentile(dist, 75))
    if dist.max() <= 0:  # all cameras at one point: no scale at all
        return out
    # over three quarters at one point make the usual distance 0: then the farthest camera is the scale
    tol = PATH_STILL_FRACTION * (usual if usual > 0 else float(dist.max()))
    still = int(np.sum(steps * span < tol))  # the distance itself, not per keyframe: across a gap too
    if still >= PATH_COLLAPSED_SHARE * len(steps):
        reps, size = [], []  # positions within tol of each other are one
        for c in C:
            k = next((k for k, r in enumerate(reps) if np.linalg.norm(c - r) < tol), None)
            if k is None:
                reps.append(c)
                size.append(1)
            else:
                size[k] += 1
        out.update(checked=True, ok=False, collapsed=True, median_step=float(f"{median:.3g}"),
                   usual_distance=float(f"{usual:.6g}"), still_steps=still, steps=len(steps),
                   distinct_positions=len(reps), collapsed_cameras=int(sum(n for n in size if n > 1)))
        return out
    if median <= 0 or usual <= 0:
        return out
    ratio, far_ratio = steps / median, dist / usual
    out.update(checked=True, median_step=round(median, 6), max_step_ratio=round(float(ratio.max()), 1),
               usual_distance=round(usual, 6), max_far_ratio=round(float(far_ratio.max()), 1))

    def name(i):
        return names[i] if names else None

    jumps = [{"from": idx[within[k]], "to": idx[within[k] + 1], "ratio": round(float(ratio[k]), 1)}
             for k in np.flatnonzero(ratio > jump_factor)]
    far = [{"keyframe": idx[k], "ratio": round(float(far_ratio[k]), 1)} for k in np.flatnonzero(far_ratio > far_factor)]
    for j in jumps:
        j.update(from_name=name(j["from"]), to_name=name(j["to"]))
    for f in far:
        f["name"] = name(f["keyframe"])
    out.update(ok=not jumps and not far, jump_count=len(jumps), far_count=len(far),
               jumps=sorted(jumps, key=lambda j: -j["ratio"])[:PATH_MAX_LISTED],
               far=sorted(sorted(far, key=lambda f: -f["ratio"])[:PATH_MAX_LISTED], key=lambda f: f["keyframe"]))
    return out
