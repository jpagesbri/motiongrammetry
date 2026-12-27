"""The details the user marked on a scan, for its clean model: kept with the scan, and worked out against the model as it is now.

shapes/details.json lists them in the order they were made: which area was marked, what it is (shapedetail.KINDS), the sizes that were typed,
and nothing that follows from those: a detail's part is worked out again (``settle``) from the scan and the model without it whenever it is
shown or built, so it goes with the parts it stands on. The marked area is a file beside it: the faces of the mesh it was marked on,
and where they are (``at``, ``way``, ``area``).

Finding the shapes again, with whatever tolerance, leaves them all. On another mesh (cleaned again, or edited) the area is looked for where it was, if
that mesh is of the same cameras: most of it has to be there, facing the same way. Else the detail stays in the list, unused, and says so.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import time

import numpy as np

from . import shapes
from .workspace import Workspace

DETAILS = "details.json"
THERE = 0.85   # of a marked area has to be found again on another mesh
MOST = 40      # details in a scan
LONGEST = 5.0  # x the object's size: a size typed


def words(w: dict, kind: str | None = None) -> dict:
    """A reason or a warning (shapedetail.py's codes) with its text."""
    share = f"{100 * w.get('value', 0):.0f}%"
    return {**w, "text": {
        "tiny": "the area is too small", "gone": "the mesh changed, and its area is not there any more: mark it again",
        "flush": "the scan is level with the model here, so nothing stands out or goes in",
        "mixed": "part of the area stands out of the model and part goes into it. Mark one of them",
        "around": "it goes all the way around the model, so it has no face of its own",
        "noflat": "there is no flat face in it", "outline": f"its outline is no {'circle' if kind == 'circle' else 'rectangle'}: the two share only {share}",
        "nocurve": "it is not round that way, or too little of it is there to tell", "bend": "it curves the other way: hollow where it stands out, or bulging where it goes in",
        "nojoin": "it would not touch the model", "nothing": "it would change nothing: the model has it already", "poor": f"it would explain only {share} of the area",
        "none": "no clean shape fits it",
        "rough": "It is barely bigger than the scan's roughness, so its measured sizes are unreliable. Type the real ones if you know them.",
        "dent": "The scan shows a rounded shape here and no flat face, as it does with small holes: its size and depth are rough. Type the real ones if you know them.",
        "loose": f"A rough match: it explains {share} of the area."}[w["what"]]}


def load(ws: Workspace) -> dict:
    try:
        d = json.loads((ws.root / shapes.FOLDER / DETAILS).read_text())
        return {"next": int(d["next"]), "list": [x for x in d["list"] if (ws.root / shapes.FOLDER / x["area"]).exists()]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"next": 1, "list": []}


def ids(ws: Workspace) -> set[str]:
    return {x["id"] for x in load(ws)["list"]}


def _write(ws: Workspace, d: dict) -> None:
    root = ws.folder(shapes.FOLDER)
    tmp = root / (DETAILS + ".tmp")
    tmp.write_text(json.dumps(d))
    tmp.replace(root / DETAILS)
    kept = {x["area"] for x in d["list"]}
    for p in root.glob("detail-*.npz"):
        if p.name not in kept:
            p.unlink(missing_ok=True)


# ---- the scan they are on ------------------------------------------------------------------------------------------------------
class Ground:
    """A scan's mesh as the details need it. It takes a second to make, so the page's server keeps the last one."""

    def __init__(self, ws: Workspace, found: dict):
        import open3d as o3d

        from . import shapefit as sf

        self.ws, self.key = ws, key(ws, found)
        self.mesh, self.tol, self.cameras = found["mesh"], found["tolerance"] / 100, shapes._cameras(ws)
        self.v, self.f = shapes.read_mesh(ws.root / self.mesh["file"])
        if len(self.f) != self.mesh["faces"]:
            raise ValueError("the shapes don't fit the mesh: find them again")
        self.s = s = sf.surface(self.v, self.f)
        self.scan = o3d.t.geometry.RaycastingScene()
        self.scan.add_triangles(o3d.core.Tensor(((self.v - s.centre) / s.size).astype(np.float32)), o3d.core.Tensor(self.f.astype(np.uint32)))
        t = self.v[self.f]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        self.at, self.area = t.mean(1), np.linalg.norm(n, axis=1) / 2
        self.way = n / np.maximum(2 * self.area, 1e-30)[:, None]
        self.bases: dict = {}

    def base(self, chosen: list[dict], surfaces: list[dict]):
        """The model these parts make, against the scan; the last few are kept."""
        from . import shapedetail as sd

        k = hashlib.sha256(json.dumps([{x: y for x, y in p.items() if x in ("type", "op", "origin", "centre", "axis", "radius", "ends", "faces")} for p in chosen]).encode()).hexdigest()
        if k not in self.bases:
            while len(self.bases) > 7:
                self.bases.pop(next(iter(self.bases)))
            self.bases[k] = sd.Base(self.s, chosen, surfaces, self.tol)
        return self.bases[k]

    def split(self, faces: np.ndarray) -> np.ndarray:
        """The search's faces of these faces of the mesh (large ones were split for it)."""
        if self.s.parent is None:
            return faces
        on = np.zeros(len(self.f), bool)
        on[faces] = True
        return np.flatnonzero(on[self.s.parent])

    def whole(self, i: np.ndarray) -> np.ndarray:
        return i if self.s.parent is None else np.unique(self.s.parent[i])


def key(ws: Workspace, found: dict) -> tuple:
    return str(ws.root), found["mesh"]["file"], tuple(found["mesh"]["stamp"]), found["tolerance"]


def ground(ws: Workspace, found: dict) -> Ground:
    return Ground(ws, found)


def _place(g: Ground, x: dict) -> tuple[np.ndarray | None, bool]:
    """A detail's area on this mesh: its faces, or None when it is not there; and whether it was looked for on another mesh."""
    from scipy.spatial import cKDTree

    d = np.load(g.ws.root / shapes.FOLDER / x["area"])
    if x["mesh"]["file"] == g.mesh["file"] and x["mesh"]["stamp"] == g.mesh["stamp"]:
        return d["faces"].astype(np.int64), False
    if x["cameras"] != g.cameras:
        return None, True
    import open3d as o3d

    s, at, way, w = g.s, d["at"].astype(float), d["way"].astype(float), d["area"].astype(float)
    hit = g.scan.compute_closest_points(o3d.core.Tensor(((at - s.centre) / s.size).astype(np.float32)))
    off = np.linalg.norm((at - s.centre) / s.size - hit["points"].numpy(), axis=1)
    near = hit["primitive_ids"].numpy().astype(np.int64)
    there = (off < g.tol) & ((g.way[near] * way).sum(1) > 0.6)
    if w[there].sum() < THERE * w.sum():
        return None, True
    far, j = cKDTree(at).query(g.at)
    on = (far < 1.2 * np.sqrt(np.median(w)) + 1e-9) & ((g.way * way[j]).sum(1) > 0.6)
    on[near[there]] = True
    return np.flatnonzero(on), True


# ---- worked out ------------------------------------------------------------------------------------------------------------------
def _lengths(typed: dict, size: float, mm: float | None) -> dict:
    """The typed sizes in units of the size. In mm they follow the real size; without one now, that of when they were typed."""
    return {k: (x["value"] / 100 if x["unit"] == "u" else x["value"] / (mm or x["mm"]) / size) for k, x in typed.items()}


def _in_scan(part: dict, x: dict, g: Ground, a, moved: bool) -> tuple[dict, dict]:
    """A detail's part and the surface it rests on, as shapemodel.py's list has them, in the scan's units."""
    from . import shapesolid as sl

    s, k = g.s, g.s.size
    measures = [{**y, "value": y["value"] * k, "measured": y["measured"] * k, "pm": y["pm"] * k, **({"unit": x["typed"][y["key"]]["unit"]} if y["typed"] else {})}
                for y in part.pop("sizes")]
    notes = [{**n, **({"off": n["off"] * k} if "off" in n else {})} for n in part.pop("notes")]
    drawn = part.pop("drawn")
    out = sl.to_scan(part, k, s.centre)
    faces = g.whole(a.i)
    at = np.average(g.at[faces], axis=0, weights=g.area[faces])
    out.update(id=x["id"], origin="user", on=[x["id"]], use=x["use"], proposed=True, why=[], measures=measures, notes=notes, moved=moved, warn=[words(w) for w in part["warn"]], rough=part["rough"] * k,
               high=part["high"] * k, way=None if a.way is None else a.way.tolist(), rev=x["rev"], drawn={"v": np.round(drawn["v"] * k + s.centre, max(0, 6 - int(np.floor(np.log10(k))))).tolist(), "f": drawn["f"].tolist()})
    kind = {"cylinder": "cylinder", "sphere": "sphere"}.get(part["kind"], "plane")
    surface = {"id": x["id"], "origin": "user", "of": [], "kind": kind, "share": float(s.FA[a.i].sum()), "at": at.tolist(), "facing": None if a.way is None else a.way.tolist(),
               "error": part["rough"] * k, "steady": True, "was": [], "notes": []}
    return out, surface


def settle(g: Ground, m: dict, details: list[dict], mm: float | None, until: str | None = None) -> list[dict]:
    """The details worked out one by one, each against the model with those before it: {id, use, kind, part or None, why, faces, …}. ``m``: the
    list of parts (shapemodel.choose). ``until``: stop before this one."""
    from . import shapedetail as sd

    chosen, out = [p for p in m["parts"] if p["use"]], []
    for x in details:
        if x["id"] == until:
            break
        item = {"id": x["id"], "use": x["use"], "kind": x["kind"], "typed": x["typed"], "line": x["line"], "rev": x["rev"], "said": x.get("said"), "part": None, "why": None,
                "surface": None, "faces": None, "moved": False}
        out.append(item)
        faces, item["moved"] = _place(g, x)
        if faces is None:
            item["why"] = words({"what": "gone"})
            continue
        item["faces"] = faces
        try:
            a = sd.Area(g.base(chosen, m["surfaces"]), g.split(faces))
            part = sd.make(a, x["kind"], g.scan, _lengths(x["typed"], g.s.size, mm), x["line"])
        except sd.NoFit as e:
            item["why"] = words(e.why, x["kind"])
            continue
        item["part"], item["surface"] = _in_scan(part, x, g, a, item["moved"])
        if x["use"]:
            chosen = [*chosen, item["part"]]
    return out


# ---- asked for by the page ---------------------------------------------------------------------------------------------------
def pack(faces: np.ndarray) -> str:
    return base64.b64encode(np.asarray(faces, "<u4").tobytes()).decode()


def _faces(text, count: int) -> np.ndarray:
    try:
        raw = base64.b64decode(text, validate=True)
        faces = np.unique(np.frombuffer(raw, "<u4")).astype(np.int64)
    except (TypeError, ValueError, binascii.Error):
        raise ValueError("faces: places in the mesh's list of faces, as base64 of 32-bit numbers") from None
    if not len(faces) or faces[-1] >= count:
        raise ValueError("faces: none, or not of this mesh")
    return faces


def _typed(d, kind: str, size: float, mm: float | None) -> dict:
    from .shapedetail import SIZES

    if not isinstance(d, dict) or set(d) - set(SIZES[kind]):
        raise ValueError(f"typed: sizes of a {kind}: {', '.join(SIZES[kind])}")
    out = {}
    for k, x in d.items():
        value, unit = (x.get("value"), x.get("unit")) if isinstance(x, dict) else (None, None)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or unit not in ("u", "mm"):
            raise ValueError(f"{k}: a length in mm, or in u")
        was = mm if mm else x.get("mm")
        if unit == "mm" and (isinstance(was, bool) or not isinstance(was, (int, float)) or not math.isfinite(was) or was <= 0):
            raise ValueError(f"{k}: there is no real size, so lengths are in u")
        share = value / 100 if unit == "u" else value / was / size
        if not 0.001 <= share <= LONGEST:
            raise ValueError(f"{k}: too {'small' if share < 0.001 else 'large'} for this object")
        out[k] = {"value": value, "unit": unit, **({"mm": was} if unit == "mm" else {})}
    return out


def _choice(found: dict, body: dict, mine: list[dict]) -> tuple[dict, list[dict]]:
    """The parts as the page has them now: the search's, and the details."""
    from . import shapemodel

    tidy, use = body.get("tidy", True), body.get("parts", {})
    if not isinstance(tidy, bool) or not isinstance(use, dict):
        raise ValueError("expected tidy: true or false, and parts: {part: \"in\" or \"out\"}")
    names = {x["id"] for x in mine}
    if any(x not in shapemodel.CHOICES for x in use.values()):
        raise ValueError("parts: in or out")
    m = shapemodel.choose(found, tidy, {k: x for k, x in use.items() if k not in names})
    if not any(p["use"] and p["op"] == "add" for p in m["parts"]):
        raise ValueError("nothing is added: choose at least one part to add")
    return m, [{**x, "use": use.get(x["id"], "in" if x["use"] else "out") == "in"} for x in mine]


def _page(x: dict) -> dict:
    return {k: y for k, y in x.items() if k not in ("faces", "surface")}


def listed(g: Ground, found: dict, body: dict, mm: float | None) -> dict:
    """All the details, worked out with the parts the page has ticked."""
    m, mine = _choice(found, body, load(g.ws)["list"])
    return {"details": [_page(x) for x in settle(g, m, mine, mm)]}


def _area(g: Ground, found: dict, body: dict) -> np.ndarray:
    """The faces asked for: marked by hand, or a listed area (left over by the shapes, not in the model) or a shape found."""
    from . import shapemodel

    where = body.get("from")
    if where is None:
        return _faces(body.get("faces"), len(g.f))
    (what, k), = where.items() if isinstance(where, dict) and len(where) == 1 else [(None, None)]
    if what not in ("left", "area", "shape") or isinstance(k, bool) or not isinstance(k, int) or k < 0:
        raise ValueError("from: {\"left\" | \"area\" | \"shape\": which}")
    if what == "area":
        model = shapemodel.load(g.ws)
        if model is None or shapemodel.outdated(g.ws, model, found):
            raise ValueError("the model is out of date: build it again")
        on = np.frombuffer((g.ws.root / shapes.FOLDER / model["folder"] / "areas.bin").read_bytes(), "<u2") == k + 1
    else:
        label = shapes.labels(g.ws, found)
        on = label == shapes.LEFT + k if what == "left" else (label < shapes.BITS) & (label // 2 == k)
    faces = np.flatnonzero(on)
    if not len(faces):
        raise ValueError("there is no such area")
    return faces


def _read(g: Ground, found: dict, body: dict, mm: float | None):
    """A detail as the page describes it, checked: (its faces, the model without it, the record it changes)."""
    from . import shapedetail as sd

    if not isinstance(body, dict):
        raise ValueError("expected an object")
    d, k, line = load(g.ws), body.get("id"), body.get("line")
    old = next((x for x in d["list"] if x["id"] == k), None)
    if k is not None and old is None:
        raise ValueError("there is no such detail")
    if line not in (None, True, False) or body.get("kind") not in (None, *sd.KINDS):
        raise ValueError(f"kind: one of {', '.join(sd.KINDS)}; line: true, false or null")
    known = {x for y in sd.SIZES.values() for x in y}
    if not isinstance(body.get("typed", {}), dict) or set(body.get("typed", {})) - known:  # those of another kind are let be: the page keeps them
        raise ValueError(f"typed: sizes by name: {', '.join(sorted(known))}")
    m, mine = _choice(found, body, d["list"])
    before = [x["part"] for x in settle(g, m, mine, mm, until=k) if x["part"] and x["use"]]
    return d, old, line, g.base([p for p in m["parts"] if p["use"]] + before, m["surfaces"])


def attempt(g: Ground, found: dict, body: dict, mm: float | None) -> dict:
    """What an area would be: every kind it can be and why not the others, and its part as the kind asked for, or else the likeliest."""
    from . import shapedetail as sd

    _, old, line, base = _read(g, found, body, mm)
    out = {"kinds": {}, "suggested": None, "kind": body.get("kind"), "part": None, "why": None}
    if old and body.get("from") is None and body.get("faces") is None:  # it is opened again: its own area
        faces, _ = _place(g, old)
        if faces is None:
            return {**out, "faces": "", "why": words({"what": "gone"})}
    else:
        faces = _area(g, found, body)
    i = g.split(faces)
    try:
        if body.get("fill") or body.get("from") is not None:
            i = sd.fill(base, i)
            faces = g.whole(i)
        out["faces"] = pack(faces)
        a = sd.Area(base, i)
    except sd.NoFit as e:
        return {**out, "faces": pack(faces), "why": words(e.why)}
    fits, no = sd.suggest(a, g.scan)
    out["kinds"] = {**{p["kind"]: {"score": p["score"]} for p in fits}, **{k: {"why": words(x, k)} for k, x in no.items()}}
    out["suggested"] = fits[0]["kind"] if fits else None
    kind = out["kind"] = body.get("kind") or out["suggested"]
    if kind is None:
        return {**out, "why": words({"what": "none"})}
    if kind in no:
        return {**out, "why": words(no[kind], kind)}
    typed = _typed({k: x for k, x in (body.get("typed") or {}).items() if k in sd.SIZES[kind]}, kind, g.s.size, mm)
    x = {"id": body.get("id") or "new", "use": True, "typed": typed, "rev": ""}
    try:
        part = sd.make(a, kind, g.scan, _lengths(typed, g.s.size, mm), line)
    except sd.NoFit as e:
        return {**out, "why": words(e.why, kind)}
    out["part"], _ = _in_scan(part, x, g, a, False)
    return out


def save(g: Ground, found: dict, body: dict, mm: float | None) -> str:
    """Keep a detail, a new one or (``id``) one changed. It has to give a part. Returns its id."""
    d, old, _, _ = _read(g, found, body, mm)
    if body.get("kind") is None:
        raise ValueError("kind: what is it?")
    if old is None and len(d["list"]) >= MOST:
        raise ValueError(f"a scan has room for {MOST} details")
    got = attempt(g, found, {**body, "fill": False}, mm)
    if got["part"] is None:
        raise ValueError(f"no clean part comes out of this area: {got['why']['text']}")
    faces = _faces(got["faces"], len(g.f))
    from .shapedetail import SIZES

    typed = _typed({k: x for k, x in (body.get("typed") or {}).items() if k in SIZES[body["kind"]]}, body["kind"], g.s.size, mm)
    name = old["id"] if old else f"u{d['next']}"
    area = f"detail-{name}-{time.time_ns()}.npz"
    np.savez_compressed(g.ws.folder(shapes.FOLDER) / area, faces=faces.astype(np.uint32), at=g.at[faces].astype(np.float32), way=g.way[faces].astype(np.float32), area=g.area[faces].astype(np.float32))
    p = got["part"]
    x = {"id": name, "area": area, "mesh": g.mesh, "cameras": g.cameras, "kind": body["kind"], "typed": typed, "line": body.get("line"), "use": True,
         "said": {"op": p["op"], "measures": p["measures"], "size": g.s.size}}
    x["rev"] = hashlib.sha256(json.dumps([x["kind"], typed, x["line"], pack(faces)]).encode()).hexdigest()[:12]
    if old:
        d["list"][[y["id"] for y in d["list"]].index(name)] = x
    else:
        d["list"].append(x)
        d["next"] += 1
    _write(g.ws, d)
    return name


def remove(ws: Workspace, name) -> None:
    d = load(ws)
    if name not in {x["id"] for x in d["list"]}:
        raise ValueError("there is no such detail")
    _write(ws, {**d, "list": [x for x in d["list"] if x["id"] != name]})


def brief(ws: Workspace) -> list[dict]:
    """The details without working them out: what the page has while the shapes are out of date."""
    return [{k: x.get(k) for k in ("id", "use", "kind", "said", "rev")} for x in load(ws)["list"]]


def used(ws: Workspace, use: dict) -> None:
    """Keep which of them the model is built with."""
    from . import shapemodel

    if any(x not in shapemodel.CHOICES for x in use.values()):
        raise ValueError(f"a part is one of {', '.join(shapemodel.CHOICES)}")
    d = load(ws)
    if any(x["use"] != (use.get(x["id"], x["use"]) in (True, "in")) for x in d["list"]):
        _write(ws, {**d, "list": [{**x, "use": use.get(x["id"], x["use"]) in (True, "in")} for x in d["list"]]})
