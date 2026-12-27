"""Details the user marks on a scan for its clean model (#88): what a marked area would be, its clean outline and depth, whether it adds or cuts,
the sizes that are typed, when no clean shape fits, and how the details are kept while the model is built again, the shapes are
found again and the mesh changes."""

import functools
import hashlib
import json
import os
import time

import numpy as np
import pytest

import solids
from motiongrammetry import cli, scale, shapedetail, shapefit, shapemarks, shapemodel, shapes, shapesolid
from motiongrammetry.workspace import Workspace
from test_geometry import _orbit_reconstruction
from test_shapes import call, near, server  # noqa: F401

TOL = 0.004


# ---- areas marked on solids of known size, against the model without them --------------------------------------------------
def _plate(s):
    flats = [(k, h, g) for k, h in enumerate((40, 30, 10)) for g in (1, -1)]
    normal = lambda k, g: (g * np.eye(3)[k]).tolist()  # noqa: E731
    faces = [{"normal": normal(k, g), "offset": float(h), "how": "face", "by": str(j + 1), "beyond": 0.0} for j, (k, h, g) in enumerate(flats)]
    return {"type": "block", "op": "add", "use": True, "on": [f["by"] for f in faces], "faces": faces}, [{"id": f["by"], "normal": f["normal"]} for f in faces]


def _rod(s):
    ends = [{"normal": [0, 0, g], "offset": h, "how": "face", "by": k, "beyond": 0.0} for g, h, k in ((-1.0, 0.0, "2"), (1.0, 100.0, "3"))]
    axis = {"axis": [0, 0, 1.0], "centre": [0, 0, 50]}
    return {"type": "cylinder", "op": "add", "use": True, "on": ["1"], "radius": 20.0, "ends": ends, **axis}, [{"id": "1", **axis}]


@functools.lru_cache(maxsize=None)
def scanned(which, noise=0.0015):
    """(the model without the detail, the scan to cast rays at, the scan's faces around the detail)."""
    import open3d as o3d

    v, f = (solids.rod_with_block if which == "rod" else functools.partial(solids.with_detail, which))(noise=noise, patches=2)
    s = shapefit.surface(v, f)
    part, surfaces = (_rod if which == "rod" else _plate)(s)
    base = shapedetail.Base(s, [part], surfaces, TOL)
    scan = o3d.t.geometry.RaycastingScene()
    scan.add_triangles(o3d.core.Tensor(((v - s.centre) / s.size).astype(np.float32)), o3d.core.Tensor(f.astype(np.uint32)))
    X = s.FX * s.size + s.centre
    return base, scan, np.flatnonzero((np.linalg.norm(X - ([23, 0, 60] if which == "rod" else [8, 5, 10]), axis=1) < 20) & (np.abs(base.d) > shapefit.ABSORB * TOL)), s.size


def area(which, noise=0.0015):
    base, scan, i, size = scanned(which, noise)
    return shapedetail.Area(base, shapedetail.fill(base, i)), scan, size


def sizes(part, size):
    return [x["value"] * size for x in part["sizes"]]


TRUE = {"rod": ("rectangle", "add", (16, 14, 5)), "block": ("rectangle", "add", (24, 14, 6)), "pocket": ("rectangle", "subtract", (22, 14, 5)), "peg": ("circle", "add", (12, 9)),
        "hole": ("circle", "subtract", (12, 8)), "bump": ("sphere", "add", (16,)), "bar": ("cylinder", "add", (12, 30))}


@pytest.mark.parametrize("which", TRUE)
def test_a_marked_detail_is_told_for_what_it_is_and_at_its_size(which):
    kind, op, true = TRUE[which]
    a, scan, size = area(which)
    fits, _ = shapedetail.suggest(a, scan)
    p = fits[0]
    assert (p["kind"], p["op"]) == (kind, op) and p["score"] > 0.85 and not p["warn"]
    for x, y in zip(sizes(p, size), true):
        assert abs(x - y) < max(0.5, 0.05 * y)
    assert all(not x["typed"] and x["measured"] == x["value"] and x["pm"] > 0 for x in p["sizes"])
    again, _ = shapedetail.suggest(area(which)[0], scan)
    assert repr(again) == repr(fits)  # the same every time


def test_a_block_on_a_rod_starts_at_its_curve_and_is_lined_up_with_it():
    a, scan, size = area("rod")
    p = shapedetail.make(a, "rectangle", scan, {}, None)
    top = max(p["faces"], key=lambda f: f["normal"][0])
    assert np.degrees(np.arccos(top["normal"][0])) < 1.5 and abs(top["normal"][2]) < 1e-9  # the rod's axis is exactly in the face
    assert any(n["what"] == "parallel" and n["to"] == "1" for n in p["notes"])
    drawn = np.array(p["drawn"]["v"]) * size + a.base.s.centre  # what it changes: from the rod's surface outwards, nothing inside it
    r = np.hypot(drawn[:, 0], drawn[:, 1])
    assert r.min() > 19.5 and near(drawn[:, 0].max(), 25, 0.02)


def test_typed_sizes_are_exact_and_the_measured_ones_stay():
    a, scan, size = area("pocket")
    p = shapedetail.make(a, "rectangle", scan, {"length": 20 / size, "height": 7 / size}, None)
    length, width, depth = p["sizes"]
    assert length["value"] * size == pytest.approx(20) and length["typed"] and near(length["measured"] * size, 22, 0.03)
    assert depth["value"] * size == pytest.approx(7) and depth["typed"] and near(depth["measured"] * size, 5, 0.05)
    assert not width["typed"]
    drawn = np.array(p["drawn"]["v"]) * size + a.base.s.centre
    assert drawn[:, 2].min() == pytest.approx(10 - 7, abs=0.1) and np.ptp(drawn[:, 0]) == pytest.approx(20, abs=0.3)
    through = shapedetail.make(a, "rectangle", scan, {"height": 40 / size}, None)  # deeper than the plate: a hole
    z = np.array(through["drawn"]["v"])[:, 2] * size + a.base.s.centre[2]
    assert z.min() < -9.9


def test_no_shape_is_made_up_where_none_fits():
    a, scan, _ = area("wedge")
    fits, no = shapedetail.suggest(a, scan)
    assert not fits and set(no) == set(shapedetail.KINDS) and no["rectangle"]["what"] == "outline"
    with pytest.raises(shapedetail.NoFit):
        shapedetail.make(a, "rectangle", scan, {}, None)
    for kind, x in no.items():
        assert shapemarks.words(x, kind)["text"]


def test_a_detail_no_bigger_than_the_roughness_is_said_to_be_unreliable():
    _, scan, _, _ = scanned("block")
    v, f = solids.with_detail("low", noise=0.0015)
    s = shapefit.surface(v, f)
    part, surfaces = _plate(s)
    base = shapedetail.Base(s, [part], surfaces, TOL)
    X = s.FX * s.size + s.centre
    on = np.flatnonzero((np.abs(X[:, 0] - 8) < 12) & (np.abs(X[:, 1] - 5) < 7) & (X[:, 2] > 9))
    try:
        fits, _ = shapedetail.suggest(shapedetail.Area(base, on), scan)
    except shapedetail.NoFit as e:
        assert e.why["what"] in ("flush", "tiny")
    else:
        assert all(any(w["what"] == "rough" for w in p["warn"]) for p in fits)


def test_details_build_into_one_closed_solid_in_their_order():
    a, scan, size = area("block")
    centre = a.base.s.centre
    p = shapesolid.to_scan(shapedetail.make(a, "rectangle", scan, {}, None), size, centre)
    plate, _ = _plate(None)
    V, F, of, about = shapesolid.solid([plate, {**p, "origin": "user", "on": ["u1"]}], size, centre)
    assert about["bodies"] == 1 and near(about["volume"], 80 * 60 * 20 + 24 * 14 * 6, 0.01) and set(of) == {0, 1}


# ---- the shapes themselves: what the pump's strict search showed --------------------------------------------------------------
def test_halves_that_lean_apart_say_nothing_of_the_way_a_ring_points_but_alike_they_do():
    p = shapesolid.Piece("cylinder", np.zeros(7), 1, [0], np.arange(1), np.arange(1), True, 0.001, np.zeros(7))
    p.apart = 12.0
    assert shapesolid._room(p, 4.9) == 2 * shapesolid.ROOM
    for apart, lean in ((0.0, 4.9), (3.0, 4.9), (9.0, 4.9), (1.5, 0.5)):  # a ring that really leans: its halves agree
        p.apart = apart
        assert shapesolid._room(p, lean) == shapesolid.ROOM


def test_flat_strips_of_a_cylinder_that_was_found_make_no_block():
    v, f = solids.collar(noise=0.0015, n=70)
    s, size = shapefit.surface(v, f), shapefit.object_size(v, f)[0]
    P = s.FX * s.size + s.centre
    tube = np.flatnonzero((np.hypot(P[:, 0], P[:, 1]) < 26) & (np.abs(s.FN[:, 2]) < 0.3) & (P[:, 2] < 145))

    def piece(kind, i, steady):
        q, side = shapesolid.on_faces(s, i, kind, TOL)
        return shapesolid.Piece(kind, q, side, [0], i, np.unique(s.cell[i]), steady, 0.001, q.copy())

    round_ = piece("cylinder", tube, True)
    strip = tube[P[tube, 0] > 22]
    assert shapesolid._facet(s, piece("plane", strip, False), [round_], TOL)
    assert not shapesolid._facet(s, piece("plane", strip, True), [round_], TOL)  # one with clear edges is a face
    end = np.flatnonzero(P[:, 2] < 1)
    assert size and not shapesolid._facet(s, piece("plane", end, False), [round_], TOL)


# ---- kept with a scan ---------------------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def rod(tmp_path_factory):
    import trimesh

    ws = Workspace(tmp_path_factory.mktemp("rod") / "scan")
    ws.sparse.mkdir(parents=True)
    _orbit_reconstruction().write(ws.sparse)
    v, f = solids.rod_with_block(noise=0.0015, n=70)
    ws.mesh.mkdir()
    trimesh.Trimesh((v - [0, 0, 50]) / 45, f, process=False).export(str(ws.mesh / "mesh_clean.ply"))
    shapes.detect(ws)
    return ws


@pytest.fixture()
def ws(rod, tmp_path):
    import shutil

    shutil.copytree(rod.root, tmp_path / "scan")
    return Workspace(tmp_path / "scan")


def on_block(ws):
    """The faces of the block, as a brush would mark them."""
    v, f = shapes.read_mesh(ws.root / shapes.load(ws)["mesh"]["file"])
    at = v[f].mean(1) * 45 + [0, 0, 50]
    return np.flatnonzero((at[:, 0] > 21.5) & (np.abs(at[:, 1]) < 7.5) & (np.abs(at[:, 2] - 60) < 8.5))


def body(ws, **more):
    """The rod alone, and the block marked."""
    found = shapes.load(ws)
    parts = found["plans"]["tidy"]["parts"]
    rod = next(p["id"] for p in parts if p["type"] == "cylinder" and p["op"] == "add")
    return {"tidy": True, "parts": {p["id"]: "in" if p["id"] == rod else "out" for p in parts}, "faces": shapemarks.pack(on_block(ws)), "kind": "rectangle", **more}


def keep(ws, **more):
    found = shapes.load(ws)
    return shapemarks.save(shapemarks.ground(ws, found), found, body(ws, **more), shapes.real_size(ws))


def build(ws):
    return shapemodel.make(ws, use=body(ws)["parts"])


def mine(m):
    return [p for p in m["parts"] if p["origin"] == "user"]


def test_a_detail_goes_into_the_model_and_survives_building_again(ws):
    mesh = hashlib.md5((ws.mesh / "mesh_clean.ply").read_bytes()).hexdigest()
    before = build(ws)
    assert keep(ws) == "u1"
    m = build(ws)
    (p,) = mine(m)
    assert p["use"] and p["op"] == "add" and [round(x["value"] * 45) for x in p["measures"]] == [16, 14, 5] and "drawn" not in p
    assert near((m["solid"]["volume"] - before["solid"]["volume"]) * 45**3, 16 * 14 * 5.41, 0.12)  # 5 over the rod's side, and what its curve leaves below that
    assert m["deviation"]["far"] < 0.5 * before["deviation"]["far"] and not m["missing"]
    folder = ws.root / "shapes" / m["folder"]
    on = np.frombuffer((folder / "surfaces.bin").read_bytes(), "<u2")
    assert (on == len(m["surfaces"])).sum() == len(on_block(ws))
    same = lambda x: {k: y for k, y in x.items() if k != "folder"}  # noqa: E731
    assert same(build(ws)) == same(m)
    said = shapemodel.report(m, None)
    assert "your detail: block, length" in said
    out = shapemodel.make(ws, use={**body(ws)["parts"], "u1": "out"})
    assert not mine(out)[0]["use"] and near(out["solid"]["volume"], before["solid"]["volume"], 1e-9)
    assert not mine(build(ws))[0]["use"]  # the choice is kept
    assert hashlib.md5((ws.mesh / "mesh_clean.ply").read_bytes()).hexdigest() == mesh


def test_details_are_changed_and_removed(ws):
    keep(ws)
    with pytest.raises(ValueError, match="no clean part"):
        keep(ws)  # the model has it already
    assert keep(ws, parts={**body(ws)["parts"], "u1": "out"}, typed={"height": {"value": 10, "unit": "u"}}) == "u2"
    assert keep(ws, id="u1", typed={"length": {"value": 12, "unit": "u"}}) == "u1"
    assert [x["id"] for x in shapemarks.load(ws)["list"]] == ["u1", "u2"]
    assert len(list((ws.root / "shapes").glob("detail-*.npz"))) == 2  # an earlier area is not left behind
    shapemarks.remove(ws, "u1")
    assert keep(ws, parts={**body(ws)["parts"], "u2": "out"}) == "u3"  # a name is not used again
    with pytest.raises(ValueError, match="no such detail"):
        shapemarks.remove(ws, "u1")


def test_finding_the_shapes_again_leaves_the_details_as_they_are(ws):
    keep(ws)
    build(ws)
    kept = (ws.root / "shapes" / "details.json").read_bytes()
    shapes.detect(ws, 0.8)
    assert (ws.root / "shapes" / "details.json").read_bytes() == kept
    (p,) = mine(build(ws))
    assert [round(x["value"] * 45) for x in p["measures"]][:2] == [16, 14] and not p["moved"]


def test_on_a_changed_mesh_a_detail_is_found_again_where_it_was_or_said_to_be_gone(ws):
    import trimesh

    keep(ws)
    path = ws.mesh / "mesh_clean.ply"
    v, f = shapes.read_mesh(path)
    o = np.random.default_rng(3).permutation(len(f))
    trimesh.Trimesh(v, f[o], process=False).export(str(path))  # the same surface, with its faces in another order
    assert shapes.state(ws)["outdated"] and shapes.state(ws)["details"][0]["said"]["op"] == "add"  # still in the list meanwhile
    shapes.detect(ws)
    (p,) = mine(build(ws))
    assert p["moved"] and [round(x["value"] * 45) for x in p["measures"]] == [16, 14, 5]
    at = v[f].mean(1) * 45 + [0, 0, 50]  # and with the block cut off
    trimesh.Trimesh(v, f[~((at[:, 0] > 20.8) & (np.abs(at[:, 1]) < 8.5) & (np.abs(at[:, 2] - 60) < 9.5))], process=False).export(str(path))
    shapes.detect(ws)
    m = build(ws)
    assert not mine(m) and [(x["id"], x["why"]["what"]) for x in m["missing"]] == [("u1", "gone")]
    assert "not in it" in shapemodel.report(m, None) and shapemarks.ids(ws) == {"u1"}


def test_sizes_typed_in_mm_follow_the_real_size(ws):
    scale.save(ws, [[0, 0, 0], [0, 0, 1]], 45)
    keep(ws, typed={"height": {"value": 7, "unit": "mm"}})
    m = build(ws)
    assert mine(m)[0]["measures"][2]["value"] * 45 == pytest.approx(7)
    scale.save(ws, [[0, 0, 0], [0, 0, 1]], 90)
    assert "typed in mm" in shapes.state(ws)["model_outdated"]
    assert mine(build(ws))[0]["measures"][2]["value"] * 90 == pytest.approx(7)


def test_the_server_works_details_out_keeps_them_and_refuses_what_makes_no_sense(server, rod):  # noqa: F811
    import shutil

    base, app = server
    shutil.copytree(rod.root, app.root / "rod")
    ws, url = Workspace(app.root / "rod"), base + "/api/workspaces/rod/shapes"
    b = body(ws)
    status, d = call(url + "/detail/try", "POST", {**b, "kind": None})
    assert status == 200 and d["suggested"] == d["kind"] == "rectangle" and d["part"]["op"] == "add" and d["part"]["drawn"]["f"]
    assert not shapemarks.ids(ws)  # nothing is kept by trying
    left = call(url + "/detail/try", "POST", {**b, "faces": None, "from": {"left": 0}})[1]
    assert left["part"] or left["why"]["text"]
    for bad in ({"faces": "nonsense"}, {"faces": ""}, {"faces": shapemarks.pack(np.array([10**8]))}, {"kind": "cone"}, {"line": "yes"}, {"id": "u9"}, {"id": ["u1"]}, {"faces": None, "from": {"left": 99}},
                {"faces": None, "from": {"left": "0"}}, {"typed": {"height": {"value": 5, "unit": "mm"}}}, {"typed": {"height": {"value": -1, "unit": "u"}}}, {"typed": {"height": {"value": 1e9, "unit": "u"}}},
                {"typed": {"weight": {"value": 1, "unit": "u"}}}, {"typed": {"height": 5}}, {"typed": [1]}, {"parts": {"p1": "melt"}}, {"parts": [1]}, {"parts": {k: "out" for k in b["parts"]}}, {"tidy": "no"}):
        got = call(url + "/detail", "POST", {**b, **bad})
        assert got[0] == 400, (bad, got)
    assert call(url + "/detail", "POST", [1])[0] == 400 and not shapemarks.ids(ws)
    status, d = call(url + "/detail", "POST", b)
    assert status == 200 and d["saved"] == "u1" and d["details"][0]["id"] == "u1"
    assert call(url + "/details", "POST", b)[1]["details"][0]["part"]["use"] is True
    assert call(url + "/build", "POST", {"tidy": True, "parts": {**b["parts"], "u1": "in"}})[0] == 200
    end = time.monotonic() + 60
    while call(url + "/job")[1]["job"]["status"] == "running" and time.monotonic() < end:
        time.sleep(0.2)
    assert [p["id"] for p in mine(call(url)[1]["model"])] == ["u1"]
    now = time.time_ns()
    os.utime(ws.mesh / "mesh_clean.ply", ns=(now, now))
    assert call(url + "/detail", "POST", b)[0] in (400, 409)  # the mesh changed: not on this one
    assert call(url + "/detail/remove", "POST", {"id": "u1"})[0] == 200 and call(url + "/detail/remove", "POST", {"id": "u1"})[0] == 400


def test_the_command_builds_with_the_details_and_can_leave_them_out(ws, capsys):
    keep(ws)
    args = [y for k, x in body(ws)["parts"].items() for y in ("--part", f"{k}={x}")]
    assert cli.main(["shapes", str(ws.root), "--build", *args]) == 0
    assert "your detail: block" in capsys.readouterr().out
    assert cli.main(["shapes", str(ws.root), "--build", *args, "--part", "u1=out", "--json"]) == 0
    assert not mine(json.loads(capsys.readouterr().out))[0]["use"]
