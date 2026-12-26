"""A clean model from shapes (#88, phase 2): solids of known size come back closed and at their size, shapes are tidied up only
where the scan allows it, what is uncertain is left out, and the model kept with a scan never touches the scan's own mesh."""

import functools
import hashlib
import json
import os
import time

import numpy as np
import pytest
import trimesh

import solids
from motiongrammetry import cli, exports, scale, shapefit, shapemodel, shapes, shapesolid
from motiongrammetry.shapes import look
from motiongrammetry.workspace import Workspace
from test_shapes import SCAN, call, made, near, server, wait, ws  # noqa: F401


@functools.lru_cache(maxsize=None)
def searched(name):
    v, f = MADE[name]()
    return v, f, *look(v, f)


MADE = {"bracket": lambda: solids.bracket(**SCAN), "collar": lambda: solids.collar(**SCAN), "holes": lambda: solids.holes(**SCAN)}


class Built:
    """A mesh, its shapes, and the solid of the parts proposed (or of ``ops``)."""

    def __init__(self, *mesh, tidy=True, ops=None):
        if isinstance(mesh[0], str):  # one of MADE, searched once for all the tests
            self.v, self.f, self.found, _ = searched(mesh[0])
        else:
            self.v, self.f = mesh
            self.found, _ = look(*mesh)
        v, f = self.v, self.f
        self.m = shapemodel.choose({**self.found, "mesh": {}}, tidy, ops)
        self.size, self.centre = shapefit.object_size(v, f)
        self.used = [p for p in self.m["parts"] if p["use"]]
        self.V, self.F, self.of, self.about = shapesolid.solid(self.used, self.size, self.centre)

    def closed(self):
        t = trimesh.Trimesh(self.V, self.F, process=False)
        assert t.is_watertight and t.is_winding_consistent and t.volume > 0 and near(t.volume, self.about["volume"], 1e-6)
        return True

    def off(self, share=0.95):
        d = np.abs(shapesolid.distances(self.v[self.f].mean(1), self.V, self.F, self.size, self.centre))
        return np.quantile(d, share) * self.size

    def surface(self, k):
        return next(x for x in self.m["surfaces"] if x["id"] == k)

    def notes(self, what):
        return [(x["id"], n) for x in self.m["surfaces"] for n in x["notes"] if n["what"] == what]


def ops(b):
    return sorted((p["type"], p["op"]) for p in b.used)


# ---- known solids -------------------------------------------------------------------------------
@pytest.mark.parametrize("solid, volume, parts", [
    ("bracket", 86_874, [("block", "add"), ("cylinder", "add"), ("cylinder", "subtract")]),
    ("collar", 314_289, [("cylinder", "add")] * 2),
    ("holes", 14 * (5000 - np.pi * (64 * 2 + 144)), [("block", "add")] + [("cylinder", "subtract")] * 3),
    (lambda: solids.cup(n=80, **SCAN), np.pi * (900 * 70 - 484 * 60), [("cylinder", "add"), ("cylinder", "subtract")]),
    (lambda: solids.ell(**SCAN), 75_000, [("block", "add")] * 2),
    (lambda: solids.pocket(**SCAN), 126_000, [("block", "add"), ("block", "subtract")]),
], ids=["bracket", "collar", "holes", "cup", "L", "pocket"])
def test_a_known_solid_comes_back_closed_and_at_its_size(solid, volume, parts):
    b = Built(solid) if isinstance(solid, str) else Built(*solid())
    assert b.closed() and b.about["bodies"] == 1
    assert ops(b) == sorted(parts)
    assert near(b.about["volume"], volume, 0.015)
    assert b.off() < 0.006 * b.size  # the noise put in is 0.15%, so most of the scan is as near as it can be
    assert set(b.of) <= set(range(len(b.used)))


def test_holes_keep_their_diameters_and_alike_ones_become_equal():
    b = Built("holes")
    d = sorted(2 * p["radius"] for p in b.used if p["type"] == "cylinder")
    assert near(d[0], 16, 0.015) and d[0] == pytest.approx(d[1], rel=1e-9) and near(d[2], 24, 0.015)
    assert b.notes("same")
    assert all(p["length"] == pytest.approx(14, abs=0.3) for p in b.used if p["type"] == "cylinder")  # through, and no longer


def test_the_same_scan_gives_the_same_model():
    a, b = Built("bracket"), Built(*solids.bracket(**SCAN))
    assert json.dumps(a.m) == json.dumps(b.m)
    assert (a.V == b.V).all() and (a.F == b.F).all() and (a.of == b.of).all()


def test_a_side_the_scan_does_not_show_is_closed_where_the_scan_ends_and_says_so():
    b = Built(*solids.without_underside(solids.bracket(**SCAN), -9))
    assert b.closed()
    (block,) = [p for p in b.used if p["type"] == "block"]
    guessed = [f for f in block["faces"] if f["how"] == "scan"]
    assert len(guessed) == 1 and guessed[0]["by"] is None and abs(guessed[0]["normal"][2]) > 0.99
    assert 17.5 < min(block["sizes"]) < 20.5


# ---- tidying up: only what the scan allows ----------------------------------------------------------
def test_what_the_scan_leaves_open_is_made_exact_and_the_measured_value_stays():
    b = Built("collar")
    tube, ring = b.used
    assert np.allclose(np.abs(np.dot(tube["axis"], ring["axis"])), 1, atol=1e-12)
    away = np.subtract(ring["centre"], tube["centre"])
    assert np.linalg.norm(away - np.dot(away, tube["axis"]) * np.array(tube["axis"])) < 1e-9 * b.size
    ((_, n),) = b.notes("coaxial")
    assert 0 < n["off"] < 0.5
    x = b.surface(ring["on"][0])
    assert x["was"][0]["diameter"] == b.found["shapes"][x["of"][0]]["diameter"] and near(x["diameter"], 66, 0.015)


def test_tidying_can_be_switched_off():
    b = Built("collar", tidy=False)
    assert not b.m["kept"] and not any(x["notes"] for x in b.m["surfaces"])
    for x in b.m["surfaces"]:
        assert len(x["of"]) == 1 and x.get("diameter") == b.found["shapes"][x["of"][0]].get("diameter")
    assert b.closed()


@pytest.mark.parametrize("degrees", [2, 6])
def test_a_rod_that_leans_goes_on_leaning(degrees):
    b = Built(*solids.leaning(degrees, **SCAN))
    (rod,) = [p for p in b.used if p["type"] == "cylinder"]
    assert np.degrees(np.arccos(abs(rod["axis"][2]))) == pytest.approx(degrees, abs=0.6)
    (kept,) = [k for k in b.m["kept"] if k["shape"] == rod["on"][0]]
    assert kept["what"] == "square" and kept["angle"] == pytest.approx(degrees, abs=0.6)
    assert b.closed() and near(2 * rod["radius"], 30, 0.015)


@pytest.mark.parametrize("degrees", [1, 3])
def test_a_tilted_top_stays_tilted(degrees):
    b = Built(*solids.wedge(degrees, **SCAN))
    n = [np.array(x["normal"]) for x in b.m["surfaces"] if abs(x["normal"][2]) > 0.9]
    assert np.degrees(np.arccos(abs(n[0] @ n[1]))) == pytest.approx(degrees, abs=0.2)
    assert near(b.about["volume"], 160_000, 0.01)


def test_a_stepped_shaft_keeps_its_two_diameters():
    b = Built(*solids.step(30, **SCAN))
    d = sorted(2 * p["radius"] for p in b.used)
    assert len(d) == 2 and near(d[0], 30, 0.012) and near(d[1], 34, 0.012)
    assert not b.notes("joined") and near(b.about["volume"], np.pi * 50 * (17**2 + 15**2), 0.015)


def test_two_halves_of_one_cylinder_are_joined_unless_an_edge_parts_them():
    """As the pump's collar: one ring, scanned tapering on one half (its underside was in the shade), found as two that lean."""
    v, f = solids.collar(**SCAN)
    r = np.hypot(v[:, 0], v[:, 1])
    on = (r > 30) & (v[:, 0] > 0)
    top = v[r > 30][:, 2].max()
    v = v.copy()
    v[on, :2] *= (1 - 0.0025 * (top - v[on, 2]))[:, None]
    s, tol = shapefit.surface(v, f), 0.004
    size, centre = shapefit.object_size(v, f)
    P = s.FX * size + centre
    R = np.hypot(P[:, 0], P[:, 1])
    ring = (R > 28) & (np.abs(s.FN[:, 2]) < 0.4)

    def piece(i, steady):
        q, side = shapesolid.on_faces(s, i, "cylinder", tol)  # any faces will do, for a given kind of shape
        rough = shapesolid._rms(shapefit.distance("cylinder", q, s.FX[i])[0], s.FA[i])
        return shapesolid.Piece("cylinder", q, side, [0], i, np.unique(s.cell[i]), steady, rough, q.copy())

    halves = [np.flatnonzero(ring & (P[:, 0] > 0)), np.flatnonzero(ring & (P[:, 0] <= 0))]
    lean = shapesolid._angle(shapesolid._dir(piece(halves[0], True)), np.array([0, 0, 1.0]))
    assert lean > 3
    assert shapesolid._joined(s, piece(halves[0], True), piece(halves[1], True), tol) is None
    one = shapesolid._joined(s, piece(halves[0], False), piece(halves[1], True), tol)
    assert one is not None and near(2 * one.q[-1] * size, 65, 0.02)
    assert shapesolid._angle(shapesolid._dir(one), np.array([0, 0, 1.0])) < lean


# ---- what is proposed -------------------------------------------------------------------------------
def test_what_is_uncertain_is_proposed_as_left_out_with_its_reason():
    b = Built(*solids.knob(**SCAN))
    out = [p for p in b.m["parts"] if not p["use"]]
    assert out and all(p["why"] for p in out) and all(not p["why"] for p in b.used)
    assert ops(b) == [("cylinder", "add")] and near(b.about["volume"], np.pi * 400 * 100, 0.03)
    lump = b.v[b.f].mean(1)[:, 0] > 23  # left out, so the scan stands out there
    d = shapesolid.distances(b.v[b.f].mean(1)[lump], b.V, b.F, b.size, b.centre)
    assert np.median(d) * b.size > 2


def test_the_user_can_leave_parts_out_and_turn_them_over():
    b = Built("bracket")
    hole = next(p["id"] for p in b.used if p["op"] == "subtract")
    boss = next(p["id"] for p in b.used if p["type"] == "cylinder" and p["op"] == "add")
    filled = Built("bracket", ops={hole: "out"})
    assert near(filled.about["volume"] - b.about["volume"], np.pi * 49 * 20, 0.05)
    turned = Built("bracket", ops={boss: "subtract"})  # it stands on the block: taking it away takes nothing
    assert turned.about["volume"] < b.about["volume"] - 0.9 * np.pi * 144 * 22
    p = next(p for p in turned.m["parts"] if p["id"] == boss)
    assert p["op"] == "subtract" and p["proposed"] == "add"
    with pytest.raises(shapesolid.NoSolid, match="nothing is added"):
        Built("bracket", ops={p["id"]: "out" if p["op"] == "add" else "subtract" for p in b.used})
    for bad in ({"p99": "add"}, {hole: "melt"}):
        with pytest.raises(ValueError, match="no such part"):
            Built("bracket", ops=bad)


def test_parts_that_leave_nothing_make_no_solid():
    b = Built("collar")
    tube = b.used[0]
    with pytest.raises(shapesolid.NoSolid):
        shapesolid.solid([tube, {**tube, "op": "subtract"}], b.size, b.centre)


# ---- kept with the scan -----------------------------------------------------------------------------
def md5(ws):
    return {p.name: hashlib.md5(p.read_bytes()).hexdigest() for p in ws.mesh.rglob("*") if p.is_file()}


def test_the_model_is_kept_beside_the_scan_whose_mesh_is_not_touched(ws):
    before, was = md5(ws), os.stat(ws.mesh / "mesh_clean.ply").st_mtime_ns
    m = shapemodel.make(ws)
    assert md5(ws) == before and os.stat(ws.mesh / "mesh_clean.ply").st_mtime_ns == was
    s = shapes.state(ws)
    assert s["model"] == json.loads(json.dumps(m)) and s["model_outdated"] is None and s["result"]["leftovers"]
    t = trimesh.load(str(shapemodel.current(ws)[0]), process=False)
    assert t.is_watertight and shapemodel.current(ws)[1] == "clean"
    assert all(x["origin"] == "search" for x in m["surfaces"] + m["parts"])
    d = m["deviation"]
    assert 0 < d["typical"] < d["most"] and 0 < d["far"] < 0.1 and d["within"] > 0.85
    assert m["areas"] and m["areas"][0]["off"] > 0 and m["areas"][0]["photos"]  # the lump: outside, and seen
    assert abs(sum(x["share"] for x in m["areas"]) + m["bits"] - d["far"]) < 1e-6  # nothing dropped in silence
    faces = m["mesh"]["faces"]
    on = np.frombuffer((ws.root / "shapes" / m["folder"] / "surfaces.bin").read_bytes(), "<u2")
    assert len(on) == faces and on.max() <= len(m["surfaces"]) and (on > 0).mean() > 0.8
    first = m["folder"]
    again = shapemodel.make(ws)
    same = lambda x: {k: y for k, y in x.items() if k != "folder"}  # noqa: E731
    assert same(again) == same(m) and [p.name for p in (ws.root / "shapes").glob("model-*")] == [again["folder"]] != [first]


def stl(ws):
    r = exports.export(ws, {"items": [{"content": "shapes", "format": "stl"}]})
    return r, trimesh.load(str(ws.root / ".ui" / "exports" / r["file"]))


def test_a_part_that_no_search_found_builds_from_the_list_alone(ws):
    """The way in for details the user points at (#88, later): a list of parts and what they rest on is all a build needs."""
    m = shapemodel.make(ws)
    on = np.frombuffer((ws.root / "shapes" / m["folder"] / "surfaces.bin").read_bytes(), "<u2").copy()
    v, f = shapes.read_mesh(ws.mesh / "mesh_clean.ply")
    lump = np.flatnonzero((v[f].mean(1)[:, 0] > 0.36) & (on == 0))
    shapes_json = (ws.root / "shapes" / "shapes.json").read_bytes()
    ball = {"id": "u1", "origin": "user", "of": [], "kind": "sphere", "diameter": 0.2, "plus_minus": 0, "error": 0.001, "share": 0.01,
            "steady": True, "at": [0.33, 0, 0], "facing": [1, 0, 0], "was": [], "notes": []}
    part = {"id": "u1", "origin": "user", "type": "sphere", "on": ["u1"], "op": "add", "use": True, "why": [], "proposed": "out",
            "centre": [0.33, 0, 0], "radius": 0.1, "volume": 4.19e-3}
    more = {**m, "surfaces": [*m["surfaces"], ball], "parts": [*m["parts"], part]}
    on[lump] = len(more["surfaces"])
    b = shapemodel.build(ws, more, on)
    assert b["solid"]["volume"] > m["solid"]["volume"] and b["solid"]["bodies"] == 1
    kept = shapemodel.load(ws)
    assert kept["parts"][-1]["origin"] == "user" and kept["surfaces"][-1]["origin"] == "user"
    assert shapes.state(ws)["model_outdated"] is None and shapemodel.report(b, None)
    parts = np.frombuffer((ws.root / "shapes" / b["folder"] / "parts.bin").read_bytes(), "<u2")
    assert len(b["parts"]) - 1 in parts
    stl(ws)
    assert (ws.root / "shapes" / "shapes.json").read_bytes() == shapes_json


def test_the_model_is_outdated_once_the_mesh_or_the_shapes_change(ws):
    shapemodel.make(ws)
    p = ws.root / "shapes" / "shapes.json"
    first = p.read_text()
    p.write_text(json.dumps({**json.loads(first), "seconds": 99}))  # the same shapes, found again: still good
    assert shapes.state(ws)["model_outdated"] is None
    p.write_text(first.replace('"use": true', '"use": false'))  # others
    s = shapes.state(ws)
    assert "found again" in s["model_outdated"] and s["model"]["parts"] and shapemodel.current(ws) is None
    p.write_text(first)
    now = time.time_ns()
    os.utime(ws.mesh / "mesh_clean.ply", ns=(now, now))
    assert "clean mesh changed" in shapes.state(ws)["model_outdated"]
    with pytest.raises(RuntimeError, match="out of date"):
        shapemodel.make(ws)
    with pytest.raises(ValueError, match="changed since"):
        shapemodel.deviation_bytes(ws)


def test_a_failed_build_leaves_the_earlier_model(ws):
    m = shapemodel.make(ws)
    with pytest.raises(shapesolid.NoSolid):
        shapemodel.make(ws, ops={p["id"]: "out" for p in m["parts"]})
    assert shapemodel.load(ws)["folder"] == m["folder"] and shapes.state(ws)["model_outdated"] is None


def test_a_scan_shapes_dont_suit_gets_no_model(ws):
    v, f = solids.lumpy(1)
    trimesh.Trimesh(v, f, process=False).export(str(ws.mesh / "mesh_clean.ply"))
    shapes.detect(ws)
    with pytest.raises(RuntimeError, match="don't suit"):
        shapemodel.make(ws)


def test_a_damaged_model_counts_as_none(ws):
    shapemodel.make(ws)
    p = ws.root / "shapes" / "model.json"
    for text in ("", "{", "[]", "{}", '{"parts": [1], "folder": "gone"}'):
        p.write_text(text)
        s = shapes.state(ws)
        assert s["model"] is None and s["model_outdated"] is None and s["result"]


def test_the_stl_is_at_the_real_size_or_says_it_has_none(ws):
    with pytest.raises((ValueError, RuntimeError, FileNotFoundError)):
        stl(ws)  # not built yet
    m = shapemodel.make(ws)
    r, t = stl(ws)
    assert t.is_watertight and near(t.volume, m["solid"]["volume"] * (100 / m["size"]) ** 3, 1e-3)
    assert [i["code"] for i in r["issues"]] == ["no-real-size"]
    scale.save(ws, [[0, 0, 0], [0, 0, 1]], 60)
    r, t = stl(ws)
    assert not r["issues"] and near(t.volume, np.pi * 400 * 100, 0.03)
    assert shapemodel.load(ws) == json.loads(json.dumps(m))  # the size changes what comes out, not what is kept


def test_the_command_builds_and_says_what_it_did(ws, capsys, caplog):
    assert cli.main(["shapes", str(ws.root), "--build"]) == 0
    said = capsys.readouterr().out
    assert "closed solid" in said and "add" in said and "not in the model 1" in said and "No real size" in said
    first = shapemodel.load(ws)["parts"][0]["id"]
    assert cli.main(["shapes", str(ws.root), "--build", "--part", f"{first}=out"]) == 1
    assert "nothing is added" in caplog.text
    assert cli.main(["shapes", str(ws.root), "--build", "--as-measured", "--quiet"]) == 0
    assert shapemodel.load(ws)["tidy"] is False


# ---- the server ---------------------------------------------------------------------------------------
@pytest.fixture()
def scan(server, made):  # noqa: F811
    import shutil

    base, app = server
    shutil.copytree(made.root, app.root / "tube")
    return f"{base}/api/workspaces/tube", app, Workspace(app.root / "tube")


def test_the_page_builds_a_model_and_reads_it(scan):
    url, app, ws = scan
    before = md5(ws)
    assert call(url + "/shapes")[1]["model"] is None
    assert call(url + "/shapes/solid")[0] == 404
    d = call(url + "/shapes/build", "POST", {})[1]
    assert d["job"]["status"] == "running" and d["job"]["what"] == "build"
    t = time.monotonic()
    call(url + "/state")
    assert time.monotonic() - t < 3  # the server goes on answering
    wait(url, "done")
    m = call(url + "/shapes")[1]["model"]
    assert m["solid"]["volume"] > 0 and md5(ws) == before
    data = call(url + "/shapes/solid")[1]
    nv, nf = np.frombuffer(data, "<u4", 2)
    assert nf == m["solid"]["faces"] and len(data) == 8 + 12 * nv + 14 * nf
    data = call(url + "/shapes/deviation")[1]
    nv, nf = np.frombuffer(data, "<u4", 2)
    assert nf == m["mesh"]["faces"] and len(data) == 8 + 12 * nv + 16 * nf
    ids = [p["id"] for p in m["parts"]]
    code, said = call(url + "/shapes/build", "POST", {"parts": dict.fromkeys(ids, "out")})
    assert code >= 400 and "nothing is added" in said["error"]
    assert call(url + "/shapes")[1]["model"]["folder"] == m["folder"]


def test_bad_requests_to_build_are_refused(scan):
    url, app, ws = scan
    for body in ({"parts": {"p1": "melt"}}, {"parts": {"../x": "add"}}, {"parts": [1]}, {"tidy": "yes"}):
        code, said = call(url + "/shapes/build", "POST", body)
        assert code >= 400 and said["error"]

    class Running:
        status = "running"
    app.jobs["tube"] = Running()
    code, said = call(url + "/shapes/build", "POST", {})
    assert code >= 400 and "a run is using this scan" in said["error"]
