"""The capture check on the server (#73): it decides whether a run goes on, whatever became of the page. The rules
of the verdicts are in test_capture.py."""

import json
import sys
import time

import pytest

from motiongrammetry.diagnostics import EXIT_CRASH, EXIT_GATE
from motiongrammetry.web import server as web_server
from motiongrammetry.web.server import App, Job, save_capture
from motiongrammetry.workspace import Workspace
from test_upload_pieces import ask, put, start, state, until, video
from test_web import call, server  # noqa: F401  (server: the fixture)

ALL = ["frames", "mask", "sfm", "mvs", "clean", "texture"]
WHO = {"subject": "object", "coverage": "around"}
STAGE = """
import json, sys, time
from motiongrammetry.workspace import Workspace
stage, root, rc, options = sys.argv[1], sys.argv[2], int(sys.argv[3]), json.loads(sys.argv[4])
diags = [{"level": "warning", "code": "camera-path-jump", "message": "m", "hint": ""}] if stage == "sfm" else []
Workspace(root).append_history({"stage": stage, "status": "ok", "diagnostics": diags, "started": time.time(), "options": options})
while (Workspace(root).root / ("hold-" + stage)).exists():
    time.sleep(0.02)
sys.exit(rc)
"""


def verdict(kind, reason=None, **more):
    return {"verdict": kind, "reason": reason or kind, "title": "T", "text": "t", "card": "c", "tip": "", "gap": None, "cams": [],
            "buildable": True, "pictures": True, "made": time.time(), **more}


@pytest.fixture()
def stages(monkeypatch):
    """Stages that only say that they ran, and a verdict of our choice: {"says": kind, "rc": {stage: exit code}}."""
    set_ = {"says": "good", "rc": {}, "asked": []}

    def judge(ws, stage, check):
        set_["asked"].append((stage, check))
        if isinstance(set_["says"], Exception):
            raise set_["says"]
        return verdict(set_["says"]) if stage == "sfm" else None

    monkeypatch.setattr(web_server.capture, "judge", judge)
    monkeypatch.setattr(Job, "_cmd", lambda self, stage: [sys.executable, "-c", STAGE, stage, str(self.ws.root), str(set_["rc"].get(stage, 0)),
                                                          json.dumps(self.options)])
    return set_


def ran(ws):
    return [h["stage"] for h in ws.history()]


@pytest.mark.parametrize("says, status, did", [("good", "done", ALL), ("gap", "paused", ALL[:3]), ("again", "paused", ALL[:3])])
def test_only_a_good_capture_goes_on_by_itself(tmp_path, stages, says, status, did):
    stages["says"] = says
    ws = Workspace(tmp_path / "w")
    job = Job(ws, ALL, {}, None, ["camera-path-jump"], WHO)  # its verdict replaces the warnings that an assisted run stops on
    job.thread.join(60)
    snap = job.snapshot(0)
    assert (snap["status"], ran(ws)) == (status, did)
    assert snap["capture"]["verdict"] == says and snap["checking"] is False
    assert ("sfm", WHO) in stages["asked"]
    if says != "good":
        assert snap["paused"] == {"stage": "sfm", "codes": [says], "skipped": ALL[3:]} and snap["failure"] is None


def test_a_run_without_the_check_is_as_before(tmp_path, stages):
    ws = Workspace(tmp_path / "w")
    job = Job(ws, ALL, {}, None, ["camera-path-jump"])
    job.thread.join(60)
    snap = job.snapshot(0)
    assert (snap["status"], snap["paused"]["codes"], snap["capture"], stages["asked"]) == ("paused", ["camera-path-jump"], None, [])


def test_a_check_that_breaks_never_ends_a_run(tmp_path, stages):
    stages["says"] = ZeroDivisionError("x")
    ws = Workspace(tmp_path / "w")
    job = Job(ws, ["sfm", "mvs"], {}, None, None, WHO)
    job.thread.join(60)
    assert job.status == "done" and any("capture check: failed" in x for x in job.lines)


@pytest.mark.parametrize("rc, kind", [(EXIT_GATE, "again"), (EXIT_CRASH, None)])
def test_cameras_that_failed_their_own_check_are_a_verdict_and_a_crash_is_not(tmp_path, stages, rc, kind):
    stages.update(says="again", rc={"sfm": rc})
    ws = Workspace(tmp_path / "w")
    job = Job(ws, ALL, {}, None, None, WHO)
    job.thread.join(60)
    assert job.status == "failed" and (job.capture or {}).get("verdict") == kind


# ---------------------------------------------------------------- what the pages are told
def _scan(server, name="s"):
    base, app = server
    call(base + "/api/workspaces", "POST", {"name": name})
    return base, app, app.ws(name)


def listed(base, name="s"):
    return next(w for w in call(base + "/api/workspaces")[1] if w["name"] == name)


def test_the_verdict_is_there_on_return_and_after_a_restart_until_you_choose(server, stages):
    base, app, ws = _scan(server)
    stages["says"] = "gap"
    assert call(base + "/api/workspaces/s/run", "POST", {"stages": ALL[1:], "options": {}, "check": WHO})[0] == 200
    until(lambda: app.jobs["s"].status != "running", 30)
    assert state(base, "s")["capture"]["verdict"] == "gap"
    assert listed(base)["capture"] == {"verdict": "gap", "card": "c", "choice": None}
    again = App(app.root)  # the app restarted: no job any more
    assert again.capture(ws)["verdict"] == "gap"
    assert call(base + "/api/workspaces/s/run", "POST", {"stages": ALL[3:], "options": {}})[0] == 200  # Build it anyway
    until(lambda: app.jobs["s"].status != "running", 30)
    assert app.jobs["s"].status == "done" and state(base, "s")["capture"]["choice"] == "build"


def test_a_verdict_lapses_with_another_video_or_other_cameras(server):
    base, app, ws = _scan(server)
    save_capture(ws, verdict("gap"))
    assert state(base, "s")["capture"]
    ws.append_history({"stage": "mvs", "status": "ok", "started": time.time() + 1})
    assert state(base, "s")["capture"]
    ws.append_history({"stage": "sfm", "status": "ok", "started": time.time() + 1})
    assert state(base, "s")["capture"] is None and listed(base)["capture"] is None
    ws2 = _scan(server, "t")[2]
    ws2.frames.mkdir()
    (ws2.frames / "a.jpg").write_bytes(b"x")
    ws2.stamp("frames")
    save_capture(ws2, verdict("again", made=time.time() + 9))
    assert state(base, "t")["capture"]
    app.set_meta(ws2, video=".ui/v.mp4")
    (ws2.root / ".ui" / "v.mp4").write_bytes(b"v")
    later = time.time() + 5
    import os

    os.utime(ws2.root / ".ui" / "v.mp4", (later, later))
    assert state(base, "t")["capture"] is None


# ---------------------------------------------------------------- started by the end of the upload
THEN = {"stages": ALL, "options": {"num": 90}, "check": WHO}


def test_the_run_starts_when_the_video_is_there_with_nobody_watching(server, stages):
    base, app, ws = _scan(server)
    data = video()
    _, up = start(base, "s", "clip.mp4", data, then=THEN)
    put(base, "s", up["key"], 0, data[:400_000])
    assert "s" not in app.jobs
    put(base, "s", up["key"], 400_000, data[400_000:])  # the last request there is
    until(lambda: "s" in app.jobs and app.jobs["s"].status != "running", 60)
    assert app.jobs["s"].status == "done" and ran(ws) == ALL
    assert ws.history()[0]["options"] == {"num": 90}


def test_without_a_run_to_start_an_upload_ends_as_before(server, stages):
    base, app, _ = _scan(server)
    data = video()
    _, up = start(base, "s", "clip.mp4", data)
    assert put(base, "s", up["key"], 0, data)[1]["done"] and "s" not in app.jobs


def test_continuing_from_a_page_that_asks_for_no_run_keeps_the_one_asked_for(server, stages):
    base, app, ws = _scan(server)
    data = video()
    _, up = start(base, "s", "clip.mp4", data, then=THEN)
    put(base, "s", up["key"], 0, data[:300_000])
    _, up = start(base, "s", "clip.mp4", data)  # e.g. on the computer
    put(base, "s", up["key"], up["offset"], data[up["offset"]:])
    until(lambda: "s" in app.jobs and app.jobs["s"].status != "running", 60)
    assert ran(ws) == ALL


def test_answers_given_during_the_upload_and_the_check_are_used_from_there_on(server, stages):
    base, app, ws = _scan(server)
    url = base + "/api/workspaces/s/answers"
    assert call(url, "POST", {"options": {}, "check": WHO}) == (200, {"used": None})  # nothing to use them
    data = video()
    _, up = start(base, "s", "clip.mp4", data, then=THEN)
    assert call(url, "POST", {"options": {"num": 80}, "check": WHO})[1] == {"used": "upload"}
    (ws.root / "hold-frames").touch()
    put(base, "s", up["key"], 0, data)
    until(lambda: ran(ws) == ["frames"], 30)
    side = {"subject": "person", "coverage": "partial"}
    assert call(url, "POST", {"options": {"mask_model": "person"}, "check": side})[1] == {"used": "run"}
    (ws.root / "hold-frames").unlink()
    until(lambda: app.jobs["s"].status != "running", 60)
    assert [h["options"] for h in ws.history()[:2]] == [{"num": 80}, {"mask_model": "person"}]
    assert ("sfm", side) in stages["asked"]


@pytest.mark.parametrize("then", ["x", {"stages": []}, {"stages": ["rm"]}, {"stages": ALL, "options": {"num": "many"}},
                                  {"stages": ALL, "check": {"coverage": "half"}}, {"stages": ALL, "check": "around"}])
def test_a_run_that_could_not_be_is_refused_before_anything_is_sent(server, then):
    base, app, _ = _scan(server)
    assert call(base + "/api/workspaces/s/upload", "POST", ask("clip.mp4", video(), then=then))[0] == 400
    assert state(base, "s")["upload"] is None
    if isinstance(then, dict) and then.get("stages") == ALL:
        body = {"stages": ["sfm"], "options": then.get("options", {}), "check": then.get("check")}
        assert call(base + "/api/workspaces/s/run", "POST", body)[0] == 400
