"""The capture check's rules (#73): which captures are good, which have a gap and which to film again. The numbers
are those of real captures, and of the same ones cut, blurred and sped up; docs/web-ui.md lists them."""

import json

import cv2
import numpy as np
import pycolmap
import pytest

from motiongrammetry import capture
from motiongrammetry.workspace import Workspace
from test_geometry import F, H, W, _look_at, _orbit_reconstruction

AROUND, SIDE, TURN = ({"subject": "object", "coverage": c} for c in ("around", "partial", "turntable"))


def measured(angles=None, away=(), n=None, jumps=(), **more):
    angles = np.linspace(0, 360, 150, endpoint=False) if angles is None else angles
    cams = [{"k": k, "a": float(a) % 360, "r": 1.0, "seen": k not in away} for k, a in enumerate(angles)]
    n = n or len(cams)
    return {"keyframes": n, "placed": len(cams), "blurred": 0.0, "motion": 0.02, "object": "masks", "cams": cams,
            "path": {"jumps": [{"from": a, "to": a + 1, "ratio": 20.0} for a in jumps]}, **more}


def said(m, check=None):
    v = capture.decide(m, check)
    assert v["verdict"] == "good" or (v["title"] and v["text"] and v["card"] and v["tip"])
    return v["verdict"], v["reason"]


def arc(degrees, n=150):
    return np.linspace(0, degrees, n)


@pytest.mark.parametrize("m, check, verdict", [
    (measured(), AROUND, ("good", "good")),
    (measured(), None, ("good", "good")),
    (measured(arc(310)), AROUND, ("good", "good")),                       # nearly closed
    (measured(arc(255)), AROUND, ("gap", "side")),
    (measured(arc(140)), None, ("gap", "side")),                          # nobody said how it was filmed
    (measured(arc(140)), SIDE, ("good", "good")),                         # one side, on purpose
    (measured(arc(140)), TURN, ("good", "good")),
    (measured(away=range(60, 100)), AROUND, ("gap", "side")),             # passed it with the object out of the picture
    (measured(away=range(60, 66)), AROUND, ("good", "good")),             # and only for a moment
    (measured(away=range(0, 150, 3)), AROUND, ("gap", "away")),
    (measured(arc(5)), AROUND, ("again", "still")),
    (measured(arc(5)), TURN, ("good", "good")),
    (measured(arc(5)), {"subject": "drone", "coverage": "partial"}, ("good", "good")),  # far away, a little is enough
    (measured(jumps=[70]), AROUND, ("gap", "break")),
    (measured(jumps=[70]), SIDE, ("gap", "break")),                       # broken however it was filmed
    (measured(jumps=[70, 71]), AROUND, ("good", "good")),                 # one stray picture on the way
    (measured(np.r_[arc(150, 70), arc(3, 5), 250 + arc(100, 70)], jumps=[69, 74]), SIDE, ("gap", "break")),
    (measured(jumps=[147]), AROUND, ("good", "good")),                    # one or two stray pictures at an end
    (measured(jumps=[2]), AROUND, ("good", "good")),
    (measured(path={"collapsed": True}), AROUND, ("again", "still")),
    (measured(arc(30, 24), n=150, motion=0.17), AROUND, ("again", "too-fast")),
    (measured(arc(30, 24), n=150, blurred=0.4), AROUND, ("again", "too-fast")),
    (measured(arc(30, 24), n=150), AROUND, ("again", "not-placed")),
    (measured(arc(360, 100), n=150, blurred=0.4, motion=0.2), AROUND, ("good", "good")),  # fast, and yet it worked
    (measured(arc(300, 12), samples=60), AROUND, ("again", "few-pictures")),
    (measured([], n=12, samples=12, motion=0.16), AROUND, ("again", "too-fast")),  # few because it was a rush
    (measured(arc(5, 12), samples=300), AROUND, ("again", "still")),      # half a minute from one spot
    (measured(arc(200), object=None), AROUND, ("good", "good")),          # the object was not found: nothing to say
])
def test_verdicts(m, check, verdict):
    assert said(m, check) == verdict


def test_the_gap_says_which_side_and_why():
    """Sides as seen from where you started, facing the object: going round to the right the dots turn left."""
    v = capture.decide(measured(arc(255)), AROUND)
    assert v["gap"] == {"from": 255.0, "to": 0.0}
    assert v["text"] == ("You stopped before going all the way around: the left side was not filmed. The model will have a hole or a blurry "
                         "patch there.")
    assert "the right side was not filmed" in capture.decide(measured(-arc(255)), AROUND)["text"]
    v = capture.decide(measured(away=range(60, 100)), AROUND)
    assert v["text"].startswith("The object was out of the picture while you passed the far side.") and v["title"] == "A side is missing"
    v = capture.decide(measured(np.r_[np.linspace(0, 130, 75), np.linspace(230, 355, 75)]), AROUND)
    assert v["text"].startswith("There are no usable pictures of the far side")
    v = capture.decide(measured(np.r_[np.linspace(0, 130, 50), np.linspace(130, 0, 25), np.linspace(355, 230, 75)]), AROUND)
    assert v["text"].startswith("The pictures don't go all the way around: the far side was not filmed.")
    v = capture.decide(measured(arc(140)), None)
    assert v["title"] == "Only one side was filmed" and v["text"].endswith("If you meant to film only a part, build it.")


def test_nothing_to_build_from_is_not_offered():
    assert capture.decide(measured([], n=140), AROUND)["text"].startswith("None of the 140 pictures could be placed.")
    v = capture.decide(measured(arc(20, 3), n=40), AROUND)
    assert v["verdict"] == "again" and not v["buildable"] and v["pictures"]


# ---------------------------------------------------------------- from a camera model and masks
def workspace(tmp_path, angles, away=(), distract=False):
    """Cameras around an object at the origin, its points and masks; in the pictures of `away` the camera looks past
    the object and the mask outlines a thing in the background instead, as real masks do."""
    ws = Workspace(tmp_path / "w")
    rng = np.random.default_rng(0)
    obj, things = rng.uniform(-0.3, 0.3, (300, 3)), rng.uniform(-0.3, 0.3, (200, 3)) + [9, 0, 0.5]
    X = np.r_[obj, things]
    rec = pycolmap.Reconstruction()
    cam = pycolmap.Camera.create_from_model_name(1, "PINHOLE", F, W, H)
    rec.add_camera_with_trivial_rig(cam)
    ws.frames.mkdir()
    ws.masks.mkdir()
    for i, a in enumerate(np.radians(angles)):
        c = np.array([4 * np.cos(a), 4 * np.sin(a), 1.5])
        R, t = _look_at(c)
        if i in away:  # turned on its own axis until the object is out
            s = np.radians(75)
            R = np.array([[np.cos(s), 0, -np.sin(s)], [0, 1, 0], [np.sin(s), 0, np.cos(s)]]) @ R
            t = -R @ c
        name = f"f{i:03d}.jpg"
        q = X @ R.T + t
        uv = np.where(q[:, 2:] > 0.1, q[:, :2] / np.maximum(q[:, 2:], 0.1), -99) * [cam.focal_length_x, cam.focal_length_y] + [cam.principal_point_x, cam.principal_point_y]
        img = pycolmap.Image(name=name, keypoints=uv, camera_id=1, image_id=i + 1)
        rec.add_image_with_trivial_frame(img, pycolmap.Rigid3d(pycolmap.Rotation3d(R), t))
        mask = np.zeros((H, W), np.uint8)
        for p in uv[300:] if i in away else uv[:300]:
            if abs(p[0]) < 5000 and abs(p[1]) < 5000:
                cv2.circle(mask, (int(p[0]), int(p[1])), 8, 255, -1)
        cv2.imwrite(str(ws.masks / f"{name}.png"), mask)
        cv2.imwrite(str(ws.frames / name), mask)
    for k, x in enumerate(X):
        track = pycolmap.Track()
        for i in range(len(angles)):
            track.add_element(i + 1, k)
        rec.add_point3D(x, track, np.zeros(3, np.uint8))
    ws.sparse.mkdir(parents=True)
    rec.write(ws.sparse)
    n = len(angles)
    ws.record("frames", {"keyframes": n, "samples": 10 * n, "segments": n, "blur_rejected": 0, "total_motion_widths": 0.2 * n})
    ws.record("sfm", {"registered": n, "camera_path": {}})
    return ws


def test_the_object_and_the_side_it_was_filmed_from_are_found_among_other_things(tmp_path):
    angles = np.linspace(90, 390, 60)
    away = set(range(20, 40))
    m = capture.measure(workspace(tmp_path, angles, away))
    assert m["object"] == "masks" and m["placed"] == 60
    assert {c["k"] for c in m["cams"] if not c["seen"]} == away
    turned = np.array([c["a"] for c in m["cams"]])
    assert np.allclose((turned - (angles - 90) + 180) % 360 - 180, 0, atol=3)  # and in the right direction, seen from above
    assert np.allclose([c["r"] for c in m["cams"]], 1, atol=0.05)
    assert capture.widest_gap(c["a"] for c in m["cams"] if c["seen"])[0] == pytest.approx(21 * 300 / 59, abs=3)


def test_judge_waits_for_the_cameras_unless_there_is_nothing_to_place(tmp_path):
    ws = workspace(tmp_path, np.linspace(0, 354, 60))
    assert capture.judge(ws, "frames") is None and capture.judge(ws, "mask") is None
    v = capture.judge(ws, "sfm", AROUND)
    assert v["verdict"] == "good" and len(v["cams"]) == 60 and v["made"]
    json.dumps(v)  # it is stored and sent as it is
    few = Workspace(tmp_path / "few")
    few.record("frames", {"keyframes": 4, "samples": 30})
    assert capture.judge(few, "frames")["reason"] == "few-pictures"


def test_cameras_without_masks_or_points_are_never_blamed_on_the_object(tmp_path):
    ws = Workspace(tmp_path / "w")
    ws.frames.mkdir()
    rec = _orbit_reconstruction(30)
    for i in rec.images.values():
        (ws.frames / i.name).write_bytes(b"x")
    ws.sparse.mkdir(parents=True)
    rec.write(ws.sparse)
    ws.record("frames", {"keyframes": 30, "samples": 300})
    ws.record("sfm", {"registered": 30})
    v = capture.judge(ws, "sfm")
    assert v["verdict"] == "good" and v["object"] == "axes" and v["cams"] == []


@pytest.mark.parametrize("m, check, offered", [
    (measured([], n=140), AROUND, True), (measured([], n=140), None, True),
    (measured(arc(5)), AROUND, True), (measured(path={"collapsed": True}), None, True),
    (measured([], n=140), TURN, False),                                    # it was checked so already
    (measured(path={"collapsed": True}, masked=False), TURN, True),        # said too late: the cameras were being placed
    (measured(path={"collapsed": True}, masked=True), TURN, False),
    (measured(arc(30, 24), n=150, motion=0.17), AROUND, False), (measured(), None, False), (measured(arc(140)), None, False),
])
def test_an_object_that_turned_is_asked_about(m, check, offered):
    """Filmed with a still camera, the background says that nothing moved: the same as a capture that failed."""
    assert capture.decide(m, check)["turned"] is offered
