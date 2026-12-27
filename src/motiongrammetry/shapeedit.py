"""Real sizes typed over those of the parts a search found (#88): a cylinder's diameter and length, a ball's diameter, a block's three sizes.

``apply`` changes a list of parts (shapesolid.py) and gives another one of the same kind; the measured list is not touched:

- a diameter changes about the part's own axis or middle, so what shares that axis goes on sharing it;
- a length moves one end only (``held`` says which stays): an end that stands on another part, or that others stand on, stays before a free
  one, and a face the scan shows before an end that is only where the scan stops. The user can ask for the other;
- a flat face that moves takes along what is on it (``_carry``): what stands on it moves with it at its own size, a hole that goes right through
  gets longer or shorter, and a block bounded by the same face goes on ending there. A size that was typed never changes this way.

``joined`` says what a list would fall apart into, before anything is built. Lengths are the scan's own units.

What was typed is kept in shapes/edits.json with the part it was typed for, *as measured then*: its form and place, not its name, which another search
gives to another part. ``matched`` finds that part again: by name while the shapes are those same ones, else the one part of the same type that
adds or cuts alike and fills the same place (``SAME`` of all the two cover). When there is none, or two, the sizes are not used, and are listed with the reason.
"""

from __future__ import annotations

import copy
import hashlib
import json

import numpy as np

from . import shapes
from .workspace import Workspace

EDITS = "edits.json"
SAME = 0.75  # of the space two parts take up together, both have to fill it, to be the same one found again
CLEAR = 0.1  # and the next best by this much less


# ---- the sizes of a part ----------------------------------------------------------------------------------------------------------
def _faces(p: dict) -> list[dict]:
    return p.get("ends") or p.get("faces") or []


def _pairs(p: dict) -> dict[str, tuple[int, int]]:
    """The sizes that run between two sides that face away from each other: which two. The end that opens a pocket is its depth's."""
    if p["type"] == "cylinder":
        through = p["op"] == "subtract" and all(e["beyond"] > 0 for e in p["ends"])
        return {} if through else {"length": (0, 1)}  # a hole right through is as long as what it goes through
    if p["type"] != "block":
        return {}
    f, two = p["faces"], []
    for i in range(len(f)):
        for j in range(i):
            if np.dot(f[i]["normal"], f[j]["normal"]) < -np.cos(np.radians(3)):
                two.append((_between(p, j, i), j, i))
    if len(two) > 3 or len({k for _, *x in two for k in x}) != 2 * len(two):
        return {}  # no box: it has no such three sizes
    two.sort(key=lambda x: (any(f[k]["how"] == "open" for k in x[1:]), -x[0]))
    names = ["length", "width", "depth" if p["op"] == "subtract" else "thickness"]
    if len(two) < 3 and two and any(f[k]["how"] == "open" for k in two[-1][1:]):
        names = [*names[: len(two) - 1], "depth"]
    return {k: (j, i) for k, (_, j, i) in zip(names, two)}


def _middle(p: dict) -> np.ndarray:
    """A place in the middle of a block: there its sizes are taken when two sides are not quite parallel."""
    if p["type"] != "block":
        return np.array(p["centre"])
    n = np.array([f["normal"] for f in p["faces"]])
    return np.linalg.lstsq(np.r_[n, 1e-9 * np.eye(3)], np.r_[[f["offset"] - f["beyond"] for f in p["faces"]], 0, 0, 0], rcond=None)[0]


def _between(p: dict, i: int, j: int) -> float:
    a, b = _faces(p)[i], _faces(p)[j]
    if p["type"] == "cylinder":
        from .shapesolid import _span

        return float(np.ptp(_span(p)) - a["beyond"] - b["beyond"])
    c = _middle(p)
    return float(sum(f["offset"] - f["beyond"] - np.dot(f["normal"], c) for f in (a, b)))


def sizes(p: dict) -> dict[str, float]:
    """What can be typed for a part, and its values now."""
    out = {"diameter": 2 * p["radius"]} if "radius" in p else {}
    return {**out, **{k: _between(p, *x) for k, x in _pairs(p).items()}}


# ---- which end stays ---------------------------------------------------------------------------------------------------------------
def _rests(p: dict, f: dict) -> bool:
    """Is this side hidden in another part, or the open end of a hole? Else it is a face of the part's own."""
    return f["beyond"] > 0 or f["how"] == "inside"


def _hold(p: dict, f: dict, used: list[dict]) -> tuple[float, float, str, str | None]:
    """How much keeps a side where it is: (rank, size of what it is on, why, the part it is on)."""
    others = [q for q in used if q["id"] != p["id"] and f["by"] is not None and any(g["by"] == f["by"] for g in _faces(q))]
    on = max((q for q in others if q["op"] == "add"), key=lambda q: q["volume"], default=None)
    big, who = (on["volume"], on["id"]) if on else (0.0, None)
    if _rests(p, f):
        return 4, big, "opens" if p["op"] == "subtract" else "rests", who
    if on:
        return 3, big, "shared", who
    if others:
        return 2, 0.0, "holes", None
    return (1, 0.0, "face", None) if f["how"] == "face" else (0, 0.0, "free", None)


def held(p: dict, key: str, used: list[dict], way=None) -> dict:
    """Which of the two sides a size runs between stays where it is: {"stays", "moves": places among the part's sides, "why", "on"}. ``way``: the one
    that looks this way, whatever is on it."""
    i, j = _pairs(p)[key]
    a, b = _hold(p, _faces(p)[i], used), _hold(p, _faces(p)[j], used)
    if b[:2] > a[:2] if way is None else np.dot(_faces(p)[j]["normal"], way) > np.dot(_faces(p)[i]["normal"], way):
        i, j, a = j, i, b
    return {"stays": i, "moves": j, "why": a[2], "on": a[3]}


# ---- changing them -----------------------------------------------------------------------------------------------------------------
def _settled(p: dict) -> None:
    """What follows from a part's sides, after they moved."""
    from . import shapesolid as sl

    if p["type"] == "cylinder":
        t = sl._span(p)
        p["centre"] = (np.array(p["centre"]) + np.array(p["axis"]) * t.mean()).tolist()
        p["length"] = _between(p, 0, 1)
        p["volume"] = sl._volume(p)
    elif p["type"] == "sphere":
        p["volume"] = sl._volume(p)
    else:
        c = _middle(p)
        size = 2 * max(abs(f["offset"] - np.dot(f["normal"], c)) for f in p["faces"])
        m = sl._make(p, size, c)
        p["volume"] = float(m.volume() * size ** 3)
        s = sorted(sizes(p).values(), reverse=True)
        if len(s) == 3:
            p["sizes"] = s


def _shift(p: dict, by: np.ndarray) -> None:
    if "centre" in p:
        p["centre"] = (np.array(p["centre"]) + by).tolist()
    for f in _faces(p):
        f["offset"] += float(np.dot(f["normal"], by))


def _carry(parts: list[dict], by: str, move: np.ndarray, done: dict, typed: dict) -> None:
    """The flat face ``by`` moved: what is on it goes along. ``done``: how far each part has been moved as a whole, None for one that only changed."""
    for q in parts:
        if q["id"] in done:
            continue
        k = next((k for k, f in enumerate(_faces(q)) if f["by"] == by), None)
        if k is None:
            continue
        f, own = _faces(q)[k], not _rests(q, _faces(q)[k])
        if q["type"] == "block":
            key = next((n for n, x in _pairs(q).items() if k in x), None)
            stretch = key not in typed.get(q["id"], ())
        else:
            other = _rests(q, _faces(q)[1 - k])
            if own and other and q["op"] == "add":
                continue  # it stands on something else and only happens to end there
            stretch = other and "length" not in typed.get(q["id"], ())
        if stretch:
            f["offset"] += float(np.dot(f["normal"], move))
            done[q["id"]], went = None, []
        else:
            _shift(q, move)
            done[q["id"]] = move
            went = [g for g in _faces(q) if not _rests(q, g)]
        _settled(q)
        for g in went:
            if g["by"] is not None and g["by"] != by:
                _carry(parts, g["by"], np.array(g["normal"]) * np.dot(g["normal"], move), done, typed)


def _through(p: dict, f: dict, parts: list[dict], size: float) -> None:
    """A hole typed as deep as what it is in, or deeper, comes out cleanly at the other side."""
    from .shapesolid import BEYOND, OVERLAP, _frame, _within

    n = np.array(f["normal"])
    if p["type"] == "cylinder":
        th = np.arange(12) * np.pi / 6
        at = np.array(p["centre"]) + n * (f["offset"] - np.dot(n, p["centre"]))
        P = at + np.concatenate([[[0, 0]], np.c_[np.cos(th), np.sin(th)] * 0.95 * p["radius"]]) @ np.stack(_frame(n))
    else:
        c = _middle(p)
        P = (c + n * (f["offset"] - np.dot(n, c)))[None]
    P = P + 2 * OVERLAP * size * n
    if not any(_within(q, P).any() for q in parts if q["op"] == "add" and q["use"]):
        f.update(offset=f["offset"] + BEYOND * size, beyond=BEYOND * size, how="open")


def apply(parts: list[dict], edits: dict[str, dict], size: float) -> tuple[list[dict], dict]:
    """The parts with their typed sizes (``edits``: part id -> {"typed": {size: length}, "hold": {size: the way the end that stays looks}, …}), and how each changed:
    {id: {"by": how far it moved as a whole, "held": {size: which end stayed}, "with": the parts it went along with}}."""
    out = copy.deepcopy(parts)
    typed = {k: set(e["typed"]) for k, e in edits.items()}
    how = {p["id"]: {"by": np.zeros(3), "held": {}, "with": []} for p in out}
    for p in out:
        e = edits.get(p["id"])
        if not e:
            continue
        used, mine = [q for q in out if q["use"]], how[p["id"]]
        for key, value in e["typed"].items():
            if key == "diameter":
                p["radius"] = value / 2
                continue
            h = held(p, key, used, e.get("hold", {}).get(key))
            f, now = _faces(p)[h["moves"]], sizes(p)[key]
            mine["held"][key] = h
            if abs(value - now) < 1e-9 * size:
                continue
            n = np.array(f["normal"])
            own = not _rests(p, f)
            by = (value - now) * (abs(np.dot(n, p["axis"])) if p["type"] == "cylinder" else 1.0)
            f["offset"] += by - f["beyond"]
            f.update(beyond=0.0, how="typed", **({} if own else {"by": None}))
            _settled(p)
            if p["op"] == "subtract":
                _through(p, f, out, size)
            if own and f["by"] is not None and p["use"]:
                done = {p["id"]: None}
                _carry(out, f["by"], n * by, done, typed)
                for k, x in done.items():
                    if k != p["id"]:
                        how[k]["with"].append(p["id"])
                        how[k]["by"] = how[k]["by"] + (0 if x is None else x)
        _settled(p)
    return out, how


def joined(chosen: list[dict], size: float, centre) -> dict:
    """What the parts would make, without building it: how many separate pieces, which added parts don't touch the main one, which holes
    take nothing away, and what keeps them from being a solid at all."""
    from . import shapesolid as sl

    out = {"pieces": 0, "loose": [], "idle": [], "problem": None}
    try:
        body, _ = sl.assemble(chosen, size, centre)
    except sl.NoSolid as e:
        return {**out, "problem": str(e)}
    pieces = [m for m in body.decompose() if m.volume() > 1e-9]
    if not pieces:
        return {**out, "problem": "nothing is left: the subtracted parts take all of it away"}
    out["pieces"] = len(pieces)
    solid = [(p, sl._make(p, size, np.array(centre, float))) for p in chosen]
    if len(pieces) > 1:
        main = max(pieces, key=lambda m: m.volume())
        out["loose"] = [p["id"] for p, m in solid if p["op"] == "add" and (m ^ main).volume() < 1e-9]
    added = [m for p, m in solid if p["op"] == "add"]
    out["idle"] = [p["id"] for p, m in solid if p["op"] == "subtract" and all((m ^ a).volume() < 1e-9 for a in added)]
    return out


# ---- kept with the scan ----------------------------------------------------------------------------------------------------------------
FORM = ("type", "op", "centre", "axis", "radius", "ends", "faces", "volume")


def load(ws: Workspace) -> dict:
    try:
        d = json.loads((ws.root / shapes.FOLDER / EDITS).read_text())
        return {"next": int(d["next"]), "list": [x for x in d["list"] if x["typed"] and x["part"]["type"] and x["id"]]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"next": 1, "list": []}


def _write(ws: Workspace, d: dict) -> None:
    root = ws.folder(shapes.FOLDER)
    tmp = root / (EDITS + ".tmp")
    tmp.write_text(json.dumps(d))
    tmp.replace(root / EDITS)


def _alike(a: dict, b: dict) -> float:
    """How much of the space two parts take up together both fill."""
    from . import shapesolid as sl

    if a["type"] != b["type"] or a["op"] != b["op"]:
        return 0.0
    c, size = _middle(a), 4 * max(np.cbrt(a["volume"]), np.cbrt(b["volume"]), max((abs(_between(a, *x)) for x in _pairs(a).values()), default=0))
    if np.linalg.norm(_middle(b) - c) > size:
        return 0.0
    try:
        m, n = sl._make(a, size, c), sl._make(b, size, c)
    except sl.NoSolid:
        return 0.0
    both = (m ^ n).volume()
    return float(both / max(m.volume() + n.volume() - both, 1e-30))


def matched(ws: Workspace, found: dict, m: dict) -> tuple[dict[str, dict], list[dict]]:
    """Which part of this list each kept edit is for: ({part id: edit}, those that are for none, with ``why``). ``m``: shapemodel.choose's."""
    cameras, best, lost = shapes._cameras(ws), {}, []
    by = {p["id"]: p for p in m["parts"]}
    for x in load(ws)["list"]:
        if x["digest"] == m["digest"] and x["tidy"] == m["tidy"] and x["of"] in by:
            score, k, again = 2.0, x["of"], False
        elif x["cameras"] != cameras:
            lost.append({**x, "why": "cameras"})
            continue
        else:
            near = sorted(((_alike(x["part"], p), k) for k, p in by.items()), key=lambda y: (-y[0], y[1]))
            score, k, again = *(near[0] if near else (0.0, None)), True
            if score < SAME or len(near) > 1 and near[1][0] > max(SAME, score - CLEAR):
                lost.append({**x, "why": "gone" if score < SAME else "two"})
                continue
        if k in best and best[k][0] >= score:
            lost.append({**x, "why": "other"})
            continue
        if k in best:
            lost.append({**best[k][1], "why": "other"})
        best[k] = (score, {**x, "again": again})
    return {k: x for k, (_, x) in best.items()}, lost


def _named(x: dict, p: dict) -> tuple[dict, dict]:
    """What was typed, and the ends that stay, under the names the sizes have on this part: the sides of a block may have changed places in the
    order of their lengths."""
    ways = {k: np.array(_faces(p)[i]["normal"]) for k, (i, _) in _pairs(p).items()}
    was = {k: np.array(_faces(x["part"])[i]["normal"]) for k, (i, _) in _pairs(x["part"]).items()}
    typed, hold = {k: y for k, y in x["typed"].items() if k == "diameter"}, {}
    for k, y in x["typed"].items():
        n = max(ways, key=lambda n: abs(ways[n] @ was[k]), default=None) if k in was else None
        if n and abs(ways[n] @ was[k]) > 0.9:
            typed[n] = y
            if k in x["hold"]:
                hold[n] = x["hold"][k]
    return typed, hold


def settle(ws: Workspace, found: dict, m: dict, mm: float | None, trial: dict | None = None) -> dict:
    """The list of parts with all that is kept typed into it: {"parts", "how": as ``apply``'s, "lost": the edits without a part}. ``trial``: {"of": a part,
    "typed", "hold"} instead of what is kept for that one."""
    from .shapemarks import _lengths

    of, lost = matched(ws, found, m)
    if trial:
        of[trial["of"]] = {"rev": "", "again": False, **trial}
    by, edits = {p["id"]: p for p in m["parts"]}, {}
    for k, x in of.items():
        typed, hold = _named(x, by[k]) if x.get("part") else (x["typed"], x["hold"])
        can = sizes(by[k])
        typed = {n: y for n, y in typed.items() if n in can}
        if typed or trial and k == trial["of"]:  # one that is being typed also says what can be
            edits[k] = {**x, "said": typed, "hold": hold, "typed": {n: y * found["size"] for n, y in _lengths(typed, found["size"], mm).items()}}
        else:
            lost.append({**x, "why": "gone"})
    parts, how = apply(m["parts"], edits, found["size"]) if edits else (m["parts"], {})
    at = {x["id"]: x for x in m["surfaces"]}
    for p in parts if edits else []:
        e, h, was = edits.get(p["id"]), how[p["id"]], by[p["id"]]
        if e:
            now, then, s = sizes(p), sizes(was), at[p["on"][0]]
            held_ = {n: h["held"].get(n) or held(p, n, [q for q in parts if q["use"]], e["hold"].get(n)) for n in _pairs(p)}
            pm = lambda k: (s.get("plus_minus") or s["error"]) if k == "diameter" else s["error"]  # noqa: E731, B023
            p["measures"] = [{"key": k, "value": e["typed"].get(k, now.get(k, v)), "measured": v, "pm": pm(k), "typed": k in e["typed"], **({"unit": e["said"][k]["unit"]} if k in e["typed"] else {})}
                             for k, v in then.items()]
            p["edit"] = {"id": e.get("id"), "rev": e["rev"], "again": e["again"], "typed": e["said"], "held": {n: _said(p, x) for n, x in held_.items()}}
        if h["with"]:
            p["with"] = sorted(set(h["with"]))
    return {"parts": parts, "how": how, "lost": [_brief(x) for x in lost]}


def _said(p: dict, h: dict) -> dict:
    """The side that stays, for the page to say and to draw."""
    f = _faces(p)[h["stays"]]
    n, c = np.array(f["normal"]), _middle(p)
    return {"why": h["why"], "on": h["on"], "at": (c + n * (f["offset"] - f["beyond"] - np.dot(n, c))).tolist() if p["type"] == "block" else
            (c + np.array(p["axis"]) * (f["offset"] - f["beyond"] - np.dot(n, c)) / np.dot(n, p["axis"])).tolist(), "normal": n.tolist()}


LOST = {"wait": "kept, and its part is looked for again once the shapes are found", "gone": "the shapes changed since, and no part is the one these sizes were typed for", "two": "the shapes changed since, and two parts could be the one these sizes were typed for",
        "other": "sizes typed later are used for the same part", "cameras": "the cameras were placed again since, so the part's place is not known"}


def brief(ws: Workspace) -> list[dict]:
    """What is kept, without looking for its parts: what the page has while the shapes are out of date."""
    return [{"rev": x["rev"], **_brief({**x, "why": "wait"})} for x in load(ws)["list"]]


def _brief(x: dict) -> dict:
    return {"id": x["id"], "type": x["part"]["type"], "op": x["part"]["op"], "typed": x["typed"], "measured": x["measured"], "size": x["size"], "why": {"what": x["why"], "text": LOST[x["why"]]}}


def displaced(P: np.ndarray, before: dict, after: dict, by: np.ndarray) -> np.ndarray:
    """How far the surface of a changed part went from a place that was on it."""
    from .shapefit import _unit

    out, best = np.array(by, float), []
    for f, g in zip(_faces(before), _faces(after)):
        n = np.array(f["normal"])
        best.append((abs(f["offset"] - f["beyond"] - np.dot(n, P)), n * (g["offset"] - g["beyond"] - f["offset"] + f["beyond"] - np.dot(n, by))))
    if "radius" in before:
        d = P - np.array(before["centre"])
        if before["type"] == "cylinder":
            d = d - (d @ np.array(before["axis"])) * np.array(before["axis"])
        best.append((abs(np.linalg.norm(d) - before["radius"]), _unit(d) * (after["radius"] - before["radius"]) if np.linalg.norm(d) > 0 else np.zeros(3)))
    return out + min(best, key=lambda x: x[0])[1]


# ---- asked for by the page ----------------------------------------------------------------------------------------------------------------
def read(ws: Workspace, found: dict, m: dict, body: dict, mm: float | None) -> dict:
    """Sizes typed for a part, checked: a trial for ``settle``."""
    from .shapemarks import _typed

    k, hold = body.get("id"), body.get("hold", {})
    p = next((p for p in m["parts"] if isinstance(k, str) and p["id"] == k), None)
    if p is None:
        raise ValueError("id: a part that was found")
    number = lambda y: isinstance(y, (int, float)) and not isinstance(y, bool) and np.isfinite(y)  # noqa: E731
    if not isinstance(hold, dict) or set(hold) - set(_pairs(p)) or not all(isinstance(y, list) and len(y) == 3 and all(map(number, y)) for y in hold.values()):
        raise ValueError("hold: {size: [x, y, z], the way the end that stays looks}")
    return {"of": k, "typed": _typed(body.get("typed", {}), tuple(sizes(p)), found["size"], mm), "hold": hold}


def save(ws: Workspace, found: dict, m: dict, body: dict, mm: float | None) -> None:
    """Keep the sizes typed for a part instead of those kept for it before; none: it is as measured again."""
    t = read(ws, found, m, body, mm)
    of, _ = matched(ws, found, m)
    d, p, old = load(ws), next(p for p in m["parts"] if p["id"] == t["of"]), of.get(t["of"])
    rows = [x for x in d["list"] if not old or x["id"] != old["id"]]
    if t["typed"]:
        now = next(q for q in settle(ws, found, m, mm, t)["parts"] if q["id"] == t["of"])
        if p["type"] == "block" and any(v <= 0 for v in sizes(now).values()):
            raise ValueError("nothing would be left of the part")
        t["hold"] = {k: h["normal"] for k, h in now["edit"]["held"].items() if k in t["typed"]}  # as it was shown, whatever parts are used later
        x = {"id": old["id"] if old else f"e{d['next']}", **t, "part": {k: p[k] for k in FORM if k in p}, "measured": sizes(p), "size": found["size"], "digest": m["digest"], "tidy": m["tidy"],
             "mesh": found["mesh"], "cameras": shapes._cameras(ws)}
        x["rev"] = hashlib.sha256(json.dumps([x["typed"], x["hold"], x["part"]]).encode()).hexdigest()[:12]
        rows.append(x)
        d["next"] += not old
    _write(ws, {**d, "list": rows})


def remove(ws: Workspace, name) -> None:
    d = load(ws)
    if name not in {x["id"] for x in d["list"]}:
        raise ValueError("there are no such sizes")
    _write(ws, {**d, "list": [x for x in d["list"] if x["id"] != name]})
