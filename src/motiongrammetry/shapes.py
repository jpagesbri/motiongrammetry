"""Find shapes: the flat faces, cylinders and spheres of a scan, with their measurements (``mg shapes``, the
Preview's Shapes panel). The geometry is shapefit.py's; here is what a scan adds: which mesh is looked at, the
result kept with it, the photos that show what is left over, and whether it still applies.

The mesh is only read. The result is the scan's shapes/ folder: shapes.json, and beside it one label per face
of the mesh (uint16, see ``LABELS``). Lengths are in the reconstruction's units, so changing the real size
(scale.py) changes what is shown and needs no new search. It is outdated once the mesh it was made from changes.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import numpy as np

from .scale import made_before_cameras, mm_per_unit
from .workspace import Workspace

log = logging.getLogger(__name__)

FOLDER, RESULT = "shapes", "shapes.json"
BUILD = 3  # bump when the search changes: earlier results are outdated
TOLERANCES = (0.1, 1.0)  # % of the object's size
DEFAULT_TOLERANCE = 0.4
# A face's label: 2k matched by shape k, 2k + 1 absorbed by it, LEFT + j in leftover j, BITS in one too small to list
LEFT, BITS = 1000, 999
LABELS = {"left": LEFT, "bits": BITS}
SMALL = 0.0015   # of the surface: smaller leftovers are counted together
MOST_LEFT = 40
PHOTOS = 8


def _stamp(p: Path) -> list:
    st = p.stat()
    return [st.st_mtime_ns, st.st_size]


def source(ws: Workspace) -> tuple[Path, str] | None:
    """The mesh to look at, and what to call it: your edits when there are any (made on the current clean
    mesh), else the clean mesh."""
    clean, edited = ws.mesh / "mesh_clean.ply", ws.mesh / "custom" / "mesh_clean.ply"
    if edited.exists() and not (clean.exists() and edited.stat().st_mtime < clean.stat().st_mtime):
        return edited, "edited"
    return (clean, "clean") if clean.exists() else None


def _cameras(ws: Workspace) -> str | None:
    p = ws.sparse / "images.bin"
    return str(p.stat().st_mtime_ns) if p.exists() else None


def check_tolerance(percent) -> float:
    try:
        t = DEFAULT_TOLERANCE if percent in (None, "") else float(percent)
    except (TypeError, ValueError):
        raise ValueError("tolerance: a percentage of the object's size") from None
    if not TOLERANCES[0] <= t <= TOLERANCES[1]:
        raise ValueError(f"tolerance: from {TOLERANCES[0]} to {TOLERANCES[1]} % of the object's size")
    return t


# ---- the photos that see a place ------------------------------------------------------------------
class Photos:
    """Which keyframes see a part of the mesh, and where in them."""

    def __init__(self, ws: Workspace, v: np.ndarray, f: np.ndarray):
        import open3d as o3d
        import pycolmap

        rec = pycolmap.Reconstruction(str(ws.sparse))
        self.images = [i for i in sorted(rec.images.values(), key=lambda i: i.name)
                       if i.has_pose and (ws.frames / i.name).exists()]
        self.scene = o3d.t.geometry.RaycastingScene()
        self.scene.add_triangles(o3d.core.Tensor(v.astype(np.float32)), o3d.core.Tensor(f.astype(np.uint32)))
        self.o3d = o3d

    def of(self, X: np.ndarray, N: np.ndarray, size: float, most: int = PHOTOS) -> list[dict]:
        """The photos that show it best, different views of it first: [{name, outline [[x, y]...] as shares of the photo}]."""
        from scipy.spatial import ConvexHull, QhullError

        if len(X) > 200:
            i = np.linspace(0, len(X) - 1, 200).astype(int)
            X, N = X[i], N[i]
        found = []
        for im in self.images:
            C, cam = im.projection_center(), im.camera
            to = C - X
            far = np.linalg.norm(to, axis=1)
            facing = (N * to).sum(1) / np.maximum(far, 1e-12)
            T = im.cam_from_world().matrix()
            P = X @ T[:, :3].T + T[:, 3]
            ok = np.flatnonzero((facing > 0.15) & (P[:, 2] > 1e-6))
            if len(ok) < 3:
                continue
            uv = cam.img_from_cam(P[ok], check_cheirality=False) / [cam.width, cam.height]
            inside = np.isfinite(uv).all(1) & ((uv > 0) & (uv < 1)).all(1)
            ok, uv = ok[inside], uv[inside]
            if len(ok) < 3:
                continue
            start = X[ok] + N[ok] * 0.004 * size  # clear of the bumps around it
            ray = np.c_[start, C - start].astype(np.float32)
            hit = self.scene.cast_rays(self.o3d.core.Tensor(ray))["t_hit"].numpy()  # 1 = at the camera
            seen = hit >= 1
            if seen.sum() < max(3, 0.25 * len(X)):
                continue
            try:
                hull = ConvexHull(uv[seen])
            except (QhullError, ValueError):
                continue
            score = seen.sum() / len(X) * np.sqrt(facing[ok][seen].mean()) * np.sqrt(hull.volume)
            way = (C - X.mean(0)) / np.linalg.norm(C - X.mean(0))
            found.append((float(score), im.name, uv[seen][hull.vertices], way))
        found.sort(key=lambda x: (-x[0], x[1]))
        out: list = []
        for apart in (0.94, 0.985, 1.1):  # 20 degrees between them, 10, then any
            for x in found:
                if len(out) < most and all(x is not y for y in out) and all(x[3] @ y[3] < apart for y in out):
                    out.append(x)
        return [{"name": n, "outline": np.round(h, 4).tolist()} for _, n, h, _ in out]


# ---- the search -----------------------------------------------------------------------------------
def areas_of(s, where: np.ndarray) -> tuple[np.ndarray, list[np.ndarray]]:
    """Some of the faces (a mask) as connected areas, the largest first: per face the area it is in (-1 none, -2 too small to
    list), and the areas."""
    from .shapefit import _parts

    out = np.full(len(where), -1)
    left = np.flatnonzero(where)
    if not len(left):
        return out, []
    has = np.zeros(len(s.X), bool)
    has[s.cell[left]] = True
    part = _parts(has, s.pairs)[s.cell[left]]
    w = np.bincount(part, s.FA[left])
    big = [p for p in np.lexsort((np.arange(len(w)), -w)) if w[p] >= SMALL][:MOST_LEFT]
    out[left] = -2
    areas = []
    for j, p in enumerate(big):
        areas.append(left[part == p])
        out[areas[-1]] = j
    return out, areas


def about_area(s, i: np.ndarray, photos: Photos | None) -> dict:
    """An area's place and size, and the photos that see it."""
    from .shapefit import _quantiles, facing

    X, w = s.FX[i], s.FA[i]
    return {"share": float(w.sum()), "at": (np.average(X, axis=0, weights=w) * s.size + s.centre).tolist(),
            "across": float(np.linalg.norm([np.ptp(_quantiles(X[:, k], w, (0.02, 0.98))) for k in range(3)]) * s.size),
            "facing": facing(s, i), "near": None, "off": None,
            "photos": photos.of(X * s.size + s.centre, s.FN[i], s.size) if photos else []}


def photos_of(ws: Workspace, path: Path, v: np.ndarray, f: np.ndarray) -> tuple[Photos | None, str | None]:
    """The scan's photos and the cameras they were placed by, when the mesh is of those cameras."""
    cameras = _cameras(ws)
    if cameras and not made_before_cameras(ws, path):
        try:
            return Photos(ws, v, f), cameras
        except Exception as e:  # the shapes are worth having without them
            log.warning("no photos for the leftovers: %s", e)
    return None, None


def read_mesh(path: Path) -> tuple[np.ndarray, np.ndarray]:
    import open3d as o3d

    m = o3d.io.read_triangle_mesh(str(path))
    v, f = np.asarray(m.vertices), np.asarray(m.triangles)
    if len(f) < 4:
        raise RuntimeError(f"{path.name} has no surface to look at")
    return v, f


def look(v: np.ndarray, f: np.ndarray, tolerance: float = DEFAULT_TOLERANCE, photos: Photos | None = None, progress=None):
    """The shapes of a mesh, their measurements and what is left: (result, a label per face)."""
    from . import shapefit as sf
    from . import shapesolid as sl

    say = progress or (lambda share, what: None)
    tol = tolerance / 100
    say(0.02, "reading the surface")
    s = sf.surface(v, f)
    say(0.1, "looking for shapes")
    shapes, owner, absorbed, off = sf.fit(s, tol, progress=lambda done: say(0.1 + 0.7 * done, "looking for shapes"))
    share = lambda i: float(s.FA[i].sum())  # noqa: E731
    # one that others left hardly anything of is no shape any more: its faces go back to be shared out
    keep = [k for k in range(len(shapes)) if share((owner == k) & ~absorbed) >= sf.MIN_AREA / 2]
    if len(keep) < len(shapes):
        shapes = [shapes[k] for k in keep]
        owner, absorbed, off = sf.assign(s, shapes, tol)
    order = sorted(range(len(shapes)), key=lambda k: -share((owner == k) & ~absorbed))
    at = np.empty(len(shapes) + 1, int)
    at[order], at[-1] = np.arange(len(shapes)), -1
    shapes, owner = [shapes[k] for k in order], at[owner]
    say(0.8, "measuring")
    found = [sf.measure(s, x, np.flatnonzero((owner == k) & ~absorbed), np.flatnonzero((owner == k) & absorbed), tol)
             for k, x in enumerate(shapes)]
    result = {"size": s.size, "tolerance": tolerance, "suits": sf.suits(found, tol),
              "coverage": {"matched": share((owner >= 0) & ~absorbed), "absorbed": share(absorbed), "left": share(owner < 0),
                           "absorbed_off": float(sf._quantiles(off[absorbed], s.FA[absorbed], (0.5,))[0] * s.size) if absorbed.any() else None,
                           "absorbed_limit": sf.ABSORB * tol * s.size}}
    if not result["suits"]:  # no shape is shown: they would mean nothing
        result.update(shapes=[], relations=[], leftovers=[], bits=0.0, tried=len(found))
        return result, np.full(len(f), BITS, np.uint16)

    cell_of = np.full(len(s.X), -1)
    cell_of[s.cell[owner >= 0]] = owner[owner >= 0]
    a, b = cell_of[s.pairs[:, 0]], cell_of[s.pairs[:, 1]]
    ok = (a >= 0) & (b >= 0) & (a != b)
    pair, n = np.unique(np.sort(np.c_[a[ok], b[ok]], 1), axis=0, return_counts=True)
    touching = {(int(i), int(j)) for (i, j), k in zip(pair, n) if k >= 6}

    part, areas = areas_of(s, owner < 0)
    leftovers = []
    for j, i in enumerate(areas):
        X, w = s.FX[i], s.FA[i]
        item = about_area(s, i, photos)
        # the shape it is on or beside, and how far it stands out of it (+) or lies in it (-)
        best = None
        for k, x in enumerate(shapes):
            mine = s.X[cell_of == k]
            if not len(mine):
                continue
            gap = np.linalg.norm(mine[:, None] - X[:: max(1, len(X) // 40)][None], axis=2).min(0).mean()
            if best is None or gap < best[0]:
                best = (gap, k, x)
        if best:
            d = sf.distance(best[2].kind, best[2].q, X)[0] * best[2].side
            item.update(near=best[1], off=float(sf._quantiles(d, w, (0.5,))[0] * s.size))
        leftovers.append(item)
        say(0.83 + 0.14 * (j + 1) / len(areas), "finding the photos that show what is left")
    result.update(shapes=found, relations=sf.relations(found, touching, tol, s.size), leftovers=leftovers,
                  bits=share(part == -2), tried=len(found))

    say(0.97, "working out the parts they make")
    result["plans"] = {k: sl.plan(s, shapes, owner, absorbed, found, tol, k == "tidy") for k in ("tidy", "measured")}

    label = np.where(owner >= 0, 2 * owner + absorbed, np.where(part >= 0, LEFT + part, BITS))
    if s.parent is not None:  # faces split for the search: each whole one goes where most of it went
        o = np.lexsort((label, s.parent))
        p, l = s.parent[o], label[o]
        first = np.flatnonzero(np.r_[True, (p[1:] != p[:-1]) | (l[1:] != l[:-1])])
        w = np.add.reduceat(s.FA[o], first)
        p, l = p[first], l[first]
        o = np.lexsort((-w, p))
        last = np.full(len(f), BITS)
        u, i = np.unique(p[o], return_index=True)
        last[u] = l[o][i]
        label = last
    return result, label.astype(np.uint16)


def detect(ws: Workspace, tolerance=None, progress=None) -> dict:
    """Look for the shapes of the scan's mesh and keep them. The mesh itself is only read."""
    tolerance = check_tolerance(tolerance)
    src = source(ws)
    if src is None:
        raise RuntimeError("no clean mesh yet: run Clean first")
    path, kind = src
    stamp, t0 = _stamp(path), time.monotonic()
    v, f = read_mesh(path)
    photos, cameras = photos_of(ws, path, v, f)
    result, labels = look(v, f, tolerance, photos, progress)
    d = ws.folder(FOLDER)
    name = f"labels-{time.time_ns()}.bin"
    (d / name).write_bytes(labels.astype("<u2").tobytes())
    result.update(build=BUILD, mesh={"file": str(path.relative_to(ws.root)), "kind": kind, "stamp": stamp, "faces": len(f)},
                  cameras=cameras, labels=name, seconds=round(time.monotonic() - t0, 1))
    tmp = d / (RESULT + ".tmp")
    tmp.write_text(json.dumps(result))
    tmp.replace(d / RESULT)
    for p in d.glob("labels-*.bin"):
        if p.name != name:
            p.unlink(missing_ok=True)
    return result


def load(ws: Workspace) -> dict | None:
    try:
        d = json.loads((ws.root / FOLDER / RESULT).read_text())
        return d if isinstance(d, dict) and (ws.root / FOLDER / d["labels"]).exists() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def mesh_changed(ws: Workspace, mesh: dict) -> str | None:
    """Why what was made on a mesh (its record: file and stamp) no longer applies, or None."""
    src = source(ws)
    if src is None:
        return "the mesh they were found on is gone"
    path, kind = src
    if str(path.relative_to(ws.root)) != mesh["file"]:
        return "you edited the mesh since" if kind == "edited" else "the edited mesh they were found on no longer applies"
    if _stamp(path) != mesh["stamp"]:
        return "you edited the mesh since" if kind == "edited" else "the clean mesh changed since"
    return None


def outdated(ws: Workspace, d: dict) -> str | None:
    """Why the shapes no longer apply, or None."""
    return mesh_changed(ws, d["mesh"]) or ("the way shapes are found changed since" if d.get("build") != BUILD else None)


def real_size(ws: Workspace) -> float | None:
    """Millimetres per unit, unless there is no real size or the mesh is of earlier cameras than the ones it was set on."""
    src = source(ws)
    return None if src and made_before_cameras(ws, src[0]) else mm_per_unit(ws)


def state(ws: Workspace) -> dict:
    """For the page: the shapes last found, whether they still apply, the real size as it is now, and the model built from them."""
    from . import shapeedit, shapemarks, shapemodel

    d, src = load(ws), source(ws)
    if d and d.get("cameras") != _cameras(ws):  # the photos' cameras are not the ones they were looked up with
        d["leftovers"] = [{**x, "photos": []} for x in d["leftovers"]]
    behind = bool(src and made_before_cameras(ws, src[0]))
    return {"available": src is not None, "source": src[1] if src else None, "result": d,
            "outdated": outdated(ws, d) if d else None, "mm_per_unit": real_size(ws), "behind": behind, "details": shapemarks.brief(ws), "edits": shapeedit.brief(ws),
            "default_tolerance": DEFAULT_TOLERANCE, **shapemodel.state(ws, d)}


def labels(ws: Workspace, d: dict) -> np.ndarray:
    return np.frombuffer((ws.root / FOLDER / d["labels"]).read_bytes(), "<u2")


def packed(v: np.ndarray, f: np.ndarray) -> bytes:
    """A mesh for the page: uint32 vertices, uint32 faces, xyz float32, faces uint32. What each face carries comes after it."""
    return np.array([len(v), len(f)], "<u4").tobytes() + np.asarray(v, "<f4").tobytes() + np.asarray(f).astype("<u4").tobytes()


def surface(ws: Workspace) -> bytes:
    """The mesh the shapes were found on with each face's label (uint16), for the page. Refused once that mesh has changed: the
    labels are of the other one."""
    d = load(ws)
    if d is None:
        raise FileNotFoundError("shapes")
    path = ws.root / d["mesh"]["file"]
    if not path.exists() or _stamp(path) != d["mesh"]["stamp"]:
        raise ValueError("the mesh changed since these shapes were found: find them again")
    of, (v, f) = labels(ws, d), read_mesh(path)
    if len(of) != len(f):
        raise ValueError("the shapes don't fit the mesh: find them again")
    return packed(v, f) + of.tobytes()


# ---- in words ---------------------------------------------------------------------------------------
def length_text(x: float, size: float, mm: float | None, err: float | None = None) -> str:
    """A length to show: in mm (m from 1 m on) at the real size, else relative to the object's size taken as 100.
    No more decimals than its error leaves room for."""
    k = mm if mm else 100 / size
    x, unit, err = x * k, "mm" if mm else "u", (err or 0) * k
    if mm and x >= 1000:
        x, err, unit = x / 1000, err / 1000, "m"
    places = 2 if x < 10 else 1
    if err > 0:
        places = min(max(0, int(np.ceil(-np.log10(err)))), 3 if unit == "m" else 2)
    return f"{x:.{places}f} {unit}"


KIND = {"plane": "Flat face", "cylinder": "Cylinder", "sphere": "Sphere"}


def report(d: dict, mm: float | None) -> str:
    """The result as text, for ``mg shapes``."""
    size, c = d["size"], d["coverage"]
    t = lambda x, e=None: length_text(x, size, mm, e)  # noqa: E731
    if not d["suits"]:
        return ("Simple shapes don't suit this scan: flat faces, cylinders and spheres would only cut it into many small bits "
                "that mean nothing. They suit man-made objects, not plants, faces or figures.")
    lines = [] if mm else ["No real size is set: lengths are relative (u), with the object's size taken as 100.\n"]
    for k, m in enumerate(d["shapes"]):
        name = f"Hollow {KIND[m['kind']].lower()}" if m.get("inside") else KIND[m["kind"]]
        if m["kind"] == "plane":
            what = f"{t(m['length'], m['error'])} x {t(m['width'], m['error'])}"
        else:
            pm = m["plus_minus"]
            what = f"diameter {t(m['diameter'], pm)}" + (f" ± {t(pm, pm)}" if pm else "")
            what += f", length {t(m['length'], m['error'])}, {m['arc']:.0f}° of its turn" if m["kind"] == "cylinder" else f", {100 * m['cap']:.0f}% of the ball"
        lines.append(f"{k + 1:3d}  {name}: {what}\n     fit error {t(m['error'], m['error'])}, {100 * m['share']:.1f}% of the surface"
                     + (f", and {100 * m['absorbed']:.1f}% absorbed" if m["absorbed"] else "")
                     + ("" if m["steady"] else "\n     less certain: its edges are not clear, so it may be only a bend"))
    for r in d["relations"]:
        a, b, deg = r["a"] + 1, r["b"] + 1, f"{r['angle']:.1f}°"
        lines.append({"parallel": lambda: f"{a} and {b}: parallel (within {deg}), {t(r['distance'], c['absorbed_limit'] / 5)} apart",
                      "angle": lambda: f"{a} and {b}: at {deg}",
                      "axes": lambda: f"{a} and {b}: axes at {deg}",
                      "coaxial": lambda: f"{a} and {b}: same axis (within {deg}, {t(r['distance'], c['absorbed_limit'] / 5)} apart)",
                      "side": lambda: f"{a} and {b}: side by side, axes {t(r['distance'], c['absorbed_limit'] / 5)} apart",
                      "square": lambda: f"{a} and {b}: square (within {deg})",
                      "tilt": lambda: f"{a} and {b}: at {deg}",
                      "along": lambda: f"{a} and {b}: along each other (within {deg})"}[r["kind"]]())
    lines.append(f"\nMatched by a shape {100 * c['matched']:.1f}%, absorbed into one nearby {100 * c['absorbed']:.1f}%"
                 + (f" (typically {t(c['absorbed_off'], c['absorbed_off'])} off)" if c["absorbed_off"] else "") + f", left over {100 * c['left']:.1f}%")
    for j, x in enumerate(d["leftovers"]):
        lines.append(f"  leftover {j + 1}: {100 * x['share']:.1f}%, {t(x['across'], x['across'] / 10)} across"
                     + (f", {t(abs(x['off']), abs(x['off']) / 5)} {'out of' if x['off'] > 0 else 'into'} shape {x['near'] + 1}" if x["near"] is not None and x["off"] else "")
                     + (f", best seen in {x['photos'][0]['name']}" if x["photos"] else ""))
    if d["bits"]:
        lines.append(f"  and {100 * d['bits']:.1f}% in bits too small to list")
    return "\n".join(lines)
