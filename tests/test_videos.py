"""More than one video in a scan (#74): keyframes that know which one they came from, a video that joins, one that does not,
and taking one out. The stages are small stand-ins that write what the real ones do; whether real videos join is in
docs/pipeline.md."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from motiongrammetry import cli
from motiongrammetry.checks import apart_diag
from motiongrammetry.diagnostics import EXIT_CRASH, EXIT_GATE
from motiongrammetry.frames import by_video, extract_keyframes, extract_videos, per_video, video_of
from motiongrammetry.sfm import _pairs_across, bent
from motiongrammetry.web.server import App, Job
from motiongrammetry.web.videos import JOINING, SWAP
from motiongrammetry.workspace import Workspace
from test_capture_run import WHO, stages, verdict  # noqa: F401  (stages: the fixture)
from test_upload_pieces import ask, put, start, state, until, video
from test_web import call, server  # noqa: F401  (server: the fixture)

ALL = ["frames", "mask", "sfm", "mvs", "clean", "texture"]
STAGE = """
import json, sys, time
from pathlib import Path
from motiongrammetry.frames import by_video, per_video, summed
from motiongrammetry.workspace import Workspace
stage, root, scan, videos, how = sys.argv[1], sys.argv[2], sys.argv[3], json.loads(sys.argv[4]), json.loads(sys.argv[5])
t, ws = time.time(), Workspace(root)
while (Path(scan) / ("hold-" + stage)).exists():
    time.sleep(0.02)
if how.get("fails") == stage:
    sys.exit(how["rc"])
write = lambda p, x: (p.parent.mkdir(parents=True, exist_ok=True), p.unlink(missing_ok=True), p.write_text(x))
if stage == "frames":
    old, videos = {p["number"]: p for p in per_video(ws.load_manifest().get("frames"))}, videos if isinstance(videos, dict) else {"1": videos}
    for n, v in videos.items():
        for i in range(4 if v else 0):
            write(ws.frames / (("frame" if n == "1" else "video%02d" % int(n)) + "_%05d.jpg" % i), Path(v).name)
    ws.record("frames", summed([{"number": int(n), "video": v, "keyframes": 4} if v else old[int(n)] for n, v in videos.items()]))
if stage == "mask":
    for p in ws.frame_paths():
        if "--keep" not in sys.argv or not ws.mask_for(p.name).exists():
            write(ws.mask_for(p.name), "mask of " + p.read_text())
    ws.record("mask", {"frames": len(ws.frame_paths())})
if stage == "sfm":
    many = by_video([p.name for p in ws.frame_paths()])
    write(ws.sparse / "images.bin", " ".join(map(str, many)))
    write(ws.dense / "sparse" / "cameras.bin", "dense")
    r = {"registered": how.get("placed", 4 * len(many)), "frames": 4 * len(many)}
    if len(many) > 1:
        r["videos"] = [{"number": n, "frames": 4, "registered": 4, "links": 20, "agree": how.get("agree", 19)} for n in many]
    ws.record("sfm", r)
ws.stamp(stage)
write(ws.root / "logs" / (stage + "-x.log"), "log of " + stage)
ws.append_history({"stage": stage, "status": "ok", "diagnostics": [], "started": t, "log": stage + "-x.log"})
sys.exit(how.get("rc", 0) if stage == "sfm" else 0)
"""


@pytest.fixture()
def scan(server, stages, monkeypatch):  # noqa: F811
    """A scan made from one video, up to its cameras: (its address, the app, its folder, what the next stages do)."""
    base, app = server
    how: dict = {}
    monkeypatch.setattr(Job, "_cmd", lambda self, stage: [sys.executable, "-c", STAGE, stage, str(self.work.root), str(self.ws.root), json.dumps(self.video),
                                                          json.dumps(how), *(["--keep"] if self.joining else [])])
    call(base + "/api/workspaces", "POST", {"name": "s"})
    send(base, "one.mp4", then={"stages": ALL[:3], "options": {}})
    done(app)
    return base, app, app.ws("s"), how


def send(base, name, **more):
    data = video(seed=name)
    code, up = start(base, "s", name, data, **more)
    assert code == 200, up
    assert put(base, "s", up["key"], 0, data)[1]["done"]


def done(app, name="s"):
    until(lambda: name in app.jobs and app.jobs[name].status != "running" and app.jobs[name].ended, 60)
    return app.jobs[name]


THEN = {"stages": ALL, "options": {}, "check": WHO}


def everything(ws):
    """Every file of the scan that a run could change, with what is in it."""
    return {str(p.relative_to(ws.root)): p.read_bytes() for d in ("frames", "masks", "colmap", "dense", ".stamps") for p in (ws.root / d).rglob("*") if p.is_file()} | {
        "manifest": ws.load_manifest()}


# ---------------------------------------------------------------- keyframes
def film(path, frames=60, seed=0):
    noise = cv2.GaussianBlur(np.random.default_rng(seed).integers(0, 255, (240, 900, 3), dtype=np.uint8), (5, 5), 0)
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (320, 240))
    for i in range(frames):
        out.write(noise[:, i * 5:i * 5 + 320])
    out.release()
    return path


def test_keyframes_know_which_video_they_are_from(tmp_path):
    a, b, out = film(tmp_path / "a.mp4"), film(tmp_path / "b.mp4", seed=1), tmp_path / "frames"
    alone = extract_keyframes(a, out, 12, 30, 640)
    one = {p.name: p.read_bytes() for p in out.glob("*.jpg")}
    info = extract_videos({1: None, 2: b}, out, alone, 12, 30, 640, 0.35)
    names = sorted(p.name for p in out.glob("*.jpg"))
    assert {n: (out / n).read_bytes() for n in one} == one  # untouched
    many = by_video(names)
    assert list(many) == [1, 2] and {video_of(n) for n in many[2]} == {2} and all(n.startswith("video02_") for n in many[2])
    assert info["keyframes"] == len(names) and [v["keyframes"] for v in info["videos"]] == [len(many[1]), len(many[2])]
    assert per_video(alone)[0]["keyframes"] == len(one)
    back = extract_videos({1: None}, out, info, 12, 30, 640, 0.35)  # the second one taken out
    assert sorted(p.name for p in out.glob("*.jpg")) == sorted(one) and "videos" not in back and back["keyframes"] == alone["keyframes"]


def test_the_command_line_adds_a_video_as_the_web_app_does(tmp_path):
    a, b, c = film(tmp_path / "a.mp4"), film(tmp_path / "b.mp4", seed=1), film(tmp_path / "c.mp4", seed=2)
    ws, o = Workspace(tmp_path / "w"), ["--num", "12"]
    many = lambda: {n: len(x) for n, x in by_video([p.name for p in ws.frame_paths()]).items()}  # noqa: E731
    assert cli.main(["frames", str(b), str(ws.root), "--add", *o]) != 0  # there is nothing to add it to
    cli.main(["frames", str(a), str(ws.root), *o])
    first = many()[1]
    cli.main(["frames", str(b), str(ws.root), "--add", *o])
    assert many().keys() == {1, 2}
    job = Job.__new__(Job)  # the command of the run that joins a video
    job.ws, job.work, job.video, job.options = Workspace(tmp_path / "scan"), ws, {1: None, 2: None, 3: str(c)}, {"num": 12}
    subprocess.run(job._cmd("frames"), check=True, capture_output=True)
    assert many().keys() == {1, 2, 3} and many()[1] == first and "--keep" in job._cmd("mask") and "--keep" not in job._cmd("sfm")


def test_the_pictures_of_two_videos_are_compared_all_across_both():
    a, b = [f"frame_{i:05d}.jpg" for i in range(60)], [f"video02_{i:05d}.jpg" for i in range(40)]
    pairs = _pairs_across({1: a, 2: b})
    assert all(video_of(x) != video_of(y) for x, y in pairs)
    assert max(int(x[-9:-4]) for x, _ in pairs) > 50 and max(int(y[-9:-4]) for _, y in pairs) > 30
    assert len(pairs) < len(a) * len(b) / 8


@pytest.mark.parametrize("second, joins", [({"registered": 30, "links": 20, "agree": 18}, True), ({"registered": 8, "links": 20, "agree": 18}, False),
                                           ({"registered": 30, "links": 20, "agree": 8}, False), ({"registered": 30, "links": 2, "agree": 2}, False),
                                           ({"registered": 30, "links": 20, "agree": 18, "bent": 0.5}, False)])
def test_a_video_joins_when_its_pictures_are_placed_and_its_ties_agree(second, joins):
    first = {"number": 1, "frames": 60, "registered": 60, "links": 20, "agree": 18}
    d = apart_diag({"videos": [first, {"number": 2, "frames": 30, **second}]})
    assert (d is None) == joins and (joins or d.code == "video-apart")
    assert apart_diag({"registered": 1, "frames": 60}) is None  # a scan with one video


def test_cameras_that_an_added_video_pushed_out_of_place_are_noticed():
    ring = {f"frame_{i:05d}.jpg": np.array([3 * np.cos(i / 10), 3 * np.sin(i / 10), 0.1 * np.sin(i)]) for i in range(60)}
    same = {k: 2 * c[[1, 0, 2]] * [1, -1, 1] + 5 for k, c in ring.items()}  # another gauge: turned, scaled and moved
    broken = {k: c + (i > 20) * np.array([0, 3, 1.0]) for i, (k, c) in enumerate(same.items())}
    assert bent(ring, same) < 1e-6 and bent(ring, broken) > 0.1
    assert bent({k: ring[k] for k in list(ring)[:3]}, same) is None


# ---------------------------------------------------------------- adding one
def test_a_video_that_joins_becomes_part_of_the_scan_and_the_run_goes_on(scan):
    base, app, ws, how = scan
    before = everything(ws)
    send(base, "two.mp4", add=True, then=THEN)
    job = done(app)
    assert job.status == "done" and [s for s in ALL if job.info[s]["status"] in ("done", "warning")] == ALL
    names = [p.name for p in ws.frame_paths()]
    assert {n: len(x) for n, x in by_video(names).items()} == {1: 4, 2: 4} and all(ws.mask_for(n).is_file() for n in names)
    assert all(everything(ws)[k] == v for k, v in before.items() if k.startswith(("frames/", "masks/")))
    assert (ws.sparse / "images.bin").read_text() == "1 2" and not (ws.root / ".ui" / JOINING).exists()
    assert not set(ws.stale_stages()) & set(ALL)
    vs = state(base, "s")["videos"]
    assert [(v["number"], v["pictures"], v["state"]) for v in vs] == [(1, 4, "in"), (2, 4, "in")] and all(v["size"] for v in vs)
    assert state(base, "s")["capture"]["verdict"] == "good"  # judged again, over both
    assert [h["stage"] for h in ws.history()] == ALL[:3] + ALL and state(base, "s")["meta"]["video"].endswith("one.mp4")


@pytest.mark.parametrize("what", [{"agree": 5}, {"placed": 2, "agree": 5}, {"rc": EXIT_GATE}])
def test_one_that_does_not_join_leaves_the_scan_as_it_was(scan, what):
    base, app, ws, how = scan
    before, verdict_ = everything(ws), app.capture(ws)
    how.update(what)
    send(base, "two.mp4", add=True, then=THEN)
    job = done(app)
    assert job.status == "paused" and job.paused == {"stage": "sfm", "codes": ["video-apart"], "skipped": ALL[3:]} and job.failure is None
    assert job.info["sfm"]["diagnostics"][0]["code"] == "video-apart"
    assert everything(ws) == before and app.capture(ws) == verdict_ and [h["stage"] for h in ws.history()] == ALL[:3]
    assert [v["state"] for v in state(base, "s")["videos"]] == ["in", "apart"] and not (ws.root / ".ui" / JOINING).exists()
    again = App(app.root)  # and the app started again
    assert again.videos.waiting(ws)["state"] == "apart"
    how.clear()  # filmed again: it takes the place of the one that did not join
    old = app.videos.file(ws, app.videos.waiting(ws))
    send(base, "three.mp4", add=True, then=THEN)
    assert done(app).status == "done" and not old.exists()
    assert [(v["name"], v["state"]) for v in state(base, "s")["videos"]][1:] == [("three.mp4", "in")]


def test_a_run_that_fails_or_is_stopped_leaves_the_scan_and_the_video(scan):
    base, app, ws, how = scan
    before = everything(ws)
    how.update(fails="mask", rc=EXIT_CRASH)
    send(base, "two.mp4", add=True, then=THEN)
    assert done(app).status == "failed" and everything(ws) == before
    assert state(base, "s")["videos"][1]["state"] == "new"
    how.clear()
    (ws.root / "hold-sfm").touch()
    assert call(base + "/api/workspaces/s/run", "POST", {"stages": ALL, "options": {}, "join": True})[0] == 200
    until(lambda: app.jobs["s"].current == "sfm", 30)
    assert call(base + "/api/workspaces/s/job")[1]["joining"] is True and everything(ws) == before
    assert call(base + "/api/workspaces/s/video/take-out", "POST", {"number": 2})[0] == 400  # while it runs
    app.jobs["s"].cancel()
    assert done(app).status == "cancelled" and everything(ws) == before
    (ws.root / "hold-sfm").unlink()
    assert call(base + "/api/workspaces/s/run", "POST", {"stages": ALL[:3], "options": {}, "join": True})[0] == 200
    assert done(app).status == "done" and len(ws.frame_paths()) == 8


def test_it_needs_the_cameras_of_the_first_video(server):  # noqa: F811
    base, app = server
    call(base + "/api/workspaces", "POST", {"name": "s"})
    assert call(base + "/api/workspaces/s/upload", "POST", ask("two.mp4", video(), add=True))[0] == 400
    assert call(base + "/api/workspaces/s/run", "POST", {"stages": ALL[:3], "options": {}, "join": True})[0] == 400


@pytest.mark.parametrize("killed_after", range(6))
def test_an_app_killed_while_it_takes_over_the_result_finishes_it_on_the_next_start(scan, monkeypatch, killed_after):
    base, app, ws, how = scan
    real, left = Path.replace, [killed_after]

    def replace(self, to):
        if JOINING in str(self) or "old" in str(to):
            if (ws.root / ".ui" / JOINING / SWAP).exists():
                if not left[0]:
                    raise KeyboardInterrupt
                left[0] -= 1
        return real(self, to)

    send(base, "two.mp4", add=True)
    work, videos = app.videos.begin(ws)
    for s in ALL[:3]:
        assert subprocess.run([sys.executable, "-c", STAGE, s, str(work.root), str(ws.root), json.dumps(videos), "{}", "--keep"]).returncode == 0
    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(KeyboardInterrupt):
        app.videos.commit(ws, work)
    monkeypatch.setattr(Path, "replace", real)
    again = App(app.root)
    again.videos.recover_all()
    assert len(ws.frame_paths()) == 8 and (ws.sparse / "images.bin").read_text() == "1 2" and (ws.dense / "sparse" / "cameras.bin").is_file()
    assert not (ws.root / ".ui" / JOINING).exists() and [e["state"] for e in again.videos.added(ws)] == ["in"]
    assert [h["stage"] for h in ws.history()] == ALL[:3] * 2 and not set(ws.stale_stages()) & set(ALL[:3])


def test_what_a_killed_run_left_is_cleared_on_the_next_start(scan):
    base, app, ws, how = scan
    before = everything(ws)
    send(base, "two.mp4", add=True)
    work, _ = app.videos.begin(ws)
    (work.frames / "video02_00000.jpg").write_text("half")
    app.videos.recover_all()
    assert work.root.is_dir()  # it may be at work: another app can have the same folder
    for p in [work.root, *work.root.rglob("*")]:
        os.utime(p, (time.time() - 9999,) * 2, follow_symlinks=False)
    app.videos.recover_all()
    assert not work.root.exists() and everything(ws)["manifest"] == before["manifest"] and app.videos.waiting(ws)["state"] == "new"


# ---------------------------------------------------------------- the ones there are
def test_an_added_video_is_taken_out_again(scan):
    base, app, ws, how = scan
    first = {k: v for k, v in everything(ws).items() if k.startswith(("frames/", "masks/"))}
    made = ws.load_manifest()["frames"]
    send(base, "two.mp4", add=True, then=THEN)
    done(app)
    path = app.videos.file(ws, app.videos.added(ws)[0])
    for p in (ws.root / ".stamps").iterdir():  # made a while ago
        os.utime(p, (time.time() - 60,) * 2)
    assert call(base + "/api/workspaces/s/video/take-out", "POST", {"number": 1})[0] == 400  # the first one is replaced, not taken out
    assert call(base + "/api/workspaces/s/video/take-out", "POST", {"number": 2})[0] == 200
    assert not path.exists() and {k: v for k, v in everything(ws).items() if k.startswith(("frames/", "masks/"))} == first
    assert ws.load_manifest()["frames"] == made and state(base, "s")["capture"] is None
    assert "sfm" in ws.stale_stages() and not {"frames", "mask"} & set(ws.stale_stages())
    assert len(state(base, "s")["videos"]) == 1
    assert call(base + "/api/workspaces/s/video/take-out", "POST", {"number": 2})[0] == 400


def test_removing_the_stored_videos_keeps_the_pictures_of_all_of_them(scan):
    base, app, ws, how = scan
    send(base, "two.mp4", add=True, then=THEN)
    done(app)
    info = call(base + "/api/workspaces/s/size")[1]["video"]
    assert info["names"] == ["one.mp4", "two.mp4"] and info["bytes"] == sum(v["size"] for v in state(base, "s")["videos"])
    assert call(base + "/api/workspaces/s/video/remove", "POST", {"video": info["name"]})[0] == 200
    vs = state(base, "s")["videos"]
    assert [(v["name"], v["size"], v["gone"], v["pictures"]) for v in vs] == [("one.mp4", None, True, 4), ("two.mp4", None, True, 4)]
    assert len(ws.frame_paths()) == 8 and not list((ws.root / ".ui").glob("*.mp4"))
    send(base, "three.mp4", add=True, then=THEN)  # another can still be added
    assert done(app).status == "done" and sorted(by_video([p.name for p in ws.frame_paths()])) == [1, 2, 3]


def test_making_the_keyframes_again_keeps_those_whose_video_is_gone(scan):
    base, app, ws, how = scan
    send(base, "two.mp4", add=True, then=THEN)
    done(app)
    app.videos.file(ws, app.videos.added(ws)[0]).unlink()
    assert call(base + "/api/workspaces/s/run", "POST", {"stages": ["frames"], "options": {}})[0] == 200
    job = done(app)
    assert job.video == {1: state(base, "s")["meta"]["video"], 2: None} and len(ws.frame_paths()) == 8


def test_another_first_video_starts_over(scan):
    base, app, ws, how = scan
    send(base, "two.mp4", add=True, then=THEN)
    done(app)
    old = app.videos.file(ws, app.videos.added(ws)[0])
    send(base, "new.mp4", replace=True)
    assert not old.exists() and [v["name"] for v in state(base, "s")["videos"]] == ["new.mp4"]


def test_a_copy_has_the_added_videos_too(scan):
    base, app, ws, how = scan
    send(base, "two.mp4", add=True, then=THEN)
    done(app)
    assert call(base + "/api/workspaces/s/duplicate", "POST", {"name": "copy"})[0] == 201
    copy = app.ws("copy")
    assert [v["name"] for v in state(base, "copy")["videos"]] == ["one.mp4", "two.mp4"] and len(copy.frame_paths()) == 8
    mine = app.videos.file(copy, app.videos.added(copy)[0])
    assert call(base + "/api/workspaces/s/delete", "POST", {"confirm": "s"})[0] == 200
    assert mine.is_file()


def test_a_scan_with_one_video_has_nothing_new_on_disk(scan):
    base, app, ws, how = scan
    assert "added" not in json.loads((ws.root / ".ui" / "meta.json").read_text()) and "videos" not in ws.load_manifest()["frames"]
    assert app.jobs["s"].video == state(base, "s")["meta"]["video"] and app.jobs["s"].join is None
