"""A scan's real size from one known length (#87): set, changed, removed, refused, lapsed when the
cameras are re-run, and the true size in every export unless a height is asked for."""

import json
import os
import time
import urllib.request

import numpy as np
import pytest

from motiongrammetry import cli, exports, scale
from motiongrammetry.workspace import Workspace
from test_geometry import _orbit_reconstruction
from test_web import call, server  # noqa: F401

A, B = [0, 0, 0], [0, 2, 0]  # the box's 2-unit edge


@pytest.fixture()
def ws(tmp_path):
    """A 1 x 2 x 3 box: 2 up as reconstructed."""
    import trimesh
    from PIL import Image

    ws = Workspace(tmp_path / "scan")
    ws.sparse.mkdir(parents=True)
    _orbit_reconstruction().write(ws.sparse)
    ws.mesh.mkdir()
    box = trimesh.creation.box((1, 2, 3)).subdivide().subdivide()
    box.export(str(ws.mesh / "mesh_clean.ply"))
    tm = trimesh.creation.box((1, 2, 3))
    tm.visual = trimesh.visual.TextureVisuals(uv=np.random.default_rng(0).random((len(tm.vertices), 2)),
                                              image=Image.new("RGB", (8, 8), (200, 0, 0)))
    tm.export(str(ws.mesh / "textured.ply"))
    return ws


def rerun_cameras(ws):
    t = time.time_ns() + 10 * 10**9
    os.utime(ws.sparse / "images.bin", ns=(t, t))


def made(ws, content, fmt, **options):
    """(extents, info) of an export, as reconstructed (`up` none) unless told otherwise."""
    import io
    import zipfile

    import trimesh

    r = exports.export(ws, {"items": [{"content": content, "format": fmt}], "options": {"up": "none", **options}})
    p = exports.export_file(ws, r["file"])
    if fmt == "obj":
        m = trimesh.load(io.BytesIO(zipfile.ZipFile(p).read("model.obj")), file_type="obj", force="mesh")
    else:
        m = trimesh.load(str(p), force="mesh")
    return m.extents, r["files"][0]


def test_a_length_between_two_points_gives_the_scale(ws):
    assert scale.state(ws) == {**scale.state(ws), "set": False, "lapsed": False, "mm_per_unit": None, "points": None}
    for length, unit, mm in [(140, "mm", 70), (14, "cm", 70), (0.14, "m", 70), (10, "in", 127)]:  # and changed
        scale.save(ws, [A, B], length, unit)
        s = scale.state(ws)
        assert s["set"] and abs(s["mm_per_unit"] - mm) < 1e-9 and (s["length"], s["unit"]) == (length, unit)
        assert s["points"] == [A, B]
    scale.save(ws, None)
    assert not scale.state(ws)["set"] and not (ws.root / "scale.json").exists()
    scale.save(ws, None)  # nothing to remove: fine


@pytest.mark.parametrize("points, length, unit", [
    ([A, A], 10, "mm"), ([A], 10, "mm"), ([[0, 0], [1, 1]], 10, "mm"), ([A, [0, float("nan"), 0]], 10, "mm"), ("ab", 10, "mm"),
    ([A, B], 0, "mm"), ([A, B], -4, "mm"), ([A, B], float("inf"), "mm"), ([A, B], None, "mm"), ([A, B], "long", "mm"),
    ([A, B], 10, "furlong"), ([A, B], 10, None), ([A, B], 10, ["mm"])])
def test_bad_input_is_refused_and_keeps_what_was_set(ws, points, length, unit):
    scale.save(ws, [A, B], 140)
    with pytest.raises(ValueError):
        scale.save(ws, points, length, unit)
    assert scale.mm_per_unit(ws) == 70


def test_a_damaged_file_is_no_scale(ws):
    for text in ["", "[]", "{}", '{"mm_per_unit": "x"}', '{"mm_per_unit": -1, "unit": "mm", "points": [1, 2]}']:
        (ws.root / "scale.json").write_text(text)
        assert scale.mm_per_unit(ws) is None and not scale.state(ws)["set"]


def test_rerunning_the_cameras_makes_it_lapse_and_never_reuses_it(ws):
    picked = scale.state(ws)["cameras"]
    scale.save(ws, [A, B], 140, "mm", picked)
    rerun_cameras(ws)
    s = scale.state(ws)
    assert s["lapsed"] and not s["set"] and s["mm_per_unit"] is None and s["points"] is None
    assert (s["length"], s["unit"]) == (140, "mm")  # offered again
    assert np.allclose(made(ws, "mesh", "ply")[0], [1, 2, 3])  # as scanned
    with pytest.raises(ValueError, match="cameras were re-run"):  # a page that still shows the old ones
        scale.save(ws, [A, B], 140, "mm", picked)


@pytest.mark.parametrize("content", ["mesh", "textured"])
def test_exports_are_at_the_real_size_in_each_formats_unit(ws, content):
    as_scanned, f = made(ws, content, "glb")
    assert np.allclose(as_scanned, [1, 2, 3], atol=1e-5) and "real_size" not in f["info"]
    scale.save(ws, [A, B], 140)
    ext, f = made(ws, content, "glb")
    assert not f["cached"] and f["info"]["real_size"]
    assert np.allclose(ext, [0.07, 0.14, 0.21], atol=1e-6)  # metres
    for fmt in ("obj", "ply") if content == "mesh" else ("obj",):
        assert np.allclose(made(ws, content, fmt)[0], [70, 140, 210], atol=1e-3)  # millimetres
    # a height asked for wins, for that file
    ext, f = made(ws, content, "glb", height_mm=50)
    assert np.allclose(ext, [0.025, 0.05, 0.075], atol=1e-6) and "real_size" not in f["info"]


def test_the_cameras_and_the_cloud(ws):
    import open3d as o3d

    ws.mvs.mkdir()
    pts = np.random.default_rng(0).uniform(0, 1, (500, 3)) * [1, 2, 3]
    pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(pts))
    o3d.io.write_point_cloud(str(ws.mvs / "scene_dense.ply"), pc)
    body = {"items": [{"content": "cameras", "format": "colmap"}]}
    exports.export(ws, body)
    scale.save(ws, [A, B], 140)
    assert exports.status(ws, body)["items"][0]["state"] == "ready"  # in the reconstruction's frame: not scaled
    r = exports.export(ws, {"items": [{"content": "cloud", "format": "ply"}], "options": {"up": "none"}})
    got = np.asarray(o3d.io.read_point_cloud(str(exports.export_file(ws, r["file"]))).points)
    assert np.allclose(np.ptp(got, axis=0), 70 * np.ptp(pts, axis=0), atol=1e-2)


def test_a_print_is_at_the_real_size_in_every_direction(ws):
    ext, _ = made(ws, "print", "stl")
    assert abs(ext[2] - 100) < 1e-3  # no real size: the scan's print height
    scale.save(ws, [A, B], 60)  # 30 x 60 x 90 mm, Z-up: 30 wide, 90 deep, 60 high
    ext, f = made(ws, "print", "stl", base=0)
    assert np.allclose(ext, [30, 90, 60], atol=0.35), ext  # to a voxel
    assert f["info"]["real_size"] and "print-base" not in [i["code"] for i in f["issues"]]
    # the flattened base is missing from the height; it stretches nothing
    ext, f = made(ws, "print", "stl", base=0.1)
    assert np.allclose(ext, [30, 90, 54], atol=0.35), ext
    base = next(i for i in f["issues"] if i["code"] == "print-base")
    assert "6.0 mm" in base["message"]
    ext, f = made(ws, "print", "stl", height_mm=80)
    assert abs(ext[2] - 80) < 1e-3 and "real_size" not in f["info"]


def test_a_stand_adds_to_a_real_size_print_instead_of_shrinking_it(ws):
    import trimesh

    # a plate leaning far out over a small foot: it needs a stand
    side = [(0, 0), (0.5, 0), (0.5, 1), (3, 1), (3, 2), (0.5, 2), (0, 2), (0, 1)]
    flat = [(0, 1, 2), (0, 2, 7), (7, 2, 5), (7, 5, 6), (2, 3, 4), (2, 4, 5)]
    v = [(*p, z) for z in (0, 1) for p in side]
    f = [t[::-1] for t in flat] + [tuple(i + 8 for i in t) for t in flat]
    f += [t for i in range(8) for j in [(i + 1) % 8] for t in ((i, j, j + 8), (i, j + 8, i + 8))]
    solid = trimesh.Trimesh(v, f)
    assert solid.is_watertight and solid.volume > 0
    solid.export(str(ws.mesh / "mesh_clean.ply"))
    scale.save(ws, [A, [0, 1, 0]], 20)
    _, f = made(ws, "print", "stl", base=0, stand="none")
    bare = f["info"]["print_size_mm"]
    _, f = made(ws, "print", "stl", base=0, min_wall=0.8)
    assert "print-stand" in [i["code"] for i in f["issues"]]
    assert abs(bare[2] - 40) < 0.4 and abs(f["info"]["print_size_mm"][2] - 42) < 0.4  # a 2 mm disc under it


def test_files_made_without_a_real_size_stay_ready_and_others_follow_it(ws):
    body = {"items": [{"content": "mesh", "format": "glb"}, {"content": "print", "format": "stl"}]}
    exports.export(ws, body)
    states = lambda b=body: [i["state"] for i in exports.status(ws, b)["items"]]  # noqa: E731
    key = json.loads((ws.root / ".ui/exports/scan-print.stl.json").read_text())["key"]["settings"]
    # exactly what earlier versions wrote: their files are not made again
    assert key == {"build": 1, "format": "stl", "up": "auto", "height_mm": None, "print": {**key["print"], "height_mm": 100.0}}
    assert "mm_per_unit" not in key["print"] and states() == ["ready", "ready"]
    assert exports.print_check(ws)["pipeline"]["current"]
    scale.save(ws, [A, B], 60)
    assert states() == ["outdated", "outdated"] and not exports.print_check(ws)["pipeline"]["current"]
    exports.export(ws, body)
    assert states() == ["ready", "ready"] and exports.print_check(ws)["pipeline"]["current"]
    scale.save(ws, [A, B], 61)
    assert states() == ["outdated", "outdated"] and not exports.print_check(ws)["pipeline"]["current"]
    high = {**body, "options": {"height_mm": 50}}
    exports.export(ws, high)
    scale.save(ws, [A, B], 62)
    assert states(high) == ["ready", "ready"] and exports.print_check(ws)["pipeline"]["current"]  # its height was asked for


def test_a_model_made_before_the_cameras_is_not_scaled(ws):
    """After SfM alone is re-run, the meshes are still in the earlier frame: a size set on the new
    cameras is not theirs."""
    rerun_cameras(ws)
    assert scale.state(ws)["behind"] == ["clean", "textured"]
    scale.save(ws, [A, B], 140)
    ext, f = made(ws, "mesh", "ply")
    assert np.allclose(ext, [1, 2, 3]) and [i["code"] for i in f["issues"]] == ["real-size-unused"]
    t = time.time_ns() + 20 * 10**9
    os.utime(ws.mesh / "mesh_clean.ply", ns=(t, t))  # clean ran again
    assert scale.state(ws)["behind"] == ["textured"]
    ext, f = made(ws, "mesh", "ply")
    assert np.allclose(ext, [70, 140, 210], atol=1e-3) and not f["issues"]


def test_the_command_line_exports_at_the_real_size(ws, tmp_path, capsys):
    import trimesh

    scale.save(ws, [A, B], 140)
    assert cli.main(["export", str(ws.root), "mesh:ply", "--up", "none", "--out", str(tmp_path / "a.ply")]) == 0
    assert "at its real size" in capsys.readouterr().out
    assert np.allclose(trimesh.load(str(tmp_path / "a.ply")).extents, [70, 140, 210], atol=1e-3)
    assert cli.main(["export", str(ws.root), "mesh:ply", "--up", "none", "--height", "20", "--out", str(tmp_path / "a.ply")]) == 0
    assert "real size" not in capsys.readouterr().out
    assert np.allclose(trimesh.load(str(tmp_path / "a.ply")).extents, [10, 20, 30], atol=1e-3)


def test_the_page_sets_and_removes_it(server):  # noqa: F811
    base, app = server
    url = base + "/api/workspaces/s"
    call(base + "/api/workspaces", "POST", {"name": "s"})
    good = {"points": [A, B], "length": 14, "unit": "cm"}
    assert call(url + "/state")[1]["scale"]["set"] is False
    assert call(url + "/scale", "POST", good)[0] == 404  # no cameras yet
    ws = Workspace(app.root / "s")
    ws.sparse.mkdir(parents=True)
    _orbit_reconstruction().write(ws.sparse)
    cams = call(url + "/state")[1]["scale"]["cameras"]
    status, r = call(url + "/scale", "POST", {**good, "cameras": cams})
    assert status == 200 and r["set"] and r["mm_per_unit"] == 70 == call(url + "/state")[1]["scale"]["mm_per_unit"]
    assert call(url + "/scale", "POST", {**good, "cameras": "1"})[0] == 400
    assert call(url + "/scale", "POST", {**good, "length": 0})[0] == 400
    assert call(url + "/scale", "POST", {})[0] == 400  # removing is said: points null
    assert call(url + "/state")[1]["scale"]["set"]
    status, r = call(url + "/scale", "POST", {"points": None})
    assert status == 200 and not r["set"] and not r["lapsed"]
    with urllib.request.urlopen(base + "/vendor/tabler-icons/ruler-measure.svg") as resp:
        assert b"icon-tabler-ruler-measure" in resp.read()
