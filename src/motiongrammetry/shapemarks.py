"""The details the user marked on a scan, for its clean model: kept with the scan, and worked out against the model as it is now.

shapes/details.json lists them in the order they were made: which area was marked, what it is (shapedetail.KINDS), the sizes that were typed,
and nothing that follows from those: a detail's part is worked out again (``settle``) from the scan and the model without it whenever it is
shown or built, so it goes with the parts it stands on, and with the sizes typed for them (shapeedit.py). One the scan is too weak to measure can be given by
hand (``by_hand``): what it is and all its sizes are then the user's. The marked area is a file beside it: the faces of the mesh it was marked on,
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
        "none": "no clean shape fits it", "edge": "it lies on more than one side of the model. Mark one of them",
        "turned": "the scan now shows the other side of it than when you added it: check it",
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

        k = hashlib.sha256(json.dumps([{x: y for x, y in p.items() if x in ("type", "op", "origin", "centre", "axis", "radius", "ends", "faces", "along", "straight")} for p in chosen]).encode()).hexdigest()
        if k not in self.bases:
            while len(self.bases) > 15:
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


def _in_scan(part: dict, x: dict, g: Ground, i, way, moved: bool) -> dict:
    """A detail's part as shapemodel.py's list has them, in the scan's units. ``i``: its faces, ``way``: how it faces."""
    from . import shapesolid as sl

    s, k = g.s, g.s.size
    measures = [{**y, "value": y["value"] * k, "measured": y["measured"] * k, "pm": y["pm"] * k, **({"unit": x["typed"][y["key"]]["unit"]} if y["typed"] else {})}
                for y in part.pop("sizes")]
    notes = [{**n, **({"off": n["off"] * k} if "off" in n else {})} for n in part.pop("notes")]
    drawn = part.pop("drawn")
    out = sl.to_scan(part, k, s.centre)
    way = None if way is None else np.asarray(way).tolist()
    out.update(id=x["id"], origin="user", on=[x["id"]], use=x["use"], proposed=True, why=[], measures=measures, notes=notes, moved=moved, warn=[words(w) for w in part["warn"]], rough=part["rough"] * k,
               high=part["high"] * k, way=way, rev=x["rev"], drawn={"v": np.round(drawn["v"] * k + s.centre, max(0, 6 - int(np.floor(np.log10(k))))).tolist(), "f": drawn["f"].tolist()})
    if x.get("by_hand"):
        out["by_hand"] = True
    return out


def _surface(g: Ground, i: np.ndarray, part: dict) -> dict:
    """The surface a detail rests on, as that list has them."""
    faces = g.whole(i)
    return {"id": part["id"], "origin": "user", "of": [], "kind": part["kind"] if part["kind"] in ("cylinder", "sphere") else "plane", "share": float(g.s.FA[i].sum()),
            "at": np.average(g.at[faces], axis=0, weights=g.area[faces]).tolist(), "facing": part["way"], "error": part["rough"], "steady": True, "was": [], "notes": []}


class Model:
    """The parts so far, as measured (what a detail is measured against) and with the sizes typed for them (what it is put on). They are the same
    list when none are."""

    def __init__(self, g: Ground, m: dict, now: dict | None = None):
        self.g, self.surfaces = g, m["surfaces"]
        self.was = [p for p in m["parts"] if p["use"]]
        how = (now or {}).get("how")
        self.now = [p for p in now["parts"] if p["use"]] if how else None
        self.by = [how[p["id"]]["by"] for p in self.was] if how else []

    @property
    def base(self):
        return self.g.base(self.was, self.surfaces)

    def onto(self, i: np.ndarray):
        """The model with its typed sizes and how far the surface under these faces moved, or None when it is the one measured."""
        from .shapeedit import displaced

        if self.now is None:
            return None
        s, base = self.g.s, self.base
        at, _, j = base.foot(np.average(s.FX[i], axis=0, weights=s.FA[i]))
        by = np.zeros(3) if j < 0 else displaced(at * s.size + s.centre, self.was[j], self.now[j], self.by[j])
        return self.g.base(self.now, self.surfaces), by / s.size

    def work(self, x: dict, i: np.ndarray, mm: float | None, moved: bool = False) -> dict:
        """A detail's part on this model, in the scan's units. Raises shapedetail.NoFit."""
        from . import shapedetail as sd

        g, onto, op = self.g, self.onto(i), (x.get("said") or {}).get("op")
        typed = _lengths(x["typed"], g.s.size, mm)
        if x.get("by_hand"):
            got = sd.by_hand(self.base, i, x["kind"], typed, {"add": 1, "subtract": -1}.get(op, 0), x["line"], onto)
            if got["part"] is None or op not in (None, got["part"]["op"]):
                raise sd.NoFit("turned")
            return _in_scan(got["part"], x, g, i, got["way"], moved)
        a = sd.Area(self.base, i)
        return _in_scan(sd.make(a, x["kind"], g.scan, typed, x["line"], onto), x, g, i, a.way, moved)

    def add(self, x: dict, i: np.ndarray, mm: float | None, moved: bool) -> dict:
        """The same, and it is in the model from now on when it is used."""
        part = self.work(x, i, mm, moved)
        if x["use"] and self.now is not None:
            was = Model(self.g, {"parts": self.was, "surfaces": self.surfaces}).work(x, i, mm, moved)
            by = self.onto(i)[1] * self.g.s.size
            self.was, self.now, self.by = [*self.was, was], [*self.now, part], [*self.by, by]
        elif x["use"]:
            self.was = [*self.was, part]
        return part


def settle(g: Ground, m: dict, details: list[dict], mm: float | None, until: str | None = None, now: dict | None = None) -> tuple[list[dict], Model]:
    """The details worked out one by one, each on the model with those before it: {id, use, kind, part or None, why, faces, …}, and that model. ``m``: the
    list of parts (shapemodel.choose), ``now``: the same with the sizes typed for them (shapeedit.settle). ``until``: stop before this one."""
    from . import shapedetail as sd

    model, out = Model(g, m, now), []
    for x in details:
        if x["id"] == until:
            break
        item = {"id": x["id"], "use": x["use"], "kind": x["kind"], "typed": x["typed"], "line": x["line"], "rev": x["rev"], "said": x.get("said"), "by_hand": bool(x.get("by_hand")),
                "part": None, "why": None, "surface": None, "faces": None, "moved": False}
        out.append(item)
        faces, item["moved"] = _place(g, x)
        if faces is None:
            item["why"] = words({"what": "gone"})
            continue
        item["faces"], i = faces, g.split(faces)
        try:
            item["part"] = model.add(x, i, mm, item["moved"])
            item["surface"] = _surface(g, i, item["part"])
        except sd.NoFit as e:
            item["why"] = words(e.why, x["kind"])
    return out, model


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


def _typed(d, names: tuple, size: float, mm: float | None) -> dict:
    """Sizes as the page sends them, checked: {name: {"value", "unit"}}, of these names."""
    if not isinstance(d, dict) or set(d) - set(names):
        raise ValueError(f"typed: sizes by name: {', '.join(names) or 'this one has none to type'}")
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


def choice(found: dict, body: dict, ws: Workspace) -> dict:
    """The found parts as the page has them now."""
    return _choice(found, body, load(ws)["list"])[0]


def _page(x: dict) -> dict:
    return {k: y for k, y in x.items() if k not in ("faces", "surface")}


def listed(g: Ground, found: dict, body: dict, mm: float | None, trial: dict | None = None) -> dict:
    """The model as it would be built with the parts the page has ticked: the found parts with the sizes typed for them (and those ``trial`` has for
    one of them, see shapeedit.py), the details worked out on them, the typed sizes that are for no part, and whether it all holds together."""
    from . import shapeedit

    m, mine = _choice(found, body, load(g.ws)["list"])
    now = shapeedit.settle(g.ws, found, m, mm, shapeedit.read(g.ws, found, m, trial, mm) if trial else None)
    details, model = settle(g, m, mine, mm, now=now)
    chosen = [p for p in now["parts"] if p["use"]] + [x["part"] for x in details if x["part"] and x["use"]]
    return {"parts": now["parts"], "details": [_page(x) for x in details], "lost": now["lost"], "joined": shapeedit.joined(chosen, g.s.size, g.s.centre)}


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
    """A detail as the page describes it, checked: (all that are kept, the one it changes, its line, the model without it)."""
    from . import shapedetail as sd
    from . import shapeedit

    if not isinstance(body, dict):
        raise ValueError("expected an object")
    d, k, line = load(g.ws), body.get("id"), body.get("line")
    old = next((x for x in d["list"] if x["id"] == k), None)
    if k is not None and old is None:
        raise ValueError("there is no such detail")
    hand, side = body.get("by_hand", False), body.get("side")
    if not isinstance(hand, bool) or side not in (None, "add", "subtract"):
        raise ValueError("by_hand: true or false; side: add, subtract or null")
    kinds = sd.BY_HAND if hand else sd.KINDS
    if line not in (None, True, False) or body.get("kind") not in (None, *kinds):
        raise ValueError(f"kind: one of {', '.join(kinds)}; line: true, false or null")
    known = {x for y in sd.SIZES.values() for x in y}
    if not isinstance(body.get("typed", {}), dict) or set(body.get("typed", {})) - known:  # those of another kind are let be: the page keeps them
        raise ValueError(f"typed: sizes by name: {', '.join(sorted(known))}")
    m, mine = _choice(found, body, d["list"])
    return d, old, line, settle(g, m, mine, mm, until=k, now=shapeedit.settle(g.ws, found, m, mm))[1]


def attempt(g: Ground, found: dict, body: dict, mm: float | None) -> dict:
    """What an area would be: every kind it can be and why not the others, and its part as the kind asked for, or else the likeliest."""
    from . import shapedetail as sd

    _, old, line, model = _read(g, found, body, mm)
    base = model.base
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
        if body.get("by_hand"):
            return _given(g, model, i, body, line, mm, out)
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
    typed = _typed({k: x for k, x in (body.get("typed") or {}).items() if k in sd.SIZES[kind]}, sd.SIZES[kind], g.s.size, mm)
    x = {"id": body.get("id") or "new", "use": True, "kind": kind, "line": line, "typed": typed, "rev": ""}
    try:
        out["part"] = model.work(x, i, mm)
    except sd.NoFit as e:
        return {**out, "why": words(e.why, kind)}
    return out


def _given(g: Ground, model: Model, i: np.ndarray, body: dict, line, mm: float | None, out: dict) -> dict:
    """``attempt`` for a detail the scan is too weak to measure: what is still to be said of it, and its part once nothing is."""
    from . import shapedetail as sd

    kind = out["kind"] = body.get("kind") or "circle"
    typed = _typed({k: x for k, x in (body.get("typed") or {}).items() if k in sd.SIZES[kind]}, sd.SIZES[kind], g.s.size, mm)
    said = {"add": 1, "subtract": -1}.get(body.get("side"), 0)
    got = sd.by_hand(model.base, i, kind, _lengths(typed, g.s.size, mm), said, line, model.onto(i))
    out["given"] = {"side": {1: "add", -1: "subtract", 0: None}[got["side"]], "shown": got["shown"], "need": got["need"], "across": [x * g.s.size for x in got["across"]]}
    if got["part"]:
        x = {"id": body.get("id") or "new", "use": True, "typed": typed, "rev": "", "by_hand": True}
        out["part"] = _in_scan(got["part"], x, g, i, got["way"], False)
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
        if got["why"]:
            raise ValueError(f"no clean part comes out of this area: {got['why']['text']}")
        raise ValueError(f"still to be said: {', '.join(got['given']['need']) or 'side: add or subtract, as the scan shows neither'}")
    faces = _faces(got["faces"], len(g.f))
    from .shapedetail import SIZES

    typed = _typed({k: x for k, x in (body.get("typed") or {}).items() if k in SIZES[body["kind"]]}, SIZES[body["kind"]], g.s.size, mm)
    name = old["id"] if old else f"u{d['next']}"
    area = f"detail-{name}-{time.time_ns()}.npz"
    np.savez_compressed(g.ws.folder(shapes.FOLDER) / area, faces=faces.astype(np.uint32), at=g.at[faces].astype(np.float32), way=g.way[faces].astype(np.float32), area=g.area[faces].astype(np.float32))
    p = got["part"]
    x = {"id": name, "area": area, "mesh": g.mesh, "cameras": g.cameras, "kind": body["kind"], "typed": typed, "line": body.get("line"), "use": True,
         "said": {"op": p["op"], "measures": p["measures"], "size": g.s.size}}
    if body.get("by_hand"):
        x["by_hand"] = True
    x["rev"] = hashlib.sha256(json.dumps([x["kind"], typed, x["line"], pack(faces), *(["by hand", p["op"]] if body.get("by_hand") else [])]).encode()).hexdigest()[:12]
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
    return [{k: x.get(k) for k in ("id", "use", "kind", "said", "rev", "by_hand")} for x in load(ws)["list"]]


def used(ws: Workspace, use: dict) -> None:
    """Keep which of them the model is built with."""
    from . import shapemodel

    if any(x not in shapemodel.CHOICES for x in use.values()):
        raise ValueError(f"a part is one of {', '.join(shapemodel.CHOICES)}")
    d = load(ws)
    if any(x["use"] != (use.get(x["id"], x["use"]) in (True, "in")) for x in d["list"]):
        _write(ws, {**d, "list": [{**x, "use": use.get(x["id"], x["use"]) in (True, "in")} for x in d["list"]]})
