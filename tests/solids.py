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
