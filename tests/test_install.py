"""docker/install.sh's settings, with stand-ins for docker, curl and ss on PATH and a HOME of its own:
nothing real is built, started or asked."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "docker" / "install.sh"
pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")


@pytest.fixture()
def install(tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    for name, body in {"docker": "exit 0", "curl": "exit 0", "ss": "exit 0",
                       "nvidia-smi": "exit 1"}.items():
        (fake / name).write_text(f"#!/bin/sh\n{body}\n")
        (fake / name).chmod(0o755)
    data = tmp_path / "data"
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    env.pop("MG_ALLOW_HOSTS", None)

    def run(*args):
        r = subprocess.run(["bash", str(SCRIPT), *args, "--data", str(data), "--gpu", "none", "--no-open", "--yes"],
                           env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        saved = dict(x.split("=", 1) for x in (data / ".env").read_text().splitlines() if "=" in x and x[0] != "#") \
            if (data / ".env").exists() else {}
        return r, saved.get("MG_ALLOW_HOSTS")
    return run


def test_allowed_hosts_are_remembered_added_to_and_forgotten(install):
    assert install()[1] == ""
    r, hosts = install("--allow-host", "My-PC.example.ts.net", "--allow-host", "pc.example.", "--allow-host", "pc.example")
    assert r.returncode == 0 and hosts == "my-pc.example.ts.net,pc.example"
    assert "it also answers as: my-pc.example.ts.net, pc.example" in r.stdout
    assert install()[1] == hosts and install("update")[1] == hosts
    assert install("--allow-host", "third.example")[1] == hosts + ",third.example"  # as the refusal page advises: the others stay
    assert install("--allow-host", "none", "--allow-host", "only.example")[1] == "only.example"
    assert install("--allow-host", "none")[1] == ""


@pytest.mark.parametrize("bad", ["https://my-pc.example.ts.net", "my-pc:443", "*.example.ts.net", "a b", "", "x\nMG_DATA=/", "é.example", "a,b"])
def test_a_wrong_host_changes_nothing(install, bad):
    install("--allow-host", "pc.example")
    r, hosts = install("--allow-host", bad)
    assert r.returncode == 1 and "takes a name" in r.stderr and hosts == "pc.example"


def test_help_lists_every_option():
    text = subprocess.run(["bash", str(SCRIPT), "--help"], capture_output=True, text=True).stdout
    assert "--allow-host NAME" in text and "--yes (no questions)" in text and "set -e" not in text


def test_compose_passes_the_allowed_hosts_on():
    assert "MG_ALLOW_HOSTS: ${MG_ALLOW_HOSTS:-}" in (SCRIPT.parent / "compose.yml").read_text()


# ---------------------------------------------------------------- cleanup
# A docker with images in a file: {id: [parent, title, named]}, and the images its containers use.
DOCKER = """#!/usr/bin/env python3
import json, os, sys
f = os.environ["FAKE_DOCKER"]; d = json.load(open(f)); im = d["images"]; a = sys.argv[1:]
if a[0] == "images": print("\\n".join(im))
elif a[:2] == ["image", "inspect"]:
    if "org.opencontainers.image.title" not in a[3]: sys.exit(0)
    if d.get("broken"): sys.exit(1)
    for i in a[4:]: print(i, im[i][0] or "-", "named" if im[i][2] else "-", im[i][1] or "")
elif a[0] == "ps": print("\\n".join(f"c{k}" for k in range(len(d["used"]))))
elif a[0] == "inspect":
    for c in a[3:]: print("used", d["used"][int(c[1:])])
elif a[0] == "rmi":
    for i in a[2:]:
        assert not any(p == i for p, _, _ in im.values()), f"{i} is still needed by another image"
        del im[i]; d["removed"].append(i)
    json.dump(d, open(f, "w"))
"""
APP = "motiongrammetry"
IMAGES = {
    "cuda": [None, None, True],                                                            # pulled: no parent
    "deps": ["cuda", None, False],                                                         # shared by every version
    "now-src": ["deps", None, False], "now": ["now-src", APP, True],                       # in use
    "old1-src": ["deps", None, False], "old1-label": ["old1-src", APP, False], "old1": ["old1-label", APP, False],
    "old2-src": ["deps", None, False], "old2": ["old2-src", APP, False],
    "old2-vggt": ["old2", APP, False],                                                     # the VGGT layer on top of old2
    "held-src": ["deps", None, False], "held": ["held-src", APP, False],                   # a stopped container's
    "kept-src": ["deps", None, False], "kept": ["kept-src", APP, True],                    # a name you gave it
    "torch-req": ["cuda", None, False], "torch": ["torch-req", None, False],               # the build cache
    "other-1": ["cuda", None, False], "other": ["other-1", "something else", False],       # not the app
    "flat": [None, APP, False],                                                            # BuildKit's: one image, no steps
}
OLD = {"old1", "old1-label", "old1-src", "old2-vggt", "old2", "old2-src", "flat"}


@pytest.fixture()
def cleanup(tmp_path):
    fake, state = tmp_path / "bin", tmp_path / "docker.json"
    fake.mkdir()
    for name, body in {"docker": DOCKER, "sleep": "#!/bin/sh\n", "curl": "#!/bin/sh\n", "ss": "#!/bin/sh\n"}.items():
        (fake / name).write_text(body)
        (fake / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "HOME": str(tmp_path), "FAKE_DOCKER": str(state)}

    def run(*args, images=IMAGES, **more):
        state.write_text(json.dumps({"images": images, "used": ["now", "held"], "removed": [], **more}))
        r = subprocess.run(["bash", str(SCRIPT), *args, "--gpu", "none", "--no-open"], env=env, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=60)
        return r, json.loads(state.read_text())["removed"]
    return run


def test_cleanup_removes_replaced_versions_with_their_steps_and_nothing_else(cleanup):
    r, removed = cleanup("cleanup", "--yes")
    assert r.returncode == 0, r.stderr
    assert "3 earlier versions of the app" in r.stdout and "removed" in r.stdout
    assert set(removed) == OLD and len(removed) == len(OLD)
    left = {k: v for k, v in IMAGES.items() if k not in OLD}
    r, removed = cleanup("cleanup", "--yes", images=left)
    assert r.returncode == 0 and "none: only the version in use" in r.stdout and not removed


def test_cleanup_removes_nothing_unasked_or_when_docker_cannot_say(cleanup):
    r, removed = cleanup("cleanup")
    assert r.returncode == 0 and "add --yes" in r.stdout and not removed
    r, removed = cleanup("cleanup", "--yes", broken=True)
    assert r.returncode == 1 and "nothing was removed" in r.stderr and not removed


def test_an_update_says_what_can_be_cleaned_and_removes_nothing(cleanup):
    r, removed = cleanup("update", "--yes")
    assert r.returncode == 0, r.stderr
    assert "3 earlier versions of the app still take up disk space" in r.stdout and "./install.sh cleanup" in r.stdout and not removed
    r, _ = cleanup("--yes")
    assert r.returncode == 0 and "earlier version" not in r.stdout  # only after an update
    r, _ = cleanup("update", "--yes", broken=True)
    assert r.returncode == 0  # the update itself went well
