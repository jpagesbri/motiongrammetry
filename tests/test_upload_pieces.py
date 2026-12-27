"""A video sent in pieces (#70): whatever happens on the way, the scan's video is the file that was sent or the
one it had before, and what is removed is only an upload's own pieces or the video you were shown."""

import base64
import errno
import hashlib
import http.client
import json
import os
import random
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from motiongrammetry.web import server as web_server
from motiongrammetry.web import uploads
from motiongrammetry.web.server import App
from motiongrammetry.workspace import Workspace
from test_web import _old_duplicate, _stored, _with_video, call, server  # noqa: F401  (server: the fixture)

DAY = 86400


def video(n=1_000_000, seed=1):
    return random.Random(seed).randbytes(n)


def ask(name, data, key=None, **more):
    """What the page says about the file it wants to send (static/upload.js)."""
    sample = b"".join(data[a:b] for a, b in uploads.sample_spans(len(data)))
    return {"key": key or os.urandom(16).hex(), "name": name, "size": len(data), "sample": base64.b64encode(sample).decode(), **more}


def start(base, scan, name, data, **more):
    what = ask(name, data, **more)
    status, body = call(f"{base}/api/workspaces/{scan}/upload", "POST", what)
    return status, {**body, "key": what["key"]}


def put(base, scan, key, offset, data):
    req = urllib.request.Request(f"{base}/api/workspaces/{scan}/upload?key={key}&offset={offset}", data=data, method="PUT")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def where(base, scan, key):
    return call(f"{base}/api/workspaces/{scan}/upload", "POST", {"key": key})


def state(base, scan):
    return call(f"{base}/api/workspaces/{scan}/state")[1]


def raw_put(base, scan, key, offset, length, body):
    """A piece whose body does not come whole: the socket, still open."""
    s = socket.create_connection(("127.0.0.1", int(base.rsplit(":", 1)[1])), timeout=10)
    s.sendall(f"PUT /api/workspaces/{scan}/upload?key={key}&offset={offset} HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: {length}\r\n\r\n".encode() + body)
    return s


def until(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else Path(data).read_bytes()).hexdigest()


def files(app, scan):
    return sorted(os.listdir(app.root / scan / ".ui"))


def new(base, name="s"):
    assert call(base + "/api/workspaces", "POST", {"name": name})[0] == 201


# ---------------------------------------------------------------- the pieces
def test_pieces_in_order_become_the_video_only_when_all_are_there(server):
    base, app = server
    data = video()
    status, r = call(base + "/api/workspaces", "POST", {"name": "s", "upload": ask("clip.mp4", data, key="k" * 20)})
    assert (status, r["offset"], r["done"]) == (201, 0, False)
    for a in range(0, len(data), 300_000):
        assert state(base, "s")["meta"].get("video") is None
        status, r = put(base, "s", "k" * 20, a, data[a:a + 300_000])
        assert (status, r["offset"], r["done"]) == (200, min(len(data), a + 300_000), a + 300_000 >= len(data))
    s = state(base, "s")
    assert sha(s["meta"]["video"]) == sha(data) and s["upload"] is None and files(app, "s") == ["clip.mp4", "meta.json"]
    # the answer to the last piece may be lost: asking again says that it is done
    assert where(base, "s", "k" * 20)[1]["done"]
    assert where(base, "s", "x" * 20)[0] == 404


def test_repeated_late_wrong_and_too_long_pieces_change_nothing(server):
    base, app = server
    data = video()
    new(base)
    key = start(base, "s", "clip.mp4", data)[1]["key"]
    assert put(base, "s", key, 0, data[:400_000])[0] == 200
    for offset, piece, status in [(0, data[:400_000], 409), (200_000, data[200_000:600_000], 409),  # repeated, late
                                  (500_000, data[500_000:600_000], 409),                             # a hole
                                  (400_000, data[400_000:] + b"more", 400), (400_000, b"", 400)]:
        got, body = put(base, "s", key, offset, piece)
        assert got == status, body
        if status == 409:
            assert (body["code"], body["offset"]) == ("offset", 400_000)
        assert (app.root / "s/.ui/upload.part").read_bytes() == data[:400_000]
    assert put(base, "s", key, 400_000, data[400_000:])[1]["done"]
    assert sha(state(base, "s")["meta"]["video"]) == sha(data)


@pytest.mark.parametrize("how", ["closed", "reset", "silent"])
def test_a_piece_cut_in_the_middle_is_kept_and_continued(server, how):
    base, app = server
    data, part = video(), app.root / "s/.ui/upload.part"
    new(base)
    key = start(base, "s", "clip.mp4", data)[1]["key"]
    s = raw_put(base, "s", key, 0, len(data), data[:300_000])
    until(lambda: part.exists() and part.stat().st_size == 300_000)
    assert state(base, "s")["upload"]["active"]
    if how == "reset":  # a phone that changes network
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    if how != "silent":  # silent: the computer doesn't know that nobody is there
        s.close()
        until(lambda: not state(base, "s")["upload"]["active"])
        assert not app.uploads.receiving
    assert where(base, "s", key)[1]["offset"] == 300_000
    if how == "silent":
        try:
            s.sendall(data[300_000:])  # what was still on its way comes after all: too late to count
        except OSError:
            pass
        s.close()
    assert part.stat().st_size == 300_000
    assert put(base, "s", key, 300_000, data[300_000:])[1]["done"]
    assert sha(state(base, "s")["meta"]["video"]) == sha(data)


def test_many_random_cuts_give_the_same_file(server):
    base, app = server
    data, rnd = video(6_000_000), random.Random(7)
    new(base)
    key = start(base, "s", "clip.mp4", data)[1]["key"]
    done, cuts = False, 0
    while not done:
        r = where(base, "s", key)[1]
        at = r["offset"]
        if cuts < 25:
            n = rnd.randrange(1, 400_000)
            s = raw_put(base, "s", key, at, len(data) - at, data[at:at + n])
            if rnd.random() < 0.5:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            if rnd.random() < 0.7:
                s.close()  # else it stays open while the next one starts
            cuts += 1
        else:
            # An open piece that only now gets its turn moves the offset on: refused, or cut off while it is being sent.
            # As the page does, ask again; the video at the end is what counts.
            try:
                status, r = put(base, "s", key, at, data[at:])
            except (urllib.error.URLError, ConnectionError):
                continue
            assert status == 200 or (status, r["code"]) == (409, "offset"), r
            done = status == 200 and r["done"]
    assert sha(state(base, "s")["meta"]["video"]) == sha(data)


# ---------------------------------------------------------------- the same video, or another
def test_the_same_video_chosen_again_continues_and_another_one_never_joins_it(server):
    base, app = server
    data, part = video(), app.root / "s/.ui/upload.part"
    new(base)
    key = start(base, "s", "clip.mp4", data)[1]["key"]
    put(base, "s", key, 0, data[:400_000])
    changed_later = data[:900_000] + video(100_000, seed=3)  # as big, the same beginning
    for name, other in [("other.mp4", data), ("clip.mp4", data + b"x"), ("clip.mp4", video(seed=2)), ("clip.mp4", changed_later)]:
        status, body = start(base, "s", name, other)
        assert (status, body["code"], body["upload"]["name"], body["upload"]["offset"]) == (409, "other", "clip.mp4", 400_000)
        assert "clip.mp4 (1 MB)" in body["error"]
    assert part.read_bytes() == data[:400_000]
    assert where(base, "s", key)[0] == 200  # the refused ones took nothing over
    status, r = start(base, "s", "clip.mp4", data)
    assert (status, r["offset"]) == (200, 400_000)
    assert put(base, "s", r["key"], 400_000, data[400_000:])[1]["done"]
    assert sha(state(base, "s")["meta"]["video"]) == sha(data)


def test_stored_pieces_that_are_not_the_videos_are_sent_again(server):
    base, app = server
    data, part = video(), app.root / "s/.ui/upload.part"
    new(base)
    key = start(base, "s", "clip.mp4", data)[1]["key"]
    put(base, "s", key, 0, data[:400_000])
    with open(part, "r+b") as f:  # the disk lost its beginning
        f.write(bytes(20_000))
    status, r = start(base, "s", "clip.mp4", data)
    assert (status, r["offset"]) == (200, 0)
    part.write_bytes(data + b"more")  # more than there can be
    assert where(base, "s", r["key"])[1]["offset"] == 0
    assert put(base, "s", r["key"], 0, data)[1]["done"] and sha(state(base, "s")["meta"]["video"]) == sha(data)


def test_another_video_instead_of_the_stopped_one_only_when_asked(server):
    base, app = server
    data, other = video(), video(seed=2)
    call(base + "/api/workspaces", "POST", {"name": "s", "upload": ask("clip.mp4", data, key="k" * 20)})
    put(base, "s", "k" * 20, 0, data[:400_000])
    id_ = state(base, "s")["upload"]["id"]
    assert start(base, "s", "b.mp4", other, instead="nonsense")[0] == 409
    status, r = start(base, "s", "b.mp4", other, instead=id_)
    assert (status, r["offset"]) == (200, 0)
    assert put(base, "s", "k" * 20, 400_000, data[400_000:])[1]["code"] == "taken"  # the page with the first one
    assert state(base, "s")["upload"]["only"]  # still a scan that was made for its upload
    assert put(base, "s", r["key"], 0, other)[1]["done"] and sha(state(base, "s")["meta"]["video"]) == sha(other)


# ---------------------------------------------------------------- two at once
def test_the_last_page_to_continue_has_the_upload_and_the_other_is_refused(server):
    base, app = server
    data, part = video(), app.root / "s/.ui/upload.part"
    new(base)
    one = start(base, "s", "clip.mp4", data)[1]["key"]
    s = raw_put(base, "s", one, 0, len(data), data[:200_000])
    until(lambda: part.exists() and part.stat().st_size == 200_000)
    status, r = start(base, "s", "clip.mp4", data)  # another tab, while the first is sending
    assert (status, r["offset"]) == (200, 200_000)
    try:
        s.sendall(data[200_000:])
    except OSError:
        pass
    s.close()
    assert part.stat().st_size == 200_000
    for status, body in (put(base, "s", one, 200_000, data[200_000:]), where(base, "s", one)):
        assert (status, body["code"]) == (409, "taken")
    assert put(base, "s", r["key"], 200_000, data[200_000:])[1]["done"]
    assert sha(state(base, "s")["meta"]["video"]) == sha(data)


def test_two_pages_fighting_over_an_upload_never_mix(server):
    base, app = server
    data = video(3_000_000)
    new(base)
    done, errors = threading.Event(), []

    def page(seed):
        rnd = random.Random(seed)
        try:
            while not done.is_set():
                status, r = start(base, "s", "clip.mp4", data, replace=False)
                if status == 409 and "already has a video" in r["error"]:
                    return done.set()
                key = r["key"]
                while status == 200 and not done.is_set():
                    at = r["offset"]
                    try:
                        status, r = put(base, "s", key, at, data[at:at + rnd.randrange(1, 120_000)])
                    except (urllib.error.URLError, ConnectionError, http.client.HTTPException):
                        status, r = where(base, "s", key)  # stopped in the middle by the other
                    if status == 200 and r["done"]:
                        done.set()
        except Exception as e:  # noqa: BLE001
            errors.append(e)
            done.set()
    pages = [threading.Thread(target=page, args=(i,)) for i in range(4)]
    [p.start() for p in pages]
    [p.join(60) for p in pages]
    assert not errors and not any(p.is_alive() for p in pages)
    assert sha(state(base, "s")["meta"]["video"]) == sha(data) and files(app, "s") == ["clip.mp4", "meta.json"]


def test_creating_a_scan_with_its_upload_twice_is_the_same_request(server):
    base, app = server
    data = video()
    body = {"name": "s", "upload": ask("clip.mp4", data)}
    assert call(base + "/api/workspaces", "POST", body)[0] == 201
    assert call(base + "/api/workspaces", "POST", body)[0] == 201  # the first answer was lost
    status, r = call(base + "/api/workspaces", "POST", {"name": "s", "upload": ask("clip.mp4", data)})
    assert status == 400 and "already exists" in r["error"]


# ---------------------------------------------------------------- the app stops
def test_an_upload_continues_after_the_app_is_killed_and_started_again(tmp_path):
    data, root = video(3_000_000), tmp_path / "root"
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"

    def app():
        p = subprocess.Popen([sys.executable, "-m", "motiongrammetry.cli", "ui", "--root", str(root), "--port", str(port)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        def up():
            assert p.poll() is None, "mg ui did not start"
            try:
                return urllib.request.urlopen(base + "/api/workspaces", timeout=5).status == 200
            except OSError:
                return False
        until(up, 60)
        return p
    p = app()
    try:
        call(base + "/api/workspaces", "POST", {"name": "s", "upload": ask("clip.mp4", data, key="k" * 20)})
        s = raw_put(base, "s", "k" * 20, 0, len(data), data[:1_234_567])
        until(lambda: (root / "s/.ui/upload.part").exists() and (root / "s/.ui/upload.part").stat().st_size == 1_234_567)
        p.send_signal(signal.SIGKILL)
        p.wait()
        s.close()
        p = app()
        up = state(base, "s")["upload"]
        assert (up["offset"], up["active"]) == (1_234_567, False)
        assert where(base, "s", "k" * 20)[1]["offset"] == 1_234_567  # the page that was sending goes on
        assert put(base, "s", "k" * 20, 1_234_567, data[1_234_567:])[1]["done"]
        assert sha(root / "s/.ui/clip.mp4") == sha(data)
    finally:
        p.kill()
        p.wait()


@pytest.mark.parametrize("when", ["renamed", "meta written"])
def test_the_app_can_stop_at_any_point_of_finishing(server, when):
    base, app = server
    src = _with_video(app)
    data = video()
    key = start(base, "orig", "new.mp4", data, replace=True)[1]["key"]
    ui = src.root / ".ui"
    up = json.loads((ui / "upload.json").read_text())
    (ui / "upload.json").write_text(json.dumps(up | {"into": "new.mp4"}))
    (ui / "new.mp4").write_bytes(data)
    if when == "meta written":
        app.set_meta(src, video=".ui/new.mp4", uploaded=key)
        assert state(base, "orig")["upload"] is None
    else:
        s = state(base, "orig")
        assert s["upload"]["offset"] == len(data) and s["meta"]["video"].endswith("clip.mp4")
    assert where(base, "orig", key)[1]["done"]
    assert _stored(src) == ".ui/new.mp4" and sha(ui / "new.mp4") == sha(data)


# ---------------------------------------------------------------- replacing, and what can refuse it
@pytest.mark.parametrize("name", ["clip.mp4", "new.mp4"])  # also of the same name
def test_the_old_video_stays_until_the_new_one_is_complete(server, name):
    base, app = server
    src, data = _framed(app), video()
    assert start(base, "orig", name, data)[0] == 409  # not asked for
    key = start(base, "orig", name, data, replace=True)[1]["key"]
    put(base, "orig", key, 0, data[:-1])
    assert _stored(src) == ".ui/clip.mp4" and (src.root / ".ui/clip.mp4").read_bytes() == b"video" * 100
    r = start(base, "orig", name, data)[1]  # continued: it was asked for when it began
    assert put(base, "orig", r["key"], len(data) - 1, data[-1:])[1]["done"]
    s = state(base, "orig")
    assert sha(s["meta"]["video"]) == sha(data) and s["new_video"]
    assert files(app, "orig") == sorted(["meta.json", Path(s["meta"]["video"]).name])


def test_a_run_that_started_meanwhile_keeps_the_old_video_and_the_new_one_waits_for_its_end(server):
    base, app = server
    src, data = _with_video(app), video()
    key = start(base, "orig", "new.mp4", data, replace=True)[1]["key"]
    app.jobs["orig"] = job = type("Running", (), {"status": "running", "ended": None})()
    status, r = put(base, "orig", key, 0, data)
    assert status == 400 and "a run is using this scan" in r["error"]
    app.uploads.seen.clear()  # a while later
    up = state(base, "orig")["upload"]
    assert _stored(src) == ".ui/clip.mp4" and (up["offset"], up["size"]) == (len(data), len(data))
    assert call(base + "/api/workspaces/orig/upload", "POST", {"id": up["id"]})[0] == 400
    job.status, job.ended = "done", time.time()
    src.stamp("frames")  # that run made keyframes, from the old video
    assert call(base + "/api/workspaces/orig/upload", "POST", {"id": up["id"]})[1]["done"]
    s = state(base, "orig")
    assert sha(s["meta"]["video"]) == sha(data) and files(app, "orig") == ["meta.json", "new.mp4"]


@pytest.mark.parametrize("name, stored", [("../../evil.mp4", "evil.mp4"), ("/etc/passwd", "passwd"), ("..\\..\\a.mp4", "a.mp4"), ("..", "video.mp4"),
                                          ("", "video.mp4"), (None, "video.mp4"), ("meta.json", "video-meta.json.mp4"), ("a\x00b\n.mp4", "ab.mp4"),
                                          ("upload.part", "video-upload.part.mp4"), ("cache", "video-cache.mp4"), ("ñ" * 300 + ".mp4", "ñ" * 50 + ".mp4")])
def test_a_video_is_only_ever_stored_under_a_name_in_its_scan(server, name, stored):
    base, app = server
    new(base)
    data = video(1000)
    key = start(base, "s", name, data)[1]["key"]
    assert put(base, "s", key, 0, data)[1]["done"]
    assert files(app, "s") == sorted(["meta.json", stored]) and [p.name for p in app.root.iterdir()] == ["s"]


def test_a_malformed_upload_is_refused_and_creates_nothing(server):
    base, app = server
    good = ask("a.mp4", video())
    for bad in ({"key": "short"}, {"key": "../../../../../etc/x"}, {"size": 0}, {"size": -1}, {"size": "9"}, {"size": 1.5}, {"size": True},
                {"size": 10 ** 18}, {"sample": ""}, {"sample": "%%%"}, {"sample": good["sample"][:-4]}, {"sample": 3}):
        status, body = call(base + "/api/workspaces", "POST", {"name": "s", "upload": good | bad})
        assert status == 400, body
        assert not (app.root / "s").exists()
    new(base)
    assert start(base, "s", "a.mp4", video())[0] == 200
    for query in ("", "?key=x", "?offset=-1", "?offset=x"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(base + "/api/workspaces/s/upload" + query, data=b"x", method="PUT"))
        assert e.value.code in (400, 409)
    c = http.client.HTTPConnection(base.removeprefix("http://"), timeout=10)
    c.putrequest("PUT", "/api/workspaces/s/upload?key=x&offset=0")
    c.endheaders()
    assert c.getresponse().status == 411


# ---------------------------------------------------------------- room on the disk
def _disk(monkeypatch, free):
    usage = shutil.disk_usage("/")
    monkeypatch.setattr(web_server.shutil, "disk_usage", lambda p: usage._replace(free=free))


def test_only_what_is_still_to_come_has_to_fit_beside_other_uploads(server, monkeypatch):
    base, app = server
    reserve, data = web_server.UPLOAD_RESERVE, video()
    check = lambda n, scan="": call(f"{base}/api/upload-check?size={n}&scan={scan}")[1]  # noqa: E731
    _disk(monkeypatch, reserve + 5000)
    assert check(5000) == {"ok": True, "error": None, "need": reserve + 5000, "free": reserve + 5000}
    r = check(5001)
    assert not r["ok"] and r["need"] == reserve + 5001 and not check(0)["ok"]
    assert "1.1 GB needed (5 kB for the video and 1.1 GB to process it), 1.1 GB free. Nothing was uploaded." in r["error"]
    status, body = call(base + "/api/workspaces", "POST", {"name": "s", "upload": ask("a.mp4", data)})
    assert status == 507 and "Nothing was uploaded" in body["error"] and not (app.root / "s").exists()
    _with_video(app)
    status, body = start(base, "orig", "new.mp4", data, replace=True)  # the old one is not counted as free: it stays till the end
    assert status == 507 and files(app, "orig") == ["clip.mp4", "meta.json"]

    _disk(monkeypatch, reserve + 1_000_000)
    new(base)
    key = start(base, "s", "a.mp4", data)[1]["key"]
    assert put(base, "s", key, 0, data[:600_000])[0] == 200
    _disk(monkeypatch, reserve + 400_000)
    assert check(1_000_000, "s")["ok"] and not check(1_000_000)["ok"]
    assert "400 kB for other uploads" in check(1000)["error"]  # it is still coming
    assert start(base, "s", "a.mp4", data)[0] == 200
    app.uploads.seen["s"] = -1e9  # it stopped: no room is held for it
    assert check(1000)["ok"]
    _disk(monkeypatch, reserve + 399_999)  # something else took the room
    key = json.loads((app.root / "s/.ui/upload.json").read_text())["key"]
    for status, body in (put(base, "s", key, 600_000, data[600_000:]), where(base, "s", key), start(base, "s", "a.mp4", data)):
        assert status == 507 and "What has arrived is kept" in body["error"]
    assert state(base, "s")["upload"]["offset"] == 600_000


def test_a_disk_that_fills_up_midway_keeps_what_arrived(server, monkeypatch):
    base, app = server
    src, data = _with_video(app), video()
    key = start(base, "orig", "new.mp4", data, replace=True)[1]["key"]
    real = uploads.Receiving.write

    def full(self, piece):
        if self.f.tell() + len(piece) > 700_000:
            real(self, piece[:max(0, 700_000 - self.f.tell())])
            raise OSError(errno.ENOSPC, "No space left on device")
        real(self, piece)
    monkeypatch.setattr(uploads.Receiving, "write", full)
    status, body = put(base, "orig", key, 0, data)
    assert status == 507 and "filled up" in body["error"]
    monkeypatch.undo()
    up = state(base, "orig")["upload"]
    assert up["offset"] == 700_000 and _stored(src) == ".ui/clip.mp4"
    assert put(base, "orig", key, 700_000, data[700_000:])[1]["done"] and sha(state(base, "orig")["meta"]["video"]) == sha(data)


def test_a_disk_that_is_full_at_the_very_end_loses_neither_video(server, monkeypatch):
    base, app = server
    src, data = _with_video(app), video()
    key = start(base, "orig", "clip.mp4", data, replace=True)[1]["key"]
    monkeypatch.setattr(App, "set_meta", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device")))
    status, body = put(base, "orig", key, 0, data)
    assert status == 507
    monkeypatch.undo()
    assert (src.root / ".ui/clip.mp4").read_bytes() == b"video" * 100 and _stored(src) == ".ui/clip.mp4"
    assert state(base, "orig")["upload"]["offset"] == len(data)
    assert where(base, "orig", key)[1]["done"] and sha(state(base, "orig")["meta"]["video"]) == sha(data)


# ---------------------------------------------------------------- discard, and what nobody continued
def discard(base, scan, id_=None):
    return call(f"{base}/api/workspaces/{scan}/upload/discard", "POST", {"id": id_ or state(base, scan)["upload"]["id"]})


def begun(base, name="s", data=None, much=400_000):
    """A scan made for an upload that stopped."""
    data = data or video()
    assert call(base + "/api/workspaces", "POST", {"name": name, "upload": ask("clip.mp4", data, key="k" * 20)})[0] == 201
    assert put(base, name, "k" * 20, 0, data[:much])[0] == 200


def test_discard_takes_the_pieces_and_a_scan_that_was_only_for_them(server):
    base, app = server
    begun(base)
    listed = next(w for w in call(base + "/api/workspaces")[1] if w["name"] == "s")
    assert (listed["upload"]["offset"], listed["upload"]["only"], listed["video"]) == (400_000, True, None)
    (app.root / "s/.ui/cache").mkdir()  # looking at the scan can make this
    (app.root / "s/.ui/cache/x.stamp").write_text("x")
    assert discard(base, "s", "another")[0] == 404 and (app.root / "s/.ui/upload.part").exists()
    assert discard(base, "s")[1] == {"discarded": "clip.mp4", "scan_deleted": True}
    assert not (app.root / "s").exists()
    assert put(base, "s", "k" * 20, 400_000, b"x")[0] == 404 and not (app.root / "s").exists()


@pytest.mark.parametrize("holds", ["made before", "a file", "a folder with one", "a link", "a video"])
def test_discard_keeps_a_scan_with_anything_else_in_it(server, tmp_path, holds):
    base, app = server
    root = app.root / "s"
    if holds == "made before":
        new(base)
        put(base, "s", start(base, "s", "clip.mp4", video())[1]["key"], 0, b"xx")
    else:
        begun(base)
    if holds == "a file":
        (root / "notes.txt").write_text("mine")
    if holds == "a folder with one":
        (root / "frames").mkdir()
        (root / "frames/f.jpg").write_text("mine")
    if holds == "a link":
        (root / "elsewhere").symlink_to(tmp_path)
    if holds == "a video":
        app.set_meta(Workspace(root), video=str(tmp_path / "mine.mp4"))
    before = {p for p in root.rglob("*") if p.name not in ("upload.part", "upload.json")}
    assert not state(base, "s")["upload"]["only"]
    assert discard(base, "s")[1]["scan_deleted"] is False
    assert set(root.rglob("*")) == before and state(base, "s")["upload"] is None


def test_discarding_while_a_piece_arrives_ends_it(server):
    base, app = server
    data = video()
    begun(base, data=data)
    s = raw_put(base, "s", "k" * 20, 400_000, 600_000, data[400_000:500_000])
    until(lambda: (app.root / "s/.ui/upload.part").stat().st_size == 500_000)
    assert discard(base, "s")[1]["scan_deleted"]
    try:
        s.sendall(data[500_000:])
    except OSError:
        pass
    s.close()
    until(lambda: not app.uploads.receiving)
    assert not (app.root / "s").exists()


def test_abandoned_pieces_go_after_seven_days_and_nothing_else_does(server):
    base, app = server
    begun(base)
    src, data = _with_video(app), video()
    key = start(base, "orig", "new.mp4", data, replace=True)[1]["key"]
    put(base, "orig", key, 0, data[:1000])
    ui = src.root / ".ui"
    (ui / "old.mp4.0a1b2c3d.part").write_bytes(b"left by an earlier version")
    (ui / "mine.part").symlink_to(ui / "clip.mp4")
    (src.root / "keep.part").write_text("not in .ui")
    odd = _with_video(app, "odd")
    (odd.root / ".ui/video.part").write_bytes(b"a video called so")
    app.set_meta(odd, video=".ui/video.part")
    everything = lambda: {p for p in app.root.rglob("*") if not p.is_dir()}  # noqa: E731
    before, now = everything(), time.time()
    app.uploads.seen["s"] = app.uploads.seen["orig"] = -1e9
    assert app.uploads.sweep(now + 7 * DAY - 60) == [] and everything() == before
    app.uploads.seen["s"] = time.monotonic()  # one that is arriving is never touched, whatever the clock says
    gone = app.uploads.sweep(now + 8 * DAY)
    assert before - everything() == set(gone) == {ui / "upload.part", ui / "upload.json", ui / "old.mp4.0a1b2c3d.part"}
    app.uploads.seen["s"] = -1e9
    assert len(app.uploads.sweep(now + 8 * DAY)) == 2
    s = state(base, "s")  # the scan stays, and says why it is empty
    assert s["upload"] is None and s["upload_removed"] == {"name": "clip.mp4", "size": 1_000_000, "offset": 400_000}
    assert _stored(src) == ".ui/clip.mp4" and (ui / "clip.mp4").read_bytes() == b"video" * 100
    assert where(base, "s", "k" * 20)[1]["code"] == "gone"
    r = start(base, "s", "clip.mp4", data)[1]
    assert r["offset"] == 0 and state(base, "s")["upload_removed"] is None


def test_a_continued_upload_starts_its_seven_days_again(server):
    base, app = server
    begun(base)
    for p in ("upload.part", "upload.json"):
        os.utime(app.root / "s/.ui" / p, (time.time() - 6 * DAY,) * 2)
    app.uploads.seen["s"] = -1e9
    assert 0 < state(base, "s")["upload"]["until"] - time.time() < DAY + 5
    start(base, "s", "clip.mp4", video())
    app.uploads.seen["s"] = -1e9
    assert app.uploads.sweep(time.time() + 6 * DAY) == []


# ---------------------------------------------------------------- removing only the video
def remove(base, scan, name="clip.mp4"):
    return call(f"{base}/api/workspaces/{scan}/video/remove", "POST", {"video": name})


def test_removing_the_video_frees_it_and_keeps_the_results(server, monkeypatch):
    monkeypatch.setattr(web_server.shutil, "which", lambda n: None)
    base, app = server
    src = _framed(app, data=os.urandom(2_000_000))
    frames, before = sorted(src.frames.iterdir()), state(base, "orig")
    z = call(base + "/api/workspaces/orig/size")[1]["video"]
    assert (z["name"], z["bytes"], z["also_in"]) == ("clip.mp4", 2_000_000, []) and z["frees"] >= 2_000_000
    assert remove(base, "orig", "other.mp4")[0] == 400  # not the one you were shown
    assert remove(base, "orig")[0] == 200
    after = state(base, "orig")
    assert files(app, "orig") == ["meta.json"] and sorted(src.frames.iterdir()) == frames
    assert after["meta"]["video"] is None and after["meta"]["video_removed"] == "clip.mp4" and not after["new_video"]
    assert {k: after[k] for k in ("done", "stale", "manifest", "layers", "layers_outdated")} == {k: before[k] for k in ("done", "stale", "manifest", "layers", "layers_outdated")}
    assert remove(base, "orig")[0] == 400
    status, body = call(base + "/api/workspaces/orig/run", "POST", {"stages": ["frames"]})
    assert status == 400 and "was removed" in body["error"]
    data = video()  # filming again
    r = start(base, "orig", "again.mp4", data)[1]
    assert put(base, "orig", r["key"], 0, data)[1]["done"]
    after = state(base, "orig")
    assert after["new_video"] and after["meta"]["video"].endswith("again.mp4") and after["meta"]["video_removed"] is None


def _framed(app, name="orig", data=b"video" * 100):
    """A scan with an uploaded video and keyframes made from it."""
    ws = _with_video(app, name, data)
    ws.frames.mkdir(exist_ok=True)
    (ws.frames / "f.jpg").write_bytes(b"x")
    os.utime(ws.root / ".ui/clip.mp4", (1, 1))
    ws.stamp("frames")
    os.utime(ws.root / ".stamps/frames", (time.time() - 60,) * 2)  # not just now
    return ws


@pytest.mark.parametrize("dup", ["linked", "old"])
def test_a_duplicate_keeps_the_video_and_nothing_is_said_to_be_freed(server, dup):
    base, app = server
    src = _framed(app)
    if dup == "linked":
        assert call(base + "/api/workspaces/orig/duplicate", "POST", {"name": "dup"})[0] == 201
    else:
        _old_duplicate(app, src, "dup")
    z = call(base + "/api/workspaces/orig/size")[1]["video"]
    assert (z["frees"], z["also_in"]) == (0, ["dup"])
    if dup == "old":  # its video is the other scan's file: not there to remove from this one
        assert call(base + "/api/workspaces/dup/size")[1]["video"] is None and remove(base, "dup")[0] == 400
    assert remove(base, "orig")[0] == 200
    s = state(base, "dup")
    assert Path(s["meta"]["video"]).parent == app.root / "dup/.ui" and Path(s["meta"]["video"]).read_bytes() == b"video" * 100
    z = call(base + "/api/workspaces/dup/size")[1]["video"]  # the last one: now it frees it
    assert z["frees"] > 0 and z["also_in"] == []


@pytest.mark.parametrize("where_", ["outside", "in the scan", "a link in .ui"])
def test_a_video_that_was_not_uploaded_is_never_removed(server, tmp_path, where_):
    base, app = server
    src = _framed(app)
    mine = (src.root if where_ == "in the scan" else tmp_path) / "mine.mp4"
    mine.write_bytes(b"mine")
    os.utime(mine, (1, 1))
    stored = mine
    if where_ == "a link in .ui":
        stored = src.root / ".ui/mine.mp4"
        stored.symlink_to(mine)
    app.set_meta(src, video=str(stored))
    listed = next(w for w in call(base + "/api/workspaces")[1] if w["name"] == "orig")
    assert listed["video_size"] is None and call(base + "/api/workspaces/orig/size")[1]["video"] is None
    status, body = remove(base, "orig", "mine.mp4")
    assert status == 400 and "no uploaded video" in body["error"]
    assert mine.read_bytes() == b"mine" and os.path.lexists(stored)


@pytest.mark.parametrize("why, says", [("a run", "a run is using"), ("an upload", "being uploaded"), ("no keyframes", "no keyframes"),
                                       ("a new video", "no keyframes"), ("the duplicate's run", "'dup'"), ("no disk", "")])
def test_removing_the_video_is_refused_and_removes_nothing(server, monkeypatch, why, says):
    base, app = server
    src = _framed(app)
    running = type("Running", (), {"status": "running", "ended": None})()
    if why == "a run":
        app.jobs["orig"] = running
    if why == "an upload":
        start(base, "orig", "new.mp4", video(), replace=True)
    if why == "no keyframes":
        shutil.rmtree(src.frames)
    if why == "a new video":
        os.utime(src.root / ".ui/clip.mp4", (time.time() + 60,) * 2)
    if why == "the duplicate's run":
        _old_duplicate(app, src, "dup")
        app.jobs["dup"] = running
    if why == "no disk":
        monkeypatch.setattr(App, "set_meta", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device")))
    status, body = remove(base, "orig")
    assert status in (400, 500) and says in body["error"]
    assert _stored(src) == ".ui/clip.mp4" and (src.root / ".ui/clip.mp4").read_bytes() == b"video" * 100


# ---------------------------------------------------------------- a video that the page made smaller (#96)
def prepared(**more):
    return {"version": "fast", "name": "walk.mov", "size": 9_000_000, "id": "ab" * 32, **more}


def meta(app, scan):
    return json.loads((app.root / scan / ".ui" / "meta.json").read_text())


def test_the_scan_says_how_its_video_was_sent(server):
    base, app = server
    new(base)
    data = video(300_000)
    _, up = start(base, "s", "walk.mp4", data, prepared=prepared())
    assert state(base, "s")["upload"]["prepared"] == prepared()
    assert put(base, "s", up["key"], 0, data)[1]["done"]
    assert meta(app, "s")["video_version"] == "fast" and state(base, "s")["videos"][0]["version"] == "fast"
    (app.root / "s" / "frames").mkdir(exist_ok=True)
    (app.root / "s" / "frames" / "a.jpg").write_bytes(b"x")
    assert call(f"{base}/api/workspaces/s/duplicate", "POST", {"name": "copy"})[0] == 201
    assert state(base, "copy")["videos"][0]["version"] == "fast"
    _, up = start(base, "s", "walk.mov", data, replace=True)  # the original again: nothing is said about it
    assert state(base, "s")["upload"]["prepared"] is None
    put(base, "s", up["key"], 0, data)
    assert state(base, "s")["videos"][0]["version"] is None


@pytest.mark.parametrize("said", [True, "fast", [], {}, prepared(version="tiny"), prepared(version=["fast"]), prepared(name=None), prepared(size=0), prepared(size=True), prepared(size="9"),
                                  prepared(id="AB" * 32), prepared(id="ab"), prepared(id=None), prepared(more=1), {k: v for k, v in prepared().items() if k != "id"}])
def test_a_malformed_version_is_refused_and_creates_nothing(server, said):
    base, app = server
    status, body = call(base + "/api/workspaces", "POST", {"name": "s", "upload": ask("a.mp4", video(1000), prepared=said)})
    assert status == 400 and "prepared must say" in body["error"] and not (app.root / "s").exists()


def test_a_smaller_video_made_again_starts_over_for_what_the_first_one_was(server):
    base, app = server
    new(base)
    old, first, again = video(200_000, 1), video(300_000, 2), video(310_000, 3)
    _, up = start(base, "s", "old.mp4", old)
    put(base, "s", up["key"], 0, old)
    then = {"stages": ["frames"], "options": {}, "check": None}
    _, up = start(base, "s", "walk.mp4", first, replace=True, prepared=prepared(), then=then)
    put(base, "s", up["key"], 0, first[:100_000])
    status, no = start(base, "s", "walk.mp4", again, prepared=prepared())
    assert status == 409 and no["code"] == "other" and no["upload"]["prepared"] == prepared()
    assert start(base, "s", "walk.mp4", again, prepared=prepared(), instead=up["id"])[0] == 409  # it has a video, and nobody said to replace it
    status, up = start(base, "s", "walk.mp4", again, prepared=prepared(), instead=up["id"], restart=True)
    kept = json.loads((app.root / "s" / ".ui" / "upload.json").read_text())
    assert status == 200 and up["offset"] == 0 and kept["replace"] is True and kept["add"] is False and kept["then"]["stages"] == ["frames"]
    assert (app.root / "s" / ".ui" / "old.mp4").read_bytes() == old
