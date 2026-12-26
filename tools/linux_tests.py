"""Run the tests on Linux from a Windows PC, in a Docker container (ON-044).

    uv run python tools/linux_tests.py [pytest arguments]    # -q tests/test_x.py, -m e2e, ...
    uv run python tools/linux_tests.py --run <command ...>   # anything else, in the same place
    uv run python tools/linux_tests.py --stop                # the container goes; it stays otherwise

What goes over is what git knows and new files it does not ignore, as a checkout on Linux would have them. The
container (tools/linux_tests.Dockerfile) has a systemd user session, so scopes work in it as on a desktop, and
Qt draws without a screen. It is privileged, because systemd in it needs its own control groups, and it sees
nothing of this PC but what this script sends.
"""

from __future__ import annotations

import hashlib
import io
import subprocess
import sys
import tarfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCKERFILE = Path(__file__).with_name("linux_tests.Dockerfile")
PACKAGES = Path(__file__).with_name("linux_packages.txt")  # the same as on GitHub (.github/workflows/tests.yml)
NAME = "bridge-linux-tests"
THERE = "/home/ubuntu/bridge"
_SESSION = {
    "XDG_RUNTIME_DIR": "/run/user/1000",
    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
    "HOME": "/home/ubuntu",
    "LANG": "C.UTF-8",
    "BRIDGE_TESTS_NEED_SCOPES": "1",
}


def _git(repo: Path, *args: str) -> list[str]:
    done = subprocess.run(["git", "-C", str(repo), *args, "-z"], check=True, capture_output=True)
    return [line for line in done.stdout.decode("utf-8").split("\0") if line]


def files_for_linux(repo: Path) -> list[str]:
    """What git tracks, and new files it does not ignore, as far as they exist."""
    return sorted({f for f in _git(repo, "ls-files", "--cached", "--others", "--exclude-standard") if (repo / f).is_file()})


def packed(repo: Path) -> bytes:
    """Those files as a tar, with the line ends and the executable bits that the repository has."""
    executable, as_they_are = set(), set()
    for line in _git(repo, "ls-files", "--stage"):
        about, name = line.split("\t", 1)
        if about.startswith("100755"):
            executable.add(name)
    for line in _git(repo, "ls-files", "--eol"):
        about, name = line.split("\t", 1)
        if about.split()[0] in ("i/crlf", "i/mixed", "i/-text"):
            as_they_are.add(name)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name in files_for_linux(repo):
            data = (repo / name).read_bytes()
            if name not in as_they_are and b"\0" not in data[:8000]:
                data = data.replace(b"\r\n", b"\n")
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(data), int(time.time())
            info.mode = 0o755 if name in executable else 0o644
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def _docker(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], **kwargs)


def _said(*args: str) -> str:
    done = _docker(*args, capture_output=True, text=True, encoding="utf-8")
    return done.stdout.strip() if done.returncode == 0 else ""


def _inside(user: str = "ubuntu") -> list[str]:
    env = [part for key, value in _SESSION.items() for part in ("-e", f"{key}={value}")]
    return ["exec", "-i", "-u", user, "-w", THERE, *(env if user == "ubuntu" else []), NAME]


def _image() -> str:
    made_of = b"".join(file.read_bytes().replace(b"\r\n", b"\n") for file in (DOCKERFILE, PACKAGES))
    tag = f"{NAME}:{hashlib.sha256(made_of).hexdigest()[:12]}"
    if not _said("image", "inspect", "--format", "{{.Id}}", tag):
        print(f"building {tag}, once for this Dockerfile", file=sys.stderr)
        _docker("build", "-q", "-t", tag, "-f", str(DOCKERFILE), str(DOCKERFILE.parent), check=True, stdout=subprocess.DEVNULL)
        for old in _said("images", NAME, "--format", "{{.Repository}}:{{.Tag}}").split():
            if old != tag:
                _docker("rmi", "-f", old, capture_output=True)
    return tag


def _container() -> None:
    tag = _image()
    if _said("inspect", "--format", "{{.State.Running}} {{.Config.Image}}", NAME) == f"true {tag}":
        return
    _docker("rm", "-f", NAME, capture_output=True)
    _docker(
        "run", "-d", "--name", NAME, "--privileged", "--cgroupns=private", "--tmpfs", "/run", "--tmpfs", "/run/lock",
        # Chromium keeps what its processes share in /dev/shm. Docker's 64 MB are too little for two windows.
        "--memory", "3g", "--shm-size", "512m", "--cpus", "4", "-v", f"{NAME}-uv:/home/ubuntu/.cache/uv", tag,
        check=True, stdout=subprocess.DEVNULL,
    )
    until = time.monotonic() + 60
    while _said(*_inside(), "systemctl", "--user", "is-system-running") not in ("running", "degraded"):
        if time.monotonic() > until:
            raise SystemExit("linux_tests: the user session in the container did not start")
        time.sleep(0.3)


def _send() -> None:
    # Everything but the environment goes first, so that what was deleted here is gone there.
    clean = f"find {THERE} -mindepth 1 -maxdepth 1 ! -name .venv -exec rm -rf {{}} + && tar xf - -C {THERE}"
    _docker(*_inside(), "sh", "-c", clean, input=packed(REPO), check=True)
    _docker(*_inside(), "uv", "sync", "-q", check=True)


def main(argv: list[str]) -> int:
    if argv == ["--stop"]:
        return _docker("rm", "-f", NAME, stdout=subprocess.DEVNULL).returncode
    _container()
    _send()
    command = argv[1:] if argv[:1] == ["--run"] else ["uv", "run", "-q", "pytest", "-p", "no:cacheprovider", *argv]
    return _docker(*_inside(), *command).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
