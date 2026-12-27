"""The clean model of a scan: a closed solid of a few parts, added and subtracted (``mg shapes --build``, the Shapes panel's
Build the model). The geometry is shapesolid.py's; here it is made for a scan and kept with it.

shapes/model.json *is* the model: a list of parts with what each does (``op``, ``use``), and of the surfaces they rest on,
each with where it came from (``origin``: "search" for those shapes.py found) and its measurements. ``build`` makes everything else from that
list and the scan's mesh alone, so a list from elsewhere, or edited, builds too. What it makes is in the folder the list names:

  solid.ply       the closed mesh, in the reconstruction's frame like the scan's own meshes
  parts.bin       which part each of its faces comes from (uint16, places in the list)
  surfaces.bin    which surface each face of the scan's mesh was taken for (uint16, its place + 1; 0: none)
  deviation.bin   how far each face of the scan's mesh is from the solid (float32; above 0: outside it)
  areas.bin       which area that is not in the model each face of the scan's mesh is in (uint16, its place + 1; 0: none)

The user's own details (shapemarks.py) are parts of that list too, with ``origin`` "user". Sizes typed for a found part (shapeedit.py) are already in its
form there; ``measures`` has them beside the measured ones, and ``with`` the parts another one went along with.

The scan's own mesh is only read. Lengths are the reconstruction's units, so the real size is applied when they are shown or
exported (exports.py). The model is outdated once that mesh changes or another search gives other shapes.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path

import numpy as np

from . import shapes
from .workspace import Workspace

MODEL = "model.json"
BUILD = 3  # bump when a model made earlier would come out otherwise: it is outdated
CHOICES = ("in", "out")  # what the user decides; whether a part adds or cuts is the scan's to say: which side of it is solid


def _digest(d: dict) -> str:
    """The shapes a search found, whenever it was run."""
    return hashlib.sha256(json.dumps(d.get("plans"), sort_keys=True).encode()).hexdigest()[:16]


def _folder(ws: Workspace, m: dict) -> Path:
    return ws.root / shapes.FOLDER / m["folder"]


def load(ws: Workspace) -> dict | None:
    try:
        m = json.loads((ws.root / shapes.FOLDER / MODEL).read_text())
        return m if isinstance(m, dict) and m["parts"] and (_folder(ws, m) / "solid.ply").exists() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def outdated(ws: Workspace, m: dict, found: dict | None = None) -> str | None:
    """Why the model no longer applies, or None. ``found``: the shapes last found, when they are at hand."""
    why = shapes.mesh_changed(ws, m["mesh"])
    if why:
        return why
    if m.get("build") != BUILD:
        return "the way models are built changed since"
    if m.get("mm") and m["mm"] != shapes.real_size(ws):
        return "the real size changed since, and some sizes were typed in mm"
    found = found or shapes.load(ws)
    return "the shapes were found again since, and came out different" if found and _digest(found) != m["digest"] else None


def current(ws: Workspace) -> tuple[Path, str] | None:
    """The model's mesh and which of the scan's meshes it was made on (clean, edited), unless there is none or it is outdated."""
    m = load(ws)
    return (_folder(ws, m) / "solid.ply", m["mesh"]["kind"]) if m and not outdated(ws, m) else None


def choose(found: dict, tidy: bool = True, use: dict | None = None) -> dict:
    """The list of parts and surfaces from a search: its proposal, with the user's choices (part id -> "in" or "out") over it.
    What a part does (``op``) is never a choice: the opposite of what the scan shows only makes a wrong model."""
    if not found.get("plans"):
        raise ValueError("there are no shapes to build with")
    plan = json.loads(json.dumps(found["plans"]["tidy" if tidy else "measured"]))
    ids = {p["id"] for p in plan["parts"]}
    for k, x in (use or {}).items():
        if k not in ids or x not in CHOICES:
            raise ValueError(f"part {k}: {x}: no such part, or not one of {', '.join(CHOICES)}")
    for p in plan["parts"]:
        p["proposed"] = p["use"]
        if p["id"] in (use or {}):
            p["use"] = use[p["id"]] == "in"
    return {"tidy": tidy, "size": found["size"], "tolerance": found["tolerance"], "mesh": found["mesh"], "digest": _digest(found), **plan}


def rest_on(found: dict, surfaces: list[dict], labels: np.ndarray) -> np.ndarray:
    """Per face of the mesh, the surface it was taken for (place + 1; 0: none), from the search's labels."""
    to = np.zeros(len(found["shapes"]) + 1, np.uint16)
    for k, x in enumerate(surfaces):
        to[x["of"]] = k + 1
    on = (labels < shapes.BITS) & (labels % 2 == 0)
    return np.where(on, to[np.where(on, labels // 2, 0)], 0).astype(np.uint16)


def build(ws: Workspace, m: dict, on: np.ndarray, progress=None) -> dict:
    """Make the solid of a list of parts, compare the scan with it and keep both. ``on``: per face of the mesh the surface it was
    taken for (``rest_on``). Raises ``shapesolid.NoSolid`` when the parts make no solid; an earlier model then stays."""
    import trimesh

    from . import shapefit as sf
    from . import shapesolid as sl

    say = progress or (lambda share, what: None)
    path = ws.root / m["mesh"]["file"]
    v, f = shapes.read_mesh(path)
    if shapes._stamp(path) != m["mesh"]["stamp"] or len(on) != len(f):
        raise RuntimeError("the mesh changed since these shapes were found: find them again")
    say(0.05, "putting the parts together")
    size, centre = sf.object_size(v, f)
    used = [p for p in m["parts"] if p["use"]]
    V, F, of, about = sl.solid(used, size, centre)
    say(0.2, "measuring how far the scan is from it")
    s = sf.surface(v, f)
    d = sl.distances(s.FX * size + centre, V, F, size, centre)
    each = d if s.parent is None else sl.distances(v[f].mean(1), V, F, size, centre)
    tol, off = m["tolerance"] / 100, np.abs(d)
    typical, most = sf._quantiles(off, s.FA, (0.5, 0.95))
    far = off > sf.ABSORB * tol
    # and the other way round: what the solid has and the scan does not show (ends that were guessed, holes the scan has in it)
    P, at = trimesh.sample.sample_surface(trimesh.Trimesh(V, F, process=False), 20_000, seed=0)
    bare = sl.distances(P, v, f, size, centre, signed=False) > sf.ABSORB * tol
    photos, cameras = shapes.photos_of(ws, path, v, f)
    part, areas = shapes.areas_of(s, far)
    listed = []
    for j, i in enumerate(areas):
        listed.append({**shapes.about_area(s, i, photos), "off": float(sf._quantiles(d[i], s.FA[i], (0.5,))[0] * size)})
        say(0.4 + 0.55 * (j + 1) / len(areas), "finding the photos that show what is missing")
    root = ws.folder(shapes.FOLDER)
    name = f"model-{time.time_ns()}"
    (root / name).mkdir()
    trimesh.Trimesh(V, F, process=False).export(str(root / name / "solid.ply"))
    place = np.array([k for k, p in enumerate(m["parts"]) if p["use"]])
    (root / name / "parts.bin").write_bytes(place[of].astype("<u2").tobytes())
    (root / name / "surfaces.bin").write_bytes(on.astype("<u2").tobytes())
    (root / name / "deviation.bin").write_bytes((each * size).astype("<f4").tobytes())
    area = np.zeros(len(f), np.uint16)
    area[(np.arange(len(f)) if s.parent is None else s.parent)[part >= 0]] = part[part >= 0] + 1
    (root / name / "areas.bin").write_bytes(area.astype("<u2").tobytes())
    m = {**m, "build": BUILD, "folder": name, "cameras": cameras, "solid": about,
         "deviation": {"typical": float(typical * size), "most": float(most * size), "limit": sf.ABSORB * tol * size, "near": sf.LOOSE * tol * size,
                       "within": float(s.FA[off < sf.LOOSE * tol].sum()), "far": float(s.FA[far].sum()), "bare": float(bare.mean())},
         "areas": listed, "bits": float(s.FA[part == -2].sum())}
    tmp = root / (MODEL + ".tmp")
    tmp.write_text(json.dumps(m))
    tmp.replace(root / MODEL)
    for p in root.glob("model-*"):
        if p.name != name:
            shutil.rmtree(p, ignore_errors=True)
    return m


def ready(ws: Workspace) -> dict:
    """The shapes last found, or why nothing can be made of them now."""
    found = shapes.load(ws)
    if found is None:
        raise FileNotFoundError("shapes (find them first)")
    why = shapes.outdated(ws, found)
    if why:
        raise RuntimeError(f"the shapes are out of date ({why}): find them again")
    if not found["suits"]:
        raise RuntimeError("simple shapes don't suit this scan, so there is nothing to build a model from")
    return found


def make(ws: Workspace, tidy: bool = True, use: dict | None = None, progress=None) -> dict:
    """Build the model from the shapes last found, as proposed or with the user's choices, the sizes typed for them, and the details the user marked."""
    from . import shapeedit, shapemarks

    found = ready(ws)
    mine = shapemarks.ids(ws)
    mm = shapes.real_size(ws)
    m = choose(found, tidy, {k: x for k, x in (use or {}).items() if k not in mine})
    shapemarks.used(ws, {k: x for k, x in (use or {}).items() if k in mine})
    on = rest_on(found, m["surfaces"], shapes.labels(ws, found))
    now = shapeedit.settle(ws, found, m, mm)
    details = shapemarks.settle(shapemarks.ground(ws, found), m, shapemarks.load(ws)["list"], mm, now=now)[0] if mine else []
    m["parts"], m["lost"] = list(now["parts"]), now["lost"]
    m["missing"] = [{"id": x["id"], "why": x["why"]} for x in details if x["use"] and not x["part"]]
    for x in details:
        if x["part"]:
            m["parts"].append({k: y for k, y in x["part"].items() if k != "drawn"})
            m["surfaces"].append(x["surface"])
            on = on.copy()
            on[x["faces"]] = len(m["surfaces"])
    if any(y["typed"] and y.get("unit") == "mm" for p in m["parts"] if p["use"] for y in p.get("measures", [])):
        m["mm"] = mm
    return build(ws, m, on, progress)


def state(ws: Workspace, found: dict | None) -> dict:
    """For the page."""
    m = load(ws)
    if m and m.get("cameras") != shapes._cameras(ws):
        m["areas"] = [{**x, "photos": []} for x in m["areas"]]
    return {"model": m, "model_outdated": outdated(ws, m, found) if m else None}


def solid_bytes(ws: Workspace) -> bytes:
    """The solid with each face's part, for the page, laid out as ``shapes.surface``."""
    import trimesh

    m = load(ws)
    if m is None:
        raise FileNotFoundError("model of shapes")
    d = _folder(ws, m)
    t = trimesh.load(str(d / "solid.ply"), force="mesh", process=False)
    return shapes.packed(np.asarray(t.vertices), np.asarray(t.faces)) + (d / "parts.bin").read_bytes()


def deviation_bytes(ws: Workspace) -> bytes:
    """The scan's mesh with each face's distance from the solid (float32), laid out as ``shapes.surface``."""
    m = load(ws)
    if m is None:
        raise FileNotFoundError("model of shapes")
    if shapes.mesh_changed(ws, m["mesh"]):
        raise ValueError("the mesh changed since this model was built: build it again")
    return shapes.packed(*shapes.read_mesh(ws.root / m["mesh"]["file"])) + (_folder(ws, m) / "deviation.bin").read_bytes()


# ---- in words ---------------------------------------------------------------------------------------
def report(m: dict, mm: float | None) -> str:
    """The model as text, for ``mg shapes --build``."""
    t = lambda x, e=None: shapes.length_text(x, m["size"], mm, e)  # noqa: E731
    pct = lambda x: f"{100 * x:.1f}%"  # noqa: E731
    surfaces = {x["id"]: x for x in m["surfaces"]}
    lines = [] if mm else ["No real size is set: lengths are relative (u), with the object's size taken as 100.\n"]
    changed = [x for x in m["surfaces"] if x["notes"]]
    if changed:
        lines.append("Tidied up:")
        for x in changed:
            lines.append(f"  shape {x['id']}: " + ", ".join(note_text(n, t) for n in x["notes"]) + was_text(x, t))
    for k in m["kept"]:
        lines.append(f"  shape {k['shape']}: left as measured, {'%.1f°' % k['angle'] if 'angle' in k else t(k['off'])} off {WHAT[k['what']]} {k['to']}, more than the scan's roughness")
    lines.append("Parts:")
    for p in m["parts"]:
        x = surfaces[p["on"][0]]
        if p.get("origin") == "user" and "measures" in p:
            what = f"your detail: {detail_text(p, t)}"
        elif "edit" in p:
            what = f"{ {'block': 'Block'}.get(p['type']) or shapes.KIND[p['type']]} {', '.join(p['on'])}: " + ", ".join(size_text(y, p["op"], t) for y in p["measures"])
        elif p["type"] == "block":
            what = f"Block {' x '.join(t(y) for y in p['sizes'])} of flat faces {', '.join(p['on'])}"
        else:
            pm = x["plus_minus"]
            what = f"{shapes.KIND[p['type']]} {p['on'][0]}: diameter {t(2 * p['radius'], pm)}" + (f" ± {t(pm, pm)}" if pm else "")
            what += f", length {t(p['length'], x['error'])}" if p["type"] == "cylinder" else ""
        does = "adds" if p["op"] == "add" else "cuts"
        lines.append(f"  {p['id']}  {does if p['use'] else 'left out':8s}  {what}" + ("" if p["use"] else f" ({does})") + "".join(f"\n{'':16s}{why_text(w)}" for w in p["why"]) + "".join(f"\n{'':16s}{w['text']}" for w in p.get("warn", []))
                     + (f"\n{'':16s}moved or changed with {', '.join(p['with'])}, whose sizes were typed" if p.get("with") else "")
                     + (f"\n{'':16s}typed for an earlier search: the same part was found again, so check it" if p.get("edit", {}).get("again") else ""))
    for x in m.get("lost", []):
        lines.append(f"  {x['id']}  not used  the sizes typed for a {x['type']}: {x['why']['text']}")
    for x in m.get("missing", []):
        lines.append(f"  {x['id']}  not in it  your detail: {x['why']['text']}")
    s, d = m["solid"], m["deviation"]
    k = (mm or 100 / m["size"]) ** 3
    lines.append(f"\nA closed solid of {s['faces']:,} faces, volume {s['volume'] * k / (1000 if mm else 1):.4g} {'cm³' if mm else 'u³'}"
                 + (f", in {s['bodies']} separate pieces" if s["bodies"] > 1 else ""))
    lines.append(f"The scan is typically {t(d['typical'], d['typical'] / 5)} from it, 95% of it within {t(d['most'], d['most'] / 5)}; "
                 f"{pct(d['within'])} is within {t(d['near'], d['near'] / 5)}, {pct(d['far'])} further than {t(d['limit'], d['limit'] / 5)}")
    if d["bare"] > 0.005:
        lines.append(f"{pct(d['bare'])} of the model's surface is where the scan shows nothing")
    for j, x in enumerate(m["areas"]):
        lines.append(f"  not in the model {j + 1}: {pct(x['share'])}, {t(x['across'], x['across'] / 10)} across, {t(abs(x['off']), abs(x['off']) / 5)} "
                     f"{'outside' if x['off'] > 0 else 'inside'} it" + (f", best seen in {x['photos'][0]['name']}" if x["photos"] else ""))
    if m["bits"] > 0:
        lines.append(f"  and {pct(m['bits'])} in bits too small to list")
    return "\n".join(lines)


WHAT = {"parallel": "parallel to", "square": "square to", "coaxial": "the axis of"}


def note_text(n: dict, t) -> str:
    by = f"{n['angle']:.1f}°" if "angle" in n else t(n["off"]) if "off" in n else ""
    return {"joined": "joined into one", "flat": "taken as flat", "coaxial": f"put on the axis of {n.get('to')} (was {by} off)",
            "parallel": f"made parallel to {n.get('to')} (was {by} off)", "square": f"made square to {n.get('to') or 'the others'} (was {by} off)",
            "same": f"given the radius of {n.get('to')} (was {by} off)", "level": f"put level with {n.get('to')} (was {by} off)"}[n["what"]]


NAMES = {"slot": ("bar with round ends", "slot with round ends"), "rectangle": ("block", "rectangular pocket"), "circle": ("round peg", "round hole"), "cylinder": ("cylinder", "hollow cylinder"), "sphere": ("sphere", "hollow sphere")}


def detail_text(p: dict, t) -> str:
    return (f"{NAMES[p['kind']][p['op'] == 'subtract']}, {', '.join(size_text(y, p['op'], t) for y in p['measures'])}"
            + (": typed, not measured from the scan" if p.get("by_hand") else ""))


def size_text(y: dict, op: str, t) -> str:
    name = ("depth" if op == "subtract" else "stands out") if y["key"] == "height" else y["key"]
    if not y["typed"]:
        return f"{name} {t(y['value'], y['pm'])} ± {t(y['pm'], y['pm'])}"
    return f"{name} {t(y['value'], 0)} (typed" + (f", measured {t(y['measured'], y['pm'])})" if y["pm"] else ")")


def was_text(x: dict, t) -> str:
    was = [w for w in x["was"] if "diameter" in w]
    return f"; measured {' and '.join(t(w['diameter'], w['plus_minus']) for w in was)}, now {t(x['diameter'], x['plus_minus'])}" if was and "diameter" in x else ""


def why_text(w: dict) -> str:
    return {"unsteady": lambda: f"less certain: {', '.join(w['on'])} has no clear edges",
            "arc": lambda: f"only {w['value']:.0f}° of its turn is there",
            "open": lambda: "the scan leaves its diameter quite open",
            "out": lambda: f"{100 * w['value']:.0f}% of it would be outside the scan",
            "full": lambda: f"{100 * w['value']:.0f}% of it is solid in the scan",
            "within": lambda: "it is inside the other parts already",
            "nothing": lambda: "it takes nothing away from the other parts"}[w["what"]]()
