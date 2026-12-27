"""Real sizes typed for the parts a search found (#88, shapeedit.py): exact, with one end that stays, what is on a moved face going along, what falls
apart said before building, and kept for the right part or none. And details given by hand where the scan is too weak to measure them."""

import hashlib
import json
import shutil

import numpy as np
import pytest

import solids
from motiongrammetry import cli, scale, shapedetail, shapeedit, shapefit, shapemarks, shapemodel, shapes, shapesolid
from motiongrammetry.workspace import Workspace
from test_shape_details import TOL, _plate, _rod, body, build, keep, mine, on_block, rod, ws  # noqa: F401
from test_shapes import call, near, server  # noqa: F401

SIZE, CENTRE = 100.0, np.zeros(3)
X, Y, Z = np.eye(3)
IN, OUT = shapesolid.OVERLAP * SIZE, shapesolid.BEYOND * SIZE


# ---- lists of parts of known size ------------------------------------------------------------------------------------------
def face(n, at, by, how="face", beyond=0.0):
    return {"normal": np.asarray(n, float).tolist(), "offset": float(at) + beyond, "how": how, "by": by, "beyond": beyond}


def block(name, x, y, z, by, op="add"):
    """Between these places along each axis; ``by``: the six faces' names."""
    sides = [(k, g, a) for k, r in zip(np.eye(3), (x, y, z)) for g, a in ((-1, r[0]), (1, r[1]))]
    p = {"id": name, "type": "block", "op": op, "use": True, "on": list(by), "faces": [face(g * k, g * a, b) for (k, g, a), b in zip(sides, by)]}
    shapeedit._settled(p)
    return p


def cylinder(name, r, low, high, op="add", at=(0, 0)):
    p = {"id": name, "type": "cylinder", "op": op, "use": True, "on": [name], "centre": [*at, 0.0], "axis": [0, 0, 1.0], "radius": r, "ends": [low, high]}
    shapeedit._settled(p)
    return p


def plate():
    """A plate 80 x 60 x 10 with a boss 20 across and 15 high on it, a hole 8 across through it and one 6 across, 5 deep, in the boss."""
    return [block("plate", (-40, 40), (-30, 30), (0, 10), ["x0", "x1", "y0", "y1", "bottom", "top"]),
            cylinder("boss", 10, face(-Z, -10, "top", beyond=IN), face(Z, 25, "head")),
            cylinder("through", 4, face(-Z, 0, "bottom", beyond=OUT), face(Z, 10, "top", beyond=OUT), "subtract", (25, 0)),
            cylinder("blind", 3, face(-Z, -20, "floor"), face(Z, 25, "head", beyond=OUT), "subtract")]


def typed(parts, **edits):
    """``edits``: part = {size: value} or ({size: value}, {size: the way the end that stays looks})."""
    e = {k: {"typed": x if isinstance(x, dict) else x[0], "hold": {} if isinstance(x, dict) else x[1]} for k, x in edits.items()}
    out, how = shapeedit.apply(parts, e, SIZE)
    return {p["id"]: p for p in out}, how


def made(parts):
    return shapesolid.solid([p for p in parts.values() if p["use"]], SIZE, CENTRE)


def along(p, k=2):
    """From where to where a part goes along an axis, without what is hidden."""
    out = [f["offset"] - f["beyond"] for f in shapeedit._faces(p) for s in (np.array(f["normal"]) @ np.eye(3)[k],) if abs(s) > 0.9]
    return pytest.approx((-out[0], out[1]), abs=1e-9)


def test_typed_sizes_are_exactly_those_of_the_solid():
    before = plate()
    was = json.dumps(before)
    p, _ = typed(before, plate={"length": 90.0, "width": 61.0, "thickness": 12.0}, boss={"diameter": 22.0, "length": 18.0}, blind={"length": 7.0, "diameter": 5.0})
    assert json.dumps(before) == was  # the measured ones are not touched
    assert shapeedit.sizes(p["plate"]) == pytest.approx({"length": 90, "width": 61, "thickness": 12})
    assert shapeedit.sizes(p["boss"]) == pytest.approx({"diameter": 22, "length": 18})
    V, F, of, about = made(p)
    assert np.ptp(V, axis=0) == pytest.approx([90, 61, 30], abs=1e-6) and about["bodies"] == 1
    round_ = lambda d: np.pi * d * d / 4 * 0.9999  # noqa: E731  (a circle of 256 sides)
    assert about["volume"] == pytest.approx(90 * 61 * 12 + round_(22) * 18 - round_(8) * 12 - round_(5) * 7, rel=1e-5)
    ball = {"id": "ball", "type": "sphere", "op": "add", "use": True, "on": ["1"], "centre": [1.0, 2, 3], "radius": 5.0}
    out, _ = typed([ball], ball={"diameter": 13.0})
    assert out["ball"]["radius"] == 6.5 and out["ball"]["centre"] == ball["centre"]


def test_the_end_that_others_are_on_stays_and_the_other_can_be_asked_for():
    parts = plate()
    used = parts
    hold = lambda k, key: shapeedit.held(next(p for p in parts if p["id"] == k), key, used)  # noqa: E731
    assert hold("plate", "thickness")["why"] == "shared" and hold("plate", "thickness")["on"] == "boss"
    assert hold("boss", "length")["why"] == "rests" and hold("boss", "length")["on"] == "plate"
    assert hold("blind", "length")["why"] == "opens"
    p, how = typed(parts, plate={"thickness": 12.0})
    assert along(p["plate"]) == (-2, 10) and along(p["boss"]) == (10, 25)
    assert along(p["through"]) == (-2, 10) and how["through"]["with"] == ["plate"] and not how["boss"]["with"]  # still right through
    p, _ = typed(parts, plate=({"thickness": 12.0}, {"thickness": [0, 0, -1]}))
    assert along(p["plate"]) == (0, 12)
    assert along(p["boss"]) == (12, 27) and along(p["blind"]) == (22, 27) and along(p["through"]) == (0, 12)  # all that is on it goes along
    assert made(p)[3]["bodies"] == 1
    p, _ = typed(parts, boss={"length": 20.0})
    assert along(p["boss"]) == (10, 30) and along(p["blind"]) == (25, 30) and along(p["plate"]) == (0, 10)
    loose = cylinder("rod", 5, face(-Z, 0, "2"), face(Z, 50, None, "scan"))
    assert along(typed([loose], rod={"length": 40.0})[0]["rod"]) == (0, 40)  # the face the scan shows, not where it stops


def test_blocks_go_on_sharing_a_face_and_one_axis_stays_one():
    foot = block("foot", (-40, 40), (-20, 20), (0, 15), ["left", "right", "front", "back", "bottom", "a"])
    up = block("up", (-40, -25), (-20, 20), (0, 60), ["left", "b", "front", "back", "bottom", "c"])
    p, _ = typed([foot, up], foot={"width": 44.0, "length": 85.0})
    assert along(p["foot"], 0) == (-40, 45) and along(p["up"], 0) == (-40, -25)  # the shared side stays
    assert repr(along(p["foot"], 1)) == repr(along(p["up"], 1)) and shapeedit.sizes(p["up"])["width"] == pytest.approx(44)
    p, _ = typed([foot, up], foot={"width": 44.0}, up={"width": 40.0})  # typed for both: each has its own
    assert shapeedit.sizes(p["foot"])["width"] == pytest.approx(44) and shapeedit.sizes(p["up"])["width"] == pytest.approx(40)
    tube = [cylinder("body", 10, face(-Z, 0, "low"), face(Z, 60, "f")), cylinder("collar", 16, face(-Z, -60, "f", beyond=IN), face(Z, 72, None, "scan")),
            cylinder("bore", 4, face(-Z, 0, "low", beyond=OUT), face(Z, 72, None, "open", OUT), "subtract")]
    p, _ = typed(tube, collar={"diameter": 34.0, "length": 14.0}, body={"length": 63.0})
    assert along(p["collar"]) == (60, 74) and along(p["body"]) == (-3, 60)
    assert all(x["centre"][:2] == [0, 0] and x["axis"] == [0, 0, 1] for x in p.values())
    assert "length" not in shapeedit.sizes(tube[2])  # one right through has none of its own


def test_a_hole_typed_deeper_than_its_part_comes_out_cleanly():
    flat = plate()[:1]
    for depth, open_ in ((9.0, False), (10.0, True), (12.0, True)):
        hole = cylinder("hole", 3, face(-Z, -5, "floor"), face(Z, 10, "top", beyond=OUT), "subtract")
        p, _ = typed([*flat, hole], hole={"length": depth})
        V, F, _, about = made(p)
        assert about["volume"] == pytest.approx(48_000 - np.pi * 9 * min(depth, 10), abs=1)
        assert (p["hole"]["ends"][0]["how"] == "open") is open_


def test_what_would_fall_apart_is_said_before_anything_is_built():
    parts = plate()
    chosen = lambda p: shapeedit.joined(list(p.values()), SIZE, CENTRE)  # noqa: E731
    assert chosen(typed(parts)[0]) == {"pieces": 1, "loose": [], "idle": [], "problem": None}
    p, _ = typed(parts, boss=({"length": 8.0}, {"length": [0, 0, 1]}))  # held at its head: its foot leaves the plate
    assert chosen(p)["pieces"] == 2 and chosen(p)["loose"] == ["boss"]
    p, _ = typed(parts, plate=({"length": 20.0}, {"length": [-1, 0, 0]}))
    assert chosen(p)["loose"] == ["boss"] and chosen(p)["idle"] == ["through"]
    p, _ = typed(parts, blind={"diameter": 25.0, "length": 40.0})
    assert chosen(p)["pieces"] == 1
    lone = [cylinder("rod", 5, face(-Z, 0, "a"), face(Z, 50, "b")), cylinder("hole", 4, face(-Z, 0, "a", beyond=OUT), face(Z, 50, "b", beyond=OUT), "subtract")]
    assert "nothing is left" in chosen(typed(lone, hole={"diameter": 12.0})[0])["problem"]


@pytest.mark.parametrize("change, same", [({"radius": 20.7}, True), ({"radius": 15.0}, False), ({"axis": [np.sin(0.05), 0, np.cos(0.05)]}, True), ({"centre": [30.0, 0, 50]}, False), ({"op": "subtract"}, False)])
def test_a_part_is_the_same_one_when_it_fills_the_same_place(change, same):
    a = cylinder("p1", 20, face(-Z, 0, "2"), face(Z, 100, "3"))
    b = {**json.loads(json.dumps(a)), "id": "p7", **change}
    if "centre" in change:
        for f in b["ends"]:
            f["offset"] += float(np.dot(f["normal"], [30, 0, 0]))
    assert (shapeedit._alike(a, b) >= shapeedit.SAME) is same
    assert shapeedit._alike(a, a) == pytest.approx(1)


# ---- kept with a scan --------------------------------------------------------------------------------------------------------------
def rod_of(ws):  # noqa: F811
    return next(k for k, x in body(ws)["parts"].items() if x == "in")


def give(ws, sizes, found=None, unit="u", **more):  # noqa: F811
    """Type sizes for the rod."""
    found = found or shapes.load(ws)
    m = shapemodel.choose(found)
    shapeedit.save(ws, found, m, {"id": rod_of(ws), "typed": {k: {"value": x, "unit": unit} for k, x in sizes.items()}, **more}, shapes.real_size(ws))


def searched(m):
    return next(p for p in m["parts"] if p["origin"] == "search" and p["use"])


def test_typed_sizes_are_kept_built_reported_and_put_back(ws, capsys):  # noqa: F811
    mesh = hashlib.md5((ws.mesh / "mesh_clean.ply").read_bytes()).hexdigest()
    first, size = build(ws), shapes.load(ws)["size"]
    give(ws, {"diameter": 38.0})
    m = build(ws)
    p, was = searched(m), searched(first)
    assert 2 * p["radius"] / size * 100 == pytest.approx(38) and p["length"] == was["length"]
    d = next(x for x in p["measures"] if x["key"] == "diameter")
    assert d["typed"] and d["measured"] == 2 * was["radius"] and d["pm"] > 0
    assert m["deviation"]["typical"] > 2 * first["deviation"]["typical"]  # no better for being typed: said as it is
    assert "diameter 38.0 u (typed, measured" in shapemodel.report(m, None)
    same = lambda x: {k: y for k, y in x.items() if k != "folder"}  # noqa: E731
    assert same(build(ws)) == same(m)
    assert shapes.state(ws)["model_outdated"] is None and shapes.state(ws)["edits"][0]["typed"]["diameter"]["value"] == 38
    assert cli.main(["shapes", str(ws.root), "--build", *(y for k, x in body(ws)["parts"].items() for y in ("--part", f"{k}={x}"))]) == 0
    assert "(typed, measured" in capsys.readouterr().out
    give(ws, {})
    assert shapeedit.load(ws)["list"] == [] and same(build(ws)) == same(first)
    assert hashlib.md5((ws.mesh / "mesh_clean.ply").read_bytes()).hexdigest() == mesh


def test_another_search_finds_the_part_again_or_does_not_use_the_sizes_and_says_so(ws):  # noqa: F811
    give(ws, {"diameter": 38.0, "length": 104.0})
    shapes.detect(ws, 0.8)
    m = build(ws)
    p = searched(m)
    assert p["edit"]["again"] and shapeedit.sizes(p)["diameter"] / m["size"] == pytest.approx(0.38) and not m["lost"]
    assert "check it" in shapemodel.report(m, None)
    f = ws.root / "shapes" / "edits.json"
    kept = json.loads(f.read_text())

    def lost(**more):
        f.write_text(json.dumps({**kept, "list": [{**kept["list"][0], **more}]}))
        m = build(ws)
        assert "measures" not in searched(m) and len(m["lost"]) == 1 and "not used" in shapemodel.report(m, None)
        return m["lost"][0]["why"]["what"]

    part = kept["list"][0]["part"]
    elsewhere = {**part, "centre": (np.array(part["centre"]) + [2 * part["radius"], 0, 0]).tolist()}
    assert lost(part=elsewhere) == "gone"  # a part of that name is there, but not at that place
    assert lost(part={**part, "op": "subtract"}) == "gone"
    assert lost(cameras="0") == "cameras"
    assert len(shapeedit.load(ws)["list"]) == 1  # never thrown away
    f.write_text(json.dumps(kept))
    give(ws, {"diameter": 39.0})  # typed again: the one that was found, not a second
    assert [x["id"] for x in shapeedit.load(ws)["list"]] == ["e1"] and not build(ws)["parts"][0].get("edit", {}).get("again")


def test_a_changed_mesh_keeps_the_sizes_for_the_same_part_only(ws):  # noqa: F811
    import trimesh

    give(ws, {"diameter": 38.0})
    path = ws.mesh / "mesh_clean.ply"
    v, f = shapes.read_mesh(path)
    trimesh.Trimesh(v * 1.004, f[::-1], process=False).export(str(path))
    assert shapes.state(ws)["outdated"] and shapes.state(ws)["edits"][0]["why"]["what"] == "wait"
    shapes.detect(ws)
    p = searched(build(ws))
    assert p["edit"]["again"] and shapeedit.sizes(p)["diameter"] / shapes.load(ws)["size"] == pytest.approx(0.38)
    trimesh.Trimesh(v * 1.4, f, process=False).export(str(path))
    shapes.detect(ws)
    m = build(ws)
    assert "measures" not in searched(m) and [x["why"]["what"] for x in m["lost"]] == ["gone"]


def test_a_detail_follows_the_part_it_stands_on_and_is_still_what_the_scan_shows(ws):  # noqa: F811
    keep(ws)
    was = mine(build(ws))[0]
    for d in (32.0, 50.0):  # with 50 the rod swallows where the scan has the block: measured against that, it would cut
        give(ws, {"diameter": d})
        m = build(ws)
        p, = mine(m)
        assert p["op"] == "add" and [x["value"] for x in p["measures"]] == [x["value"] for x in was["measures"]] and m["solid"]["bodies"] == 1
        top = max(p["faces"], key=lambda f: f["normal"][0])
        high = top["offset"] - np.dot(top["normal"], searched(m)["centre"])
        assert high == pytest.approx(searched(m)["radius"] + p["measures"][2]["value"], abs=0.002 * m["size"])


def test_sizes_typed_in_mm_follow_the_real_size(ws):  # noqa: F811
    scale.save(ws, [[0, 0, 0], [0, 0, 1]], 45)
    give(ws, {"diameter": 41.0}, unit="mm")
    assert 2 * searched(build(ws))["radius"] * 45 == pytest.approx(41)
    scale.save(ws, [[0, 0, 0], [0, 0, 1]], 90)
    assert "typed in mm" in shapes.state(ws)["model_outdated"]


# ---- by hand -----------------------------------------------------------------------------------------------------------------------
def soft(which, depth, noise=0.0008, r=4.0):
    """(the plate's top or the rod's side with a soft dent (or bump: depth below 0) at (8, 5, 10) or (20, 0, 60), its model)."""
    if which == "plate":
        v, f = solids.dented_plate(depth, r, noise=noise, n=90)
    else:
        v, f = solids.dented_rod(depth, r, noise=noise, n=90)
    s = shapefit.surface(v, f)
    part, surfaces = (_plate if which == "plate" else _rod)(s)
    base = shapedetail.Base(s, [part], surfaces, TOL)
    at = np.array([8.0, 5, 10] if which == "plate" else [20.0, 0, 60])
    return base, np.flatnonzero(np.linalg.norm(s.FX * s.size + s.centre - at - [1, 0, 0] if which == "plate" else s.FX * s.size + s.centre - at - [0, 0, 1], axis=1) < 6), at


@pytest.mark.parametrize("which, depth", [("plate", 1.2), ("rod", 1.2), ("plate", -1.2)])
def test_a_detail_given_by_hand_is_where_it_was_marked_at_exactly_its_sizes(which, depth):
    base, i, at = soft(which, depth)
    size, c = base.s.size, base.s.centre
    typed = {"diameter": 6 / size, "height": 7 / size}
    got = shapedetail.by_hand(base, i, "circle", typed)
    p = got["part"]
    assert got["shown"] and p["op"] == ("subtract" if depth > 0 else "add")
    assert shapedetail.by_hand(base, i, "circle", typed, int(np.sign(depth)))["part"]["op"] == p["op"]  # what the scan shows, whatever was said
    n = np.array(p["axis"])
    assert abs(n @ (Z if which == "plate" else X)) > 0.995
    d = np.array(p["centre"]) * size + c - at
    assert np.linalg.norm(d - (d @ n) * n) < 1.0  # the mark was 1 off: the dent's own middle counts
    now, _, volume = shapedetail._change(base, p)
    change = abs(now.volume() - base.body.volume()) * size**3
    assert near(change, np.pi * 9 * 7, 0.015 if which == "plate" else 0.03)


def test_where_the_scan_shows_neither_the_user_says_which_and_all_sizes_are_needed():
    base, i, _ = soft("plate", 0.0)
    size = base.s.size
    typed = {"length": 8 / size, "width": 5 / size}
    got = shapedetail.by_hand(base, i, "slot", typed)
    assert not got["shown"] and got["side"] == 0 and got["need"] == ["height"] and got["part"] is None
    typed["height"] = 3 / size
    assert shapedetail.by_hand(base, i, "slot", typed)["part"] is None
    for said, op in ((1, "add"), (-1, "subtract")):
        p = shapedetail.by_hand(base, i, "slot", typed, said)["part"]
        now, _, _ = shapedetail._change(base, p)
        assert p["op"] == op and near(abs(now.volume() - base.body.volume()) * size**3, (np.pi * 2.5**2 + 3 * 5) * 3, 0.01)
    deep = shapedetail.by_hand(base, i, "rectangle", {**typed, "height": 20 / size}, -1)["part"]  # as deep as the plate: right through
    now, _, _ = shapedetail._change(base, deep)
    assert now.genus() == 1 and near(base.body.volume() - now.volume(), 8 * 5 * 20 / size**3, 1e-3)


def test_a_side_the_scan_does_not_clearly_show_is_asked_for_and_never_guessed(monkeypatch):
    """A screw hole of the pump was taken for a bump, as the scan is a little out around it, with no way to say otherwise (#97)."""
    base, i, _ = soft("rod", -0.9)
    assert shapedetail.side(base, i) == 1
    monkeypatch.setattr(shapedetail, "CLEAR", 50.0)  # the same place on a scan too rough to tell
    assert shapedetail.side(base, i) == 0
    typed = {"diameter": 4 / base.s.size, "height": 5 / base.s.size}
    got = shapedetail.by_hand(base, i, "circle", typed)
    assert not got["shown"] and got["part"] is None
    assert shapedetail.by_hand(base, i, "circle", typed, -1)["part"]["op"] == "subtract"


def test_a_mark_over_an_edge_has_no_direction():
    base, _, _ = soft("plate", 0.0)
    P = base.s.FX * base.s.size + base.s.centre
    with pytest.raises(shapedetail.NoFit, match="edge"):
        shapedetail.by_hand(base, np.flatnonzero(np.linalg.norm(P - [40, 0, 10], axis=1) < 6), "circle", {})


def test_one_given_by_hand_is_kept_named_as_such_and_goes_with_its_part(ws):  # noqa: F811
    v, f = shapes.read_mesh(ws.mesh / "mesh_clean.ply")
    at = v[f].mean(1) * 45 + [0, 0, 50]
    here = shapemarks.pack(np.flatnonzero(np.linalg.norm(at - [-20, 0, 40], axis=1) < 4))
    found = shapes.load(ws)
    g = shapemarks.ground(ws, found)
    b = {**body(ws), "faces": here, "kind": "circle", "by_hand": True, "typed": {k: {"value": x, "unit": "u"} for k, x in {"diameter": 6, "height": 5}.items()}}
    got = shapemarks.attempt(g, found, b, None)
    assert got["given"]["need"] == [] and len(got["given"]["across"]) == 2
    with pytest.raises(ValueError, match="still to be said"):
        shapemarks.save(g, found, {**b, "typed": {}, "side": "subtract"}, None)
    side = got["given"]["side"] or "subtract"
    assert shapemarks.save(g, found, {**b, "side": side}, None) == "u1"
    m = build(ws)
    p, = mine(m)
    assert p["by_hand"] and p["op"] == side and [x["value"] / m["size"] for x in p["measures"]] == pytest.approx([0.06, 0.05])
    assert "typed, not measured from the scan" in shapemodel.report(m, None)
    give(ws, {"diameter": 42.0})
    m = build(ws)
    p, body_ = mine(m)[0], searched(m)
    mouth = np.array(p["ends"][0]["normal"]) * p["ends"][0]["offset"]
    assert mouth @ np.array(p["ends"][0]["normal"]) and near(np.linalg.norm(np.cross(np.array(p["centre"]) - body_["centre"], body_["axis"])),
                                                           body_["radius"] + (1 if side == "add" else -1) * 0.025 * m["size"], 0.03)


def test_the_server_tries_keeps_and_refuses(server, rod):  # noqa: F811
    base, app = server
    shutil.copytree(rod.root, app.root / "rod")
    ws, url = Workspace(app.root / "rod"), base + "/api/workspaces/rod/shapes"  # noqa: F811
    b = {"tidy": True, "parts": body(ws)["parts"], "id": rod_of(ws), "typed": {"diameter": {"value": 30, "unit": "u"}}}
    status, d = call(url + "/part/try", "POST", b)
    p = next(p for p in d["parts"] if p["id"] == b["id"])
    assert status == 200 and p["measures"][0]["typed"] and d["joined"]["pieces"] == 1 and not shapeedit.load(ws)["list"]
    held = call(url + "/part/try", "POST", {**b, "typed": {"length": {"value": 60, "unit": "u"}}})[1]
    held = next(p for p in held["parts"] if p["id"] == b["id"])["edit"]["held"]["length"]
    assert held["why"] and len(held["normal"]) == 3
    for bad in ({"id": "p99"}, {"id": None}, {"id": "u1"}, {"typed": {"height": {"value": 5, "unit": "u"}}}, {"typed": {"diameter": {"value": -5, "unit": "u"}}}, {"typed": {"diameter": 5}}, {"typed": None},
                {"typed": {"diameter": {"value": 5, "unit": "mm"}}}, {"hold": {"length": "up"}}, {"hold": {"length": [0, 0, "1"]}}, {"hold": [1]}, {"tidy": 3}, {"parts": {"p1": "melt"}}):
        for path in ("/part", "/part/try"):
            got = call(url + path, "POST", {**b, **bad})
            assert got[0] == 400, (path, bad, got)
    assert not shapeedit.load(ws)["list"]
    status, d = call(url + "/part", "POST", b)
    assert status == 200 and d["edits"][0]["id"] == "e1"
    assert call(url + "/details", "POST", b)[1]["parts"][0].get("edit") or b["id"] != "p1"
    hand = {"tidy": True, "parts": b["parts"], "faces": shapemarks.pack(on_block(ws)), "by_hand": True, "kind": "slot"}
    for bad in ({"side": "melt"}, {"side": 1}, {"by_hand": "yes"}, {"kind": "sphere"}, {"by_hand": False}, {"typed": {"diameter": 5}}):
        got = call(url + "/detail", "POST", {**hand, **bad})
        assert got[0] == 400, (bad, got)
    assert call(url + "/detail/remove", "POST", {"id": "e1"})[0] == 200 and call(url + "/detail/remove", "POST", {"id": "e1"})[0] == 400
