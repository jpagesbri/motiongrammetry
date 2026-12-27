"""Finds the simple shapes a mesh is made of: flat faces, cylinders and spheres, with their sizes.

The surface is grown, not sampled at random, so the same mesh always gives the same shapes:

1. ``Surface``: normals from a smoothed copy (a scan's own are too rough), and the faces gathered into
   some 13,000 even cells, so a mesh of any size takes about as long.
2. From seeds spread over the surface, the smoothest places first, each kind of shape is fitted to a small patch
   and grown: the connected cells that lie on it *and* face the way it does, fitted again, until it stops growing.
3. The largest is kept, its cells are taken away, those that overlapped it are grown again, and so on.
4. Parts that lie on one shape (strips of a cylinder a dent cut in two) are joined, and each shape is
   fitted a last time to the scan's own surface (scipy's ``least_squares``, soft_l1).
5. Every face then belongs to a shape it matches, is absorbed by one near it, or is left over. Nothing is dropped.

Everything here is in units of the object's size (``Surface.size``), tolerances too: a scan has no scale of its own.
A shape is (kind, q): plane = unit normal (outwards), offset; sphere = centre, radius; cylinder = point on the axis,
unit axis, radius. ``side`` is 1 for a surface seen from outside (a peg, a ball), -1 from inside (a hole, a bowl).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

KINDS = ("plane", "cylinder", "sphere")
TOLERANCE = 0.004     # how far from a shape its surface may be: about the roughness of a video scan
LOOSE = 1.5           # x tolerance: matched, once the shape is known
ABSORB = 2.75         # x tolerance: absorbed by the shape beside it
ANGLE = np.cos(np.radians(27))         # between the surface and the shape: matched
ANGLE_ABSORB = np.cos(np.radians(50))  # and absorbed
CELLS = 7_000         # cells wanted; both sides of an edge count, so there are about twice as many
MIN_AREA = 0.008      # of the surface: a smaller shape is not worth its measurements
MIN_ARC = 40.0        # degrees of a cylinder: under this its radius is a guess
MIN_CAP = 25.0        # degrees from the middle of a sphere's cap to its edge
MAX_SHAPES = 40
# Curved shapes have more freedom, so they match more by chance: they have to win by more than that
WORTH = {"plane": 1.0, "cylinder": 0.95, "sphere": 0.85}


@dataclass
class Surface:
    """The mesh, scaled to size 1, as faces (``FX`` centres on the scan itself, ``FS`` on its smoothed copy, ``FN``
    normals, ``FA`` areas) and as cells (``X``, ``N``, ``A``) with the pairs that touch (``pairs``)."""
    size: float
    centre: np.ndarray
    FX: np.ndarray
    FS: np.ndarray
    FN: np.ndarray
    FA: np.ndarray
    cell: np.ndarray        # face -> cell
    X: np.ndarray
    N: np.ndarray
    A: np.ndarray           # areas, adding up to 1
    h: float                # the cells' spacing
    pairs: np.ndarray
    area: float = 1.0       # of the whole, in units of size²
    parent: np.ndarray | None = None  # face -> face of the mesh given, when large ones were split
    corners: np.ndarray | None = None  # the faces' corners, on the scan itself


@dataclass
class Shape:
    kind: str
    q: np.ndarray
    side: int
    cells: np.ndarray                      # those it was grown on
    faces: np.ndarray | None = None        # matched, then absorbed
    absorbed: np.ndarray | None = None
    measures: dict = field(default_factory=dict)


# ---- the surface ------------------------------------------------------------------------------
def _quantiles(x: np.ndarray, w: np.ndarray, q) -> np.ndarray:
    """Quantiles by area, so they don't depend on how fine the mesh is."""
    o = np.argsort(x, kind="stable")
    c = np.cumsum(w[o])
    return np.interp(np.asarray(q) * c[-1], c - w[o] / 2, x[o])


def object_size(v: np.ndarray, f: np.ndarray) -> tuple[float, np.ndarray]:
    """The object's size (the diagonal of its box, without the outer 2%) and its middle."""
    t = v[f]
    a = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / 2
    lo, hi = np.array([_quantiles(t.mean(1)[:, k], a, (0.02, 0.98)) for k in range(3)]).T
    return float(np.linalg.norm(hi - lo)), (lo + hi) / 2


def surface(v: np.ndarray, f: np.ndarray, cells: int = CELLS) -> Surface:
    import open3d as o3d
    from scipy.spatial import cKDTree

    v, f = np.asarray(v, float), np.asarray(f, np.int64)
    if not len(f) or not np.isfinite(v).all():
        raise ValueError("the mesh is empty or broken")
    size, centre = object_size(v, f)
    if not size > 0:
        raise ValueError("the mesh is empty or broken")
    v = (v - centre) / size
    parent = None
    area = np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1).sum() / 2
    h = float(np.sqrt(area / cells))
    edge = np.sqrt(((v[f] - v[np.roll(f, -1, 1)]) ** 2).sum(-1)).max(1)
    if (edge > 3 * h).any():  # a light mesh: its large faces are split, so that they are more than one place
        from trimesh.remesh import subdivide_to_size

        v, f, parent = subdivide_to_size(v, f, 3 * h, max_iter=12, return_index=True)
        v, first = np.unique(np.round(v, 9), axis=0, return_inverse=True)
        f = first.reshape(-1)[f]
    m = o3d.geometry.TriangleMesh(o3d.utility.Vector3dVector(v), o3d.utility.Vector3iVector(f.astype(np.int32)))
    s = np.asarray(m.filter_smooth_taubin(10).vertices)
    if not np.isfinite(s).all():
        s = v
    t = s[f]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a = np.linalg.norm(n, axis=1)
    n = n / np.maximum(a, 1e-30)[:, None]
    a = np.maximum(a, 1e-12 * a.max())
    fs, a = t.mean(1), a / a.sum()
    # cells: a grid, apart by the side they face, so the two sides of a thin wall stay two
    g = np.floor((fs - fs.min(0)) / h).astype(np.int64)
    k = np.abs(n).argmax(1)
    way = 2 * k + (n[np.arange(len(n)), k] < 0)
    d = g.max(0) + 1
    key = ((g[:, 0] * d[1] + g[:, 1]) * d[2] + g[:, 2]) * 6 + way
    _, cell = np.unique(key, return_inverse=True)
    cell = cell.reshape(-1)
    A = np.bincount(cell, a)
    mean = lambda x: np.stack([np.bincount(cell, a * x[:, i]) for i in range(3)], 1) / A[:, None]  # noqa: E731
    X, N = mean(fs), mean(n)
    N /= np.maximum(np.linalg.norm(N, axis=1), 1e-12)[:, None]
    pairs = cKDTree(X).query_pairs(1.9 * h, output_type="ndarray")
    return Surface(size, centre, v[f].mean(1), fs, n, a, cell, X, N, A, h, pairs, float(area), parent, v[f])


# ---- one shape --------------------------------------------------------------------------------
def distance(kind: str, q: np.ndarray, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Signed distance from the shape's surface, and the shape's normal there (away from its axis or centre)."""
    if kind == "plane":
        return X @ q[:3] - q[3], np.broadcast_to(q[:3], X.shape)
    d = X - q[:3]
    if kind == "cylinder":
        d = d - np.outer(d @ q[3:6], q[3:6])
    r = np.linalg.norm(d, axis=1)
    return r - q[-1], d / np.maximum(r, 1e-12)[:, None]


def _unit(x):
    return x / max(np.linalg.norm(x), 1e-30)


def _start(kind: str, X, N, A) -> tuple[np.ndarray, int] | None:
    """A first shape through a patch, from its points and normals (a linear fit: point = centre + radius x normal)."""
    w = A / A.sum()
    if kind == "plane":
        c = w @ X
        _, V = np.linalg.eigh(((X - c) * w[:, None]).T @ (X - c))
        n = V[:, 0] if V[:, 0] @ (w @ N) >= 0 else -V[:, 0]
        return np.r_[n, n @ c], 1
    axis = None
    if kind == "cylinder":
        L, V = np.linalg.eigh((N * w[:, None]).T @ N)  # the axis: the one way no normal points
        if L[1] < 4 * L[0] or L[1] < 1e-4:
            return None
        axis = V[:, 0]
        X = X - np.outer(X @ axis, axis)
        N = N - np.outer(N @ axis, axis)
        N /= np.maximum(np.linalg.norm(N, axis=1), 1e-12)[:, None]
    mx, mn = w @ X, w @ N
    dx, dn = X - mx, N - mn
    den = (w * (dn ** 2).sum(1)).sum()
    if den < 1e-5:
        return None
    r = (w * (dx * dn).sum(1)).sum() / den
    if not 0.004 < abs(r) < 3:
        return None
    c = mx - r * mn
    return (np.r_[c, abs(r)] if axis is None else np.r_[c, axis, abs(r)]), (1 if r > 0 else -1)


def _step(kind: str, q, X, A, scale: float) -> np.ndarray | None:
    """One robust Gauss-Newton step of the fit (cheap: used while growing)."""
    d, n = distance(kind, q, X)
    w = A / np.sqrt(1 + (d / scale) ** 2)
    if kind == "plane":
        return _start("plane", X, np.broadcast_to(q[:3], X.shape), w)[0]
    if kind == "sphere":
        J = np.c_[-n, -np.ones(len(X))]
    else:
        a = q[3:6]
        u = _unit(np.cross(a, np.eye(3)[np.abs(a).argmin()]))
        b = np.cross(a, u)
        z = (X - q[:3]) @ a
        nu, nb = n @ u, n @ b
        J = np.c_[-nu, -nb, -z * nu, -z * nb, -np.ones(len(X))]
    H = (J * w[:, None]).T @ J
    try:
        s = np.linalg.solve(H + 1e-9 * np.trace(H) * np.eye(len(H)), -(J * w[:, None]).T @ d)
    except np.linalg.LinAlgError:
        return None
    m = np.abs(s).max()
    if not np.isfinite(m):
        return None
    s *= min(1.0, 0.2 / max(m, 1e-12))
    if kind == "sphere":
        q = q + s
    else:
        q = np.r_[q[:3] + s[0] * u + s[1] * b, _unit(a + s[2] * u + s[3] * b), q[6] + s[4]]
    return q if 0.004 < q[-1] < 5 else None


def refine(kind: str, q, X, A, scale: float) -> np.ndarray:
    """The last fit: least squares with the far points counting less (soft_l1)."""
    from scipy.optimize import least_squares

    if len(X) > 60_000:  # evenly over them, always the same ones
        i = np.linspace(0, len(X) - 1, 60_000).astype(int)
        X, A = X[i], A[i]
    w = np.sqrt(A / A.mean())
    c = np.average(X, axis=0, weights=A)
    if kind == "plane":
        u = _unit(np.cross(q[:3], np.eye(3)[np.abs(q[:3]).argmin()]))
        b = np.cross(q[:3], u)
        at = lambda z: np.r_[(n := _unit(q[:3] + z[0] * u + z[1] * b)), n @ c + z[2]]  # noqa: E731
        z0 = np.array([0, 0, q[3] - q[:3] @ c])
    elif kind == "sphere":
        at = lambda z: q + z  # noqa: E731
        z0 = np.zeros(4)
    else:
        a = q[3:6]
        p = q[:3] + a * ((c - q[:3]) @ a)  # the point of the axis beside the patch: turning it moves the rest least
        u = _unit(np.cross(a, np.eye(3)[np.abs(a).argmin()]))
        b = np.cross(a, u)
        at = lambda z: np.r_[p + z[0] * u + z[1] * b, _unit(a + z[2] * u + z[3] * b), q[6] + z[4]]  # noqa: E731
        z0 = np.zeros(5)
    r = least_squares(lambda z: w * distance(kind, at(z), X)[0], z0, loss="soft_l1", f_scale=scale, max_nfev=60)
    out = at(r.x)
    return out if np.isfinite(out).all() and (kind == "plane" or out[-1] > 0) else q


def _on(kind, q, side, X, N, tol, angle=ANGLE) -> np.ndarray:
    d, n = distance(kind, q, X)
    return (np.abs(d) < tol) & (side * (n * N).sum(1) > angle)


# ---- growing ------------------------------------------------------------------------------------
def _parts(mask: np.ndarray, pairs: np.ndarray) -> np.ndarray:
    """The connected part each cell of the mask is in (-1: not in it)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    i = np.flatnonzero(mask)
    at = np.full(len(mask), -1)
    at[i] = np.arange(len(i))
    a, b = at[pairs[:, 0]], at[pairs[:, 1]]
    e = (a >= 0) & (b >= 0)
    _, l = connected_components(coo_matrix((np.ones(e.sum(), bool), (a[e], b[e])), shape=(len(i),) * 2), directed=False)
    out = np.full(len(mask), -1)
    out[i] = l
    return out


def grow(s: Surface, kind: str, q, side: int, seed: np.ndarray, free: np.ndarray, tol: float, rounds: int = 25):
    """Grow a shape from its seed cells over the free ones: (q, cells), or None when it falls apart."""
    before = None
    for _ in range(rounds):
        on = _on(kind, q, side, s.X, s.N, tol) & free
        if on[seed].sum() < 3:
            return None
        l = _parts(on, s.pairs)
        near = l[seed]
        near = near[near >= 0]
        cells = np.flatnonzero(l == np.bincount(near, s.A[seed][l[seed] >= 0]).argmax())
        if len(cells) < 8:
            return None
        if before is not None and len(np.setxor1d(cells, before, assume_unique=True)) <= 0.003 * len(cells):
            break
        before = seed = cells
        i = cells if len(cells) <= 4000 else cells[np.linspace(0, len(cells) - 1, 4000).astype(int)]
        for _ in range(2):
            q = _step(kind, q, s.X[i], s.A[i], tol / 2)
            if q is None:
                return None
    return q, cells


def _bent(s: Surface, kind: str, q, cells, tol: float) -> bool:
    """Is it really curved? An almost flat end fits a huge sphere better than a plane, by its extra freedom only:
    then its radius means nothing. Enough of it must turn, and stand clear of the best plane."""
    X, N, A = s.X[cells], s.N[cells], s.A[cells]
    _, n = distance(kind, q, X)
    if kind == "cylinder":
        if arc(q, X, A) < MIN_ARC:
            return False
        z = X @ q[3:6]
        if np.ptp(_quantiles(z, A, (0.02, 0.98))) < 0.25 * q[6] * np.radians(MIN_ARC):  # a thin ring: any axis goes
            return False
    else:
        m = _unit(A @ n)
        if np.degrees(np.arccos(np.clip(_quantiles(n @ m, A, (0.03,))[0], -1, 1))) < MIN_CAP:
            return False
        g = _start("cylinder", X, N, A)  # a band of a ball is as well a piece of a cylinder, the simpler answer
        c = g and g[0]
        for _ in range(5):
            c = c is not None and _step("cylinder", c, X, A, tol / 2)
            if c is None or c is False:
                break
        else:
            if A[np.abs(distance("cylinder", c, X)[0]) < LOOSE * tol].sum() >= 0.75 * A.sum():
                return False
    p, _ = _start("plane", X, N, A)
    return A[np.abs(distance("plane", p, X)[0]) < LOOSE * tol].sum() < 0.75 * A.sum()


def arc(q, X, A) -> float:
    """Degrees of a cylinder's turn that its surface covers."""
    a = q[3:6]
    u = _unit(np.cross(a, np.eye(3)[np.abs(a).argmin()]))
    d = X - q[:3]
    th = np.arctan2(d @ np.cross(a, u), d @ u)
    w = np.bincount(((th + np.pi) / (2 * np.pi) * 72).astype(int) % 72, A, 72)
    return float((w > 0.15 * np.median(w[w > 0])).sum() * 5)


def _seeds(s: Surface, tree, radius: float, most: int) -> np.ndarray:
    """Places to start from, spread evenly, the smoothest first."""
    near = tree.query(s.X, 12)[1]
    rough = 1 - np.linalg.norm(s.N[near].mean(1), axis=1)
    order, taken, out = np.lexsort((np.arange(len(rough)), np.round(rough, 6))), np.zeros(len(rough), bool), []
    for i in order:
        if not taken[i]:
            out.append(i)
            taken[tree.query_ball_point(s.X[i], radius)] = True
            if len(out) >= most:
                break
    return np.array(out)


def _tries(s: Surface, seeds, tree, tol: float, free, radii=(0.03, 0.06, 0.12)) -> list:
    """Every kind of shape grown from every seed: [area x worth, kind, q, side, cells]."""
    out = []
    covered = {k: np.zeros(len(s.X), np.int32) for k in KINDS}  # how many of that kind already have the cell
    for i in seeds:
        for kind in KINDS:
            if covered[kind][i] >= 2:  # grown there already, from another seed
                continue
            best = None
            for r in radii:
                at = np.array(sorted(tree.query_ball_point(s.X[i], max(r, 3 * s.h))))
                at = at[free[at] & (s.N[at] @ s.N[i] > -0.2)]
                if len(at) < 8:
                    continue
                g = _start(kind, s.X[at], s.N[at], s.A[at])
                if g is None:
                    continue
                on = at[_on(kind, g[0], g[1], s.X[at], s.N[at], 1.5 * tol)]
                if s.A[on].sum() < 0.6 * s.A[at].sum():
                    continue
                g2 = grow(s, kind, *g, on, free, tol)
                if g2 is None or kind != "plane" and not _bent(s, kind, *g2, tol):
                    continue
                score = s.A[g2[1]].sum() * WORTH[kind]
                if best is None or score > best[0]:
                    best = [score, kind, g2[0], g[1], g2[1]]
            if best:
                out.append(best)
                covered[kind][best[4]] += 1
    return out


def _same(s: Surface, a: Shape, b: Shape, tol: float) -> Shape | None:
    """The two as one shape, when one shape is what both lie on."""
    from scipy.spatial import cKDTree

    if a.kind != b.kind or a.side != b.side:
        return None
    if a.kind == "plane":
        if a.q[:3] @ b.q[:3] < np.cos(np.radians(8)):
            return None
    elif abs(a.q[-1] - b.q[-1]) > 0.15 * max(a.q[-1], b.q[-1]) + tol:
        return None
    elif a.kind == "cylinder" and abs(a.q[3:6] @ b.q[3:6]) < np.cos(np.radians(12)):
        return None
    if cKDTree(s.X[a.cells]).query(s.X[b.cells])[0].min() > 0.1:
        return None
    both = np.r_[a.cells, b.cells]
    q = a.q
    for _ in range(4):
        q = _step(a.kind, q, s.X[both], s.A[both], tol / 2)
        if q is None:
            return None
    for x in (a, b):
        on = _on(a.kind, q, a.side, s.X[x.cells], s.N[x.cells], 2 * tol)
        if s.A[x.cells][on].sum() < 0.75 * s.A[x.cells].sum():
            return None
    return Shape(a.kind, q, a.side, np.sort(both))


def find(s: Surface, tol: float = TOLERANCE, min_area: float = MIN_AREA, progress=None) -> list[Shape]:
    """The shapes, largest first, on the cells they were grown on."""
    from scipy.spatial import cKDTree

    tree, free = cKDTree(s.X), np.ones(len(s.X), bool)
    found: list[Shape] = []
    seeds = _seeds(s, tree, 0.045, 400)
    for round_ in range(2):  # the second one: what is left, from its own seeds
        tries = _tries(s, seeds, tree, tol, free)
        while tries and len(found) < MAX_SHAPES:
            tries.sort(key=lambda t: -t[0])  # stable: the same order for the same mesh
            best = tries.pop(0)
            if not free[best[4]].all():  # something took part of it since: grown again on what is left
                g = grow(s, best[1], best[2], best[3], best[4], free, tol)
                if g and (best[1] == "plane" or _bent(s, best[1], *g, tol)) and s.A[g[1]].sum() >= min_area:
                    tries.append([s.A[g[1]].sum() * WORTH[best[1]], best[1], g[0], best[3], g[1]])
                continue
            if s.A[best[4]].sum() < min_area:
                continue
            _, kind, q, side, cells = best
            found.append(Shape(kind, q, side, cells))
            free[cells] = False
            around = _on(kind, q, side, s.X, s.N, LOOSE * tol) & free  # its own rough rim is nobody else's shape
            l = _parts(around | ~free & np.isin(np.arange(len(free)), cells), s.pairs)
            rim = around & (l == l[cells[0]])
            found[-1].cells = np.sort(np.r_[cells, np.flatnonzero(rim)])
            free[rim] = False
            if progress:
                progress(1 - s.A[free].sum())
        if round_ == 0:
            left = np.flatnonzero(free)
            if len(left) < 50:
                break
            seeds = _seeds(s, tree, 0.03, 10_000)
            seeds = seeds[free[seeds]][:200]
    joined = True
    while joined:
        joined = False
        found.sort(key=lambda x: -s.A[x.cells].sum())
        for i in range(len(found)):
            for j in range(i + 1, len(found)):
                one = _same(s, found[i], found[j], tol)
                if one:
                    found[i] = one
                    del found[j]
                    joined = True
                    break
            if joined:
                break
    return found


# ---- what every face belongs to -------------------------------------------------------------------
def assign(s: Surface, shapes: list[Shape], tol: float = TOLERANCE) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per face: the shape it belongs to (-1: none), whether it is only absorbed, its distance from it."""
    from scipy.spatial import cKDTree

    of = np.full(len(s.X), -1)
    for k, x in enumerate(shapes):
        of[x.cells] = k
    d, near = cKDTree(s.X).query(s.X, 40)
    beside = np.zeros((len(s.X), len(shapes)), bool)  # the shapes near each cell
    for j in range(near.shape[1]):
        k = of[near[:, j]]
        ok = (k >= 0) & (d[:, j] < 5 * s.h)
        beside[np.flatnonzero(ok), k[ok]] = True
    owner, off = np.full(len(s.FA), -1), np.full(len(s.FA), np.inf)
    absorbed, cost = np.zeros(len(s.FA), bool), np.full(len(s.FA), np.inf)
    for k, x in enumerate(shapes):
        i = np.flatnonzero(beside[s.cell, k])
        dist, n = distance(x.kind, x.q, s.FS[i])
        c = x.side * (n * s.FN[i]).sum(1)
        dist = np.abs(dist)
        own = of[s.cell[i]] == k
        match = (dist < LOOSE * tol) & (c > ANGLE)
        take = match | (dist < ABSORB * tol) & (c > ANGLE_ABSORB)
        price = dist + tol * (1 - c) + np.where(match, 0, 10) + np.where(own, 0, tol)
        b = take & (price < cost[i])
        cost[i[b]], owner[i[b]], off[i[b]], absorbed[i[b]] = price[b], k, dist[b], ~match[b]
    return owner, absorbed, off


def fit(s: Surface, tol: float = TOLERANCE, min_area: float = MIN_AREA, progress=None):
    """The shapes with their last fit, on the scan's own surface, and what every face belongs to (``assign``)."""
    shapes = find(s, tol, min_area, progress)
    owner, absorbed, off = assign(s, shapes, tol)
    for _ in range(2):
        for k, x in enumerate(shapes):
            i = np.flatnonzero((owner == k) & ~absorbed)
            if len(i) >= 20:
                x.q = refine(x.kind, x.q, s.FX[i], s.FA[i], tol / 2)
        owner, absorbed, off = assign(s, shapes, tol)
    return shapes, owner, absorbed, off


# ---- measuring --------------------------------------------------------------------------------
STEADY = 1.3  # a shape that is really there takes about the same area with a tolerance twice as wide
SURE = ((0.0025, 0.004, 0.008), (0.30, 0.48, 0.70))  # and such shapes make up at least this share of the surface, by tolerance: else they don't suit the scan


def _let_in(s: Surface, x: Shape, tol: float) -> np.ndarray | None:
    """The cells it would take with a tolerance twice as wide."""
    on = _on(x.kind, x.q, x.side, s.X, s.N, 2 * LOOSE * tol)
    if not on[x.cells].any():
        return None
    part = _parts(on, s.pairs)
    mine = part[x.cells]
    return np.flatnonzero(part == np.bincount(mine[mine >= 0], s.A[x.cells][mine >= 0]).argmax())


def steady(s: Surface, x: Shape, share: float, tol: float) -> bool:
    """Is the shape really there? A real face or cylinder ends at an edge, whatever the tolerance. On something grown (a leaf, a
    face) the surface only bends away from the shape that happens to touch it, so a wider tolerance takes in more and more."""
    more = _let_in(s, x, tol)
    return more is not None and bool(s.A[more].sum() <= STEADY * share)


def _refit(s: Surface, x: Shape, cells: np.ndarray, tol: float) -> float:
    """Its radius on other cells."""
    q = x.q
    for _ in range(12):
        q2 = _step(x.kind, q, s.X[cells], s.A[cells], tol / 2)
        if q2 is None:
            break
        q = q2
    return float(q[-1])


def suits(measures: list[dict], tol: float) -> bool:
    """Do shapes suit this scan? Any smooth surface can be cut into flat and round bits, the more easily the looser the tolerance; they
    mean something when most of it is in shapes that are really there. (Tried, at 0.25, 0.4, 0.8 and 1%: a real pump and man-made solids
    have at least 0.46, 0.67, 0.83 and 0.84 in such shapes; a plant and grown forms at most 0.13, 0.31, 0.58 and 0.55.)"""
    return bool(sum(m["share"] for m in measures if m["steady"]) >= np.interp(tol, *SURE))


def _spread(s: Surface, x: Shape, i: np.ndarray, tol: float, blocks: int = 8) -> float:
    """How far the radius moves when an eighth of its surface is left out (a jackknife over
    compact blocks, as a scan's bumps are wide), doubled."""
    X, A = s.FX[i], s.FA[i]
    if len(X) > 8000:
        j = np.linspace(0, len(X) - 1, 8000).astype(int)
        X, A = X[j], A[j]
    d = X - np.average(X, axis=0, weights=A)
    _, V = np.linalg.eigh((d * A[:, None]).T @ d)
    side = (d @ V[:, ::-1] > 0) @ np.array([1, 2, 4])
    if x.kind == "cylinder":  # around and along: its eighths
        a = x.q[3:6]
        u = _unit(np.cross(a, np.eye(3)[np.abs(a).argmin()]))
        r = X - x.q[:3]
        z = r @ a
        th = np.arctan2(r @ np.cross(a, u), r @ u)
        th = (th - np.arctan2(A @ np.sin(th), A @ np.cos(th))) % (2 * np.pi)
        th = np.where(th > np.pi, th - 2 * np.pi, th)
        cuts = _quantiles(th, A, (0.25, 0.5, 0.75))
        side = np.digitize(th, cuts) + 4 * (z > _quantiles(z, A, (0.5,))[0])
    out = []
    for b in range(blocks):
        k = side != b
        if A[k].sum() < 0.2 * A.sum() or k.all():
            continue
        q = x.q
        for _ in range(6):
            q2 = _step(x.kind, q, X[k], A[k], tol / 2)
            if q2 is None:
                break
            q = q2
        out.append(q[-1])
    out = np.array(out)
    return 2 * float(np.sqrt((len(out) - 1) / len(out) * ((out - out.mean()) ** 2).sum())) if len(out) > 2 else float("nan")


def _rectangle(U: np.ndarray, w: np.ndarray) -> tuple[float, float]:
    """The sides of the smallest rectangle around flat points, without the outer 0.5%."""
    best = None
    for t in np.radians(np.arange(0, 90, 1.0)):
        c, n = np.cos(t), np.sin(t)
        a, b = (float(np.ptp(_quantiles(U @ e, w, (0.005, 0.995)))) for e in (np.array([c, n]), np.array([-n, c])))
        if best is None or a * b < best[0]:
            best = (a * b, max(a, b), min(a, b))
    return best[1], best[2]


def facing(s: Surface, faces: np.ndarray) -> list | None:
    """The side a part is seen from, or None when it goes all the way around."""
    n = s.FA[faces] @ s.FN[faces] / s.FA[faces].sum()
    return _unit(n).tolist() if np.linalg.norm(n) > 0.3 else None


def measure(s: Surface, x: Shape, matched: np.ndarray, absorbed: np.ndarray, tol: float) -> dict:
    """A shape's sizes (in the mesh's own units), how well it fits, and how much of the surface it takes."""
    every = np.r_[matched, absorbed]
    X, A, D = s.FX[every], s.FA[every], s.size
    d = np.abs(distance(x.kind, x.q, X)[0])
    m = len(matched)
    out = {"kind": x.kind, "share": float(s.FA[matched].sum()), "absorbed": float(s.FA[absorbed].sum()),
           "steady": steady(s, x, float(s.FA[matched].sum()), tol),
           "error": float(np.sqrt(np.average(d[:m] ** 2, weights=A[:m])) * D),
           "absorbed_off": float(_quantiles(d[m:], A[m:], (0.5,))[0] * D) if len(absorbed) else None,
           "at": (np.average(X[:m], axis=0, weights=A[:m]) * D + s.centre).tolist(), "facing": facing(s, matched)}
    if x.kind == "plane":
        n = x.q[:3]
        u = _unit(np.cross(n, np.eye(3)[np.abs(n).argmin()]))
        U = X @ np.c_[u, np.cross(n, u)]
        j = np.linspace(0, len(U) - 1, min(len(U), 6000)).astype(int)
        long, short = _rectangle(U[j], A[j])
        return {**out, "length": long * D, "width": short * D, "normal": n.tolist(), "offset": float(x.q[3] * D + n @ s.centre)}
    # The ±: how far the diameter moves when part of the surface is left out, and when more is let in (where does it end?); and half
    # the scan's roughness on each side, as rounded edges and a bias that small can't be told from it. On solids of known size the
    # true diameter was within it 9 times in 10 (6 in 10 with the first alone). It says how well the scan pins the number down, not how true the scan is.
    pm, more = _spread(s, x, matched, tol), _let_in(s, x, tol)
    ends = 0.0 if more is None else _refit(s, x, more, tol) - x.q[-1]
    pm = np.sqrt((2 * pm * D) ** 2 + (2 * ends * D) ** 2 + out["error"] ** 2)
    out.update(diameter=float(2 * x.q[-1] * D), plus_minus=float(pm) if np.isfinite(pm) else None, inside=x.side < 0)
    if x.kind == "cylinder":
        a, z = x.q[3:6], X @ x.q[3:6]
        lo, hi = _quantiles(z, A, (0.005, 0.995))
        mid = x.q[:3] + a * ((lo + hi) / 2 - x.q[:3] @ a)
        out.update(length=float((hi - lo) * D), arc=arc(x.q, s.FS[matched], s.FA[matched]), axis=a.tolist(),
                   centre=(mid * D + s.centre).tolist())
    else:
        r = x.q[-1]
        out.update(cap=float(min(1.0, (s.FA[matched].sum() * s.area) / (4 * np.pi * r * r))), centre=(x.q[:3] * D + s.centre).tolist())
    return out


def relations(measures: list[dict], touching: set, tol: float, size: float, most: int = 12) -> list[dict]:
    """How the shapes lie to each other: flat faces that are parallel (and how far apart) or meet at an angle, cylinders that
    share an axis or run side by side, and what a cylinder is square to. The largest shapes first."""
    out = []
    ang = lambda a, b: float(np.degrees(np.arccos(np.clip(abs(np.dot(a, b)), 0, 1))))  # noqa: E731
    # a ring as short as the collar of a tube says little about where its axis points
    firm = lambda m: m["kind"] != "cylinder" or m["length"] > 0.5 * m["diameter"]  # noqa: E731
    for j, b in enumerate(measures):
        for i, a in enumerate(measures[:j]):
            kinds, weight = {a["kind"], b["kind"]}, min(a["share"], b["share"])
            if "sphere" in kinds:
                continue
            r = {"a": i, "b": j}
            if kinds == {"plane"}:
                angle = ang(a["normal"], b["normal"])
                if angle < 4:
                    gap = abs(np.dot(np.subtract(b["at"], a["at"]), _unit(np.add(a["normal"], np.multiply(b["normal"], np.sign(np.dot(a["normal"], b["normal"])))))))
                    if gap < 2 * tol * size:
                        continue
                    r.update(kind="parallel", angle=angle, distance=float(gap))
                elif (i, j) in touching:
                    # the angle the two faces make, as a try square reads it from outside, 0-180
                    r.update(kind="angle", angle=180 - float(np.degrees(np.arccos(np.clip(np.dot(a["normal"], b["normal"]), -1, 1)))))
                else:
                    continue
            elif kinds == {"cylinder"}:
                angle = ang(a["axis"], b["axis"])
                if angle > 6:
                    if (i, j) not in touching or not (firm(a) and firm(b)):
                        continue
                    r.update(kind="axes", angle=angle)
                else:
                    d = np.subtract(b["centre"], a["centre"])
                    m = _unit(np.array(a["axis"]))
                    off = float(np.linalg.norm(d - m * (d @ m)))
                    r.update(kind="coaxial" if off < 4 * tol * size and off < 0.25 * min(a["diameter"], b["diameter"]) else "side",
                             angle=angle, distance=off)
            else:
                p, c = (a, b) if a["kind"] == "plane" else (b, a)
                tilt = ang(p["normal"], c["axis"])
                if (i, j) not in touching or 3 < tilt < 87 and not firm(c):
                    continue
                r.update(**{"kind": "square", "angle": tilt} if tilt <= 3 else {"kind": "along", "angle": 90 - tilt} if tilt >= 87
                         else {"kind": "tilt", "angle": 90 - tilt})
            out.append((-weight, i, j, r))
    return [r for *_, r in sorted(out, key=lambda x: x[:3])[:most]]
