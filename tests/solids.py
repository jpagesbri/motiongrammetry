"""Solids with known sizes for the shape tests: a distance field meshed like a scan, with its wide and fine bumps,
rounded edges and missing patches. Each function gives (vertices, faces)."""

import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates
from skimage.measure import marching_cubes


def _box(P, c, half):
    d = np.abs(P - np.array(c)) - np.array(half)
    return np.linalg.norm(np.maximum(d, 0), axis=-1) + np.minimum(d.max(-1), 0)


def _cylinder(P, c, r, half):
    p = P - np.array(c)
    d = np.stack([np.linalg.norm(p[..., :2], axis=-1) - r, np.abs(p[..., 2]) - half], -1)
    return np.linalg.norm(np.maximum(d, 0), axis=-1) + np.minimum(d.max(-1), 0)


def _ball(P, c, r):
    return np.linalg.norm(P - np.array(c), axis=-1) - r


def _mesh(field, lo, hi, noise=0.0, patches=0, seed=0, n=100):
    lo, hi = np.array(lo, float), np.array(hi, float)
    s = (hi - lo).max() / n
    P = np.stack(np.meshgrid(*[np.arange(a, b, s) for a, b in zip(lo, hi)], indexing="ij"), -1)
    D = gaussian_filter(field(P), 0.8)
    v, f, _, _ = marching_cubes(D, 0, spacing=(s,) * 3)
    rng, size = np.random.default_rng(seed), np.linalg.norm(np.ptp(v, axis=0))
    at, off = v.T / s, np.zeros_like(v)
    if noise:
        for wide in (2, 6):
            for k in range(3):
                q = gaussian_filter(rng.normal(size=D.shape), wide)
                off[:, k] += map_coordinates(q / q.std(), at, order=1) / np.sqrt(2)
    v = v + lo + noise * size * off
    mid, keep = v[f].mean(1), np.ones(len(f), bool)
    for _ in range(patches):
        keep &= np.linalg.norm(mid - mid[rng.integers(len(mid))], axis=1) > 0.05 * size
    used, f = np.unique(f[keep], return_inverse=True)
    return v[used], f.reshape(-1, 3)


def bracket(**kw):
    """A plate 80 x 50 x 20 with a boss 24 across and 22 high on it, and a hole 14 across through it."""
    return _mesh(lambda P: np.maximum(np.minimum(_box(P, (0, 0, 0), (40, 25, 10)), _cylinder(P, (-20, 0, 20), 12, 12)),
                                      -_cylinder(P, (18, 0, 0), 7, 20)), (-46, -31, -16), (46, 31, 38), **kw)


def collar(**kw):
    """A tube 46 across and 150 long with a collar 66 across and 19 high at its end."""
    return _mesh(lambda P: np.minimum(_cylinder(P, (0, 0, 75), 23, 75), _cylinder(P, (0, 0, 159.5), 33, 9.5)),
                 (-39, -39, -6), (39, 39, 175), **kw)


def ball_on_box(**kw):
    """A ball 36 across, half sunk in a box 60 x 60 x 24."""
    return _mesh(lambda P: np.minimum(_box(P, (0, 0, -12), (30, 30, 12)), _ball(P, (0, 0, 4), 18)), (-36, -36, -30), (36, 36, 28), **kw)


def domed(**kw):
    """A rod 50 across whose top is almost flat: a cap of a ball 440 across."""
    return _mesh(lambda P: np.maximum(_cylinder(P, (0, 0, 0), 25, 40), _ball(P, (0, 0, -190), 220)), (-31, -31, -46), (31, 31, 37), **kw)


def knob(**kw):
    """A tube 40 across and 100 long, with a lump on its side that is no simple shape."""
    def f(P):
        q = (P - np.array([24, 0, 50])) / np.array([9.0, 7.0, 13.0])
        lump = (np.linalg.norm(q, axis=-1) - 1 - 0.22 * np.sin(5 * q[..., 2] + 2) * np.cos(4 * q[..., 1])) * 7
        return np.minimum(_cylinder(P, (0, 0, 50), 20, 50), lump)
    return _mesh(f, (-26, -26, -6), (42, 26, 106), **kw)


def lumpy(seed=0):
    """Something grown, not made: a ball with bumps of every size."""
    from trimesh.creation import icosphere

    m, rng = icosphere(5), np.random.default_rng(seed)
    v = np.array(m.vertices)
    r = np.ones(len(v))
    for _ in range(40):
        d = rng.normal(size=3)
        d /= np.linalg.norm(d)
        r += rng.uniform(-0.3, 0.45) * np.exp(-(1 - v @ d) / rng.uniform(0.01, 0.12))
    return v * r[:, None] * 50, np.array(m.faces)


def _turned(P, c, degrees):
    """The places as seen by something turned about the y axis through ``c``."""
    a = np.radians(degrees)
    p = P - np.array(c)
    return np.stack([np.cos(a) * p[..., 0] - np.sin(a) * p[..., 2], p[..., 1], np.sin(a) * p[..., 0] + np.cos(a) * p[..., 2]], -1)


def step(small=30, **kw):
    """Two cylinders end to end on one axis: 34 across and 50 long, then ``small`` across and 50 long."""
    return _mesh(lambda P: np.minimum(_cylinder(P, (0, 0, 25), 17, 25), _cylinder(P, (0, 0, 74), small / 2, 26)), (-22, -22, -6), (22, 22, 106), **kw)


def leaning(degrees=6, **kw):
    """A rod 30 across and 60 high that leans on a plate 100 x 60 x 16 (its top is at z = 0)."""
    return _mesh(lambda P: np.minimum(_box(P, (0, 0, -8), (50, 30, 8)), _cylinder(_turned(P, (0, 0, 0), degrees), (0, 0, 25), 15, 35)),
                 (-56, -36, -22), (56, 36, 68), **kw)


def wedge(degrees=3, **kw):
    """A block 80 x 50 x 40 whose top is tilted."""
    return _mesh(lambda P: np.maximum(_box(P, (0, 0, 0), (40, 25, 30)), _turned(P, (0, 0, 10), degrees)[..., 2]), (-46, -31, -36), (46, 31, 36), **kw)


def ell(**kw):
    """An L: a foot 80 x 40 x 15 and an upright 15 x 40 x 60 at its end."""
    return _mesh(lambda P: np.minimum(_box(P, (0, 0, 7.5), (40, 20, 7.5)), _box(P, (-32.5, 0, 30), (7.5, 20, 30))), (-46, -26, -6), (46, 26, 66), **kw)


def pocket(**kw):
    """A block 80 x 60 x 30 with a pocket 40 x 30 and 15 deep in its top."""
    return _mesh(lambda P: np.maximum(_box(P, (0, 0, 0), (40, 30, 15)), -_box(P, (5, 0, 10), (20, 15, 10))), (-46, -36, -21), (46, 36, 21), **kw)


def holes(**kw):
    """A plate 100 x 50 x 14 with two holes 16 and one 24 across."""
    return _mesh(lambda P: np.maximum.reduce([_box(P, (0, 0, 0), (50, 25, 7)), -_cylinder(P, (-34, 0, 0), 8, 15), -_cylinder(P, (34, 0, 0), 8, 15),
                                              -_cylinder(P, (0, 0, 0), 12, 15)]), (-56, -31, -13), (56, 31, 13), **kw)


def without_underside(mesh, z):
    """The same surface as a scan of it standing on a table: nothing below ``z``."""
    v, f = mesh
    f = f[v[f][:, :, 2].min(1) > z]
    used, f = np.unique(f, return_inverse=True)
    return v[used], f.reshape(-1, 3)


def _rod_x(P, c, r, half):
    """A cylinder along x."""
    return _cylinder(np.stack([P[..., 1], P[..., 2], P[..., 0]], -1), (c[1], c[2], c[0]), r, half)


DETAILS = {  # what stands on the plate (its top is at z = 10) or is cut into it, and its true sizes
    "block": (lambda P, D: np.minimum(D, _box(P, (8, 5, 12), (12, 7, 4))), (24, 14, 6)),
    "peg": (lambda P, D: np.minimum(D, _cylinder(P, (8, 5, 14), 6, 5)), (12, 9)),
    "pocket": (lambda P, D: np.maximum(D, -_box(P, (8, 5, 12), (11, 7, 7))), (22, 14, 5)),
    "hole": (lambda P, D: np.maximum(D, -_cylinder(P, (8, 5, 12), 6, 10)), (12, 8)),
    "bump": (lambda P, D: np.minimum(D, _ball(P, (8, 5, 10), 8)), (16,)),
    "bar": (lambda P, D: np.minimum(D, _rod_x(P, (5, 0, 10), 6, 15)), (12, 30)),
    "wedge": (lambda P, D: np.minimum(D, np.maximum(_box(P, (8, 5, 12), (13, 12, 6)), 0.75 * (P[..., 0] - 8) + 0.66 * (P[..., 1] - 5))), ()),
    "low": (lambda P, D: np.minimum(D, _box(P, (8, 5, 10), (12, 7, 0.6))), ()),
}


def with_detail(which, **kw):
    """A plate 80 x 60 x 20 with one detail on top."""
    add, _ = DETAILS[which]
    return _mesh(lambda P: add(P, _box(P, (0, 0, 0), (40, 30, 10))), (-46, -36, -16), (46, 36, 26), **kw)


def rod_with_block(**kw):
    """A rod 40 across and 100 long with a block 16 (along it) x 14 on its side whose flat face is 25 from the axis: 5 over the rod."""
    return _mesh(lambda P: np.minimum(_cylinder(P, (0, 0, 50), 20, 50), _box(P, (12.5, 0, 60), (12.5, 7, 8))), (-26, -26, -6), (32, 26, 106), **kw)


def dented_plate(depth, r, **kw):
    """The plate with a soft dent in its top at (8, 5), ``depth`` at its middle and gone some ``r`` from it (a bump: below 0), as a scan shows a small hole."""
    return _mesh(lambda P: np.maximum(_box(P, (0, 0, 0), (40, 30, 14)), P[..., 2] - 10 + depth * np.exp(-((P[..., 0] - 8) ** 2 + (P[..., 1] - 5) ** 2) / r ** 2)),
                 (-46, -36, -20), (46, 36, 20), **kw)


def dented_rod(depth, r, **kw):
    """A rod 40 across and 100 long with such a dent in its side at (20, 0, 60)."""
    return _mesh(lambda P: np.maximum(np.abs(P[..., 2] - 50) - 50, np.hypot(P[..., 0], P[..., 1]) - 20
                                      + np.where(P[..., 0] > 0, depth * np.exp(-(P[..., 1] ** 2 + (P[..., 2] - 60) ** 2) / r ** 2), 0)), (-26, -26, -6), (26, 26, 106), **kw)
