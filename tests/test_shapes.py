"""Find shapes (#88, phase 1): known solids give their sizes, the same every time, nothing of the surface is dropped,
an unsuitable scan is told so, and the result kept with a scan follows its mesh and its real size."""

import json
import os
import struct
import time

import numpy as np
import pytest

import solids
from motiongrammetry import cli, scale, shapes
from motiongrammetry.shapes import BITS, LEFT, look
from motiongrammetry.workspace import Workspace
from test_geometry import _orbit_reconstruction
from test_web import call, server  # noqa: F401

SCAN = {"noise": 0.0015, "patches": 3}  # as a good video scan


def of(result, kind):
    return [m for m in result["shapes"] if m["kind"] == kind]


def near(value, true, share=0.02):
    return abs(value - true) <= share * true


# ---- known solids -------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def bracket():
    v, f = solids.bracket(**SCAN)
    return v, f, *look(v, f)


def test_a_bracket_gives_its_faces_its_boss_and_its_hole(bracket):
    _, _, r, _ = bracket
    assert r["suits"] and len(of(r, "sphere")) == 0
    boss, hole = of(r, "cylinder")
    assert near(boss["diameter"], 24) and not boss["inside"] and near(boss["length"], 22, 0.08) and boss["arc"] > 330
    assert near(hole["diameter"], 14, 0.03) and hole["inside"] and near(hole["length"], 20, 0.08)
    top = [m for m in of(r, "plane") if m["share"] > 0.15]
    assert len(of(r, "plane")) == 7 and len(top) == 2
    assert all(near(m["length"], 80, 0.04) and near(m["width"], 50, 0.04) for m in top)
    for m in r["shapes"]:  # an error is given, and it is about the noise put in (0.15% of the size)
        assert 0 < m["error"] < 0.004 * r["size"] and m["steady"]
    apart = sorted(x["distance"] for x in r["relations"] if x["kind"] == "parallel")
    assert any(near(d, 20) for d in apart) and any(near(d, 50) for d in apart)
    angles = [x["angle"] for x in r["relations"] if x["kind"] == "angle"]
    assert angles and all(abs(a - 90) < 1.5 for a in angles)


def test_every_part_of_the_surface_is_accounted_for(bracket):
    v, f, r, labels = bracket
    c = r["coverage"]
    assert abs(c["matched"] + c["absorbed"] + c["left"] - 1) < 1e-6
    assert abs(sum(m["share"] for m in r["shapes"]) - c["matched"]) < 1e-6
    assert abs(sum(x["share"] for x in r["leftovers"]) + r["bits"] - c["left"]) < 1e-6
    assert len(labels) == len(f)
    area = np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1)
    known = labels < BITS
    assert abs(area[known & (labels % 2 == 0)].sum() / area.sum() - c["matched"]) < 0.02
    assert set(np.unique(labels[known] // 2)) == set(range(len(r["shapes"])))


def test_the_same_mesh_gives_the_same_shapes_and_the_order_of_its_faces_changes_nothing(bracket):
    v, f, r, labels = bracket
    again, l2 = look(v, f)
    assert json.dumps(again) == json.dumps(r) and (l2 == labels).all()
    o = np.random.default_rng(1).permutation(len(f))
    other, _ = look(v, f[o])
    assert [m["kind"] for m in other["shapes"]] == [m["kind"] for m in r["shapes"]]
    for a, b in zip(other["shapes"], r["shapes"]):
        if a["kind"] != "plane":
            assert near(a["diameter"], b["diameter"], 0.002)


def test_a_rougher_scan_still_gives_the_diameters_and_says_it_knows_them_less_well():
    fine, rough = (look(*solids.collar(noise=n, patches=4))[0] for n in (0.0008, 0.003))
    for r in (fine, rough):
        tube, ring = of(r, "cylinder")[:2]
        assert near(tube["diameter"], 46) and near(ring["diameter"], 66, 0.025) and near(tube["length"], 150, 0.04)
        assert not of(r, "sphere")  # a collar is also a band of a ball: the simpler answer wins
        both = [r["shapes"].index(tube), r["shapes"].index(ring)]
        assert any(x["kind"] == "coaxial" and [x["a"], x["b"]] == both for x in r["relations"])
    assert rough["shapes"][0]["error"] > 2 * fine["shapes"][0]["error"]
    assert rough["shapes"][0]["plus_minus"] > fine["shapes"][0]["plus_minus"] > 0


def test_a_ball_is_a_sphere():
    r, _ = look(*solids.ball_on_box(**SCAN))
    (ball,) = of(r, "sphere")
    assert near(ball["diameter"], 36, 0.015) and not ball["inside"] and 0.4 < ball["cap"] < 0.75


def test_an_almost_flat_end_is_a_flat_face_not_a_piece_of_a_huge_ball():
    r, _ = look(*solids.domed(**SCAN))
    assert not of(r, "sphere") and len(of(r, "plane")) == 2
    (rod,) = of(r, "cylinder")
    assert near(rod["diameter"], 50)


def test_a_part_no_shape_explains_is_listed_as_left_over():
    r, labels = look(*solids.knob(**SCAN))
    assert near(of(r, "cylinder")[0]["diameter"], 40)
    x = r["leftovers"][0]
    assert x["share"] > 0.01 and x["near"] == 0 and x["off"] > 0  # it sticks out of the tube
    assert x["at"][0] > 20 and abs(x["at"][2] - 50) < 15 and x["facing"][0] > 0.5
    assert (labels == LEFT).sum() > 50


@pytest.mark.parametrize("seed, tolerance", [(1, 0.4), (0, 0.8)])  # a loose tolerance fits more to anything
def test_something_grown_gets_no_shapes_but_a_no(seed, tolerance):
    v, f = solids.lumpy(seed)
    r, labels = look(v, f, tolerance)
    assert not r["suits"] and r["shapes"] == r["relations"] == r["leftovers"] == [] and (labels == BITS).all()
    said = shapes.report(r, None)
    assert "don't suit" in said and "iameter" not in said


def test_a_mesh_of_few_large_faces_works_too():
    import trimesh

    m = trimesh.creation.box((1, 2, 3))
    r, labels = look(np.array(m.vertices), np.array(m.faces))
    assert len(of(r, "plane")) == 6 and len(labels) == 12 and r["coverage"]["left"] < 0.01
    assert near(max(x["length"] for x in r["shapes"]), 3, 0.03)
    assert sorted(np.bincount(labels // 2)) == [2] * 6  # each face's two triangles


def test_a_broken_mesh_is_refused():
    for v, f in [(np.zeros((0, 3)), np.zeros((0, 3), int)), (np.zeros((3, 3)), np.array([[0, 1, 2]])), (np.full((3, 3), np.nan), np.array([[0, 1, 2]]))]:
        with pytest.raises(ValueError, match="empty or broken"):
            look(v, f)


# ---- kept with the scan -----------------------------------------------------------------------------
@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """A scan of the tube with the lump, at the size of the test cameras' subject, and its shapes."""
    import cv2
    import trimesh

    ws = Workspace(tmp_path_factory.mktemp("shapes") / "scan")
    ws.sparse.mkdir(parents=True)
    rec = _orbit_reconstruction()
    rec.write(ws.sparse)
    ws.frames.mkdir()
    for im in rec.images.values():
        cv2.imwrite(str(ws.frames / im.name), np.zeros((im.camera.height, im.camera.width, 3), np.uint8))
    v, f = solids.knob(n=70, **SCAN)
    ws.mesh.mkdir()
    trimesh.Trimesh((v - [0, 0, 50]) / 60, f, process=False).export(str(ws.mesh / "mesh_clean.ply"))
    mesh = ws.mesh / "mesh_clean.ply"
    before = (mesh.read_bytes(), mesh.stat().st_mtime_ns)
    shapes.detect(ws)
    assert (mesh.read_bytes(), mesh.stat().st_mtime_ns) == before  # the scan's own mesh is only read
    return ws


@pytest.fixture()
def ws(made, tmp_path):
    import shutil

    shutil.copytree(made.root, tmp_path / "scan")
    return Workspace(tmp_path / "scan")


def test_the_real_size_changes_what_is_shown_and_nothing_else(ws):
    s = shapes.state(ws)
    assert s["mm_per_unit"] is None and s["outdated"] is None and s["source"] == "clean"
    d, kept = s["result"], (ws.root / "shapes" / "shapes.json").read_bytes()
    said = shapes.report(d, None)
    assert "No real size is set" in said and " mm" not in said
    scale.save(ws, [[0, 0, 0], [0, 0, 1]], 60)
    s = shapes.state(ws)
    assert s["mm_per_unit"] == 60 and s["outdated"] is None and s["result"] == d
    assert near(s["result"]["shapes"][0]["diameter"] * 60, 40)
    said = shapes.report(d, 60)
    assert "No real size" not in said and " mm" in said and " u" not in said.replace(" unit", "")
    assert (ws.root / "shapes" / "shapes.json").read_bytes() == kept
    cams = ws.sparse / "images.bin"  # SfM re-run: the size lapses, and the mesh is of the earlier cameras
    t = time.time_ns() + 60 * 10**9
    os.utime(cams, ns=(t, t))
    s = shapes.state(ws)
    assert s["mm_per_unit"] is None and s["behind"] and all(x["photos"] == [] for x in s["result"]["leftovers"])


def test_the_photos_that_see_a_leftover_outline_it(ws):
    x = shapes.state(ws)["result"]["leftovers"][0]
    assert x["photos"]
    rec = {i.name: i for i in _orbit_reconstruction().images.values()}
    for p in x["photos"]:
        im, o = rec[p["name"]], np.array(p["outline"])
        assert im.projection_center()[0] > -0.01  # the lump is on the x side: never seen from behind
        T = im.cam_from_world().matrix()
        u, v = im.camera.img_from_cam((T[:, :3] @ x["at"] + T[:, 3])[None])[0] / [im.camera.width, im.camera.height]
        assert o[:, 0].min() - 0.02 <= u <= o[:, 0].max() + 0.02 and o[:, 1].min() - 0.02 <= v <= o[:, 1].max() + 0.02


def test_shapes_are_outdated_once_the_mesh_changes_or_is_edited(ws):
    import shutil

    clean, edited = ws.mesh / "mesh_clean.ply", ws.mesh / "custom" / "mesh_clean.ply"
    edited.parent.mkdir()
    shutil.copy(clean, edited)  # an edit: from now on it is what is looked at
    s = shapes.state(ws)
    assert s["source"] == "edited" and "edited" in s["outdated"] and s["result"]["shapes"]
    t = clean.stat().st_mtime_ns - 10**10  # an edit of an earlier clean mesh is not
    os.utime(edited, ns=(t, t))
    assert shapes.state(ws)["outdated"] is None
    now = time.time_ns()
    os.utime(clean, ns=(now, now))
    assert "clean mesh changed" in shapes.state(ws)["outdated"]
    with pytest.raises(ValueError, match="changed since"):
        shapes.surface(ws)  # their labels are of another mesh
    clean.unlink()
    edited.unlink()
    s = shapes.state(ws)
    assert not s["available"] and s["outdated"]
    with pytest.raises(RuntimeError, match="run Clean"):
        shapes.detect(ws)


def test_a_damaged_result_counts_as_none(ws):
    p = ws.root / "shapes" / "shapes.json"
    for text in ("", "{", "[]", "{}", '{"labels": "gone.bin"}'):
        p.write_text(text)
        assert shapes.state(ws)["result"] is None


def test_lengths_show_no_more_than_their_error_allows():
    t = shapes.length_text
    assert t(1.23456, 2, None, 0.03) == "62 u" and t(1.23456, 2, None, 0.003) == "61.7 u"
    assert t(0.5, 2, 100, 0.0012) == "50.0 mm" and t(0.5, 2, 100, 0.03) == "50 mm" and t(30, 40, 100, 0.02) == "3.000 m"
    assert t(0.01234, 2, 100) == "1.23 mm" and t(0.5, 2, 100) == "50.0 mm"


def test_the_command_finds_and_prints_them(ws, capsys):
    before = shapes.load(ws)
    assert cli.main(["shapes", str(ws.root)]) == 0
    said = capsys.readouterr().out
    assert "Cylinder: diameter" in said and "fit error" in said and "left over" in said and "No real size" in said
    after = shapes.load(ws)
    same = lambda d: {k: x for k, x in d.items() if k not in ("labels", "seconds")}  # noqa: E731
    assert same(after) == same(before) and len(list((ws.root / "shapes").glob("labels-*.bin"))) == 1
    assert cli.main(["shapes", str(ws.root), "--tolerance", "50"]) == 1
    with pytest.raises(SystemExit, match="no scan"):
        cli.main(["shapes", str(ws.root / "nothing")])
    assert not (ws.root / "nothing").exists()


# ---- the server ---------------------------------------------------------------------------------------
def wait(url, status):
    for _ in range(600):
        j = call(url + "/shapes/job")[1]["job"]
        if j["status"] != "running":
            assert j["status"] == status, j
            return j
        time.sleep(0.1)
    raise AssertionError("still running")


@pytest.fixture()
def scan(server, made):  # noqa: F811
    import shutil

    base, app = server
    shutil.copytree(made.root, app.root / "tube")
    shutil.rmtree(app.root / "tube" / "shapes")
    return f"{base}/api/workspaces/tube", app, Workspace(app.root / "tube")


def test_the_page_starts_a_search_and_reads_the_result(scan):
    url, app, ws = scan
    d = call(url + "/shapes")[1]
    assert d["available"] and d["result"] is None and d["job"] is None
    d = call(url + "/shapes", "POST", {"tolerance": 0.5})[1]
    assert d["job"]["status"] == "running"
    first = app.searches["tube"]
    t = time.monotonic()
    call(url + "/state")
    call(url + "/shapes", "POST", {})  # asked twice (two pages): the same search goes on
    assert app.searches["tube"] is first and time.monotonic() - t < 3  # and the server goes on answering
    wait(url, "done")
    d = call(url + "/shapes")[1]
    assert d["result"]["tolerance"] == 0.5 and d["result"]["shapes"] and d["outdated"] is None
    data = call(url + "/shapes/surface")[1]
    nv, nf = struct.unpack_from("<II", data)
    assert nf == d["result"]["mesh"]["faces"] and len(data) == 8 + 12 * nv + 14 * nf


def test_a_search_can_be_stopped_and_goes_with_its_scan(scan):
    url, app, ws = scan
    call(url + "/shapes", "POST", {})
    d = call(url + "/shapes/cancel", "POST", {})[1]
    assert d["job"]["status"] == "cancelled" and d["result"] is None and app.searches["tube"].proc.poll() is not None
    call(url + "/shapes", "POST", {})
    proc = app.searches["tube"].proc
    call(url + "/delete", "POST", {"confirm": "tube"})
    assert proc.poll() is not None and not ws.root.exists() and "tube" not in app.searches


def test_a_search_is_refused_or_fails_with_its_reason(scan):
    url, app, ws = scan

    def refused(body=None):
        code, said = call(url + "/shapes", "POST", body or {})
        assert code >= 400, said
        return said["error"]

    assert "tolerance" in refused({"tolerance": 9}) and "tolerance" in refused({"tolerance": "a"})

    class Running:
        status = "running"
    app.jobs["tube"] = Running()
    assert "a run is using this scan" in refused()
    del app.jobs["tube"]
    mesh = ws.mesh / "mesh_clean.ply"
    mesh.write_bytes(b"not a mesh")
    call(url + "/shapes", "POST", {})
    assert "no surface" in wait(url, "failed")["error"]
    mesh.unlink()
    assert "clean mesh" in refused()
