"""A scan's video sent in pieces, and continued from the last byte the computer has.

An unfinished upload is two files in the scan's .ui/: ``upload.part``, the bytes so far (how many there
are is the offset, so nothing else can disagree with it), and ``upload.json``, what is being sent. The
video becomes the scan's only when all of it is there, by a rename; until then the scan and the video it
had are untouched.

The requests follow the ideas of the IETF's draft for resumable uploads (draft-ietf-httpbis-resumable-upload:
a piece says its offset, a wrong one is a 409 with the right one, a new request ends the one before it), as
plain JSON and PUT, which is all that the app's own pages need:

  POST /api/workspaces               {"name", "upload": {...}}: a new scan and its upload, or neither
  POST /api/workspaces/<ws>/upload   {"key", "name", "size", "sample", "replace", "instead", "prepared"} starts, or continues
                                     the same video; {"key"} says how much has arrived; {"id"} finishes one that
                                     has all its bytes. Answers {"id", "offset", "size", "done"}. With "add": true it
                                     goes beside the scan's videos, not in the place of one (videos.py)
  PUT  /api/workspaces/<ws>/upload?key=K&offset=N   a piece
  POST /api/workspaces/<ws>/upload/discard          {"id"}

"then" in the request that starts one, {"stages", "options", "check"} as in /run, is the run to start as soon as
the video is all here: the computer does it, so it happens with the phone locked or gone. /answers changes it.

Who sends: ``key``, a random word that the page makes. Starting or continuing with another key takes the
upload over, and the page that had it is refused from then on, so two of them never mix. One key means one
file in one page, so its pieces can only differ in how late they come, which the offset settles.

What is sent: the video's name, its size and ``sample``, 12 bits of 16 kB spread over all of it. An upload
goes on only with the same three, and the parts of the sample that have already arrived must be what is
stored.

"prepared", from a page that made the video smaller before sending it (static/prepare.js): {"version": "fast", and the
original's "name", "size" and "id" (64 hex digits that the page works out from it)}. What is sent then is the smaller file. The
scan keeps the version, to show how its video was sent, and the page finds by the id which video to choose again. Made
again, the smaller file can have other bytes: with "instead" and "restart": true it starts over in the place of the one
that stopped, and is for the same as that one was ("replace", "add", "then").
"""

from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import socket
import threading
import time
from http import HTTPStatus
from pathlib import Path

from ..workspace import STAGES, Workspace

log = logging.getLogger(__name__)

UPLOAD_RESERVE = 1 << 30  # disk space an upload must leave free, for processing the video (1 GiB)
KEEP = 7 * 86400          # an upload that nobody continued is removed after this long (the pages and docs say 7 days)
QUIET = 20                # s without a byte: whoever was sending is gone, or waits for its connection
PART, RECORD = "upload.part", "upload.json"
SAMPLES, SAMPLE = 12, 16384  # as in static/upload.js
KEY_RE = re.compile(r"[A-Za-z0-9]{16,64}")
VERSIONS = ("fast",)      # how a page can have prepared a video; without one it is the original
ID_RE = re.compile(r"[0-9a-f]{64}")


class Refused(Exception):
    """A request turned down with a status of its own (the other errors: see Handler._guard in server.py).
    ``info`` goes into the answer: what the page needs to go on."""

    def __init__(self, status: HTTPStatus, message: str, **info):
        super().__init__(message)
        self.status, self.info = status, info


def fmt_size(n: float) -> str:
    """As the pages write sizes: 2.1 GB, 340 MB, 12 kB."""
    return next((f"{n / d:.{p}f} {u}" for d, p, u in ((1e9, 1, "GB"), (1e6, 0, "MB"), (1e3, 0, "kB")) if n >= d), f"{n} bytes")


def sample_spans(size: int) -> list[tuple[int, int]]:
    """Which bytes of a video of ``size`` bytes its sample is: (from, to), all of a small one."""
    if size <= SAMPLES * SAMPLE:
        return [(0, size)]
    return [(a, a + SAMPLE) for a in ((size - SAMPLE) * i // (SAMPLES - 1) for i in range(SAMPLES))]


def video_name(name) -> str:
    """The file name to store a video under: only a name, never a path, and none that .ui/ uses itself."""
    from .server import UI_FILES

    name = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "").replace("\\", "/").rsplit("/", 1)[-1]).strip().lstrip(".")
    stem, dot, ext = name.rpartition(".")
    name = f"{stem[:50]}.{ext[:10]}" if dot else name[:50]
    if not name or name in UI_FILES or name.endswith((".part", ".tmp")):
        name = f"video-{name}.mp4" if name else "video.mp4"
    return name


class Receiving:
    """The request that is writing a piece now. Once ``stop`` returns it never writes again."""

    def __init__(self, f, conn: socket.socket | None):
        self.f, self.conn = f, conn
        self.lock, self.stopped, self.at = threading.Lock(), False, time.monotonic()

    def write(self, data: bytes) -> None:
        with self.lock:
            if self.stopped:
                raise ConnectionAbortedError("another request took this upload over")
            left = memoryview(data)
            while left:
                left = left[self.f.write(left):]
            self.at = time.monotonic()

    def stop(self) -> None:
        with self.lock:
            self.stopped = True
        try:
            self.conn.shutdown(socket.SHUT_RDWR)  # it may be waiting for bytes that never come
        except (OSError, AttributeError):
            pass


class Uploads:
    def __init__(self, app):
        self.app = app
        self.lock = app.video_lock                 # an upload ends by changing the scan's video
        self.receiving: dict[str, Receiving] = {}  # scan -> the request writing into it
        self.seen: dict[str, float] = {}           # scan -> when a piece last ended well: the next one follows

    # ---- what is stored -------------------------------------------------------------------
    @staticmethod
    def _files(ws: Workspace) -> tuple[Path, Path]:
        return ws.root / ".ui" / PART, ws.root / ".ui" / RECORD

    def _save(self, ws: Workspace, up: dict) -> None:
        path = self._files(ws)[1]
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(up))
            tmp.replace(path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    def get(self, ws: Workspace) -> dict | None:
        """The scan's unfinished upload, as stored."""
        part, record = self._files(ws)
        if not record.exists():
            return None
        with self.lock:
            try:
                up = json.loads(record.read_text())
                up["id"], up["key"], up["name"], up["size"], up["fingerprint"]
            except (OSError, ValueError, KeyError, TypeError):
                return None
            into = part.with_name(up["into"]) if up.get("into") else None
            if into and not part.exists() and into.is_file():  # the app stopped while it was finishing
                if self.app.meta(ws).get("video") == str(into) or any(self.app.videos.file(ws, e) == into for e in self.app.videos.added(ws)):
                    record.unlink()  # all but this was done
                    return None
                into.replace(part)
            return up

    def have(self, ws: Workspace) -> int:
        try:
            return self._files(ws)[0].stat().st_size
        except FileNotFoundError:
            return 0

    def active(self, ws: Workspace) -> bool:
        """Is it arriving now (or between two pieces)?"""
        name, now = ws.root.name, time.monotonic()
        rx = self.receiving.get(name)
        return now - rx.at < QUIET if rx else now - self.seen.get(name, -QUIET) < QUIET

    def info(self, ws: Workspace) -> dict | None:
        """The unfinished upload for the pages: what, how much of it, and until when it is kept."""
        up = self.get(ws)
        if not up:
            return None
        return {"id": up["id"], "name": up["name"], "size": up["size"], "offset": self.have(ws), "active": self.active(ws), "prepared": up.get("prepared"),
                "until": self._last(ws) + KEEP, "only": self._only_this(ws, up)}  # only: discarding it takes the scan too

    def _last(self, ws: Workspace) -> float:
        return max((p.stat().st_mtime for p in self._files(ws) if p.exists()), default=0.0)

    def _only_this(self, ws: Workspace, up: dict | None) -> bool:
        """Was the scan made for this upload, and holds nothing else? (.ui/cache is made from what a scan holds.)"""
        ui = ws.root / ".ui"
        own = {ui / "meta.json", *self._files(ws)}
        return bool(up and up.get("fresh") and not self.app.meta(ws).get("video") and all(
            p in own or p.is_relative_to(ui / "cache") for p in ws.root.rglob("*") if p.is_symlink() or not p.is_dir()))

    # ---- room on the disk -----------------------------------------------------------------
    def check(self, size: int, ws: Workspace | None = None, have: int | None = None, freed: int = 0) -> dict:
        """Whether a video of ``size`` bytes would be taken: what is still to come has to fit with UPLOAD_RESERVE
        to spare, beside what other uploads are bringing. A video it replaces doesn't count as free: it stays
        until the new one is complete."""
        if have is None:
            up = self.get(ws) if ws else None
            have = self.have(ws) if up and up["size"] == size else 0
        others = 0
        for name in {*self.receiving, *self.seen}:
            if ws is None or name != ws.root.name:
                root = self.app.root / name
                other = Workspace(root, create=False) if root.is_dir() else None
                up = self.get(other) if other and self.active(other) else None
                others += up["size"] - self.have(other) if up else 0
        free = shutil.disk_usage(ws.root if ws else self.app.root).free + freed
        need = size - have + others + UPLOAD_RESERVE
        error = None
        if size <= 0:
            error = "the video file is empty"
        elif need > free:
            error = (f"not enough disk space on the computer: {fmt_size(need)} needed ({fmt_size(size - have)} for "
                     f"{'the rest of the video' if have else 'the video'}{f', {fmt_size(others)} for other uploads' if others else ''} and "
                     f"{fmt_size(UPLOAD_RESERVE)} to process it), {fmt_size(free)} free. "
                     + ("What has arrived is kept." if have else "Nothing was uploaded."))
        return {"ok": error is None, "error": error, "need": need, "free": free}

    def _room(self, size: int, ws: Workspace | None, have: int, freed: int = 0) -> None:
        fits = self.check(size, ws, have, freed)
        if not fits["ok"]:
            raise Refused(HTTPStatus.INSUFFICIENT_STORAGE if size > 0 else HTTPStatus.BAD_REQUEST, fits["error"])

    # ---- start or continue ----------------------------------------------------------------
    @staticmethod
    def _asked(body) -> dict:
        """What the page wants to send, checked."""
        body = body if isinstance(body, dict) else {}
        key, size = body.get("key"), body.get("size")
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):
            raise ValueError("an upload needs a key: 16 to 64 letters and digits")
        if type(size) is not int or not 0 <= size < 10 ** 18:
            raise ValueError("an upload has to say how big the video is")
        if not size:
            raise ValueError("the video file is empty")
        spans = sample_spans(size)
        try:
            data = base64.b64decode(body.get("sample") or "", validate=True)
        except (TypeError, ValueError, binascii.Error):
            data = b""
        if len(data) != sum(b - a for a, b in spans):
            raise ValueError("the upload's sample of the video is not the right one")
        return {"key": key, "name": video_name(body.get("name")), "size": size, "sample": data, "spans": spans,
                "replace": body.get("replace") is True, "add": body.get("add") is True, "instead": body.get("instead"), "restart": body.get("restart") is True,
                "then": Uploads._then(body.get("then")), "prepared": Uploads._prepared(body.get("prepared"))}

    @staticmethod
    def _prepared(said) -> dict | None:
        if said is None:
            return None
        if (not isinstance(said, dict) or set(said) != {"version", "name", "size", "id"} or said["version"] not in VERSIONS
                or not isinstance(said["name"], str) or type(said["size"]) is not int or not 0 < said["size"] < 10 ** 18
                or not isinstance(said["id"], str) or not ID_RE.fullmatch(said["id"])):
            raise ValueError("prepared must say the version, and the name, size and id of the original")
        return {**said, "name": video_name(said["name"])}

    @staticmethod
    def _then(then) -> dict | None:
        if then is None:
            return None
        if not isinstance(then, dict) or not isinstance(then.get("stages"), list) or not then["stages"] or set(then["stages"]) - set(STAGES):
            raise ValueError("then must be a run: its stages, options and check")
        from .server import App

        then = {"stages": then["stages"], "options": then.get("options") or {}, "check": then.get("check")}
        App._run_asked(then["options"], then["check"])
        return then

    def answered(self, ws: Workspace, options: dict, check: dict) -> bool:
        """Other options for the run that follows the upload, if there is one on its way."""
        up = self.get(ws)
        if not up or not up.get("then"):
            return False
        self._save(ws, up | {"then": {**up["then"], "options": options, "check": check}})
        return True

    def create(self, name: str, body) -> dict:
        """A new scan with its upload: when that can't be, no scan either."""
        want, root = self._asked(body), self.app.root / name
        with self.lock:
            if root.exists():
                up = self.get(Workspace(root)) if (root / ".ui" / RECORD).exists() else None
                if not up or up["key"] != want["key"]:
                    raise ValueError(f"scan {name!r} already exists")
                return self._answer(Workspace(root), up)  # asked again: the first answer was lost
            self._room(want["size"], None, 0)
            ws = Workspace(root)
            try:
                self.app.set_meta(ws)
                return self._start(ws, want, fresh=True)
            except BaseException:
                self._forget(ws)
                (ws.root / ".ui" / "meta.json").unlink(missing_ok=True)
                _rmdirs(ws.root)
                raise

    def begin(self, ws: Workspace, body) -> dict:
        """Start an upload, continue it, or say where it is."""
        body = body if isinstance(body, dict) else {}
        with self.lock:
            if "size" not in body:
                return self._where(ws, body)
            want, up, freed = self._asked(body), self.get(ws), 0
            if up and want["instead"] == up["id"]:  # you were asked: this video instead of the one that stopped
                if want["restart"]:  # the same video, prepared again: for what the stopped one was
                    want |= {"replace": bool(up["replace"]), "add": bool(up.get("add")), "then": want["then"] or up.get("then")}
                freed, fresh, up = self.have(ws), up.get("fresh"), None
            else:
                fresh = False
            if not up:
                self._may(ws, want)
                self._room(want["size"], ws, 0, freed)
                self._forget(ws)
                return self._start(ws, want, fresh)
            if (up["name"], up["size"], up["fingerprint"]) != (want["name"], want["size"], _hash(want["sample"])):
                raise Refused(HTTPStatus.CONFLICT, f"this is not the video whose upload stopped here: that one is {up['name']} "
                              f"({fmt_size(up['size'])}). Choose that one to continue, or discard its upload first.",
                              code="other", upload=self.info(ws))
            self._stop(ws)
            up |= {"replace": up["replace"] or want["replace"], "add": bool(up.get("add")) and not want["replace"]}
            self._may(ws, up)
            if not self._stored_is(ws, want):  # damaged on this disk: it is sent again from the start
                log.warning("%s: the stored part of %s is not the video's: starting over", ws.root.name, up["name"])
                self._files(ws)[0].unlink()
            self._room(up["size"], ws, self.have(ws))
            up |= {"key": want["key"], "then": want["then"] or up.get("then")}
            self._save(ws, up)
            return self._answer(ws, up)

    def _may(self, ws: Workspace, up: dict) -> str | None:
        """Raises unless the scan can take this video: beside its others, or as its only one. The one it replaces."""
        if up.get("add"):
            return self.app.videos.may_add(ws)
        return self.app._may_take_video(ws, up["replace"])

    def _start(self, ws: Workspace, want: dict, fresh: bool) -> dict:
        up = {"id": secrets.token_hex(8), "key": want["key"], "name": want["name"], "size": want["size"],
              "fingerprint": _hash(want["sample"]), "replace": want["replace"], "add": want["add"], "fresh": bool(fresh), "then": want["then"],
              **({"prepared": want["prepared"]} if want["prepared"] else {})}
        self._save(ws, up)
        self.app.set_meta(ws, upload_removed=None)
        return self._answer(ws, up)

    def _where(self, ws: Workspace, body: dict) -> dict:
        """How much has arrived, for a page that lost its connection. A request still open from before it did
        is ended first: what it might still bring would move the offset."""
        up = self.get(ws)
        if body.get("id") and up and up["id"] == body["id"] and self.have(ws) == up["size"]:
            return self._answer(ws, up)  # all here: it only had to be finished
        if body.get("key") and self.app.meta(ws).get("uploaded") == body["key"]:
            return {"id": None, "offset": None, "size": None, "done": True}  # the answer to the last piece was lost
        up = self._held(ws, body.get("key"))
        self._stop(ws)
        if self.have(ws) < up["size"]:
            self._room(up["size"], ws, self.have(ws))
        return self._answer(ws, up)

    def _answer(self, ws: Workspace, up: dict) -> dict:
        have = self.have(ws)
        if have > up["size"]:  # not ours to guess what happened: from the start
            self._files(ws)[0].unlink()
            have = 0
        self.seen[ws.root.name] = time.monotonic()
        if have == up["size"]:
            self._finish(ws, up)
        return {"id": up["id"], "offset": have, "size": up["size"], "done": have == up["size"]}

    def _held(self, ws: Workspace, key) -> dict:
        """The upload, if ``key`` is the one that sends it."""
        up = self.get(ws)
        if not up:
            raise Refused(HTTPStatus.NOT_FOUND, "this upload is not on the computer any more: it was discarded, or finished "
                          "from somewhere else", code="gone")
        if up["key"] != key:
            raise Refused(HTTPStatus.CONFLICT, "this upload was continued from another page or device", code="taken")
        return up

    def _stored_is(self, ws: Workspace, want: dict) -> bool:
        have, at = self.have(ws), 0
        if not have:
            return True
        with open(self._files(ws)[0], "rb") as f:
            for a, b in want["spans"]:
                n = max(0, min(b, have) - a)
                f.seek(a)
                if n and f.read(n) != want["sample"][at:at + n]:
                    return False
                at += b - a
        return True

    def _stop(self, ws: Workspace) -> None:
        rx = self.receiving.pop(ws.root.name, None)
        if rx:
            rx.stop()

    # ---- the pieces -----------------------------------------------------------------------
    def piece(self, ws: Workspace, key: str, offset: int, length: int, read, conn=None) -> dict:
        """Take ``length`` bytes from ``read(n)`` as the video's from ``offset`` on. What arrives before the
        connection drops is kept."""
        name = ws.root.name
        with self.lock:
            up = self._held(ws, key)
            self._continues(ws, offset)
            if not 0 < length <= up["size"] - offset:
                raise ValueError(f"this piece doesn't fit: the video has {up['size']} bytes, and {length} came for {offset}")
            self._room(up["size"], ws, offset)
            self._stop(ws)
            self._continues(ws, offset)  # the one just stopped may have written meanwhile
            f = open(self._files(ws)[0], "r+b" if offset else "wb", buffering=0)
            f.seek(offset)
            rx = self.receiving[name] = Receiving(f, conn)
        whole = False
        try:
            while length:
                data = read(min(length, 1 << 20))
                if not data:
                    raise ConnectionAbortedError("the connection dropped")
                rx.write(data)
                length -= len(data)
            whole = True
        except TimeoutError as e:
            raise ConnectionAbortedError("nothing came for a while") from e
        except OSError as e:
            if e.errno in (errno.ENOSPC, errno.EDQUOT):
                raise _full() from e
            raise
        finally:
            f.close()
            with self.lock:
                if self.receiving.get(name) is rx:
                    del self.receiving[name]
                    if whole:
                        self.seen[name] = time.monotonic()
                    else:
                        self.seen.pop(name, None)
        with self.lock:
            return self._answer(ws, self._held(ws, key))

    def _continues(self, ws: Workspace, offset: int) -> None:
        have = self.have(ws)
        if offset != have:
            raise Refused(HTTPStatus.CONFLICT, f"the computer has {have} bytes of this video, not {offset}", code="offset", offset=have)

    def _finish(self, ws: Workspace, up: dict) -> None:
        """All of it is here: it becomes the scan's video."""
        app, (part, record) = self.app, self._files(ws)
        old = self._may(ws, up)  # again: an upload takes minutes
        add = bool(up.get("add"))
        prev = [] if add else [p for p in [app.own_video(ws)] if p]  # a video elsewhere is never touched
        gone = [] if add else [p for e in app.videos.added(ws) if (p := app.videos.file(ws, e))]  # they filled the sides of the old one
        try:
            app._keep_video_for_others(ws, prev)
            with open(part, "r+b") as f:
                os.fsync(f.fileno())  # on the disk before the old one goes
            os.utime(part)            # newer than any keyframes there are: it was not used yet
            dst = app.free_name(ws, up["name"])
            self._save(ws, up | {"into": dst.name})  # see get()
            part.replace(dst)
            version = (up.get("prepared") or {}).get("version")
            if add:
                app.videos.take(ws, dst, version, uploaded=up["key"])
            else:
                app.set_meta(ws, video=str(dst.relative_to(ws.root)), uploaded=up["key"], video_removed=None, **({"added": None} if app.videos.added(ws) else {}),
                             **({"video_version": version} if version or app.meta(ws).get("video_version") else {}))
        except OSError as e:
            if e.errno in (errno.ENOSPC, errno.EDQUOT):
                raise _full() from e
            raise
        record.unlink()
        self.seen.pop(ws.root.name, None)
        for p in prev + gone:
            p.unlink(missing_ok=True)
        log.info("scan %s: %s uploaded (%s)%s", ws.root.name, dst.name, fmt_size(up["size"]), ", replacing the video it had" if old else "")
        app.run_uploaded(ws, up.get("then"), join=add)

    # ---- discard, and what nobody continued -------------------------------------------------
    def _forget(self, ws: Workspace) -> None:
        self._stop(ws)
        self.seen.pop(ws.root.name, None)
        for p in self._files(ws):
            p.unlink(missing_ok=True)

    def discard(self, ws: Workspace, id_: str) -> dict:
        """Remove an unfinished upload's pieces, and the scan if it was made for it and holds nothing else."""
        with self.lock:
            up = self.get(ws)
            if not up or up["id"] != id_:
                raise Refused(HTTPStatus.NOT_FOUND, "this upload is not there any more", code="gone")
            alone = self._only_this(ws, up)
            self._forget(ws)
            if alone:
                remove_tree(ws.root / ".ui" / "cache")
                (ws.root / ".ui" / "meta.json").unlink(missing_ok=True)
                alone = _rmdirs(ws.root)
            if alone:
                self.app.jobs.pop(ws.root.name, None)
            log.info("scan %s: the upload of %s was discarded%s", ws.root.name, up["name"], ", and the scan with it" if alone else "")
            return {"discarded": up["name"], "scan_deleted": alone}

    def sweep(self, now: float | None = None) -> list[Path]:
        """Remove the pieces of uploads that nobody continued for KEEP seconds, and the .part files that earlier
        versions could leave: only those files. The scan stays, and says what happened."""
        now, gone = time.time() if now is None else now, []
        for ui in sorted(self.app.root.glob("*/.ui")):
            if ui.is_symlink() or ui.parent.is_symlink():
                continue
            with self.lock:
                try:
                    ws = Workspace(ui.parent, create=False)
                    if ws.root.name not in self.app.jobs or self.app.jobs[ws.root.name].status != "running":
                        self.app.videos.recover(ws)
                    up = self.get(ws)
                    if self.active(ws) or ws.root.name in self.receiving or now - self._last(ws) < KEEP:
                        mine = []
                    else:
                        mine = [p for p in self._files(ws) if p.is_file() and not p.is_symlink()]
                    video = self.app.meta(ws).get("video")
                    old = [p for p in ui.glob("*.part") if p.name != PART and p.is_file() and not p.is_symlink()
                           and str(p) != video and now - p.stat().st_mtime >= KEEP]
                    if up and mine:
                        self.app.set_meta(ws, upload_removed={"name": up["name"], "size": up["size"], "offset": self.have(ws)})
                    for p in mine + old:
                        p.unlink()
                        gone.append(p)
                        log.info("removed %s: an upload that nobody continued", p)
                except (OSError, ValueError) as e:  # one scan's trouble is not the others'
                    log.warning("could not look for abandoned uploads in %s: %s", ui.parent.name, e)
        return gone

    def keep_swept(self, every: float = 3600) -> None:
        """Now and every hour, in the background."""
        def run():
            while True:
                try:
                    self.sweep()
                except Exception:  # pragma: no cover - never the end of the sweeping
                    log.exception("looking for abandoned uploads failed")
                time.sleep(every)
        threading.Thread(target=run, daemon=True).start()


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _full() -> Refused:
    return Refused(HTTPStatus.INSUFFICIENT_STORAGE, "the computer's disk filled up during the upload. What has arrived is kept: "
                   "free some space and continue, or discard it.")


def remove_tree(root: Path) -> None:
    """Remove a folder and all it holds, also when a request that was reading the scan puts a picture in it
    meanwhile. Once it is gone nothing makes it again (Workspace.folder)."""
    for left in range(20, -1, -1):
        try:
            return shutil.rmtree(root)
        except FileNotFoundError:
            if not root.exists():
                return
            if not left:
                raise
        except OSError as e:
            if e.errno != errno.ENOTEMPTY or not left:
                raise
        time.sleep(0.05)


def _rmdirs(root: Path) -> bool:
    """Remove a folder of empty folders. One that holds a file stays (rmdir refuses)."""
    for d, _, _ in os.walk(root, topdown=False):
        try:
            os.rmdir(d)
        except OSError:
            pass
    return not root.exists()
