"""From the shapes found on a scan (shapefit.py) to a closed solid made of a few parts, added and subtracted.

1. ``tidy``: pieces of one shape are joined, an almost flat one becomes flat, and directions, axes, radii and levels that
   are nearly the same are made the same. Each change is kept only where the scan leaves it open: it may move the
   shape by no more than half the scan's own roughness there (``ROOM``). What was measured stays beside the result.
2. ``parts``: the finite parts those surfaces make (cylinders, balls, blocks between flat faces), ending at the flat faces that
   bound them, and a proposal: added, subtracted or left out, with the reason. Whatever is doubtful is left out.
3. ``solid``: chosen parts put together with manifold3d. ``distances``: how far places of the scan are from it.

The fits are in units of the object's size, as in shapefit. The parts are plain dicts in the scan's own units, and ``solid`` needs
nothing else: that list, not the mesh made from it, is the model, wherever its parts came from. There is no chance in any of it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import shapefit as sf
from .shapefit import LOOSE, Shape, Surface, _unit

ROOM = 0.5         # of the roughness: how much a change may move a shape on its own surface
FLOOR = 0.0002     # the least roughness reckoned with (a mesh made by a program has none)
NEAR = 10.0        # degrees: what is further from parallel or square is not meant to be
OVERLAP = 0.002    # what stands on a face goes this far into it, so that the two become one body
BEYOND = 0.01      # and a hole's open end this far out of it
FILLED = 0.9       # of an added part has to be inside the scan (and of a subtracted one outside)
TURN = 200.0       # degrees of its turn that a cylinder needs to be proposed
SEGMENTS, BALL = 256, 128


@dataclass(eq=False)
class Piece:
    """A surface of the scan taken for one shape: ``of`` the shapes found that it stands for, ``i`` the faces it is fitted to,
    ``q0`` its free fit there and ``rough`` the scan's distance from that, ``q`` the shape as tidied, ``notes`` what was changed,
    ``apart`` the degrees by which the axes of those it was joined from lean apart."""
    kind: str
    q: np.ndarray
    side: int
    of: list[int]
    i: np.ndarray
    cells: np.ndarray
    steady: bool
    rough: float
    q0: np.ndarray
    notes: list = field(default_factory=list)
    apart: float = 0.0


# ---- fitting with some of it given ---------------------------------------------------------------------
def _frame(a):
    u = _unit(np.cross(a, np.eye(3)[np.abs(a).argmin()]))
    return u, np.cross(a, u)


def fit(kind: str, q, X, A, scale: float, free: str = "all", rounds: int = 40) -> np.ndarray:
    """Robust least squares (soft_l1) from ``q``, holding part of the shape. ``free``: "all", "place" (its direction is given) or
    "radius" (its axis too)."""
    if len(X) > 20_000:  # evenly over them, always the same ones
        j = np.linspace(0, len(X) - 1, 20_000).astype(int)
        X, A = X[j], A[j]
    q = np.array(q, float)
    mid = np.average(X, axis=0, weights=A)
    if kind == "cylinder" and free != "radius":
        q[:3] += q[3:6] * ((mid - q[:3]) @ q[3:6])
    for _ in range(rounds):
        d, n = sf.distance(kind, q, X)
        w = A / np.sqrt(1 + (d / scale) ** 2)
        if kind == "plane":
            u, b = _frame(q[:3])
            J = np.c_[(X - mid) @ u, (X - mid) @ b, -np.ones(len(X))]
            use = [0, 1, 2] if free == "all" else [2]
        elif kind == "sphere":
            J = np.c_[-n, -np.ones(len(X))]
            use = [0, 1, 2, 3]
        else:
            u, b = _frame(q[3:6])
            z = (X - q[:3]) @ q[3:6]
            J = np.c_[-n @ u, -n @ b, -z * (n @ u), -z * (n @ b), -np.ones(len(X))]
            use = {"all": [0, 1, 2, 3, 4], "place": [0, 1, 4], "radius": [4]}[free]
        J = J[:, use]
        H = (J * w[:, None]).T @ J
        step = np.zeros(5)
        step[use] = np.linalg.solve(H + 1e-12 * np.trace(H) * np.eye(len(H)), -(J * w[:, None]).T @ d)
        step *= min(1.0, 0.1 / max(np.abs(step).max(), 1e-12))
        if kind == "plane":
            new = _unit(q[:3] + step[0] * u + step[1] * b)
            q = np.r_[new, new @ mid + (q[3] - q[:3] @ mid) + step[2]]
        elif kind == "sphere":
            q = q + step[:4]
        else:
            q = np.r_[q[:3] + step[0] * u + step[1] * b, _unit(q[3:6] + step[2] * u + step[3] * b), q[6] + step[4]]
        if np.abs(step).max() < 1e-9:
            break
    return q


def on_faces(s: Surface, i: np.ndarray, kind: str, tol: float) -> tuple[np.ndarray, int] | None:
    """A shape of the given kind through the given faces, whoever chose them: (q, side), or None when they are not of that kind."""
    X, A = s.FX[i], s.FA[i]
    g = sf._start(kind, X, s.FN[i], A)
    if g is None:
        return None
    q = fit(kind, g[0], X, A, tol / 2)
    return (q, g[1]) if np.isfinite(q).all() and (kind == "plane" or 0.004 < q[-1] < 5) else None


def _rms(d, A) -> float:
    return float(np.sqrt(np.average(d ** 2, weights=A)))


def _moved(s: Surface, q, p: Piece) -> float:
    """How far another fit moves the shape on its own surface, against the scan's roughness there."""
    X = s.FX[p.i]
    return _rms(sf.distance(p.kind, q, X)[0] - sf.distance(p.kind, p.q0, X)[0], s.FA[p.i]) / p.rough


def _angle(a, b) -> float:
    return float(np.degrees(np.arccos(np.clip(abs(a @ b), 0, 1))))


def _dir(p: Piece):
    return p.q[:3] if p.kind == "plane" else p.q[3:6] if p.kind == "cylinder" else None


# ---- tidying up ------------------------------------------------------------------------------------------
def pieces(s: Surface, shapes: list[Shape], owner, absorbed, steady: list[bool]) -> list[Piece]:
    out = []
    for k, x in enumerate(shapes):
        i = np.flatnonzero((owner == k) & ~absorbed)
        rough = max(FLOOR, _rms(sf.distance(x.kind, x.q, s.FX[i])[0], s.FA[i]))
        out.append(Piece(x.kind, x.q.copy(), x.side, [k], i, x.cells, steady[k], rough, x.q.copy()))
    return out


def _flat(s: Surface, p: Piece, tol: float) -> Piece | None:
    """The same surface as a flat face, when that explains it about as well as the bend does."""
    X, A = s.FX[p.i], s.FA[p.i]
    q, _ = on_faces(s, p.i, "plane", tol)
    d = sf.distance("plane", q, X)[0]
    if _rms(d, A) > (1 + ROOM) * p.rough or A[np.abs(d) < LOOSE * tol].sum() < 0.95 * A.sum():
        return None
    return Piece("plane", q, 1, p.of, p.i, p.cells, p.steady, max(FLOOR, _rms(d, A)), q.copy(), [{"what": "flat"}])


def _joined(s: Surface, a: Piece, b: Piece, tol: float) -> Piece | None:
    """The two as one, when they are the same shape within the scan's roughness. Or two cylinders side by side around the same
    stretch of one axis, one of them without clear edges: a step ends at an edge, so what fades into the other is the same
    surface, scanned unevenly, and it is enough that both lie as near the one cylinder as what it absorbs."""
    from scipy.spatial import cKDTree

    if a.kind != b.kind or a.side != b.side:
        return None
    if a.kind != "sphere" and _angle(_dir(a), _dir(b)) > 30 or a.kind == "plane" and _dir(a) @ _dir(b) < 0:
        return None
    if a.kind != "plane" and abs(a.q[-1] - b.q[-1]) > 0.15 * max(a.q[-1], b.q[-1]):
        return None
    if cKDTree(s.X[a.cells]).query(s.X[b.cells])[0].min() > 0.1:
        return None
    i = np.sort(np.r_[a.i, b.i])
    X, A = s.FX[i], s.FA[i]
    q = fit(a.kind, a.q, X, A, tol / 2)
    if a.kind != "plane" and not 0.004 < q[-1] < 5:
        return None
    if max(_moved(s, q, a), _moved(s, q, b)) > ROOM:
        if a.kind != "cylinder" or a.steady and b.steady:
            return None
        za, zb = (sf._quantiles(s.FX[p.i] @ q[3:6], s.FA[p.i], (0.02, 0.98)) for p in (a, b))
        if min(za[1], zb[1]) - max(za[0], zb[0]) < 0.6 * min(np.ptp(za), np.ptp(zb)):
            return None
        for p in (a, b):
            on = np.abs(sf.distance("cylinder", q, s.FX[p.i])[0]) < sf.ABSORB * tol
            if s.FA[p.i][on].sum() < 0.9 * s.FA[p.i].sum():
                return None
    cells = np.sort(np.r_[a.cells, b.cells])
    # what one half lets in with a wider tolerance is the other half: as one, its edges may well be clear
    steady = a.steady or b.steady or sf.steady(s, Shape(a.kind, q, a.side, cells), float(A.sum()), tol)
    return Piece(a.kind, q, a.side, sorted(a.of + b.of), i, cells, steady, max(FLOOR, _rms(sf.distance(a.kind, q, X)[0], A)), q.copy(),
                 [{"what": "joined"}], max(a.apart, b.apart, _angle(_dir(a), _dir(b)) if a.kind == "cylinder" else 0.0))


def _room(p: Piece, lean: float) -> float:
    """How far a change may move it. The halves of a cylinder that really leans lean alike; when they lean apart by more than twice
    what is to be taken away, the scan says nothing about the way it points, and it may move as far as the scan is rough."""
    return 2 * ROOM if p.apart > 2 * max(lean, 1.0) else ROOM


def tidy(s: Surface, found: list[Piece], tol: float) -> tuple[list[Piece], list[dict]]:
    """The pieces cleaned up, the largest first, and what looked like a match but the scan says is not one."""
    area = lambda p: float(s.FA[p.i].sum())  # noqa: E731
    out = [(p.kind != "plane" and _flat(s, p, tol)) or p for p in found]
    again = True
    while again:
        again = False
        out.sort(key=lambda p: (-area(p), p.of))
        for a, b in ((a, b) for a in range(len(out)) for b in range(a + 1, len(out))):
            one = _joined(s, out[a], out[b], tol)
            if one:
                out[a] = one
                del out[b]
                again = True
                break
    kept: list[dict] = []
    refs: list[tuple[np.ndarray, Piece]] = []  # directions to match: those of the larger shapes
    for p in out:
        a = _dir(p)
        if a is None:
            continue
        X, A = s.FX[p.i], s.FA[p.i]
        cross = [_unit(np.cross(g, h)) for j, (g, _) in enumerate(refs) for h, _ in refs[:j] if abs(g @ h) < 1e-9]
        cand = [(_angle(a, g), False, g, r) for g, r in refs] + [(_angle(a, g), False, g, None) for g in cross]
        cand = sorted((c for c in cand if c[0] < NEAR), key=lambda c: round(c[0], 9))
        cand += [c for c in ((90 - _angle(a, g), True, g, r) for g, r in refs) if c[0] < NEAR]  # the largest first
        what = lambda across, r: "square" if r is None or across == (p.kind == r.kind) else "parallel"  # noqa: E731, B023
        for angle, across, g, r in cand:
            new = _unit(a - (a @ g) * g) if across else g if a @ g > 0 else -g
            c = np.average(X, axis=0, weights=A)
            q0 = np.r_[new, new @ c] if p.kind == "plane" else np.r_[p.q[:3] + a * ((c - p.q[:3]) @ a), new, p.q[6]]
            q = fit(p.kind, q0, X, A, tol / 2, "place")
            if _moved(s, q, p) <= _room(p, angle):
                p.q = q
                p.notes.append({"what": what(across, r), "to": r, "angle": angle})
                break
        else:
            c = next((c for c in cand if c[3] is not None), None)
            if c:
                kept.append({"shape": p, "to": c[3], "what": what(c[1], c[3]), "angle": c[0]})
        if p.steady:
            refs.append((_dir(p), p))
    cyl = [p for p in out if p.kind == "cylinder"]
    for j, p in enumerate(cyl):  # one axis
        for r in cyl[:j]:
            off = r.q[:3] - p.q[:3]
            off = float(np.linalg.norm(off - (off @ _dir(p)) * _dir(p)))
            if not r.steady or abs(_dir(p) @ _dir(r)) < 1 - 1e-12 or off > 0.25 * min(p.q[6], r.q[6]):
                continue
            q = fit("cylinder", np.r_[r.q[:3], p.q[3:]], s.FX[p.i], s.FA[p.i], tol / 2, "radius")
            if _moved(s, q, p) <= _room(p, _angle(p.q0[3:6], _dir(r))):
                p.q = q
                p.notes.append({"what": "coaxial", "to": r, "off": off})
                break
            kept.append({"shape": p, "to": r, "what": "coaxial", "off": off})
    round_ = [p for p in out if p.kind != "plane"]
    for j, p in enumerate(round_):  # one radius
        for r in round_[:j]:
            if p.kind != r.kind or p.side != r.side or any(x["what"] == "same" for x in r.notes):
                continue
            group = [r, *(x for x in round_ if any(y["what"] == "same" and y["to"] is r for y in x.notes)), p]
            both = float(np.average([x.q0[-1] for x in group], weights=[area(x) for x in group]))
            if max(abs(both - x.q0[-1]) / x.rough for x in group) > ROOM or abs(p.q[-1] - r.q[-1]) > 0.05 * both:
                continue
            p.notes.append({"what": "same", "to": r, "off": abs(p.q[-1] - r.q[-1])})
            for x in group:
                x.q[-1] = both
            break
    flat = [p for p in out if p.kind == "plane"]
    for j, p in enumerate(flat):  # one level
        for r in flat[:j]:
            if p.q[:3] @ r.q[:3] < 1 - 1e-12 or p.q[3] == r.q[3]:
                continue
            q = np.r_[p.q[:3], r.q[3]]
            if _moved(s, q, p) <= ROOM:
                p.notes.append({"what": "level", "to": r, "off": abs(p.q[3] - r.q[3])})
                p.q = q
                break
    return out, kept


# ---- inside and outside of the scan ---------------------------------------------------------------------------
class Inside:
    """Whether places are inside the scan, by how much of what is seen from there is its inner side (the winding number): it
    needs no closed mesh, as few scans have an underside, only that most of the surface is there."""

    def __init__(self, s: Surface):
        self.X = s.X
        self.V = np.stack([np.bincount(s.cell, s.FA * s.FN[:, k], len(s.X)) for k in range(3)], 1) * s.area

    def __call__(self, P: np.ndarray) -> np.ndarray:
        out = np.empty(len(P))
        for a in range(0, len(P), 500):
            d = self.X[None] - P[a : a + 500, None]
            r = np.maximum((d ** 2).sum(-1), 1e-6) ** 1.5
            out[a : a + 500] = ((d * self.V).sum(-1) / r).sum(1)
        return out / (4 * np.pi) > 0.5


# ---- parts, in units of size ------------------------------------------------------------------------------------
def _span(part: dict) -> np.ndarray:
    """Where along its axis, from its centre, a cylinder's two ends are."""
    c, a = np.array(part["centre"]), np.array(part["axis"])
    return np.array([(e["offset"] - np.dot(e["normal"], c)) / np.dot(e["normal"], a) for e in part["ends"]])


def _within(part: dict, P: np.ndarray, margin: float = 0.0) -> np.ndarray:
    if part["type"] == "block":
        n, d = np.array([f["normal"] for f in part["faces"]]), np.array([f["offset"] for f in part["faces"]])
        return (P @ n.T < d - margin).all(1)
    D = P - np.array(part["centre"])
    if part["type"] == "sphere":
        return (D ** 2).sum(1) < (part["radius"] - margin) ** 2
    a = np.array(part["axis"])
    ok = ((D - np.outer(D @ a, a)) ** 2).sum(1) < (part["radius"] - margin) ** 2
    for e in part["ends"]:
        ok &= P @ np.array(e["normal"]) < e["offset"] - margin
    return ok


def _places(part: dict) -> np.ndarray:
    """Places spread through a part, clear of its surface."""
    if part["type"] == "cylinder":
        t, a = np.sort(_span(part)), np.array(part["axis"])
        th = np.arange(12) * np.pi / 6
        ring = np.concatenate([[[0, 0]], *[np.c_[np.cos(th), np.sin(th)] * k for k in (0.4, 0.65, 0.85)]]) * part["radius"]
        z = t[0] + (np.arange(9) + 0.5) / 9 * (t[1] - t[0])
        return ((np.array(part["centre"]) + z[:, None] * a)[:, None] + (ring @ np.stack(_frame(a)))[None]).reshape(-1, 3)
    if part["type"] == "sphere":
        lo, hi = np.array(part["centre"]) - part["radius"], np.array(part["centre"]) + part["radius"]
    else:
        lo, hi = np.array(part["box"])
    g = (np.arange(12) + 0.5) / 12
    P = lo + np.stack(np.meshgrid(g, g, g, indexing="ij"), -1).reshape(-1, 3) * (hi - lo)
    return P[_within(part, P, 0.08 * float((hi - lo).min()))]


def _trim(m, faces):
    for f in faces:  # manifold3d keeps the side the normal points to
        m = m.trim_by_plane([-x for x in f["normal"]], -f["offset"])
    return m


def _poly(faces):
    """The block between these faces, or None when it has no end on some side."""
    from manifold3d import Manifold

    m = _trim(Manifold.cube([8, 8, 8], True), faces)
    if m.is_empty() or m.volume() < 1e-6 or np.abs(np.array(m.bounding_box())).max() > 3:
        return None
    return m


def _touches(s: Surface, a: Piece, b: Piece, gap: float) -> bool:
    from scipy.spatial import cKDTree

    return bool((cKDTree(s.X[a.cells]).query(s.X[b.cells])[0] < gap).sum() >= 6)


def _cylinder(s: Surface, p: Piece, flats: list[tuple[int, Piece]], inside: Inside, tol: float, k: int) -> dict:
    """A finite cylinder: each end at the flat face there (``how`` face, ``by`` which), else where the scan stops showing it
    (scan), or, when that is inside the object, on into it (inside); a hole that comes out where there is no face is open.
    ``beyond`` is how much of it is only there to join or cut cleanly, and no part of its length."""
    a, r = p.q[3:6], p.q[6]
    X, A = s.FX[p.i], s.FA[p.i]
    c = p.q[:3] + a * ((np.average(X, axis=0, weights=A) - p.q[:3]) @ a)
    lo, hi = sf._quantiles((X - c) @ a, A, (0.005, 0.995))
    th = np.arange(8) * np.pi / 4
    disc = c + np.concatenate([[[0, 0]], *[np.c_[np.cos(th), np.sin(th)] * m for m in (0.5 * r, max(0.8 * r, r - tol))]]) @ np.stack(_frame(a))
    ends: list[dict] = []
    for t, o in ((-lo, -a), (hi, a)):  # t along o
        best = None
        for j, f in flats:
            n = f.q[:3]
            if ends and ends[0]["by"] == j:
                continue
            slope = abs(n @ o)
            if slope < np.cos(np.radians(45)) or not _touches(s, p, f, max(4 * s.h, 5 * tol)):
                continue
            at = (f.q[3] - n @ c) / (n @ o)
            miss = abs(at - t)
            if miss < 5 * tol + 0.15 * r + r * np.sqrt(max(0.0, 1 - slope ** 2)) / slope and (best is None or miss < best[0]):
                best = (miss, at, j, n)
        if best:
            _, at, j, n = best
            on = n @ o < 0  # the face looks back at it: it stands on that face, or that is a hole's floor
            n = -n if on else n
            extra = OVERLAP if on and p.side > 0 else BEYOND if not on and p.side < 0 else 0.0
            ends.append({"normal": n.tolist(), "offset": float(n @ (c + (at + extra) * o)), "how": "face", "by": j, "beyond": extra})
            continue
        how, at, extra = "scan", t, 0.0
        if p.side > 0:
            step = max(2 * tol, 0.05 * r)
            z = t + step
            while z < t + r and inside(disc + z * o).all():
                how, at, z = "inside", z, z + step
        elif inside(disc + (t + 3 * tol) * o).mean() < 0.5:
            how, at, extra = "open", t + BEYOND, BEYOND
        ends.append({"normal": o.tolist(), "offset": float(o @ (c + at * o)), "how": how, "by": None, "beyond": extra})
    return {"type": "cylinder", "on": [k], "centre": c.tolist(), "axis": a.tolist(), "radius": float(r), "ends": ends}


def _cliques(ok: np.ndarray, most: int = 300) -> list[list[int]]:
    """The largest groups in which every two go together (Bron-Kerbosch)."""
    near = [set(np.flatnonzero(x).tolist()) for x in ok]
    out: list[list[int]] = []

    def go(r, p, x):
        if len(out) >= most:
            return
        if not p and not x:
            out.append(sorted(r))
            return
        pivot = max(sorted(p | x), key=lambda v: len(near[v] & p))
        for v in sorted(p - near[pivot]):
            go([*r, v], p & near[v], x & near[v])
            p, x = p - {v}, x | {v}

    go([], set(range(len(ok))), set())
    return sorted(out)


def _facet(s: Surface, p: Piece, tidied: list[Piece], tol: float) -> bool:
    """Is a flat face without clear edges only a flattish strip of a cylinder that was found? Such strips close no block."""
    if p.steady:
        return False
    X, A = s.X[p.cells], s.A[p.cells]
    for c in tidied:
        if c.kind == "cylinder" and c.steady and abs(p.q[:3] @ _dir(c)) < np.sin(np.radians(NEAR)):
            lo, hi = c.side * sf._quantiles(sf.distance("cylinder", c.q, X)[0], A, (0.02, 0.98))[:: c.side]
            if lo > -0.2 * c.q[6] and hi < sf.ABSORB * tol:
                return True
    return False


def _blocks(s: Surface, flats: list[tuple[int, Piece]], tol: float, sign: int) -> list[dict]:
    """The convex blocks between flat faces (sign 1), or the pockets (-1). Two faces can bound the same block when each has a fair
    part on the inner side of the other. One side may be missing, as the underside of what stood on a table is: the block then
    ends where the scan does."""
    n = np.array([sign * p.q[:3] for _, p in flats]).reshape(-1, 3)
    d = np.array([sign * p.q[3] for _, p in flats])
    if len(n) < 4:
        return []
    share = np.array([[np.average(s.X[p.cells] @ n[j] < d[j] + 2 * LOOSE * tol, weights=s.A[p.cells]) for j in range(len(n))] for _, p in flats])
    ok = (share > 0.15) & (share.T > 0.15)
    np.fill_diagonal(ok, False)
    out, seen = [], set()
    for group in _cliques(ok):
        if len(group) < 4:
            continue
        faces = [{"normal": n[j].tolist(), "offset": float(d[j]), "how": "face", "by": flats[j][0], "beyond": 0.0} for j in group]
        m = _poly(faces)
        for j in sorted(group, key=lambda j: -s.A[flats[j][1].cells].sum()) if m is None else []:
            sides = [s.X[flats[g][1].cells] for g in group if abs(n[g] @ n[j]) < 0.5]
            if len(sides) < 3:
                continue
            at = max(float(np.quantile(x @ -n[j], 0.995)) for x in sides)
            cap = {"normal": (-n[j]).tolist(), "offset": at + (BEYOND if sign < 0 else 0), "how": "scan" if sign > 0 else "open", "by": None,
                   "beyond": BEYOND if sign < 0 else 0.0}
            m = _poly([*faces, cap])
            if m is not None:
                faces.append(cap)
                break
        if m is None:
            continue
        mesh = m.to_mesh64()
        v, f = np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts)
        g = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        area = np.linalg.norm(g, axis=1) / 2
        g /= np.maximum(2 * area, 1e-30)[:, None]
        faces = [x for x in faces if area[(g @ np.array(x["normal"]) > 1 - 1e-6) & (np.abs(v[f[:, 0]] @ np.array(x["normal"]) - x["offset"]) < 1e-6)].sum() > 1e-5]
        by = sorted(x["by"] for x in faces if x["by"] is not None)
        if len(by) < 4 or tuple(by) in seen:
            continue
        seen.add(tuple(by))
        out.append({"type": "block", "on": by, "faces": faces, "box": [v.min(0).tolist(), v.max(0).tolist()], "corners": v.tolist(), "volume": float(m.volume())})
    return out


def _volume(part: dict) -> float:
    if part["type"] == "block":
        return part["volume"]
    r = part["radius"]
    return 4 / 3 * np.pi * r ** 3 if part["type"] == "sphere" else float(np.pi * r ** 2 * np.ptp(_span(part)))


def parts(s: Surface, tidied: list[Piece], measures: list[dict], tol: float) -> list[dict]:
    """The parts the surfaces make, the largest first, each with a proposal: ``op`` add or subtract, ``use``, and ``why`` not.
    ``on``: the surfaces it rests on, as places in ``tidied``."""
    inside = Inside(s)
    flats = [(k, p) for k, p in enumerate(tidied) if p.kind == "plane"]
    out = []
    for k, p in enumerate(tidied):
        op = "add" if p.side > 0 else "subtract"
        if p.kind == "cylinder":
            out.append({**_cylinder(s, p, flats, inside, tol, k), "op": op})
        elif p.kind == "sphere":
            out.append({"type": "sphere", "on": [k], "centre": p.q[:3].tolist(), "radius": float(p.q[3]), "op": op})
    whole = [(k, p) for k, p in flats if not _facet(s, p, tidied, tol)]
    out += [{**b, "op": op} for sign, op in ((1, "add"), (-1, "subtract")) for b in _blocks(s, whole, tol, sign)]
    for x in out:
        x["volume"], x["why"] = _volume(x), []
        loose = [k for k in x["on"] if not measures[k]["steady"]]
        if loose:
            x["why"].append({"what": "unsteady", "on": loose})
        m = measures[x["on"][0]]
        if x["type"] == "cylinder" and m["arc"] < TURN:
            x["why"].append({"what": "arc", "value": m["arc"]})
        if x["type"] != "block" and (m["plus_minus"] or 0) > 0.1 * m["diameter"]:
            x["why"].append({"what": "open"})
    out.sort(key=lambda x: (-x["volume"], x["on"]))
    P = [_places(x) for x in out]
    IN = [inside(p) if len(p) else np.zeros(0, bool) for p in P]
    for x, p, i in zip(out, P, IN):  # the holes first: what they take away is not missing from the rest
        full = float(i.mean()) if len(p) else 1.0
        if x["op"] == "subtract" and full > 1 - FILLED:
            x["why"].append({"what": "full", "value": full})
    holes = [x for x in out if x["op"] == "subtract" and not x["why"]]
    used: list[dict] = []
    for x, p, i in zip(out, P, IN):
        if x["op"] != "add":
            continue
        rest = np.ones(len(p), bool)
        for h in holes:
            rest &= ~_within(h, p, -2 * tol)
        empty = float(1 - i[rest].mean()) if rest.any() else 1.0
        if empty > 1 - FILLED:
            x["why"].append({"what": "out", "value": empty})
        elif not x["why"]:
            mine = np.r_[p, np.concatenate([s.X[tidied[k].cells] for k in x["on"]])]
            have = np.zeros(len(mine), bool)
            for y in used:
                have |= _within(y, mine, -2 * tol)
            if have[: len(p)].mean() > 0.98 and have[len(p) :].mean() > 0.9:
                x["why"].append({"what": "within"})
            else:
                used.append(x)
    for x, p in zip(out, P):
        if x["op"] == "subtract" and not x["why"] and not any(_within(y, p).any() for y in used):
            x["why"].append({"what": "nothing"})
    # the same faces make more than one block: one left out is no news when all its faces bound parts in use
    busy = {k for x in out if not x["why"] for k in [*x["on"], *(f["by"] for f in x.get("ends", []))]}
    out = [x for x in out if x["type"] != "block" or not x["why"] or not busy.issuperset(x["on"])]
    for n, x in enumerate(out):
        x.update(id=f"p{n + 1}", use=not x["why"])
        x.pop("box", None)
    return out


def to_scan(part: dict, size: float, centre) -> dict:
    """The same part in the scan's own units."""
    c = np.array(centre)
    out = {**part, "volume": part["volume"] * size ** 3}
    if "radius" in part:
        out.update(radius=part["radius"] * size, centre=(np.array(part["centre"]) * size + c).tolist())
    for k in ("ends", "faces"):
        if k in part:
            out[k] = [{**f, "offset": f["offset"] * size + float(np.dot(f["normal"], c)), "beyond": f["beyond"] * size} for f in part[k]]
    if "corners" in part:
        out["corners"] = (np.array(part["corners"]) * size + c).tolist()
    if "straight" in part:
        out["straight"] = part["straight"] * size
    if part["type"] == "cylinder":
        t = _span(out)
        out.update(length=float(np.ptp(t) - sum(e["beyond"] for e in out["ends"])), centre=(np.array(out["centre"]) + np.array(out["axis"]) * t.mean()).tolist())
    return out


def _sizes(part: dict) -> list[float]:
    """A block's three sizes, the largest first: between the faces that look away from each other, or, when it is not that square,
    those of the box around it, along its largest face."""
    n, d = np.array([f["normal"] for f in part["faces"]]), np.array([f["offset"] - f["beyond"] for f in part["faces"]])
    out = [float(d[i] + d[j]) for i in range(len(n)) for j in range(i) if n[i] @ n[j] < -np.cos(np.radians(3))]
    if len(out) != 3 or len(n) != 6:
        v, best = np.array(part["corners"]), None
        for a in n:
            for b in n:
                w = b - (a @ b) * a
                if np.linalg.norm(w) > 0.5:
                    w = _unit(w)
                    box = [float(np.ptp(v @ x)) for x in (a, w, np.cross(a, w))]
                    if best is None or np.prod(box) < np.prod(best) * (1 - 1e-9):
                        best = box
        out = best
    return sorted(out, reverse=True)


def plan(s: Surface, shapes: list[Shape], owner, absorbed, found: list[dict], tol: float, clean: bool = True) -> dict:
    """The parts proposed for the shapes found, in the scan's own units and with ids: ``surfaces``, each with where it came
    from (``origin``), its measurements and what was changed, and ``parts`` resting on them (``on``). ``clean`` False: no tidying."""
    p = pieces(s, shapes, owner, absorbed, [m["steady"] for m in found])
    kept: list[dict] = []
    if clean:
        p, kept = tidy(s, p, tol)
        own, ab, _ = sf.assign(s, [Shape(x.kind, x.q, x.side, x.cells) for x in p], tol)
    else:
        own, ab = owner, absorbed
    ids = {id(x): "+".join(str(k + 1) for k in x.of) for x in p}
    out = []
    for k, x in enumerate(p):
        m = sf.measure(s, Shape(x.kind, x.q, x.side, x.cells), np.flatnonzero((own == k) & ~ab), np.flatnonzero((own == k) & ab), tol) if clean else dict(found[k])
        m["steady"] = x.steady
        was = [{y: found[j][y] for y in ("kind", "diameter", "plus_minus", "length", "width") if y in found[j]} for j in x.of]
        d = [w["diameter"] for w in was if "diameter" in w]
        if len(d) > 1 and m.get("plus_minus"):  # what it was joined from doesn't agree better than this
            m["plus_minus"] = max(m["plus_minus"], (max(d) - min(d)) / 2)
        notes = [{**n, **({"to": ids[id(n["to"])]} if n.get("to") else {}), **({"off": n["off"] * s.size} if "off" in n else {})} for n in x.notes]
        out.append({"id": ids[id(x)], "origin": "search", "of": x.of, **m, "was": was, "notes": notes})
    name = lambda k: None if k is None else out[k]["id"]  # noqa: E731
    made = []
    for x in parts(s, p, out, tol):
        x = to_scan({**x, "origin": "search"}, s.size, s.centre)
        x["on"] = [name(k) for k in x["on"]]
        x["why"] = [{**w, **({"on": [name(k) for k in w["on"]]} if "on" in w else {})} for w in x["why"]]
        for f in x.get("ends", x.get("faces", [])):
            f["by"] = name(f["by"])
        if x["type"] == "block":
            x["sizes"] = _sizes(x)
            x.pop("corners")
        made.append(x)
    kept = [{**k, "shape": ids[id(k["shape"])], "to": ids[id(k["to"])], **({"off": k["off"] * s.size} if "off" in k else {})} for k in kept]
    return {"surfaces": out, "parts": made, "kept": kept}


# ---- the solid --------------------------------------------------------------------------------------------------
class NoSolid(ValueError):
    """The chosen parts make no solid; the message says why."""


def _make(part: dict, size: float, centre: np.ndarray):
    """One part as a manifold3d solid, in units of the size around the object's middle."""
    from manifold3d import Manifold

    planes = [{"normal": f["normal"], "offset": (f["offset"] - float(np.dot(f["normal"], centre))) / size} for f in part.get("ends", part.get("faces", []))]
    if part["type"] == "block":
        m = _trim(Manifold.cube([8, 8, 8], True), planes)
        if not m.is_empty() and np.abs(np.array(m.bounding_box())).max() > 3.9:
            raise NoSolid("a block has no end on one side")
        return m
    r, c = part["radius"] / size, (np.array(part["centre"]) - centre) / size
    if part["type"] == "sphere":  # with ends: only a cap of it
        return _trim(Manifold.sphere(r, BALL).translate(c.tolist()), planes)
    a = _unit(np.array(part["axis"], float))
    u, b = _frame(a)
    t = _span({"centre": c, "axis": a, "ends": planes})
    tilt = np.array([abs(np.dot(f["normal"], a)) for f in planes])
    slant = r * np.sqrt(np.maximum(0.0, 1 - tilt ** 2)) / tilt
    slant[tilt > 1 - 1e-12] = 0
    j, k = (0, 1) if t[0] < t[1] else (1, 0)
    lo, hi = t[j] - 1.01 * slant[j], t[k] + 1.01 * slant[k]
    if part["type"] == "slot":  # a cylinder drawn out along ``along``: its two round ends are ``straight`` apart
        u = _unit(np.array(part["along"], float))
        b, by = np.cross(a, u), part["straight"] / size / 2 * u
        m = Manifold.batch_hull([Manifold.cylinder(hi - lo, r, r, SEGMENTS).transform(np.c_[u, b, a, c + lo * a + x]) for x in (-by, by)])
    else:
        m = Manifold.cylinder(hi - lo, r, r, SEGMENTS).transform(np.c_[u, b, a, c + lo * a])
    return _trim(m, [f for f, x in zip(planes, slant) if x])


def assemble(chosen: list[dict], size: float, centre):
    """The parts put together, as a manifold3d solid in units of the size around the object's middle: those a search found are added, then the
    ones to subtract are taken away; the user's details come after them, one by one in their order. And which part each of its originals is."""
    from manifold3d import Error, Manifold

    centre = np.array(centre, float)
    if not any(p["op"] == "add" for p in chosen):
        raise NoSolid("nothing is added: choose at least one part to add")
    body, ids = Manifold(), {}
    mine = lambda p: p.get("origin") == "user"  # noqa: E731
    order = [n for op in ("add", "subtract") for n, p in enumerate(chosen) if p["op"] == op and not mine(p)] + [n for n, p in enumerate(chosen) if mine(p)]
    for n in order:
        p = chosen[n]
        m = _make(p, size, centre)
        if m.status() != Error.NoError or m.is_empty():
            raise NoSolid(f"part {p.get('id', n + 1)} has no volume")
        m = m.as_original()
        ids[m.original_id()] = n
        body = body + m if p["op"] == "add" else body - m
    return body, ids


def solid(chosen: list[dict], size: float, centre) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """The parts put together (``assemble``): (vertices, faces, which part each face comes from, about it).
    It is checked: closed, every edge between two faces wound alike, with a volume. Raises ``NoSolid``."""
    from manifold3d import Error

    centre = np.array(centre, float)
    body, ids = assemble(chosen, size, centre)
    if body.status() != Error.NoError:
        raise NoSolid(f"the parts don't make a solid ({body.status().name})")
    if body.is_empty() or body.volume() < 1e-9:
        raise NoSolid("nothing is left: the subtracted parts take all of it away")
    mesh = body.to_mesh64()
    v, f = np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts).astype(np.int64)
    part, run = np.zeros(len(f), np.int64), np.asarray(mesh.run_index) // 3
    for k, i in enumerate(np.asarray(mesh.run_original_id)):
        part[run[k] : run[k + 1]] = ids[int(i)]
    a, b = np.asarray(mesh.merge_from_vert, np.int64), np.asarray(mesh.merge_to_vert, np.int64)
    if len(a):  # vertices kept apart where parts meet, as one
        to = np.arange(len(v))
        to[a] = b
        while (to[to] != to).any():
            to = to[to]
        f = to[f]
    used, f = np.unique(f, return_inverse=True)
    v, f = v[used], f.reshape(-1, 3)
    problem = not_closed(v, f)
    if problem:
        raise NoSolid(f"the parts don't make a closed solid ({problem})")
    return v * size + centre, f, part, {"volume": float(body.volume() * size ** 3), "bodies": len(body.decompose()), "faces": len(f)}


def not_closed(v: np.ndarray, f: np.ndarray) -> str | None:
    """What keeps a mesh from being a closed, consistently wound surface around a volume, or None."""
    if not len(f) or not np.isfinite(v).all():
        return "it is empty"
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    if (e[:, 0] == e[:, 1]).any():
        return "a face without area"
    a, b = np.sort(e[:, 0] * len(v) + e[:, 1]), np.sort(e[:, 1] * len(v) + e[:, 0])
    if (a[1:] == a[:-1]).any() or (a != b).any():
        return "an open or doubled edge"
    t = v[f]
    return None if np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() > 0 else "it is inside out"


def distances(P: np.ndarray, v: np.ndarray, f: np.ndarray, size: float, centre, signed: bool = True) -> np.ndarray:
    """How far places are from a mesh, in units of the size; signed (the mesh has to be closed): positive outside it."""
    import open3d as o3d

    scene = o3d.t.geometry.RaycastingScene()
    to = lambda x: o3d.core.Tensor(((np.asarray(x) - centre) / size).astype(np.float32))  # noqa: E731
    scene.add_triangles(to(v), o3d.core.Tensor(f.astype(np.uint32)))
    q = to(P)
    return (scene.compute_signed_distance(q, nsamples=3) if signed else scene.compute_distance(q)).numpy().astype(float)
