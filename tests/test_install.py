"""docker/install.sh's settings, with stand-ins for docker, curl and ss on PATH and a HOME of its own:
nothing real is built, started or asked."""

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
