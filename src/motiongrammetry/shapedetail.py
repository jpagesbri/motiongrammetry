"""Details the user points at: an area of the scan the shapes left out ("this matters") becomes one clean part of the model (#88).

The user marks an area and may choose what it is (``KINDS``); everything else is read from the scan, against the model without it (``Base``):

- whether it adds or cuts: the side of the model's surface the area is on;
- its clean outline: of all rectangles (or circles) on the area's plane, the one that overlaps it best. Its edge runs where the scan is as
  near the detail's own face as the model's surface, half way up its sides: a scan rounds edges off, and there that changes nothing;
- its directions: put in line with the model's own where the scan leaves that open, as shapesolid's ``tidy`` does;
- where it ends: a block or peg goes down into the model until all of it is inside, whatever that surface's form; a pocket or
  hole opens outwards and is as deep as the scan shows.

``KINDS`` are tried and the one that explains the area best is suggested. One that does not explain it gives no part, with the reason: none is
made up. Where the scan is too weak for that, the user can say what is there and type all of its sizes (``by_hand``): only its place, its direction and,
when the scan shows it at all, whether it adds or cuts are then read from the scan.

The measuring is always against the model as measured. When sizes of its parts were typed (shapeedit.py), the detail is put on that other model
(``onto``), moved as far as the surface it is on. The result is a part like those of a search (shapesolid.py), with ``origin`` "user", so all that is done with the model includes it.
Lengths in here are in units of the object's size, as in shapefit; there is no chance in any of it.
"""

from __future__ import annotations

import functools

import numpy as np

from . import shapefit as sf
from . import shapesolid as sl
from .shapefit import ABSORB, ANGLE, LOOSE, Shape, Surface, _unit
from .shapesolid import BEYOND, NEAR, OVERLAP, ROOM, _angle, _frame, _rms

KINDS = ("rectangle", "circle", "cylinder", "sphere")
BY_HAND = ("circle", "rectangle", "slot")
SIZES = {"slot": ("length", "width", "height"), "rectangle": ("length", "width", "height"), "circle": ("diameter", "height"), "cylinder": ("diameter", "length"), "sphere": ("diameter",)}
EXPLAINS = 0.5    # of how far the area is from the model, a shape has to take away at least this much
WELL = 0.7        # and under this it is said to be a rough match
CLEAR = 4.0       # x the scan's roughness: a detail lower or narrower (x 3) than that is hardly told from it
WORTH = {"rectangle": 1.0, "circle": 1.0, "cylinder": 0.98, "sphere": 0.95}  # as shapefit.WORTH: curved ones match more by chance
SHARED = 0.65     # what a flat face's outline and the clean one share, of all they cover
MIN_FACES = 12
SHOWN = 3.0       # x what the scan does at other places around it: then a marked area goes in or out, however little
SPLIT = np.array([[i + 1 / 3, j + 1 / 3, 10 / 3 - i - j] for i in range(4) for j in range(4 - i)]
                 + [[i + 2 / 3, j + 2 / 3, 8 / 3 - i - j] for i in range(3) for j in range(3 - i)]) / 4  # the middles of the 16 parts of a face


class NoFit(ValueError):
    """The area gives no such part: ``why`` = {"what": …} says the reason (``shapemodel.why_text``)."""

    def __init__(self, what: str, **more):
        super().__init__(what)
        self.why = {"what": what, **more}


class Base:
    """The model without the detail, as closed solid, and the scan against it: ``d`` how far outside it each face of the scan is."""

    def __init__(self, s: Surface, chosen: list[dict], surfaces: list[dict], tol: float):
        import open3d as o3d

        self.s, self.tol, self.chosen = s, tol, chosen
        self.body, _ = sl.assemble(chosen, s.size, s.centre)
        mesh = self.body.to_mesh64()
        self.scene = o3d.t.geometry.RaycastingScene()
        self.scene.add_triangles(o3d.core.Tensor(np.asarray(mesh.vert_properties)[:, :3].astype(np.float32)), o3d.core.Tensor(np.asarray(mesh.tri_verts).astype(np.uint32)))
        self.T = lambda x: o3d.core.Tensor(np.asarray(x, np.float32))
        used = {k for p in chosen for k in [*p["on"], *(f["by"] for f in p.get("ends", p.get("faces", [])))]}
        self.dirs: list[tuple[np.ndarray, str | None]] = []  # the directions of what it is made of, the largest first
        self.round: list[tuple[np.ndarray, np.ndarray, str]] = []
        for x in surfaces:
            a = x.get("normal") or x.get("axis")
            if x["id"] in used and a:
                a = np.array(a)
                if all(_angle(a, b) > 0.01 for b, _ in self.dirs):
                    self.dirs.append((a, x["id"]))
                if "axis" in x:
                    self.round.append(((np.array(x["centre"]) - s.centre) / s.size, a, x["id"]))
        off = lambda f: (f["offset"] - f["beyond"] - float(np.dot(f["normal"], s.centre))) / s.size  # noqa: E731
        self.faces = [(np.array(f["normal"]), off(f), f["by"]) for p in chosen if p["op"] == "add" for f in p.get("ends", p.get("faces", []))]
        for j, (a, _) in enumerate(self.dirs[:]):
            for b, _ in self.dirs[:j]:
                c = np.cross(a, b)
                if abs(a @ b) < 1e-6 and all(_angle(c, e) > 0.01 for e, _ in self.dirs):
                    self.dirs.append((_unit(c), None))

    @functools.cached_property
    def d(self) -> np.ndarray:
        return self.off(self.s.FX)

    def off(self, P) -> np.ndarray:
        """Signed distance from the model, positive outside it."""
        return self.scene.compute_signed_distance(self.T(P), nsamples=3).numpy().astype(float)

    def way(self, P) -> np.ndarray:
        """The model's own direction outwards at the places nearest to these."""
        return self.scene.compute_closest_points(self.T(P))["primitive_normals"].numpy().astype(float)

    def foot(self, p) -> tuple[np.ndarray, np.ndarray, int]:
        """The place on the model nearest to this one, the way its surface faces there, and which of its parts that is (its place in ``chosen``)."""
        got = self.scene.compute_closest_points(self.T(p[None]))
        at, facet = got["points"].numpy()[0].astype(float), got["primitive_normals"].numpy()[0].astype(float)
        best = None
        for j, x in enumerate(self.chosen):
            c = (np.array(x.get("centre", self.s.centre)) - self.s.centre) / self.s.size
            ends = [(abs((f["offset"] - f["beyond"] - np.dot(f["normal"], self.s.centre)) / self.s.size - np.dot(f["normal"], at)), np.array(f["normal"])) for f in x.get("ends", x.get("faces", []))]
            if "radius" in x and x["type"] != "slot":
                d = at - c
                d = d if x["type"] == "sphere" else d - (d @ np.array(x["axis"])) * np.array(x["axis"])
                r = float(np.linalg.norm(d))
                ends.append((abs(r - x["radius"] / self.s.size), d / max(r, 1e-12)))
            for off, n in ends:
                n = n if x["op"] == "add" else -n
                if n @ facet > 0.99 and (best is None or off < best[0] - 1e-6):
                    best = (off, n, j)
        return (at, best[1], best[2]) if best and best[0] < 1e-3 else (at, facet, -1)

    def through(self, P, way, enter: bool) -> np.ndarray:
        """How far from each place along ``way`` until it is inside the model (``enter``) or out of it again; inf: never, 0: it is already."""
        P = np.asarray(P, float)
        t = self.scene.cast_rays(self.T(np.c_[P, np.broadcast_to(way, P.shape)]))["t_hit"].numpy().astype(float)
        return np.where((self.off(P) < 0) == enter, 0.0, t)


def _reach(base: Base, p, n, sign: int) -> float:
    """How high a place is over the model's surface along ``n`` (sign 1), or how deep in it (-1); below 0: it is past it. inf: there is none."""
    t = base.through(p[None], -n, True)[0] if sign > 0 else base.through(p[None], n, False)[0]
    return float(t) if t > 0 else -float(base.through(p[None], n, False)[0] if sign > 0 else base.through(p[None], -n, True)[0])


class Area:
    """The marked faces against the model: which side of it they are on, how far, and how rough the scan is beside them."""

    def __init__(self, base: Base, i: np.ndarray):
        s, tol = base.s, base.tol
        if len(i) < MIN_FACES:
            raise NoFit("tiny")
        self.base, self.i, self.w, d = base, i, s.FA[i], base.d[i]
        self.X, self.N = s.FX[i], s.FN[i]
        out, inn = (float((self.w * np.maximum(k * d, 0)).sum()) for k in (1, -1))
        self.sign = 1 if out >= inn else -1
        self.d = self.sign * d
        self.high = float(sf._quantiles(self.d, self.w, (0.9,))[0])
        self.extent = float(np.linalg.norm(np.ptp(self.X, axis=0)))
        self.middle = np.average(self.X, axis=0, weights=self.w)
        # what is beside it: how far the scan is from the model where the model is right
        r = np.linalg.norm(s.FX - self.middle, axis=1) < 0.75 * self.extent + 4 * s.h
        r[i] = False
        r &= np.abs(base.d) < LOOSE * tol
        self.rough = _rms(base.d[r], s.FA[r]) if s.FA[r].sum() > 0.2 * self.w.sum() else tol / 2
        self.rough = max(sl.FLOOR, self.rough)
        if self.high < max(1.5 * self.rough, 0.5 * tol):
            raise NoFit("flush")
        if min(out, inn) > 0.4 * max(out, inn):
            raise NoFit("mixed")
        self.core = self.d > self.high / 2
        g = self.w[self.core] @ base.way(self.X[self.core])
        self.way = _unit(g) if np.linalg.norm(g) > 0.3 * self.w[self.core].sum() else None  # None: all the way around it


# ---- the flat ones: a clean outline on the area's own plane ------------------------------------------------------------------
def _plane(a: Area) -> tuple[np.ndarray, np.ndarray, bool]:
    """The flat face in the area that looks the way the model does there: (plane, the faces on it, is it flat at all)."""
    tol, X, N, w, best = a.base.tol, a.X, a.N, a.w, None
    if a.way is None:
        raise NoFit("around")
    core = np.flatnonzero(a.core)
    for c in core[np.linspace(0, len(core) - 1, min(len(core), 24)).astype(int)]:
        for share in (0.15, 0.35):
            j = np.flatnonzero((np.linalg.norm(X - X[c], axis=1) < share * a.extent) & (N @ N[c] > 0.5))
            if len(j) < 6:
                continue
            for _ in range(8):
                q = sf._start("plane", X[j], N[j], w[j])[0]
                on = np.flatnonzero((np.abs(X @ q[:3] - q[3]) < LOOSE * tol) & (N @ q[:3] > ANGLE))
                if len(on) < 6 or np.array_equal(on, j):
                    break
                j = on
            if len(on) >= 6:
                score = w[on].sum() * max(0.0, q[:3] @ a.way) ** 2 * (np.average(a.d[on], weights=w[on]) > 0.4 * a.high)
                if best is None or score > best[0] + 1e-12:
                    best = (score, q, on)
    top = core[a.N[core] @ a.way > 0.5]
    if best and best[0] > 0.25 * w[top].sum():
        _, q, on = best
        return sl.fit("plane", q, X[on], w[on], tol / 2), on, True
    # a dent or a bump rather than a face: the plane its deepest or highest part is on
    if len(top) < 6:
        raise NoFit("noflat")
    q = sf._start("plane", X[top], N[top], w[top])[0]
    q = q if q[:3] @ a.way > np.cos(np.radians(25)) else np.r_[a.way, 0]
    q[3] = sf._quantiles(X[top] @ q[:3], w[top], (0.5,))[0]
    return q, top, False


def _lined(a: Area, q, on, line) -> tuple[np.ndarray, list]:
    """The plane in line with one of the model's directions, or square to one, if the scan leaves it open (``line`` True: if it is near at all)."""
    X, w, n = a.X[on], a.w[on], q[:3]
    rough = np.hypot(max(sl.FLOOR, _rms(X @ n - q[3], w)), a.rough)
    cand = [(_angle(n, g), False, g, k) for g, k in a.base.dirs]
    cand = sorted((c for c in cand if c[0] < NEAR), key=lambda c: round(c[0], 9)) + [c for c in ((90 - _angle(n, g), True, g, k) for g, k in a.base.dirs) if c[0] < NEAR]
    for angle, across, g, k in cand if line is not False else []:
        new = _unit(n - (n @ g) * g) if across else g if n @ g > 0 else -g
        o = sf._quantiles(X @ new, w, (0.5,))[0]
        if line or _rms(X @ new - o - (X @ n - q[3]), w) <= ROOM * rough:
            return np.r_[new, o], [{"what": "square" if across != (k in {r[2] for r in a.base.round}) else "parallel", "to": k, "angle": angle}]
    return q, [{"what": "kept", "to": cand[0][3], "angle": cand[0][0]}] if cand and cand[0][0] > 0.5 else []


def _overlap(U, w, total, kind, z) -> float:
    """What two outlines share, of all they cover: the marked one, as points with their areas, and a clean one."""
    if kind == "circle":
        inside, area = w[((U - z[:2]) ** 2).sum(1) < z[2] ** 2].sum(), np.pi * z[2] ** 2
    else:
        inside, area = w[(U[:, 0] > z[0]) & (U[:, 0] < z[1]) & (U[:, 1] > z[2]) & (U[:, 1] < z[3])].sum(), (z[1] - z[0]) * (z[3] - z[2])
    return float(inside / (total + area - inside)) if area > 0 else 0.0


def _rect(U, w, total, z=None, rounds=4) -> tuple[float, np.ndarray]:
    """The upright rectangle that overlaps flat points best: each side in turn where it does so most, until none moves."""
    z = np.array([U[:, 0].min(), U[:, 0].max(), U[:, 1].min(), U[:, 1].max()]) if z is None else np.array(z, float)
    got = -1.0
    for _ in range(rounds):
        for k in range(4):
            x, y, (lo, hi) = U[:, k // 2], U[:, 1 - k // 2], (z[2:] if k < 2 else z[:2])
            j = np.flatnonzero((y > lo) & (y < hi) & ((x < z[k + 1]) if k % 2 == 0 else (x > z[k - 1])))
            if len(j) < 3:
                continue
            j = j[np.argsort(-x[j] if k % 2 == 0 else x[j], kind="stable")]  # from the other side outwards
            at, inside = x[j], np.cumsum(w[j])
            area = np.abs(at - (z[k + 1] if k % 2 == 0 else z[k - 1])) * (hi - lo)
            z[k] = at[np.argmax(inside / (total + area - inside))]
        now = _overlap(U, w, total, "rectangle", z)
        if now <= got + 1e-6:
            break
        got = now
    return got, z


def _round(U, w, total) -> tuple[float, np.ndarray]:
    z = np.r_[np.average(U, axis=0, weights=w), np.sqrt(total / np.pi)]
    got, step = _overlap(U, w, total, "circle", z), 0.25 * z[2]
    while step > 0.004 * z[2]:
        tries = [z + step * np.array(m) for m in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1), (0.7, 0, 0.7), (-0.7, 0, 0.7),
                                                  (0, 0.7, 0.7), (0, -0.7, 0.7), (0.7, 0, -0.7), (-0.7, 0, -0.7), (0, 0.7, -0.7), (0, -0.7, -0.7))]
        s = [_overlap(U, w, total, "circle", t) if t[2] > 0 else 0 for t in tries]
        k = int(np.argmax(s))
        if s[k] > got:
            got, z = s[k], tries[k]
        else:
            step /= 2
    return got, z


def _region(a: Area, q, share: float = 0.5) -> np.ndarray:
    """The marked faces that are the detail's own: nearer its plane than the model's surface (with another ``share``, higher or lower on its sides)."""
    up = np.abs(a.X @ q[:3] - q[3])
    return np.flatnonzero((a.d > np.maximum(share * (np.maximum(a.d, 0) + up), 0.5 * a.rough)) & (a.N @ q[:3] > 0))


def _outline(a: Area, q, kind: str, line, notes: list) -> dict:
    """The clean outline on the plane: its middle, its directions ``u`` and ``v``, half its sizes and how far each may be off."""
    u, v = _frame(q[:3])

    def flat(share):
        j = _region(a, q, share)
        w = a.w[j] * np.abs(a.N[j] @ q[:3]) * a.base.s.area
        P = (SPLIT @ a.base.s.corners[a.i[j]]).reshape(-1, 3) @ np.c_[u, v]  # 16 places on each face: by their middles alone the edges come out short
        k = np.linspace(0, len(P) - 1, min(len(P), 6000)).astype(int)
        w, total = np.repeat(w, len(SPLIT))[k], float(w.sum())
        return P[k], w * total / max(w.sum(), 1e-30), total

    U, w, total = flat(0.5)
    if len(U) < 6:
        raise NoFit("noflat")
    lower, upper = flat(0.35), flat(0.65)
    if kind == "circle":
        fit, z = _round(U, w, total)
        r = [np.sqrt(t / np.pi) for _, _, t in (lower, upper)]
        return {"fit": fit, "at": q[:3] * q[3] + z[0] * u + z[1] * v, "u": u, "v": v, "half": [z[2], z[2]], "pm": [abs(r[0] - r[1])] * 2}
    turn = lambda U, t: U @ np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])  # noqa: E731
    best = (-1.0, 0.0, None)
    for step, steps in ((6.0, 15), (2.0, 5), (0.5, 7)):  # degrees
        for k in range(steps):
            t = k * step if step == 6 else mid + (k - steps // 2) * step
            fit, z = _rect(turn(U, np.radians(t)), w, total, rounds=2 if step > 1 else 4)
            if fit > best[0] + 1e-9:
                best = (fit, t, z)
        mid = best[1]
    fit, t, z = best
    if line is not False:  # its sides along the model's own directions
        along = [(np.degrees(np.arctan2(g @ v, g @ u)), g, k) for g, k in a.base.dirs if np.linalg.norm(g - (g @ q[:3]) * q[:3]) > 0.7]
        off = [((x - t + 45) % 90 - 45, k) for x, _, k in along]
        off = [x for x in off if abs(x[0]) < NEAR]
        if off:
            by, k = min(off, key=lambda x: round(abs(x[0]), 6))
            f2, z2 = _rect(turn(U, np.radians(t + by)), w, total)
            if line or f2 > fit - 0.03 or f2 > 0.96 * fit:
                fit, t, z = f2, t + by, z2
                if abs(by) > 0.25:
                    notes.append({"what": "turned", "to": k, "angle": float(abs(by))})
    c, n = np.cos(np.radians(t)), np.sin(np.radians(t))
    e, f = c * u + n * v, -n * u + c * v
    if line is not False:  # and level with a face of the model that one ends beside: there the scan has rounded both edges off
        for k in range(4):
            out = (e, f)[k // 2] * (1 if k % 2 else -1)
            near = [(abs(o - q[3] * (q[:3] @ g) - (z[k] if k % 2 else -z[k])), o - q[3] * (q[:3] @ g), by) for g, o, by in a.base.faces if g @ out > 1 - 1e-6]
            if near and near[0][0] > 1e-9:
                gap, o, by = min(near, key=lambda x: x[0])
                if gap < (3 if line else 1) * max(a.rough, a.base.tol):
                    z[k] = o if k % 2 else -o
                    notes.append({"what": "level", "to": by, "off": float(gap)})
    ends = [_rect(turn(U2, np.radians(t)), w2, t2, z)[1] if len(U2) > 5 else z for U2, w2, t2 in (lower, upper)]
    pm = [abs((ends[0][k + 1] - ends[0][k]) - (ends[1][k + 1] - ends[1][k])) / 2 for k in (0, 2)]
    out = {"fit": _overlap(turn(U, np.radians(t)), w, total, "rectangle", z), "at": q[:3] * q[3] + (z[0] + z[1]) / 2 * e + (z[2] + z[3]) / 2 * f, "u": e, "v": f, "half": [(z[1] - z[0]) / 2, (z[3] - z[2]) / 2], "pm": pm}
    if out["half"][0] < out["half"][1]:
        out.update(u=f, v=-e, half=out["half"][::-1], pm=pm[::-1])
    return out


def _grid(o: dict, kind: str) -> np.ndarray:
    """Places over the outline, its middle first and its corners among them."""
    k = np.linspace(-1, 1, 9) * 0.999
    if kind == "slot":
        th, r = np.arange(24) * np.pi / 12, o["half"][1] / o["half"][0]
        P = np.concatenate([[[0, 0]], np.c_[k, 0 * k], *[np.c_[np.cos(th) * r + np.sign(np.cos(th)) * (1 - r), np.sin(th)] * m for m in (0.5, 0.999)]])
    elif kind == "circle":
        th = np.arange(24) * np.pi / 12
        P = np.concatenate([[[0, 0]], *[np.c_[np.cos(th), np.sin(th)] * r for r in (0.25, 0.5, 0.75, 0.999)]])
    else:
        P = np.stack(np.meshgrid(k, k), -1).reshape(-1, 2)
        P = P[np.argsort((P ** 2).sum(1), kind="stable")]
    return o["at"] + (P * o["half"]) @ np.stack([o["u"], o["v"]])


def _size(key: str, measured: float, pm: float, typed: dict) -> dict:
    return {"key": key, "value": float(typed.get(key, measured)), "measured": float(measured), "pm": float(pm), "typed": key in typed}


def _placed(onto: Base, sign: int, P, n, top: float) -> list[dict]:
    """The two ends of a flat detail whose face is at ``top`` along ``n``: ``P`` are places over its outline, on that face."""
    if sign > 0:  # down until all of it is inside, but never out of the other side
        t = onto.through(P, -n, True)
        hits = np.isfinite(t) & (t < 1)
        if not hits.any():
            raise NoFit("nojoin")
        far = t[hits] + onto.through(P[hits] - (t[hits, None] + 1e-4) * n, -n, False)
        end = top - max(t[hits].min() + OVERLAP, min(t[hits].max() + OVERLAP, (far - OVERLAP).min()))
        ends = [(n, top, 0.0, "scan"), (-n, -end, OVERLAP, "inside")]
    else:
        t = onto.through(P, n, False)
        hits = np.isfinite(t)
        if not hits.any():
            raise NoFit("nojoin")
        ends = [(-n, -top, 0.0, "scan"), (n, top + t[hits].max() + BEYOND, BEYOND, "open")]
    return [{"normal": m.tolist(), "offset": float(f), "how": how, "by": None, "beyond": b} for m, f, b, how in ends]


def _flat_part(a: Area, kind: str, typed: dict, line, onto: Base | None = None, shift=0.0) -> dict:
    base, tol = a.base, a.base.tol
    q, on, flat = _plane(a)
    q, notes = _lined(a, q, on, line)
    o = _outline(a, q, kind, line, notes)
    n = q[:3]
    names = ("length", "width") if kind == "rectangle" else ("diameter", "diameter")
    sizes = [_size(k, 2 * h, np.sqrt(pm ** 2 + a.rough ** 2 + tol ** 2), typed) for k, h, pm in zip(names, o["half"], o["pm"])]
    o["half"] = [x["value"] / 2 for x in sizes]
    P = _grid(o, kind)
    if a.sign > 0:
        t = base.through(P, -n, True)
        hits = np.flatnonzero(np.isfinite(t) & (t < 1))
        if not len(hits):
            raise NoFit("nojoin")
        tall = float(t[hits[0]])  # over the model where its middle is (or the place nearest to that with the model under it)
    else:
        t = base.through(P, n, False)
        hits = np.flatnonzero(np.isfinite(t))
        tall = float(t[0])
        if not np.isfinite(tall):
            raise NoFit("nojoin")
    if tall < 0.25 * a.rough:
        raise NoFit("flush")
    height = _size("height", tall, np.hypot(a.rough, _rms(a.X[on] @ n - q[3], a.w[on])), typed)
    if o["fit"] < SHARED:
        raise NoFit("outline", value=o["fit"])
    if onto:  # on the model with its typed sizes: as far from its surface, wherever that is now
        P, o["at"] = P + shift, o["at"] + shift
        tall = _reach(onto, P[hits[0] if a.sign > 0 else 0], n, a.sign)
        if not np.isfinite(tall):
            raise NoFit("nojoin")
        q = np.r_[n, q[3] + n @ (np.zeros(3) + shift)]
    move = (height["value"] - tall) * a.sign * n
    top = q[3] + move @ n
    if a.sign > 0:
        ends = _placed(onto or base, 1, P + move, n, top)
    else:  # it opens from where the scan is: one typed deeper can be out of the other side
        down = 0.0 if tall > 0 else tall - 1e-4
        ends = _placed(onto or base, -1, P + down * n, n, q[3] + down)
        ends[0]["offset"] = float(-top)
    at = o["at"] + move
    part = {"op": "add" if a.sign > 0 else "subtract", "sizes": [*sizes[: 2 if kind == "rectangle" else 1], height], "notes": notes, "flat": flat}
    if kind == "circle":
        return {**part, "type": "cylinder", "centre": at.tolist(), "axis": n.tolist(), "radius": o["half"][0], "ends": ends}
    for e, h in ((o["u"], o["half"][0]), (o["v"], o["half"][1])):
        ends += [{"normal": (k * e).tolist(), "offset": float(k * e @ at + h), "how": "scan", "by": None, "beyond": 0.0} for k in (1, -1)]
    return {**part, "type": "block", "faces": ends}


# ---- the round ones ------------------------------------------------------------------------------------------------------------
def _curved(a: Area, kind: str) -> tuple[np.ndarray, int, np.ndarray]:
    """The cylinder or ball most of the area lies on: (shape, side, the faces on it)."""
    tol, best = a.base.tol, None
    core = np.flatnonzero(a.core)
    tries = [core, np.flatnonzero(a.d > 0.2 * a.high)]
    for c in core[np.linspace(0, len(core) - 1, min(len(core), 10)).astype(int)]:
        r = np.linalg.norm(a.X - a.X[c], axis=1)
        tries += [np.flatnonzero(r < k * a.extent) for k in (0.2, 0.4)]
    for j in tries:
        g = sf._start(kind, a.X[j], a.N[j], a.w[j]) if len(j) >= 8 else None
        if g is None:
            continue
        q, side = g
        for _ in range(12):
            on = np.flatnonzero(sf._on(kind, q, side, a.X, a.N, LOOSE * tol))
            if len(on) < 8:
                break
            q = sf._step(kind, q, a.X[on], a.w[on], tol / 2)
            if q is None:
                break
        if q is None or len(on) < 8:
            continue
        got = a.w[on].sum()
        if best is None or got > best[0] + 1e-12:
            best = (got, q, side, on)
    if best is None or best[0] < 0.35 * a.w[core].sum():
        raise NoFit("nocurve")
    _, q, side, on = best
    q = sl.fit(kind, q, a.X[on], a.w[on], tol / 2)
    if not 0.004 < q[-1] < 1.5 or kind == "cylinder" and sf.arc(q, a.X[on], a.w[on]) < sf.MIN_ARC:
        raise NoFit("nocurve")
    if side != a.sign:
        raise NoFit("bend")
    return q, side, on


def _with_radius(q, r: float, X, w) -> np.ndarray:
    """The same shape with another radius, moved so that it stays on the surface that was seen of it."""
    _, n = sf.distance("sphere" if len(q) == 4 else "cylinder", q, X)
    L, V = np.linalg.eigh((n * w[:, None]).T @ n / w.sum())
    by = V @ (np.where(L > 0.02, 1 / np.maximum(L, 0.02), 0) * (V.T @ (w @ n / w.sum()))) * (q[-1] - r)
    most = abs(q[-1] - r)
    by *= min(1.0, most / max(np.linalg.norm(by), 1e-12))
    return np.r_[q[:3] + by, q[3:-1], r]


def _measured(a: Area, kind: str, q, side: int, on) -> dict:
    s = a.base.s
    m = sf.measure(s, Shape(kind, q, side, np.unique(s.cell[a.i[on]])), a.i[on], np.zeros(0, int), a.base.tol)
    pm = m["plus_minus"]
    if pm is not None and pm > 0.6 * m["diameter"]:
        raise NoFit("nocurve")
    return {"diameter": 2 * q[-1], "pm": max(a.rough, pm / s.size if pm else 0.0) if pm is not None else q[-1]}


def _cylinder_part(a: Area, typed: dict, line, onto: Base | None = None, shift=0.0) -> dict:
    base, s, tol = a.base, a.base.s, a.base.tol
    q, side, on = _curved(a, "cylinder")
    X, w, notes = a.X[on], a.w[on], []
    if line is not False:
        rough = np.hypot(max(sl.FLOOR, _rms(sf.distance("cylinder", q, X)[0], w)), a.rough)
        moved = lambda new: _rms(sf.distance("cylinder", new, X)[0] - sf.distance("cylinder", q, X)[0], w) / rough  # noqa: E731
        c = np.average(X, axis=0, weights=w)
        for angle, across, g, k in sorted([(_angle(q[3:6], g), False, g, k) for g, k in base.dirs] + [(90 - _angle(q[3:6], g), True, g, k) for g, k in base.dirs],
                                          key=lambda c: (c[1], round(c[0], 9))):
            if angle > NEAR:
                continue
            n = q[3:6]
            new = _unit(n - (n @ g) * g) if across else g if n @ g > 0 else -g
            q2 = sl.fit("cylinder", np.r_[q[:3] + n * ((c - q[:3]) @ n), new, q[6]], X, w, tol / 2, "place")
            if line or moved(q2) <= ROOM:
                notes.append({"what": "square" if across == (k in {r[2] for r in base.round}) else "parallel", "to": k, "angle": angle})
                for at, axis, k in base.round:  # and on one axis with it
                    d = at - q2[:3]
                    d = d - (d @ new) * new
                    if abs(axis @ new) > 1 - 1e-9 and np.linalg.norm(d) < 0.25 * q2[6]:
                        q3 = sl.fit("cylinder", np.r_[at, new, q2[6]], X, w, tol / 2, "radius")
                        if moved(q3) <= ROOM:
                            notes.append({"what": "coaxial", "to": k, "off": float(np.linalg.norm(d))})
                            q2 = q3
                            break
                q = q2
                break
    m = _measured(a, "cylinder", q, side, on)
    size = _size("diameter", m["diameter"], m["pm"], typed)
    q = _with_radius(q, size["value"] / 2, X, w) if size["typed"] else q
    n, r = q[3:6], q[6]
    c = q[:3] + n * ((np.average(X, axis=0, weights=w) - q[:3]) @ n)
    lo, hi = sf._quantiles((X - c) @ n, w, (0.005, 0.995))
    th = np.arange(12) * np.pi / 6
    disc = c + np.concatenate([[[0, 0]], *[np.c_[np.cos(th), np.sin(th)] * k * r for k in (0.5, 0.9)]]) @ np.stack(_frame(n))
    for k, o in ((0, -n), (1, n)):  # up to a flat end, where one was marked
        j = np.flatnonzero((a.N @ o > 0.8 if side > 0 else a.N @ o < -0.8) & (np.linalg.norm(np.cross(a.X - c, n), axis=1) < 1.1 * r) & a.core)
        if a.w[j].sum() * s.area > 0.15 * np.pi * r * r:
            z = float(sf._quantiles((a.X[j] - c) @ o, a.w[j], (0.5,))[0])
            if z > 0:
                lo, hi = (-z, hi) if k == 0 else (lo, z)

    def reaching(base, disc):
        ends = []  # [where along the axis, its hidden rest, how, where its size is measured to]
        for t, o in ((-lo, -n), (hi, n)):
            P = disc + t * o
            if side > 0:  # against the model: on into it
                go = base.through(P, o, True)
                joined = np.isfinite(go).mean() > 0.8 and go[np.isfinite(go)].max() < max(r, 4 * tol) and (go > 0).any() or (go == 0).all()
                ends.append([t + go[np.isfinite(go)].max() + OVERLAP, OVERLAP, "inside", t + go[0] if np.isfinite(go[0]) else t] if joined else [t, 0.0, "scan", t])
            else:  # does it come out of the model there?
                go = base.through(P, o, False)
                opens = go[0] < max(r, 4 * tol)
                ends.append([t + go.max() + BEYOND, BEYOND, "open", t + go[0]] if opens else [t, 0.0, "scan", t])
        return ends

    ends = reaching(base, disc)
    length = _size("length", ends[0][3] + ends[1][3], np.hypot(a.rough, tol), typed)
    if onto:
        c, ends = c + shift, reaching(onto, disc + shift)
    free = [k for k in (0, 1) if ends[k][2] == "scan"] or [0, 1]
    for k in free:
        ends[k][0] += (length["value"] - length["measured"]) / len(free)
    if ends[0][0] + ends[1][0] <= 0:
        raise NoFit("nothing")
    ends = [{"normal": o.tolist(), "offset": float(o @ (c + t * o)), "how": how, "by": None, "beyond": b} for (t, b, how, _), o in zip(ends, (-n, n))]
    return {"type": "cylinder", "op": "add" if side > 0 else "subtract", "centre": c.tolist(), "axis": n.tolist(), "radius": float(r), "ends": ends,
            "sizes": [size, length], "notes": notes, "flat": True}


def _sphere_part(a: Area, typed: dict, line, onto: Base | None = None, shift=0.0) -> dict:
    q, side, on = _curved(a, "sphere")
    X, w = a.X[on], a.w[on]
    m = _measured(a, "sphere", q, side, on)
    size = _size("diameter", m["diameter"], m["pm"], typed)
    q = _with_radius(q, size["value"] / 2, X, w) if size["typed"] else q
    c, r, X = q[:3] + shift, q[3], X + shift
    part = {"type": "sphere", "op": "add" if side > 0 else "subtract", "centre": c.tolist(), "radius": float(r), "sizes": [size], "notes": [], "flat": True}
    if a.way is None:
        return part
    # only the cap that was seen: the rest of a large ball could come out of the model elsewhere
    u, v = _frame(a.way)
    th = np.arange(24) * np.pi / 12
    low = float(sf._quantiles((X - c) @ a.way, w, (0.02,))[0])
    if side > 0:
        for deep in (0.5, 0.25, 0.1, 0.05, 0.02, 0.0):
            z = max(low - deep * r - OVERLAP, -r)
            ring = c + z * a.way + np.sqrt(max(0.0, r * r - z * z)) * (np.cos(th)[:, None] * u + np.sin(th)[:, None] * v)
            if z <= -r or ((onto or a.base).off(ring) < 0).all():
                break
    else:  # all of it that is in the model, below where it opens
        z = -r
    if z > -r:
        n = -a.way
        part["ends"] = [{"normal": n.tolist(), "offset": float(n @ (c + z * a.way)), "how": "inside", "by": None, "beyond": 0.0}]
    return part


# ---- a detail ------------------------------------------------------------------------------------------------------------------
def _change(base: Base, part: dict) -> tuple:
    """What the part changes in the model: (the model with it, that change alone as a mesh, the part's volume)."""
    body = base.body
    m = sl._make(part, 1.0, np.zeros(3))
    if m.is_empty():
        raise NoFit("nothing")
    now, change = (body + m, m - body) if part["op"] == "add" else (body - m, m ^ body)
    if change.is_empty() or change.volume() < 1e-9 or now.is_empty():
        raise NoFit("nothing")
    if part["op"] == "add" and len(now.decompose()) > len(body.decompose()):
        raise NoFit("nojoin")
    return now, dict(zip("vf", _mesh(change))), float(m.volume())


def _mesh(m) -> tuple:
    m = m.to_mesh64()
    return np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts).astype(np.int64)


def _judge(a: Area, part: dict, scan) -> dict:
    """What the part changes in the model, and how much of the area that explains: 1 when the area lies on the new model, 0 when it is as far
    from it as before; less for each bit of new surface that the scan does not show."""
    import open3d as o3d
    import trimesh

    now, drawn, volume = _change(a.base, part)
    V, F = _mesh(now)
    scene = o3d.t.geometry.RaycastingScene()
    scene.add_triangles(a.base.T(V), o3d.core.Tensor(F.astype(np.uint32)))
    left = scene.compute_distance(a.base.T(a.X)).numpy().astype(float)
    explained = 1 - float((a.w * left).sum() / (a.w * np.abs(a.d)).sum())
    P, _ = trimesh.sample.sample_surface(trimesh.Trimesh(drawn["v"], drawn["f"], process=False), 1500, seed=0)
    P = P[np.abs(a.base.off(P)) > 1e-4]  # what is new, not where it meets the model
    bare = float((scan.compute_distance(a.base.T(P)).numpy() > max(ABSORB * a.base.tol, 0.35 * a.high)).mean()) if len(P) else 0.0
    explained, bare = round(explained, 6), round(bare, 6)  # Open3D's distances differ in the last digits from one run to the next
    return {"explained": explained, "bare": bare, "score": round(explained * (1 - bare), 6), "drawn": drawn, "volume": volume}


def _part(a: Area, kind: str, typed: dict, line, *on) -> dict:
    if kind in ("rectangle", "circle"):
        return _flat_part(a, kind, typed, line, *on)
    return (_cylinder_part if kind == "cylinder" else _sphere_part)(a, typed, line, *on)


def make(a: Area, kind: str, scan, typed: dict | None = None, line=None, onto=None) -> dict:
    """The area as one clean part of this kind, in units of the size. ``scan``: the scan's mesh as an Open3D scene. ``typed``: sizes to use instead
    of the measured ones. ``line``: whether to line it up with the model (None: if the scan leaves it open). ``onto``: the model
    it is put on, when that is another than the one it is measured against, and how far the surface there moved. Raises ``NoFit`` when it is none."""
    part = _part(a, kind, {}, line)
    seen = _judge(a, part, scan)  # whether it is one is the scan's to say, whatever sizes are typed
    if seen["score"] < EXPLAINS:
        raise NoFit("poor", value=max(0.0, seen["score"]))
    across = min(x["measured"] for x in part["sizes"] if x["key"] != "height")
    warn = []
    if a.high < CLEAR * a.rough or across < 3 * CLEAR * a.rough:
        warn.append({"what": "rough", "low": bool(a.high < CLEAR * a.rough)})
    if not part["flat"]:
        warn.append({"what": "dent"})
    if seen["score"] < WELL:
        warn.append({"what": "loose", "value": seen["score"]})
    if typed or onto:
        part = _part(a, kind, typed or {}, line, *(onto or ()))
        _, seen["drawn"], seen["volume"] = _change(onto[0] if onto else a.base, part)
    part.pop("flat")
    return {**part, "kind": kind, "rough": a.rough, "high": a.high, **seen, "warn": warn}


def suggest(a: Area, scan) -> tuple[list[dict], dict]:
    """Every kind tried on the area, the best match first, and the reasons of those that are none."""
    found, no = [], {}
    for kind in KINDS:
        try:
            found.append(make(a, kind, scan))
        except NoFit as e:
            no[kind] = e.why
    return sorted(found, key=lambda p: -round(p["score"] * WORTH[p["kind"]], 6)), no


# ---- one the scan is too weak to show -----------------------------------------------------------------------------------------
def side(base: Base, i: np.ndarray) -> int:
    """Whether the scan goes out (1) or in (-1) at the marked faces, or shows neither (0). A dent far too soft to measure still tells the
    side: what counts is how far its middle is in or out of a ring around it, against the same at other places nearby."""
    s = base.s
    try:
        a = Area(base, i)
        if a.high > CLEAR * a.rough:
            return a.sign
    except NoFit:
        pass
    X, w = s.FX[i], s.FA[i]
    c = np.average(X, axis=0, weights=w)
    r = float(np.sqrt(np.average(((X - c) ** 2).sum(1), weights=w))) * 1.42 + s.h  # of a round area
    way = _unit(w @ base.way(X))
    near = np.flatnonzero((np.linalg.norm(s.FX - c, axis=1) < 7 * r) & (s.FN @ way > 0.3))
    P, A, d = s.FX[near], s.FA[near], np.clip(base.d[near], -4 * ABSORB * base.tol, 4 * ABSORB * base.tol)

    def stands(at) -> float:
        """How far the scan is out at a place, against a ring around it."""
        x = np.linalg.norm(P - at, axis=1) / r
        inner, ring = A * np.exp(-1.5 * x ** 2) * (x < 1.3), A * ((x > 1.4) & (x < 2.3))
        if ring.sum() * s.area < 0.5 * np.pi * r * r * (2.3 ** 2 - 1.4 ** 2):
            return np.nan  # by the edge of a face there is no all around
        return float(np.average(d, weights=inner) - np.average(d, weights=ring))

    u, v = _frame(way)
    around = [base.foot(c + r * k * (np.cos(t) * u + np.sin(t) * v))[0] for k, m in ((3.0, 8), (4.6, 12)) for t in np.arange(m) * 2 * np.pi / m]
    off, others = stands(c), np.array([stands(x) for x in around])
    others = others[np.isfinite(others)]
    if not np.isfinite(off) or len(others) < 5:
        return 0
    return 0 if abs(off) < SHOWN * max(sl.FLOOR, float(np.sqrt(np.mean(np.sort(others ** 2)[: int(np.ceil(0.85 * len(others)))])))) else int(np.sign(off))


def by_hand(base: Base, i: np.ndarray, kind: str, typed: dict, said: int = 0, line=None, onto=None) -> dict:
    """What the user says is at the marked faces, at exactly the sizes typed: a round hole or peg, a rectangular pocket or block, or a slot with round
    ends. Its middle is the area's (of what goes in or out there, when the scan shows it), its direction the model's own surface there, and the way
    it lies the area's own or the model's. ``said``: 1 adds, -1 cuts, for where the scan shows neither. Without all its sizes, or a side, there is no
    part yet: ``need`` says what is missing."""
    s = base.s
    if len(i) < MIN_FACES:
        raise NoFit("tiny")
    shown = side(base, i)
    sign, X, w = shown or said, s.FX[i], s.FA[i]
    if shown:
        d = np.maximum(shown * (base.d[i] - np.quantile(shown * base.d[i], 0.1) * shown), 0)
        w = w * d
    at, n, _ = base.foot(np.average(X, axis=0, weights=w))
    if s.FA[i][base.way(X) @ n > 0.6].sum() < 0.7 * s.FA[i].sum():
        raise NoFit("edge")
    u, v = _frame(n)
    U = (s.FX[i] - at) @ np.c_[u, v]
    L, V = np.linalg.eigh(np.cov(U.T, aweights=s.FA[i]))
    long = V[0, 1] * u + V[1, 1] * v if L[1] > 1.4 * L[0] else None
    across = [4 * float(np.sqrt(x)) for x in L[::-1]]  # of an ellipse with that spread
    notes, own = [], [(_unit(g - (g @ n) * n), k) for g, k in base.dirs if np.linalg.norm(g - (g @ n) * n) > 0.7]
    if long is not None and own and line is not False:
        g, k = min(own, key=lambda x: round(_angle(long, x[0]), 6))
        if _angle(long, g) < 2 * NEAR:
            notes.append({"what": "turned", "to": k, "angle": _angle(long, g)})
            long = g
    if long is None:
        long = own[0][0] if own else u
    out = {"side": sign, "shown": shown != 0, "across": across, "need": [k for k in SIZES[kind] if k not in typed], "part": None}
    if out["need"] or not sign:
        return out
    move, model = np.zeros(3), base
    if onto:
        model, move = onto
        at = at + move
        at = at - _reach(model, at + 1e-4 * n, n, 1) * n + 1e-4 * n
        if not np.isfinite(at).all():
            raise NoFit("nojoin")
    half = [typed["diameter"] / 2] * 2 if kind == "circle" else [typed["length"] / 2, typed["width"] / 2]
    if kind == "slot" and half[0] < half[1]:  # its round ends are at the ends of its longer side
        long, half = np.cross(n, long), half[::-1]
    e, f = long, np.cross(n, long)
    top = at @ n + sign * typed["height"]
    P = _grid({"at": at, "u": e, "v": f, "half": half}, kind)
    if sign > 0:
        ends = _placed(model, 1, P + typed["height"] * n, n, top)
    else:
        ends = _placed(model, -1, P - 1e-4 * n, n, at @ n - 1e-4)
        ends[0]["offset"] = float(-top)
        if (model.off(P - (typed["height"] + 2 * OVERLAP) * n) > 0).mean() > 0.5:  # right through: out of the other side cleanly
            ends[0].update(offset=float(-top + BEYOND), beyond=BEYOND, how="open")
    middle = at + sign * typed["height"] * n
    part = {"op": "add" if sign > 0 else "subtract", "kind": kind, "notes": notes if kind != "circle" else [], "sizes": [_size(k, typed[k], 0.0, typed) for k in SIZES[kind]]}
    if kind == "rectangle":
        ends += [{"normal": (k * g).tolist(), "offset": float(k * g @ middle + h), "how": "scan", "by": None, "beyond": 0.0} for g, h in ((e, half[0]), (f, half[1])) for k in (1, -1)]
        part.update(type="block", faces=ends)
    else:
        part.update(type="cylinder", centre=middle.tolist(), axis=n.tolist(), radius=half[1], ends=ends)
        if kind == "slot":
            part.update(type="slot", along=e.tolist(), straight=2 * (half[0] - half[1]))
    _, part["drawn"], part["volume"] = _change(model, part)
    return {**out, "part": {**part, "rough": 0.0, "high": float(abs(np.average(base.d[i], weights=s.FA[i]))), "warn": []}, "way": n}


def fill(base: Base, i: np.ndarray) -> np.ndarray:
    """The marked faces and the rest of the detail they are on: what is connected to them on the same side of the model, clear of it."""
    s, a = base.s, Area(base, i)
    d = np.bincount(s.cell, s.FA * base.d * a.sign, len(s.X)) / s.A
    marked = np.bincount(s.cell[i], s.FA[i], len(s.X)) > 0.3 * s.A
    near = np.linalg.norm(s.X - a.middle, axis=1) < 0.8 * a.extent + 3 * s.h
    on = marked | (d > max(1.25 * base.tol, 0.15 * a.high)) & near
    part = sf._parts(on, s.pairs)
    more = np.isin(part, np.unique(part[marked])) & on & (part >= 0)
    keep = np.zeros(len(s.FA), bool)
    keep[i] = True
    return np.flatnonzero(keep | more[s.cell] & (base.d * a.sign > 0.5 * base.tol))
