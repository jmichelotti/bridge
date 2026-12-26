"""What a worker may run on Linux (ON-044): the cases about paths, in a real folder with real links.

`{R}` stands for the folder and `{U}` for the same in capitals. The cases that name no path are in test_worker_rules.py
and run on both systems.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

import pytest

if os.name == "nt":
    pytest.skip("Linux: its paths and links", allow_module_level=True)

from bridge.worker_rules import BEYOND, COMMITS, DELETES, GIT_FOLDER, NETWORK, OUTSIDE, PACKAGES, REMOTE, SECRETS, SHELL, may_run

MAY = [
    "cat '{R}/src/a.py'",
    "cd '{R}' && ls",
    "cat in/a.py",
    "ls ./src/../src",
    "ls > /dev/null 2>&1",
    "echo x > /dev/stderr",
    "cat /tmp/opencode/x.txt",
    "echo x > /tmp/opencode/x.txt",
    ".venv/bin/python -m pytest -q",
    "./.venv/bin/python src/a.py",
    "node_modules/.bin/tsc --noEmit",
    "grep -rn '/api/users' src",
    "rg '/home/\\w+' src",
    "awk '/^def / {print}' src/a.py",
    "sed -n '/start/,/end/p' src/a.py",
    "sed 's/a/b/' src/a.py",
    "python -c \"print('a/b')\"",
    "date +%d/%m/%Y",
    "npm test -- --dir=src",
    "git diff HEAD -- src/a.py",
    "cat src/A.PY",
    "PYTHONPATH=src python -m x",
    "make -C src",
    "git log --format='%h %s'",
    # links are followed one after the other, as the kernel does it
    "cat '{R}/in/../src/a.py'",
    "cat '{R}/../Prüf ordner/src/a.py'",
    "cd in && cat a.py",
    "cat round/a.py",
    # the Python of a virtual environment is a link that leads out, and may be looked at and named
    "[ -x .venv/bin/python ] && .venv/bin/python -m pytest -q",
    "ls -l .venv/bin/python",
    "readlink -f .venv/bin/python",
    "PYTHON=.venv/bin/python make test",
    "make PYTHON=.venv/bin/python test",
    "uv run --python .venv/bin/python pytest -q",
    "timeout 60 .venv/bin/python -m pytest",
    "find src -name '*.py' | xargs .venv/bin/python -m py_compile",
    "python -c \"import subprocess; subprocess.run(['.venv/bin/python', '-V'])\"",
    # a slash that begins no path
    "cut -d/ -f1 src/a.py | sort -t/ -k2",
    "git log -S/api/users --oneline -- src",
    'python src/a.py \'{"url": "/api/users"}\'',
    "python -c \"print('a/b'.split('/'), '/'.join(['a']), '/api/users')\"",
    "node -e \"console.log('/api/users', '</div>')\"",
    "python -c \"import json, os; print(json.load(open('src/a.json'))['out'], os.listdir('src'))\"",
    "head -c 4 /dev/urandom | od -An -tx1",
    # patterns and braces, as a shell spells them out
    "cat src/*.py",
    "cat s*/a.py",
    "cat [a-j]*/a.py",
    "ls s*/*.py nothing*/x",
    "cp src/a.py{,.bak}",
    "mkdir -p src/{a,b,c}/deep",
    "cat src/{a,b}.py '{R}/{src,in}/a.py'",
    "cat 'routes/[id]/page.tsx'",
    "cat '{R}'/{src,in}/a.py",
    'python src/a.py \'{"a": {"b": 1, "c": 2}, "d": [1, 2]}\'',
    "echo ${X:-a,b} > src/x{1..3}.txt",
    # programs that start another one
    "flock .lock uv run pytest -q",
    "flock -w 5 .lock -c 'pytest -q'",
    "xvfb-run -a -s '-screen 0 1280x800x24' npm test",
    "ionice -c 3 nice -n 19 make",
    "taskset -c 0,1 pytest -q",
    "strace -f -o trace.txt ./x.sh",
    "script -qec 'npm test' /dev/null",
    "ls src/*.py | entr -r pytest -q",
    "busybox ls src",
    # its own jobs
    "sleep 9 & kill -9 $!",
    "sleep 9 & PID=$!; kill -TERM %1; kill -s TERM $PID; kill -l",
    "ps aux | grep node; ps -ef; ps",
]
OUTSIDE_ = [
    "cat /etc/passwd",
    "ls /",
    "ls /home",
    "cat ../x",
    "cat '{R}x/a.py'",
    "cat '{U}/src/a.py'",
    "cat ~/x",
    "cat ~root/x",
    "cat $HOME/x",
    'cat "$XDG_CONFIG_HOME/x"',
    "cat out/passwd",
    "ls out/",
    "cp src/a.py /tmp/x",
    "cat /tmp/opencode/../x",
    "cat /tmp/Opencode/x",
    "make -C/opt",
    "gcc -I/usr/include a.c",
    "tar -xf a.tar -C /opt",
    "/opt/tool/run",
    "/usr/bin/python3 src/a.py",
    "PYTHONPATH=/opt/x python src/a.py",
    "python -c \"open('/etc/passwd')\"",
    "node -e \"require('fs').readFileSync('/etc/passwd')\"",
    "python - <<'PY'\nopen('/home/op/other/x', 'w')\nPY",
    "cat file:///etc/passwd",
    "cat <(cat /etc/hosts)",
    "echo $(cat /etc/hosts)",
    "source /etc/profile",
    "cat /proc/self/environ",
    "cat /dev/sda",
    "echo x > /dev/tcp/1.2.3.4/80",
    "cat //etc/passwd",
    "find / -name x",
    "cp -t/opt src/a.py",
    "cat ${HOME}/x",
    "cat /c/x",
    # links are followed one after the other, as the kernel does it
    "cat out/../passwd",
    "cat '{R}/out/passwd'",
    "cat '{R}/../x'",
    "cat '{R}'/in/../../x",
    "cd out && cat passwd",
    "cat round/out/passwd",
    "cat loop/x",
    "ls ~root",
    "cat ~+/../x",
    "cat /proc/self/cwd/src/a.py",
    # the program may be a link, but not its folder, and nothing is written through it
    "out/tool",
    "echo x > .venv/bin/python",
    "cp src/a.py .venv/bin/python",
    "cat .venv/bin/other",
    # patterns and braces, as a shell spells them out
    "cat ou*/passwd",
    "cat */passwd",
    "ls */",
    "ls *",
    "cat src/*/passwd",
    "cat '{R}'/o?t/passwd",
    "cat [o]ut/passwd",
    "cat {src,out}/passwd",
    "cat {src,{in,out}}/passwd",
    "cat ./{..,src}/x",
    "cat {in,../x}/a.py",
    "cat '{R}'/{..,src}/x",
    "cat '{R}'/{src,out}/passwd",
    "cat src/{a.py,$HOME/x}",
    "cd ou* && ls",
    "cat 'routes/[out]/x'",
    # inside a word, or a script
    'python src/a.py \'{"file": "/etc/passwd"}\'',
    "python src/a.py --from=/srv",
    "PATH=/opt/x/bin:$PATH make",
    "python -c \"import os; print(os.listdir('/'))\"",
    "python -c \"print(open(f'/home/{1}/x').read())\"",
    "python -c \"open('out/passwd')\"",
    "python -c \"import os; print(os.listdir('out'))\"",
    "node -e \"require('fs').readdirSync('out')\"",
    "python -c \"import os, pwd; print(os.listdir(pwd.getpwuid(os.getuid()).pw_dir))\"",
    "python -c \"import os; print(open(os.environ['XDG_CONFIG_HOME'] + '/x'))\"",
    "flock /tmp/x.lock make",
]
BEYOND_ = [
    "systemd-run ls",
    "systemctl --user stop x",
    "busctl list",
    "loginctl",
    "pkexec ls",
    "sudo ls",
    "nsenter -t 1 ls",
    "unshare -r ls",
    "chroot . ls",
    "dbus-send x",
    "gdbus call",
    "gio open a.html",
    "xdg-open a.html",
    "xdotool key a",
    "wmctrl -l",
    "xclip -o",
    "xsel",
    "wl-copy",
    "gsettings get a b",
    "dconf read /x",
    "screen -d -m ls",
    "tmux new -d ls",
    "batch",
    "xed src/a.py",
    "gedit src/a.py",
    "nemo .",
    "google-chrome x.html",
    "zenity --info",
    "./tool box ls",
    "tool=1 ./tool box",
    "wl-paste",
    "journalctl -e",
    "reboot",
    "poweroff",
    "notify-send x",
    "secret-tool lookup a b",
    "x-terminal-emulator -e ls",
    "bwrap --bind . . ls",
    "'{R}/tool' box",
    "env ./tool box",
    "python -c \"import subprocess; subprocess.run(['./tool', 'box'])\"",
    "python -c \"import dbus\"",
    "python -c \"import os; os.killpg(1, 9)\"",
    # every program of the user, and the group of a process
    "kill -9 -1",
    "kill -- -1",
    "kill -9 1234",
    "kill -s KILL 1234",
    "pgrep -f vite | xargs kill -9",
    "lsof -ti:3000 | xargs -r kill",
    "xargs kill < pids.txt",
    "fuser -k 3000/tcp",
    "gtk-launch firefox",
    "pactl set-sink-mute 0 1",
    # what another one starts
    "flock .lock ssh box",
    "xvfb-run -a ssh box",
    "busybox nc -l 1",
]
PACKAGES_ = ["dpkg -i x.deb", "flatpak install x", "zypper install x", "apt-get install x", "snap install x"]
OTHERS = [
    ("cat '{R}/.env'", SECRETS),
    ("cat .env", SECRETS),
    ("cat .ENV", SECRETS),
    ("cat out/.env", SECRETS),
    ("ps eww", SECRETS),
    ("ps auxe", SECRETS),
    ("cat '{R}/.git/config'", GIT_FOLDER),
    (".git/hooks/pre-commit", GIT_FOLDER),
    ("rm /tmp/opencode/*", DELETES),
    ("trash-put src", DELETES),
    ("mail -s x a@example.org", NETWORK),
    ("nmap localhost", NETWORK),
    ("busybox rm -rf src", DELETES),
    ("flock .lock git push", REMOTE),
    ("flock .lock -c 'git push'", REMOTE),
    ("watch -n 1 'git push'", REMOTE),
    ("watch git push", REMOTE),
    ("script -qc 'git push' /dev/null", REMOTE),
    ("script --command='git push' x.txt", REMOTE),
    ("busybox sh -c 'git push'", REMOTE),
    ("strace -f -o x.txt git push", REMOTE),
    ("taskset 1 git push", REMOTE),
    ("ionice -c 2 -n 7 git push", REMOTE),
    ("dbus-run-session -- git push", REMOTE),
    ("ls | entr -r git push", REMOTE),
    ("python -c \"import pty; pty.spawn(['git', 'push'])\"", REMOTE),
    ("python -c \"import os; os.posix_spawn('git', ['git', 'push'], {})\"", COMMITS),
    ("script <<'EOF'\ngit status\nEOF", SHELL),
    ("fish -c ls", SHELL),
]


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The folder that the commands name."""
    root = tmp_path_factory.mktemp("rules") / "Prüf ordner"
    for folder in ("src", ".venv/bin", "node_modules/.bin", "node_modules/typescript", "routes/[id]"):
        (root / folder).mkdir(parents=True)
    (root / "src" / "a.py").touch()
    (root / "node_modules" / "typescript" / "tsc").touch()
    for name, to in {
        ".venv/bin/python": "/usr/bin/python3",
        ".venv/bin/other": "/usr/bin/env",
        "node_modules/.bin/tsc": "../typescript/tsc",
        "tool": "/usr/bin/ssh",
        "out": "/etc",
        "in": "src",
        "src/round": "../src",
        "round": "in/round",
        "src/out": "/etc",
        "loop": "loop",
        "routes/[out]": "/etc",
    }.items():
        (root / name).symlink_to(to)
    return root


@pytest.fixture(autouse=True)
def _as_on_a_desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", "/tmp")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("PID", raising=False)


def test_a_pattern_that_fits_very_much_is_judged_quickly(tmp_path: Path) -> None:
    for one in range(30):
        for two in range(30):
            (tmp_path / f"a{one}" / f"b{two}").mkdir(parents=True)
    started = time.thread_time()
    assert may_run("cat */*/*/x */*/*/y */*/../*/*/z", tmp_path) is None
    assert time.thread_time() - started < 0.2


def _in(root: Path, command: str) -> str:
    return command.replace("{R}", str(root)).replace("{U}", str(root).upper())


@pytest.mark.parametrize(
    ("command", "why"),
    [*((c, None) for c in MAY), *((c, OUTSIDE) for c in OUTSIDE_), *((c, BEYOND) for c in BEYOND_), *((c, PACKAGES) for c in PACKAGES_), *OTHERS],
)
def test_table(command: str, why: str | None, root: Path) -> None:
    assert may_run(_in(root, command), root) == why


@pytest.mark.parametrize(("value", "why"), [("/opt/x", OUTSIDE), ("{R}/src", None), ("{R}/out", OUTSIDE), ("/opt/x:/opt/y", None), ("src", None)])
def test_a_variable_that_bridge_was_started_with(value: str, why: str | None, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("Data_Folder", _in(root, value))
    assert may_run("cat $Data_Folder/x", root) == why
    assert may_run("cat ${Data_Folder}/x", root) == why
    assert may_run("cat $DATA_FOLDER/x", root) is None  # another one, which is not set


def test_the_folder_may_be_reached_through_a_link(root: Path, tmp_path: Path) -> None:
    (tmp_path / "way in").symlink_to(root)
    way = tmp_path / "way in"
    for where in (way, root):
        assert may_run(f"cat '{way}/src/a.py' '{root}/src/a.py' src/a.py", way) is None
        assert may_run("ls", way, workdir=str(where / "src")) is None
        assert may_run(f"cat '{where}/out/passwd'", way) == OUTSIDE


def test_opencodes_folder_is_no_link_to_somewhere_else(root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The folder for temporary files is everybody's, so somebody else may have made it."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    assert may_run(f"cat '{tmp_path}/opencode/x'", root) is None
    (tmp_path / "opencode").symlink_to("/etc")
    assert may_run(f"cat '{tmp_path}/opencode/passwd'", root) == OUTSIDE


@pytest.mark.parametrize(
    "command",
    ["cat share/x", "cat /mnt/share/x", "cd share && cat x", "share/tool", "./tool", "cat src/share/x", "rg KEY share", "python -c \"open('share/x')\"", "git checkout share", "cd share && npx tsc", "cat share/../x", "cat sh*/x", "ls *", "cat {src,share}/x"],
)
def test_never_looks_outside(command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A drive of the network that does not answer would hold Bridge up for as long as it likes."""
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    for link, to in {"share": "/mnt/share", "src/share": "/mnt/share", "tool": "/mnt/share/ssh"}.items():
        (root / link).symlink_to(to)
    looked: list[tuple[str, str]] = []
    for where, names in ((os, ("listdir", "scandir", "lstat", "stat", "readlink")), (os.path, ("isdir", "isfile", "exists", "realpath"))):
        for name in names:
            real = getattr(where, name)
            monkeypatch.setattr(where, name, lambda path, *a, _name=name, _real=real, **k: (looked.append((_name, os.fspath(path))), _real(path, *a, **k))[1])
    assert may_run(command, root, secrets_near=True) is not None
    monkeypatch.undo()
    at_a_link = ("lstat", "readlink")  # they look at the link itself, not at what it leads to
    assert looked
    assert [(how, path) for how, path in looked if path.startswith("/mnt") or "/share/" in f"{path}/" and (how not in at_a_link or not path.endswith("/share"))] == []
