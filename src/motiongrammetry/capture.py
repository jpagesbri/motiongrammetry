"""Is this capture good enough? Judged once the cameras are placed, while the person is still by the object.

:func:`measure` reads what the first three steps left (keyframes, masks, the camera model) and
:func:`decide` turns it into one of three verdicts, with the reason in plain words:

- ``good``   carry on to the full model
- ``gap``    usable, but something is missing: the person chooses
- ``again``  there is little to build from: film it again (or build anyway)

A wrong ``again`` costs the person's time, a wrong ``good`` only processing, so anything unclear is ``good``.
What each limit rests on is said beside it; docs/web-ui.md has the captures they were checked on.

**Where the object is.** The masks alone don't say: with the object out of the picture, the segmentation
outlines whatever else is there. So the object is the part of the sparse cloud that falls inside the mask in the
most pictures (a chair outlined in ten of them loses to the object outlined in a hundred), and from its place
and the cameras' it follows, picture by picture, whether the object was in view and from which side.
"""

from __future__ import annotations

import logging

import numpy as np

from .workspace import Workspace

log = logging.getLogger(__name__)

FEW_KEYFRAMES = 20     # fewer than this never go round an object
LONG_ENOUGH = 150      # analysed frames (15 s): few keyframes from more than that are of a camera that stood still
PLACED_LITTLE = 0.5    # of the keyframes: under it SfM's own quality gate fails too
GAP_WIDE = 75.0        # degrees without a picture of the object
AWAY_MANY = 0.25       # of the pictures without the object in view
BREAK_SHARE = 0.1      # both parts of a broken path hold at least this share of the pictures
GOES_ON = 20.0         # degrees around the object, from before a few stray pictures to after them
BLUR_MANY = 0.25       # of the viewpoints had only blurred frames (as advice.py)
FAST_MOTION = 0.08     # picture widths moved per analysed frame (10 a second)
MIN_VOTE = 0.4         # the object is in the mask of this share of the pictures, or its place is not trusted
MIN_ARC = 15.0         # degrees: under it the camera stayed on one spot
BUILD_FROM = 5         # placed pictures: with fewer there is nothing to build at all
MASK_SIDE = 256
MAX_POINTS = 20_000


# ---------------------------------------------------------------- what the steps measured
def measure(ws: Workspace) -> dict:
    """The numbers :func:`decide` needs. Without a camera model, only those of the keyframes."""
    m = ws.load_manifest()
    f, s = m.get("frames") or {}, m.get("sfm") or {}
    samples = max(f.get("samples") or 1, 1)
    out = {"keyframes": f.get("keyframes") or 0, "placed": 0, "blurred": (f.get("blur_rejected") or 0) / max(f.get("segments") or 1, 1),
           "motion": (f.get("total_motion_widths") or 0) / samples, "samples": samples, "path": {}, "cams": [], "object": None, "masked": None}
    if not (ws.sparse / "images.bin").exists() or not s:
        return out
    out["videos"] = len(f.get("videos") or [1])
    out.update(placed=s.get("registered") or 0, path=s.get("camera_path") or {}, masked=bool(s.get("masked_features")))
    if out["placed"] >= 3:
        out.update(sides(ws))
    return out


def sides(ws: Workspace) -> dict:
    """Where each placed picture was taken from, around the object, as seen from above, and whether the object is
    in it: ``cams`` [{"k": keyframe, "a": degrees from the first one, "r": distance over the usual one, "seen"}],
    and ``object``: how it was found ("masks", or "axes": where the cameras look) or None."""
    import cv2
    import pycolmap

    from .clean import _camera_up

    rec = pycolmap.Reconstruction(ws.sparse)
    order = {p.name: k for k, p in enumerate(ws.frame_paths())}
    imgs = sorted((i for i in rec.images.values() if i.has_pose and i.name in order), key=lambda i: i.name)
    R = np.array([i.cam_from_world().rotation.matrix() for i in imgs])
    t = np.array([i.cam_from_world().translation for i in imgs])
    C = np.array([i.projection_center() for i in imgs])
    X = np.array([p.xyz for p in rec.points3D.values() if p.track.length() >= 3]).reshape(-1, 3)
    if len(X) > MAX_POINTS:
        X = X[np.random.default_rng(0).choice(len(X), MAX_POINTS, replace=False)]

    def project(k, P):  # into picture k: (x, y) from 0 to 1, and whether each is inside it
        c, q = imgs[k].camera, P @ R[k].T + t[k]
        z = np.where(q[:, 2] > 1e-9, q[:, 2], np.nan)
        uv = np.c_[c.focal_length_x * q[:, 0] / z / c.width + 0.5, c.focal_length_y * q[:, 1] / z / c.height + 0.5]
        return uv, np.all((uv >= 0) & (uv < 1), axis=1)  # behind the camera: nan, so not inside

    votes = np.zeros(len(X))
    for k, img in enumerate(imgs):
        mask = cv2.imread(str(ws.mask_for(img.name)), cv2.IMREAD_GRAYSCALE) if len(X) else None
        if mask is None:
            continue
        mask = cv2.resize(mask, (MASK_SIDE, MASK_SIDE), interpolation=cv2.INTER_NEAREST) > 127
        uv, inside = project(k, X)
        q = (uv[inside] * MASK_SIDE).astype(int)
        votes[np.flatnonzero(inside)[mask[q[:, 1], q[:, 0]]]] += 1
    found = None
    if len(votes) and votes.max() >= MIN_VOTE * len(imgs):
        top = X[votes >= 0.6 * votes.max()]
        if len(top) >= 10:
            found, centre = "masks", np.median(top, axis=0)
    if not found:  # the point nearest to every camera's line of sight
        P = np.eye(3) - R[:, 2, :, None] * R[:, 2, None, :]
        if np.linalg.cond(P.sum(0)) > 1e4:  # all look the same way: they meet nowhere
            return {"object": None, "cams": []}
        found, centre = "axes", np.linalg.solve(P.sum(0), (P @ C[:, :, None]).sum(0)[:, 0])
    up = _camera_up(R, C)
    e1 = np.cross(up, np.eye(3)[np.argmin(np.abs(up))])
    e1 /= np.linalg.norm(e1)
    w = C - centre
    x, y = w @ e1, w @ np.cross(up, e1)
    a, r = np.degrees(np.arctan2(y, x)), np.hypot(x, y)
    usual = float(np.median(r)) or 1.0
    seen = [bool(project(k, centre[None])[1][0]) for k in range(len(imgs))]
    return {"object": found, "cams": [{"k": order[i.name], "a": round(float((a[k] - a[0]) % 360), 1), "r": round(float(r[k] / usual), 2),
                                       "seen": seen[k]} for k, i in enumerate(imgs)]}


def widest_gap(angles) -> tuple[float, float, float] | None:
    """The widest stretch of the circle without one of ``angles`` (degrees): (its size, from, to)."""
    a = np.sort(np.asarray(list(angles), float) % 360)
    if not len(a):
        return None
    g = np.diff(np.r_[a, a[0] + 360])
    k = int(np.argmax(g))
    return float(g[k]), float(a[k]), float((a[k] + g[k]) % 360)


# ---------------------------------------------------------------- the verdict
def side_of(angle: float) -> str:
    """The side that ``angle`` (degrees from the first picture, turning left as seen from above) is on, for someone
    standing where they started, facing the object."""
    return ("the side you started from", "the right side", "the far side", "the left side")[round((angle % 360) / 90) % 4]


SLOWER = "Next time: walk slower, one full turn in about 30 seconds, with more light."
OVERLAP = "Next time: move slowly and evenly, and keep the object and what is around it in the picture all the time."


def decide(m: dict, check: dict | None = None) -> dict:
    """The verdict on what :func:`measure` found. ``check``: {"coverage": how it was filmed, as in advice.py, or
    None}. Only one side, or a turning object, is never blamed for not going all the way round; when nobody said
    how it was filmed, it is taken as all the way around, as the filming tips ask."""
    coverage = (check or {}).get("coverage") or "around"
    n, placed, path = m["keyframes"], m["placed"], m["path"]
    cams, share = m["cams"], m["placed"] / max(m["keyframes"], 1)
    fast = m["blurred"] > BLUR_MANY or m["motion"] > FAST_MOTION

    def say(verdict, reason, title="", text="", card="", tip="", gap=None):
        return {"verdict": verdict, "reason": reason, "title": title, "text": text, "card": card, "tip": tip, "gap": gap,
                "cams": cams if m["object"] == "masks" else [], "pictures": n > 0, "buildable": placed >= BUILD_FROM,
                # What is missing can be filmed on its own and added (web/videos.py)
                "fill": reason == "side",
                # A turning object looks like this too, as long as its cameras are not placed by the object alone
                "turned": reason in ("still", "not-placed") and (coverage != "turntable" or m.get("masked") is False),
                "numbers": {"keyframes": n, "placed": placed, "blurred": round(m["blurred"], 2), "motion": round(m["motion"], 3)}}

    still = ("again", "still", "Film it again", "The camera hardly moved, and a model needs pictures from different sides.",
             "the camera hardly moved", "Next time: walk around the object, slowly.")
    if n < FEW_KEYFRAMES and m.get("samples", 0) >= LONG_ENOUGH:  # keyframes are taken as the picture changes
        return say(*still)
    if n < FEW_KEYFRAMES and not (fast and share < PLACED_LITTLE):
        return say("again", "few-pictures", "Film it again", f"The video gave only {n} usable picture{'' if n == 1 else 's'}. "
                   "That is too few for a model.", "the video is too short", "Next time: film for 20 to 60 seconds, walking slowly around the object.")
    if share < PLACED_LITTLE:
        why = ("The camera moved too fast, so most of them are blurred or have too little in common." if fast
               else "They have too little in common to tell where each was taken from.")
        return say("again", "too-fast" if fast else "not-placed", "Film it again",
                   f"{f'Only {placed}' if placed else 'None'} of {'' if placed else 'the '}{n} pictures could be placed. {why}",
                   "the video moves too fast" if fast else "the pictures don't connect", SLOWER if fast else OVERLAP)
    if path.get("collapsed"):
        return say("again", "still", "Film it again", "The pictures don't show how the camera moved: most of them seem to be taken from the same spot.",
                   "the camera did not move", "Next time: walk around the object instead of turning on the spot.")
    seen = [c for c in cams if c["seen"]]
    where = widest_gap(c["a"] for c in seen) if m["object"] else None
    if where and 360 - where[0] < MIN_ARC and coverage != "turntable" and (check or {}).get("subject") != "drone":
        return say(*still)
    if where and coverage == "around" and where[0] >= GAP_WIDE:
        return say("gap", "side", *_side_missing(where, cams, seen, n, not (check or {}).get("coverage"), m.get("videos", 1) > 1), gap={"from": where[1], "to": where[2]})
    broken = _broken(path, cams)
    if broken:
        return say("gap", "break", "The pictures don't connect", f"Between pictures {broken[0] + 1} and {broken[1] + 1} the camera moved "
                   "too much at once. Parts of the model could be doubled or in the wrong place.", "the pictures don't connect", OVERLAP)
    if m["object"] and len(cams) - len(seen) > AWAY_MANY * len(cams):
        return say("gap", "away", "The object is often out of the picture", f"It is missing from {len(cams) - len(seen)} of {len(cams)} "
                   "pictures. The model may lack detail or have holes.", "the object is often out of the picture",
                   "Next time: keep all of the object in the middle of the picture.")
    return say("good", "good", "Good capture")


def _broken(path: dict, cams: list[dict]) -> tuple[int, int] | None:
    """The jump of the camera path that cuts off a real part of the pictures. A few stray ones don't matter, at an
    end or on the way when the path goes on from where it was."""
    parts, jumps = [[]], {j["from"]: j for j in path.get("jumps") or []}
    for c in cams:  # in the order they were filmed
        parts[-1].append(c)
        if c["k"] in jumps:
            parts.append([])
    big = [p for p in parts if len(p) >= max(1, BREAK_SHARE * len(cams))]
    for a, b in zip(big, big[1:]):
        a, b = a[-1], b[0]
        straight = jumps.get(a["k"], {}).get("to") == b["k"]
        if straight or abs((b["a"] - a["a"] + 180) % 360 - 180) > GOES_ON or abs(b["r"] - a["r"]) > 0.3:
            return a["k"], b["k"]
    return None


def _side_missing(where, cams, seen, n, unsaid, several=False) -> tuple[str, str, str, str]:
    """Title, text, the card's words and the tip for a gap in the circle, with its cause as far as it shows."""
    size, a0, a1 = where
    side = side_of(a0 + size / 2)
    inside = [c for c in cams if not c["seen"] and 0 < (c["a"] - a0) % 360 < size]
    edges = [next(c["k"] for c in seen if c["a"] % 360 == a) for a in (a0, a1)]
    ends = max(edges) - min(edges) > 0.8 * n and not several  # between the first pictures and the last ones: never filmed
    hole = "The model will have a hole or a blurry patch there."
    if size > 180:
        title, card = "Only one side was filmed", "only one side was filmed"
        text = f"The pictures go about {max(1, round((360 - size) / 45)) * 45}\u00b0 around the object, less than half. The model will be open at the back."
    else:
        title, card = "A side is missing", "a side is missing"
        if len(inside) >= 3:
            text = f"The object was out of the picture while you passed {side}. {hole}"
        elif ends:
            text = f"You stopped before going all the way around: {side} was not filmed. {hole}"
        elif several or max(edges) - min(edges) > 0.05 * n:  # e.g. from the middle to one side, back, and to the other
            text = f"The pictures don't go all the way around: {side} was not filmed. {hole}"
        else:
            text = f"There are no usable pictures of {side}: you may have passed it too quickly. {hole}"
    if unsaid:
        text += " If you meant to film only a part, build it."
    return title, text, card, ("Next time: keep the object in the middle of the picture, all the way around." if len(inside) >= 3 and size <= 180
                               else "Next time: go all the way around, slowly, until you are back where you started.")


def judge(ws: Workspace, stage: str, check: dict | None = None) -> dict | None:
    """The verdict after ``stage`` of a run that checks the capture, or None when it can't be known yet: after SfM,
    whatever its own gate says, or before if there are too few keyframes to go on with."""
    import time

    if stage not in ("frames", "sfm") or (stage == "frames" and (ws.load_manifest().get("frames") or {}).get("keyframes", 0) >= 8):
        return None
    m = measure(ws)
    out = {**decide(m, check), "object": m["object"], "check": check or {}, "made": time.time()}
    log.info("capture check: %s (%s), %s", out["verdict"], out["reason"], out["numbers"])
    return out
