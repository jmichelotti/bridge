"""May a worker run this shell command? (ON-039)

opencode asks before every command of a helper that works, and Bridge answers by this rule, never the operator. A command is
taken apart the way bash does it, and every program in it is judged by its name and its arguments. What cannot be taken apart
is refused.

On Linux the same lists hold, and the paths are Linux's (`_JudgeOnLinux`, ON-044).

It judges a text. That stops accidents, and what a model tries next when it was refused. It is no wall: a script that the
worker wrote into a file can do anything.
"""
from __future__ import annotations

import os
import re
import stat
import tempfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

COMMITS = "staging, commits and branches are for the chat that asked"
REMOTE = "git that reaches a remote, or changes history or settings"
DISCARDS = "git that throws work away"
SHELL = "another shell"
BEYOND = "a program that reaches beyond this folder"
NETWORK = "the network"
PACKAGES = "installing packages"
DELETES = "deleting folders or many files at once, or by a script"
SECRETS = "a .env file, or the whole environment"
GIT_FOLDER = "the .git folder"
OUTSIDE = "a path outside this folder"
_ORDER = (COMMITS, REMOTE, DISCARDS, SHELL, BEYOND, NETWORK, PACKAGES, DELETES, SECRETS, GIT_FOLDER, OUTSIDE)

_MANY = 5  # files that one `rm` may name
_DEEP = 5  # commands inside commands
_MANY_PLACES = 20  # that one command line may go to


def may_run(command: str, root: Path, *, secrets_near: bool = False, workdir: str | None = None) -> str | None:
    """None when a worker may run it, else why not.

    ``root`` is the top of the repository, or the folder. Paths are resolved from there: too strict for a command that runs in
    a subfolder, never too loose. ``secrets_near``: a `.env` file lies in the repository, so a search by content could print it.
    ``workdir``: the folder it runs in, where the worker named one.
    """
    try:
        judge = (_Judge if os.name == "nt" else _JudgeOnLinux)(root, secrets_near)
        reasons = {*judge.runs_in(workdir or ""), *judge.text(command)}
    except (_Unclear, RecursionError, OSError, ValueError):
        return OUTSIDE
    return min(reasons, key=_ORDER.index, default=None)


# ---- taking a command line apart ----


class _Unclear(Exception):
    """It cannot be said with certainty what this runs."""


_HERE, _ABOVE = "$PWD", "$PWD/.."


@dataclass
class _Command:
    words: list[str] = field(default_factory=list)  # without their quotes. What bash fills in stays: "$NAME", and "$()" for a command
    files: list[str] = field(default_factory=list)  # what it reads or writes with < and >
    given: str | None = None  # its input, where the command line itself holds it
    before: _Command | None = None  # the one whose output is its input
    used: bool = False  # its output becomes a part of another command


_PLAIN = re.compile(r"[^\s\\'\"`$;&|<>()]+")
_PLAIN_IN_QUOTES = re.compile(r"[^\\\"`$]+")
_REDIRECT = re.compile(r"&>>?|<<<|<<-?|<>|<&|>&|>>|>\||<\(|>\(|<|>")
_NAMED = re.compile(r"\$(?:[A-Za-z_]\w*|[0-9@*#?$!-])?")
_ANSI = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.S)
_AS_BARE, _AS_WRITTEN = str.maketrans("{,}", "\ue000\ue001\ue002"), str.maketrans("\ue000\ue001\ue002", "{,}")  # the shell looks only at those outside quotes
_ONE_IN_BRACES = re.compile("\ue000([^\ue000\ue001\ue002]*)\ue002")
_IN_BRACES = re.compile("\ue000([^\ue000\ue002]*)\ue002")


def _braces(word: str) -> list[str]:
    """What the shell makes of `.env{,.example}`, before it does anything else with a word. Bare signs in it are marked."""
    if "\ue001" not in word or "\ue000" not in word:
        return [word.translate(_AS_WRITTEN)]
    words, done = [word], []
    while words:
        word = words.pop()
        for _ in range(_LINKS):
            word, changed = _ONE_IN_BRACES.subn(r"{\1}", word)  # `{}` and `{x}` stay as they are
            if not changed:
                break
        else:
            raise _Unclear
        found = _IN_BRACES.search(word)
        parts = found[1].split("\ue001") if found else []
        if len(words) + len(done) + len(parts) > _FITS:
            raise _Unclear
        if found:
            words += [word[: found.start()] + part + word[found.end() :] for part in reversed(parts)]
        else:
            done.append(word.translate(_AS_WRITTEN))
    return done


class _Splitter:
    """The simple commands of a command line, also those inside `$(…)`, backticks and brackets."""

    def __init__(self, text: str, here: set[str] | None = None) -> None:
        self.text, self.at = text, 0
        self.commands: list[_Command] = []
        self._meant: list[str] = []  # what the shell makes of the last word
        self._here = {"PWD"} if here is None else here  # the variables that hold the folder the command runs in
        self._waiting: list[tuple[str, bool, bool, _Command]] = []  # here-documents, whose text begins on the next line

    def split(self) -> list[_Command]:
        self._list("")
        return self.commands

    def _peek(self, what: str) -> bool:
        return self.text.startswith(what, self.at)

    def _list(self, closer: str, used: bool = False) -> None:
        command = _Command(used=used)

        def _next(before: _Command | None = None) -> None:
            nonlocal command
            if command.words or command.files or command.given is not None:
                self.commands.append(command)
                self._remember(command.words)
            command = _Command(before=before, used=used)

        while self.at < len(self.text):
            c = self.text[self.at]
            if c == "\n":
                self.at += 1
                if command.words or command.files or command.before is None:  # else it goes on after "a |"
                    _next()
                self._read_waiting()
            elif c.isspace():
                self.at += 1
            elif self._peek("\\\n") or self._peek("\\\r\n"):
                self.at = self.text.index("\n", self.at) + 1
            elif c == "#":
                end = self.text.find("\n", self.at)
                self.at = len(self.text) if end < 0 else end
            elif c == "(":
                self.at += 1
                _next()
                self._list(")", used)
            elif c == ")":
                self.at += 1
                _next()
                if closer:
                    return
            elif c in "<>" or self._peek("&>"):
                self._redirect(command)
            elif c == "|" and not self._peek("||"):
                self.at += 2 if self._peek("|&") else 1
                _next(before=command)
            elif c in ";&|":
                self.at += 2 if self._peek("&&") or self._peek("||") else 1
                _next()
            else:
                start = self.at
                word = self._word()
                if word.isdigit() and self.text[self.at : self.at + 1] in ("<", ">") and self.text[start : self.at] == word:
                    continue  # the number of a stream
                command.words += self._meant
                if word == "[[" and all(w in _KEYWORDS for w in command.words[:-1]):
                    self._condition(command)
        if closer:
            raise _Unclear
        _next()

    def _remember(self, words: list[str]) -> None:
        """Which variables hold this folder from here on."""
        for word in words[words[:1] in (["export"], ["local"], ["readonly"], ["declare"]) :]:
            found = _ASSIGNED.match(word)
            if found is None:
                return
            (self._here.add if word[found.end() :] == _HERE else self._here.discard)(found[1])

    def _printed(self, start: int) -> str:
        """What stands for the output of the commands from ``start`` on: the place that the last one prints, or "$()"."""
        words = self.commands[-1].words if len(self.commands) > start else []
        if not words:
            return "$()"
        name, args = _program(words[0]), words[1:]
        of = [a for a in args if not a.startswith("-")]
        if name == "pwd" or name in ("realpath", "readlink", "cygpath") and of in (["."], [_HERE]):
            return _HERE
        if name == "dirname" and of[:1] == [_HERE]:
            return _ABOVE
        if name == "git" and "rev-parse" in args:
            if "--show-toplevel" in args:
                return _HERE
            if not {"--git-dir", "--absolute-git-dir", "--git-common-dir"}.isdisjoint(args):
                return ".git"
            if "--git-path" in args:
                return "/".join([".git", *args[args.index("--git-path") + 1 :][:1]])
        return "$()"

    def _condition(self, command: _Command) -> None:
        """What stands in `[[ … ]]`. Brackets, bars and signs in it start nothing, and what comes after `=~` is no file."""
        pattern = False
        while self.at < len(self.text):
            start = self.at
            if self.text[start].isspace():
                self.at += 1
                pattern = pattern and self.text[start - 1] == "~"
                continue
            word = self._word()
            self.at += self.at == start
            if word == "=~":
                pattern = True
            elif not pattern:
                command.words.append(word or self.text[start])
            if word == "]]":
                return
        raise _Unclear

    def _redirect(self, command: _Command) -> None:
        found = _REDIRECT.match(self.text, self.at)
        assert found is not None
        sign, self.at = found[0], found.end()
        if sign.endswith("("):
            self._list(")", used=True)
            command.words.append("$()")
            return
        while self._peek(" ") or self._peek("\t"):
            self.at += 1
        if self._peek("<(") or self._peek(">("):
            self._redirect(command)
            return
        start = self.at
        word = self._word()
        if self.at == start:
            raise _Unclear
        if sign in ("<<", "<<-"):
            self._waiting.append((word, sign == "<<-", self.text[start : self.at] != word, command))
        elif sign == "<<<":
            command.given = f"{command.given or ''}{word}\n"
        elif sign not in ("<&", ">&") or not re.fullmatch(r"\d*-?", word):
            command.files += self._meant

    def _read_waiting(self) -> None:
        for word, tabs, quoted, command in self._waiting:
            lines: list[str] = []
            while self.at < len(self.text):
                end = self.text.find("\n", self.at)
                end = len(self.text) if end < 0 else end
                line = self.text[self.at : end].removesuffix("\r")
                self.at = min(end + 1, len(self.text))
                if (line.lstrip("\t") if tabs else line) == word:
                    break
                lines.append(line)
            body = "\n".join(lines)
            if not quoted:  # bash fills in variables, and what a command in it prints
                inside = _Splitter(body, self._here)
                body = inside._quoted("")
                self.commands += inside.commands
            command.given = f"{command.given or ''}{body}\n"
        self._waiting.clear()

    def _word(self) -> str:
        out: list[str] = []
        while self.at < len(self.text):
            c = self.text[self.at]
            if c.isspace() or c in ";&|<>()":
                break
            if c == "\\":
                if self._peek("\\\r\n"):
                    self.at += 3
                    continue
                following = self.text[self.at + 1 : self.at + 2]
                self.at += 2
                out.append("" if following == "\n" else following)
            elif c == "'":
                end = self.text.find("'", self.at + 1)
                if end < 0:
                    raise _Unclear
                out.append(self.text[self.at + 1 : end])
                self.at = end + 1
            elif c == '"':
                self.at += 1
                out.append(self._quoted('"'))
            elif c == "`":
                out.append(self._ticks())
            elif c == "$":
                out.append(self._filled_in(quoted=False))
            else:
                found = _PLAIN.match(self.text, self.at)
                assert found is not None
                out.append(found[0].translate(_AS_BARE))
                self.at = found.end()
        word = "".join(out)
        self._meant = _braces(word)
        return word.translate(_AS_WRITTEN)

    def _quoted(self, end: str) -> str:
        """What stands between double quotes, or with no ``end`` in the text of a here-document."""
        out: list[str] = []
        while self.at < len(self.text):
            c = self.text[self.at]
            if c == "\\":
                following = self.text[self.at + 1 : self.at + 2]
                self.at += 2
                out.append("" if following == "\n" else following if following in ("$", "`", '"', "\\") else c + following)
            elif c == "`":
                out.append(self._ticks())
            elif c == "$":
                out.append(self._filled_in(quoted=True))
            elif c == '"':
                self.at += 1
                if end:
                    return "".join(out)
                out.append(c)
            else:
                found = _PLAIN_IN_QUOTES.match(self.text, self.at)
                assert found is not None
                out.append(found[0])
                self.at = found.end()
        if end:
            raise _Unclear
        return "".join(out)

    def _ticks(self) -> str:
        end = self.at + 1
        while end < len(self.text) and self.text[end] != "`":
            end += 2 if self.text[end] == "\\" else 1
        if end >= len(self.text):
            raise _Unclear
        inside = _Splitter(re.sub(r"\\([\\`$])", r"\1", self.text[self.at + 1 : end]), self._here)
        inside._list("", used=True)
        self.commands += inside.commands
        self.at = end + 1
        return inside._printed(0)

    def _filled_in(self, quoted: bool) -> str:
        """At a `$`: what bash puts there, as far as that can be said."""
        if self._peek("$((") and self._sum():
            return "0"
        if self._peek("$("):
            self.at += 2
            start = len(self.commands)
            self._list(")", used=True)
            return self._printed(start)
        if self._peek("${"):
            start = self.at
            self.at += 2
            while not self._peek("}"):
                c = self.text[self.at : self.at + 1]
                if not c:
                    raise _Unclear
                if c == '"':
                    self.at += 1
                    self._quoted('"')
                elif c == "`":
                    self._ticks()
                elif c == "$":
                    self._filled_in(quoted)
                else:
                    self.at += 2 if c == "\\" else 1
            self.at += 1
            name = re.match(r"\$\{(\w+)([}%])", self.text[start : self.at])
            if name is not None and name[1] in self._here:
                return _HERE if name[2] == "}" else _ABOVE  # `${PWD%/*}`
            return self.text[start : self.at]
        if not quoted and self._peek('$"'):
            self.at += 2
            return self._quoted('"')
        if not quoted and self._peek("$'"):
            found = _ANSI.match(self.text, self.at)
            if found is None or re.search(r"\\[^\\'\"ntr]", found[1]):
                raise _Unclear
            self.at = found.end()
            return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t", "r": "\r"}.get(m[1], m[1]), found[1])
        found = _NAMED.match(self.text, self.at)
        assert found is not None
        self.at = found.end()
        return _HERE if found[0][1:] in self._here else found[0]

    def _sum(self) -> bool:
        """Step over `$((…))`. False when it is a command after all."""
        depth, end = 2, self.at + 3
        while depth and end < len(self.text):
            depth += {"(": 1, ")": -1}.get(self.text[end], 0)
            end += 1
        if depth or self.text[end - 2 : end] != "))":
            return False
        if re.search(r"\$\((?!\()|`", self.text[self.at + 3 : end]):
            raise _Unclear
        self.at = end
        return True


# ---- what a program is known for ----


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


_KEYWORDS = _set("if then elif else fi while until do done ! { } esac coproc")
_ASSIGNED = re.compile(r"([A-Za-z_]\w*)(?:\[[^\]]*\])?\+?=")

_SHELLS = _set("sh bash dash ash")
_OTHER_SHELLS = _set("powershell pwsh cmd wsl zsh fish ksh mksh yash rbash csh tcsh nu xonsh elvish cscript wscript mshta expect tclsh wish parallel")
_CMDLET = re.compile(r"(?:remove|invoke|start|stop|set|new|copy|move|rename|clear|out|add)-(?:item|itemproperty|process|service|content|file|webrequest|restmethod|expression|command)")
_REACHES_BEYOND = _set(
    # other machines
    "ssh ssh-add ssh-agent ssh-keygen ssh-copy-id scp sftp rsync rclone telnet nc ncat netcat socat ftp tftp gh glab hub docker docker-compose podman kubectl helm tailscale "
    "aws gcloud az terraform heroku vercel netlify firebase wrangler flyctl twine psql mysql mysqldump mongosh mongo redis-cli sqlcmd "
    # other agents
    "claude codex vibe vibe-acp vibe-app-server opencode agy gemini aider goose copilot cursor cursor-agent ollama llm "
    # the PC, its programs and its screen
    "reg regedit regsvr32 rundll32 schtasks at crontab sc net netsh systemctl service launchctl wmic msiexec setx icacls takeown diskpart bcdedit vssadmin fsutil cmdkey certutil bitsadmin subst mount umount "
    "taskkill tskill pkill killall shutdown logoff runas sudo su doas psexec start explorer open xdg-open cygstart code notepad chrome msedge firefox clip gpg webbrowser "
    # the same on Linux: the system and its session
    "systemd-run systemd-inhibit busctl loginctl journalctl hostnamectl timedatectl localectl machinectl coredumpctl networkctl resolvectl udisksctl bluetoothctl nmcli reboot poweroff halt init telinit pkexec run0 "
    "runuser setpriv sg newgrp nsenter unshare chroot bwrap firejail proot start-stop-daemon sshfs fusermount fusermount3 batch screen tmux byobu zellij "
    # its desktop
    "dbus-send gdbus qdbus gio gvfs-open kde-open exo-open gtk-launch dex xdg-email xdg-mime xdg-settings xdotool ydotool wmctrl xte xkill xrandr xset xclip xsel wl-copy wl-paste zenity kdialog yad notify-send gsettings dconf "
    "secret-tool scrot gnome-screenshot flameshot maim grim pactl wpctl amixer pulseaudio spd-say espeak aplay paplay mpv vlc ffplay cinnamon-session-quit gnome-session-quit xfce4-session-logout "
    "xed gedit gnome-text-editor pluma mousepad kate kwrite geany leafpad featherpad codium subl zed nemo nautilus thunar dolphin caja pcmanfm "
    "google-chrome google-chrome-stable google-chrome-beta chromium chromium-browser brave brave-browser microsoft-edge microsoft-edge-stable vivaldi opera epiphany konqueror falkon firefox-esr "
    "x-www-browser www-browser gnome-www-browser sensible-browser x-terminal-emulator gnome-terminal konsole xterm uxterm xfce4-terminal mate-terminal tilix terminator alacritty kitty wezterm ghostty"
)
# Of these names, the ones that a project gives its own programs and modules too.
_EVERYDAY = _set("init batch script screen mail halt watch start open service hub host code net at clip mount")
_NETWORK_PROGRAMS = _set("curl wget aria2c http https xh nslookup ping dig host tracert traceroute whois lynx w3m nmap mail mailx sendmail msmtp mutt")

# Programs that start the one in their arguments, with their options that take a value of their own.
_STARTERS: dict[str, frozenset[str]] = {
    "env": _set("-u --unset -C --chdir"),
    "timeout": _set("-k --kill-after -s --signal"),
    "nohup": frozenset(),
    "time": _set("-f --format -o --output"),
    "nice": _set("-n --adjustment"),
    "stdbuf": _set("-i -o -e --input --output --error"),
    "setsid": frozenset(),
    "command": frozenset(),
    "builtin": frozenset(),
    "exec": _set("-a"),
    "winpty": frozenset(),
    "xargs": _set("-I -n -P -L -d -a -E -s --max-args --max-procs --max-lines --max-chars --delimiter --arg-file"),
    "flock": _set("-w --wait --timeout -E --conflict-exit-code"),
    "ionice": _set("-c --class -n --classdata -p --pid -P --pgid -u --uid"),
    "taskset": frozenset(),
    "strace": _set("-a -b -e -E -I -o -O -p -P -s -S -u -U -X"),
    "ltrace": _set("-a -A -D -e -F -l -n -o -p -s -u -w -x"),
    "valgrind": frozenset(),
    "unbuffer": frozenset(),
    "fakeroot": _set("-l --lib --faked -s -i -b"),
    "xvfb-run": _set("-e --error-file -f --auth-file -n --server-num -p --xauth-protocol -s --server-args -w --wait"),
    "dbus-run-session": _set("--config-file --dbus-daemon"),
    "entr": frozenset(),
    "busybox": frozenset(),
}
_FIRST_AN_ARGUMENT = _set("timeout taskset flock")  # of their own: the time, the processors, the file
_UV_OPTIONS = _set("--project --directory --cache-dir --config-file --color")
_UV_RUN_OPTIONS = _UV_OPTIONS | _set(
    "--with --with-editable --with-requirements --extra --no-extra --group --no-group --only-group --python -p --env-file --index --default-index --index-url -i --extra-index-url --find-links -f "
    "--package --refresh-package --reinstall-package --upgrade-package -P --config-setting -C --link-mode --resolution --prerelease --exclude-newer --python-platform"
)
_RUNNERS = _set("poetry pipenv pdm hatch rye")  # `poetry run x`

# The package managers: what is known to install nothing, or what is known to install.
_NPM_OPTIONS = _set("--prefix -C -w --workspace --loglevel --registry --cache --userconfig --script-shell")
_NPM_MAY = _set("test t tst run run-script start stop restart ls list ll la explain why prefix root bin help pack")
_YARN_MAY_NOT = _set("install i add remove rm un uninstall up update upgrade dlx create x global link ln unlink import publish fetch store setup env deploy self-update set info view outdated audit search login logout whoami npm version")
_PIP_MAY = _set("list show freeze check help debug inspect")
_UV_MAY = _set("run sync lock tree export venv build version help format init")
_UV_MAY_TOO = _set("pip:list pip:show pip:freeze pip:tree pip:check python:list python:find python:dir cache:dir tool:list tool:dir")
_NOT = {  # program -> its subcommands that fetch or change what is installed
    "cargo": _set("install add remove rm update uninstall publish login owner yank"),
    "go": _set("install get"),
    "gem": _set("install update uninstall push"),
    "bundle": _set("install update add"),
    "composer": _set("install require update remove global create-project"),
    "dotnet": _set("add tool nuget workload"),
    "conda": _set("install create update remove uninstall env"),
    "mamba": _set("install create update remove uninstall env"),
    "poetry": _set("install add remove update publish self"),
    "pipenv": _set("install uninstall update sync"),
    "pdm": _set("install add remove update sync publish self"),
    "rye": _set("add remove sync install fetch publish self"),
    "deno": _set("install add remove uninstall upgrade publish"),
    "playwright": _set("install install-deps uninstall"),
}
_ALWAYS_PACKAGES = _set("uvx bunx pipx apt apt-get brew choco winget scoop dnf yum pacman snap nuget corepack nvm fnm volta pyenv rustup dpkg aptitude flatpak zypper rpm nix-env")

_GIT_LOOKS = _set(
    "status diff log show blame annotate grep ls-files ls-tree rev-parse rev-list merge-base cat-file check-ignore check-attr describe shortlog whatchanged name-rev for-each-ref show-ref show-branch "
    "diff-tree diff-index diff-files range-diff cherry count-objects var version help merge-tree"
)
_GIT_REMOTE = _set(
    "push pull fetch clone ls-remote send-pack fetch-pack remote submodule rebase config filter-branch filter-repo replace update-ref gc prune repack reflog fast-import svn p4 send-email request-pull "
    "imap-send credential daemon instaweb maintenance lfs"
)
_GIT_DISCARDS = _set("reset restore clean stash")
_GIT_OPTIONS = _set("-C --git-dir --work-tree --namespace --exec-path --config-env")
_GIT_STARTS_A_PROGRAM = re.compile(r"alias\.|include|core\.(?:fsmonitor|sshcommand|editor|askpass|hookspath|gitproxy)|diff\.external|sequence\.editor|credential\.|gpg\.|filter\.|.*\.(?:textconv|command|cmd|driver|tool)\b", re.I)
_GIT_BRANCH_CHANGES = _set("-d -D -m -M -c -C -f -u -t --delete --move --copy --force --edit-description --set-upstream-to --unset-upstream --track --no-track --create-reflog")
_GIT_TAG_CHANGES = _set("-a -s -u -f -d -m -F -e --annotate --sign --local-user --force --delete --message --file --edit --create-reflog")
_GIT_LISTS = re.compile(r"-l|-n\d*|--(?:list|contains|no-contains|merged|no-merged|points-at)(?:=.*)?")

# Programs whose first argument is no file but what to look for or to do: their options with a value, and those that stand in for it.
_GREP = _set("grep egrep fgrep")
_PATTERN_FIRST = {
    **dict.fromkeys(_GREP, "efABCmdD"),
    "rg": "efgtTABCmjMrEd",
    "ag": "ABCGm",
    "ack": "ABCm",
    "sed": "efl",
    **dict.fromkeys(("awk", "gawk", "mawk"), "Fvfe"),
    "jq": "f",
}
_PATTERN_LONG = _set("--regexp --file --glob --iglob --type --type-not --include --exclude --exclude-dir --expression --max-count --context --after-context --before-context --max-depth --replace --ignore --ignore-dir --field-separator --assign --source")
_GIVES_PATTERN = _set("-e --regexp --expression --source")
_NAMES_FILE = _set("-f --file --exclude-from")
_NOT_FILES = _set("--exclude --exclude-dir --ignore --ignore-dir --include --glob --iglob")  # the word after it is a pattern, whatever the program
_SEPARATOR = {"cut": "-d", "paste": "-d", "sort": "-t", "join": "-t", "column": "-s"}  # and the one after this is a sign
_TEXT_ONLY = _set("echo printf : true false alias")
_NAMES_ONLY = _set("ls test [ [[ stat find")  # they show that a file is there, not what is in it
_ONLY_NAMES = _set("-l -L -c -q --files-with-matches --files-without-match --count --count-matches --quiet --silent --files")  # searches that print no line
_READERS = _GREP | _set("rg ag ack cat head tail less more sed awk gawk mawk sort uniq cut strings xxd od hexdump base64 diff cmp nl tac paste comm join fold fmt rev bat jq")
_FIND_PATTERNS = _set("-name -iname -path -ipath -wholename -iwholename -regex -iregex -lname -ilname")
_FIND_STARTS = _set("-exec -execdir -ok -okdir")
# Searches that go through links by themselves when they are told so: with this letter, or one of these words.
_FOLLOWS = {
    **dict.fromkeys(_GREP, ("-R", "--dereference-recursive")),
    "rg": ("-L", "--follow"),
    "ag": ("-f", "--follow"),
    **dict.fromkeys(("fd", "fdfind"), ("-L", "--follow")),
    "find": ("-L", "-follow"),
}
_IN_GITS_FOLDER = ("HEAD", "index", "config")  # for "would this pattern fit one there?"
_JUST_A_VARIABLE = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)\})")
_SECRET_NAMES = (".env", "prod.env", ".env.local", "x.env.y")  # for "would this pattern fit one?"

# ---- scripts ----

_PYTHON = re.compile(r"(?:python|pypy)[\d.]*w?|py")
_OTHER_INTERPRETERS = _set("node nodejs deno bun ruby perl php lua rscript")
_SCRIPT_REACHES = re.compile(r"\b(?:winreg|ctypes|win32api|webbrowser)\b|\bos\.(?:startfile|killpg|kill)\b|\bprocess\.kill\b|\b(?:import|from)\s+(?:dbus|pydbus|dasbus|gi\.repository|Xlib|pyautogui|pynput|secretstorage)\b")
_SCRIPT_NETWORK = re.compile(
    r"\bimport\s+(?:[\w.]+\s*,\s*)*(?:requests|urllib3|urllib(?!\.parse\b)|httpx|aiohttp|socket|smtplib|ftplib|imaplib|poplib|paramiko|telnetlib|websockets?|http\.client)\b"
    r"|\bfrom\s+(?:requests|urllib3|urllib(?!\.parse\b|\s+import\s+parse\b)|httpx|aiohttp|socket|smtplib|ftplib|imaplib|poplib|paramiko|telnetlib|websockets?|http\.client)\b"
    r"|\b(?:require\(|from\s)\s*['\"](?:node:)?(?:https?|http2|net|tls|dgram|axios|node-fetch|undici|got|ws|ssh2)['\"]"
    r"|\b(?:__import__|import_module)\(\s*['\"](?:requests|urllib3|urllib(?!\.parse\b)|httpx|aiohttp|socket|http\.client)\b|\bopen_connection\("
)
_SCRIPT_FETCH = re.compile(r"(?<![\w.])fetch\s*\(")
_SCRIPT_DELETES = re.compile(
    r"\brmtree\b|\bos\.(?:remove|unlink|rmdir|removedirs)\b|\.(?:unlink|rmdir)\(|\bfrom\s+os\s+import\b[^\n]*\b(?:remove|unlink|rmdir|removedirs)\b|\bsend2trash\b|\b(?:rm|rmdir|unlink)Sync\b"
    r"|\bfs(?:\.promises)?\.(?:rm|rmdir|unlink)\b|\brimraf\b|\bFile\.(?:delete|unlink)\b|\bFileUtils\.rm"
)
_SCRIPT_DELETES_TOO = re.compile(r"(?<![\w.])unlink\b|\b(?:rm|rmdir)\s*\(")  # in JavaScript and Perl
_SCRIPT_PACKAGES = re.compile(r"\bpip\.main\(|\bpip\._internal\b|\bfrom\s+pip\b")
_WHOLE = r"(?:[\w.]+\(\s*){0,5}(?:\{\s*(?:\*\*|\.\.\.)\s*)?(?:\b(?:os\.)?environ|\bprocess\.env)\b(?:\.copy\(\))?"
_SCRIPT_ENVIRONMENT = re.compile(
    rf"\b(?:print|dumps?|write|log|info|debug|warn|error|table|dir|stringify|inspect|pprint)\(\s*{_WHOLE}\s*[,)}}]"
    r"|\benviron\.(?:items|values)\(|\bObject\.(?:entries|values)\(\s*process\.env\s*\)|\bdotenv_values\b"
    rf"|\bfor\s+\w+(?:\s*,\s*\w+)?\s+in\s+{_WHOLE}(?!\s*[.\[])|\bfor\s*\(\s*(?:const|let|var)\s[^()\n]{{1,60}}\s(?:in|of)\s+{_WHOLE}(?!\s*[.\[])"
    r"|%ENV\b|\$_ENV\b(?!\s*\[)|\bENV\.(?:to_h|to_a|each|map|values|inspect|sort)\b|\b(?:pp?|puts|print)\s+ENV\b(?!\s*[\[.])"
)
_HOME_NAMED = (
    r"(?:\b(?:os\.)?(?:environ(?:\.get\(|\[)|getenv\()\s*['\"](?:HOME|HOMEPATH|USERPROFILE|(?:LOCAL)?APPDATA|XDG_\w+)['\"][^()\[\]\n]{0,40}[)\]]"
    r"|\bprocess\.env\.(?:HOME|HOMEPATH|USERPROFILE|(?:LOCAL)?APPDATA|XDG_\w+)\b)"
)
_SCRIPT_HOME = re.compile(  # the home folder, and the one above
    r"\bPath\.home\(|\bhomedir\(|\bpw_dir\b|\bos\.pardir\b|\bcwd\(\)\s*\.parents?\b|\bdirname\(\s*(?:os\.getcwd|process\.cwd|Path\.cwd)\("
    rf"|\b(?:join|open|Path|resolve|\w+Sync|listdir|scandir|walk|i?glob|exists|isfile|isdir|chdir)\(\s*{_HOME_NAMED}|{_HOME_NAMED}\s*\)?\s*[+/]|\{{\s*{_HOME_NAMED}\s*\}}[/\\]"
)
_SCRIPT_SECRET = re.compile(r"['\"`]([^'\"`\n]*\.env(?:\.[\w-]+)*)['\"`]", re.I)
_SCRIPT_GIT_FOLDER = re.compile(r"['\"`](?:[^'\"`\n]*[/\\])?\.git[/\\]+[\w.]|['\"`]\.git['\"`]\s*\)?\s*/\s*['\"`\w]|\bjoin\([^()\n]{0,200}['\"`]\.git['\"`]\s*,", re.I)
_SCRIPT_ROUTE = re.compile(r"(\.(?:get|post|put|patch|delete|head|options|websocket_connect|goto)\(\s*)(['\"`])/[^'\"`\n]{0,1000}\2")  # of a web app
_SCRIPT_AWAY = re.compile(r"(['\"`])((?:\.\.(?=[/\\'\"`])|~(?=[/\\'\"`])|[A-Za-z]:[/\\]|/(?:[A-Za-z]|tmp|etc|usr|var|home|root|opt|mnt|proc|dev|bin|sbin)(?=[/'\"`])|\\\\\\\\|\$\{?\w|\$\(\))[^'\"`\n]{0,1000})")
_SCRIPT_NAME = re.compile(r"['\"`]([\w. \-]+)[/\\][^'\"`\n]{0,1000}['\"`]")
# On Linux: whatever begins with a slash, if there is such a folder at the top. `'/'` alone is mostly a sign, and `'data'` a word, unless something opens it.
_SCRIPT_AWAY_ON_LINUX = re.compile(r"(['\"`])((?:\.\.(?=[/'\"`])|~(?=[/'\"`])|/(?=[\w.])|\$\{?\w|\$\(\))[^'\"`\n]{0,1000})")
_SCRIPT_OPENS = re.compile(r"\b(?:open|Path|listdir|scandir|walk|chdir|i?glob|\w+Sync)\(\s*(['\"`])(/|[\w. \-]+)\1")
_SCRIPT_STARTS = re.compile(r"\bsubprocess\b|\bos\.(?:system|popen|exec\w*|(?:posix_)?spawn\w*)\b|\bpty\.spawn\b|\bchild_process\b|\bPopen\b|\bcreate_subprocess_\w+|\bsystem\s*\(")
_SCRIPT_STRING = re.compile(r"(['\"])((?:\\.|(?!\1)[^\\\n]){0,2000})\1(\s*,\s*\[?\s*(?=['\"]))?")

# ---- paths ----

_URL = re.compile(r"\b(?!file:)[a-z][a-z0-9+.-]{0,20}://\S*", re.I)
_VARIABLE = re.compile(r"\$\{(\w+)[^}]{0,200}\}|\$(\w+)|%(\w+(?:\(x86\))?)%")
_HOMES = _set("HOME HOMEPATH USERPROFILE XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME XDG_RUNTIME_DIR")
# Where in a word a path may begin that leads out: at its start, after a short option, and after what separates.
_AWAY = re.compile(r"(?:^-\w|^|:-|[=:,;@(<>\"'\[{|\s])(?=\.\.(?:[/\\]|$)|~(?:[/\\]|$)|[A-Za-z]:[/\\]|/[A-Za-z](?:/|$)|\\\\|\$\{?\w|\$\(\)|%\w)")
_AWAY_ON_LINUX = re.compile(r"(?:^-\w|^|:-|[=:,;@(<>\"'\[{|\s])(?=\.\.(?:/|$)|~(?:[A-Za-z_+-][\w.-]*)?(?:/|$)|/|\$\{?\w|\$\(\))")
_FILLED_IN = re.compile(r"^(?:\$\(\)|\$\{[^}]*\}|\$(?:\w+|[@*])|%\w+%)(?=[/\\]|$)")
_ESCAPES = re.compile(r"(?:\\(?:[abefnrtv\\]|[0-7]{1,3}|x[0-9a-fA-F]{1,2}))+")  # `\\n` is no file
_AFTER_SIGN = re.compile(r"-{0,2}[\w.\-]+=(.*)", re.S)
_SECRET = re.compile(r"(?:^|[/\\:=])(?!\.env\.example$)[^/\\:]*\.env(?!\.example$)(?:\.[^/\\:]*)?(?::[^/\\]*)?$")
_IN_GIT_FOLDER = re.compile(r"(?:^|[/\\:=])(?:\.git[. ]*|git~\d)(?=[/\\]|$)")
_EXCLUDES = re.compile(r":(?:!|\^|\(exclude)|!")  # `:!x` and `!x`: everything but x
_SOME = re.compile(r"[*?\[{]")
_NO_FILE = re.compile(r"/dev/(?:null|zero|full|u?random|std(?:in|out|err)|tty|fd/\d+)")  # on Linux
_A_SETTING = re.compile(r"[A-Z][A-Z0-9_]*=")  # `make PYTHON=…`
_LOOKS_AT = _NAMES_ONLY | _set("readlink realpath file uv")  # they do not write to what they are given
_LINKS = 40  # that one path may go through: as many as the kernel follows
_FITS = 500  # places that the patterns of one command line are looked for in
_LONGEST = 4096  # path that the kernel takes
_BELOW = 50_000  # names that one command line is looked for links among


def _program(word: str) -> str:
    return re.sub(r"\.(?:exe|cmd|bat|com)$", "", re.split(r"[/\\]", word.lower())[-1])


def _options(args: list[str], letters: str = "", longs: frozenset[str] = frozenset()) -> tuple[list[tuple[str, str]], list[str]]:
    """The options, each with its value or "", and the other arguments. ``letters`` and ``longs`` are the options that take a value."""
    options: list[tuple[str, str]] = []
    rest: list[str] = []
    left = iter(args)
    for word in left:
        if word == "--":
            rest += left
        elif word.startswith("--"):
            name, sign, value = word.partition("=")
            options.append((name, value if sign or name not in longs else next(left, "")))
        elif word.startswith("-") and len(word) > 1:
            for n, letter in enumerate(word[1:], 2):
                takes = letter in letters
                options.append((f"-{letter}", (word[n:] or next(left, "")) if takes else ""))
                if takes:
                    break
        else:
            rest.append(word)
    return options, rest


def _after_options(args: list[str], with_value: frozenset[str]) -> list[str]:
    """The arguments from the first that is no option."""
    at = 0
    while at < len(args) and args[at].startswith("-") and args[at] != "-":
        if args[at] == "--":
            return args[at + 1 :]
        at += 2 if args[at] in with_value else 1
    return args[at:]


def _fits_a_secret(pattern: str) -> bool:
    last = re.split(r"[/\\]", pattern.lower())[-1]
    return any(fnmatchcase(name, last) for name in _SECRET_NAMES)


def _leaves_secrets_out(patterns: Iterable[str]) -> bool:
    given = [p.lower() for p in patterns]
    return all(any(fnmatchcase(name, p) for p in given) for name in _SECRET_NAMES)


def _spelled_out(word: str) -> list[str]:
    """What a program makes of a pattern such as `src/{a,b}` that the shell has left to it. A word with quotes or blanks in it
    is a text in braces."""
    words, done = [word], []
    while words:
        word = words.pop()
        found = None if re.search(r"[\s\"']", word) else re.search(r"(?<!\$)\{([^{},]*(?:,[^{},]*)+)\}", word)
        if found is None:
            done.append(word)
        else:
            words += [word[: found.start()] + part + word[found.end() :] for part in found[1].split(",")]
        if len(words) + len(done) > _FITS:
            raise _Unclear
    return done


# ---- git ----


def _git(args: list[str], exists: bool) -> str | None:
    """Why git may not do this. ``exists``: one of the arguments is a file here."""
    at = 0
    while at < len(args) and args[at].startswith("-"):
        if args[at] in ("--version", "--help", "-v", "-h"):
            return None
        if args[at].startswith("-c"):
            setting = args[at][2:] or " ".join(args[at + 1 : at + 2])
            if _GIT_STARTS_A_PROGRAM.match(setting) and not setting.lower().startswith("alias."):  # an alias is a subcommand on no list
                return REMOTE
            at += 1 if args[at][2:] else 2
        else:
            at += 2 if args[at] in _GIT_OPTIONS else 1
    if at >= len(args):
        return None
    sub, rest = args[at], args[at + 1 :]
    if sub in _GIT_LOOKS or _git_only_looks(sub, rest):
        return None
    if sub in _GIT_REMOTE:
        return REMOTE
    if sub in _GIT_DISCARDS or sub == "checkout" and not {"-b", "-B", "--orphan", "-t", "--track", "--detach"} & set(rest) and ("--" in rest or "." in rest or exists):
        return DISCARDS
    return COMMITS


def _git_only_looks(sub: str, rest: list[str]) -> bool:
    """For the subcommands that look with some arguments and change something with others."""
    first = rest[0] if rest else ""
    names = [a for a in rest if not a.startswith("-")]
    flags = {a.partition("=")[0] for a in rest if a.startswith("-")}
    if sub in ("stash", "worktree"):
        return first == "list" or (sub == "stash" and first == "show")
    if sub == "config":
        options, values = _options(rest, "f", _set("--file --type --default --blob --get --get-all --get-regexp"))
        given = {name for name, _value in options}
        if given & {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l"} or values[:1] in (["get"], ["list"]):
            return True
        return len(values) == 1 and not given & {"--unset", "--unset-all", "--add", "--replace-all", "--edit", "-e", "--remove-section", "--rename-section"}
    if sub == "remote":
        return not names or first == "get-url"
    if sub in ("branch", "tag"):
        changes = _GIT_BRANCH_CHANGES if sub == "branch" else _GIT_TAG_CHANGES
        return not flags & changes and (not names or any(_GIT_LISTS.fullmatch(a) for a in rest))
    if sub == "submodule":
        return first in ("", "status", "summary")
    if sub == "notes":
        return first in ("", "list", "show")
    if sub == "reflog":
        return first in ("", "show", "list", "exists") or first.startswith("-")
    if sub == "bisect":
        return first == "log"
    if sub == "symbolic-ref":
        return len(names) == 1 and not flags & {"-d", "--delete"}
    if sub == "clean":
        return any(a == "--dry-run" or re.fullmatch(r"-[a-zA-Z]*n[a-zA-Z]*", a) for a in rest)
    if sub == "apply":
        return bool(flags & {"--check", "--stat", "--numstat", "--summary"})
    if sub == "lfs":
        return first in ("ls-files", "status", "version")
    return False


def _ends_others(args: list[str], jobs: set[str]) -> bool:
    """Whether `kill` is given more than jobs of its own, as in `kill %1` and `kill -9 $!`. `-1` is every program of the user, and a
    minus before another number a group. ``jobs``: the variables that hold one."""
    of = args[2:] if args[:1] in (["-s"], ["-n"], ["--signal"]) else args[1:] if args and args[0].startswith("-") and args[0] != "--" else args
    return any(a != "--" and not re.fullmatch(r"%\d*", a) and not _is_a_job(a, jobs) for a in of)


def _is_a_job(word: str, jobs: set[str]) -> bool:
    named = _JUST_A_VARIABLE.fullmatch(word)
    return word == "$!" or named is not None and (named[1] or named[2]) in jobs


def _find_looks_in(args: list[str]) -> tuple[list[str], list[str]]:
    """What `find` is told before its folders, and the folders."""
    own = next((n for n, a in enumerate(args) if not re.match(r"-[HLPO]", a)), len(args))
    until = next((n for n in range(own, len(args)) if args[n].startswith(("-", "(", "!"))), len(args))
    return args[:own], args[own:until]


def _changes_in_place(name: str, args: list[str]) -> bool:
    if name in ("perl", "ruby"):
        return any(re.match(r"-[lnpaws0-9]*i", a) for a in args)
    return name in ("dos2unix", "unix2dos") or name == "sed" and any(re.match(r"-[a-zA-Z]*i|--in-place", a) for a in args)


# ---- packages ----


def _packages(name: str, args: list[str]) -> bool:
    """Whether this fetches a package, or changes which are installed."""
    if name in _ALWAYS_PACKAGES or name == "npx" and args:
        return True
    if name == "npm":
        rest = _after_options(args, _NPM_OPTIONS)
        return bool(rest) and rest[0] not in _NPM_MAY and rest != ["version"] and rest[:2] not in (["config", "get"], ["config", "list"])
    if name in ("yarn", "pnpm", "bun"):
        words = [a for a in args if not a.startswith("-")]
        until = next((n for n, word in enumerate(words) if word in ("run", "exec", "test")), len(words))
        return name == "yarn" and not words and args != ["-v"] or not _YARN_MAY_NOT.isdisjoint(words[:until])  # `yarn` alone installs
    if re.fullmatch(r"pip[\d.]*", name):
        rest = _after_options(args, frozenset())
        return bool(rest) and rest[0] not in _PIP_MAY and rest[:2] not in (["config", "list"], ["config", "get"])
    if name == "uv":
        rest = _after_options(args, _UV_OPTIONS)
        return bool(rest) and rest[0] not in _UV_MAY and ":".join(rest[:2]) not in _UV_MAY_TOO
    rest = _after_options(args, frozenset())
    if name == "go" and rest[:1] == ["run"]:
        return any("@" in a for a in rest)
    return bool(rest) and rest[0] in _NOT.get(name, ())


# ---- the judge ----


class _Judge:
    def __init__(self, root: Path, secrets_near: bool) -> None:
        self._root = os.path.abspath(root)
        self._secrets_near = secrets_near
        self._looked: dict[str, tuple[str, bool]] = {}  # path -> where it really leads, and whether it is there
        places = (self._root, os.path.join(os.path.abspath(tempfile.gettempdir()), "opencode"))
        self._inside = [self._real(place) for place in places]
        self._drives = {os.path.splitdrive(place)[0].lower() for place in (*places, *self._inside)}
        self._places = [self._root]  # and the folders the command goes into
        self._names: dict[str, set[str]] = {}  # what lies in such a place
        self._own: set[str] = set()  # variables the command sets itself
        self._jobs: set[str] = set()  # and those that hold nothing but a program it has started: `PID=$!`
        self._finds_git = False  # a search in it gives the names of git's own files too
        self._seen_below = 0
        self._out: dict[tuple[str, int], bool] = {}
        self._depth = 0

    def runs_in(self, folder: str) -> Iterator[str]:
        """The reasons against the folder that a command runs in."""
        yield from self._path(folder)
        if folder and not self._leads_out(folder):
            self._go_to(folder)

    def text(self, command: str) -> Iterator[str]:
        """The reasons against a command line."""
        commands = _Splitter(command).split()
        for c in commands:
            if c.words[:1] in (["cd"], ["pushd"]) and len(c.words) > 1:
                if not self._leads_out(c.words[-1]):  # else it is refused, and nobody has to look there: that can take long on the network
                    self._go_to(c.words[-1])
                    if len(self._places) > _MANY_PLACES:
                        raise _Unclear
            elif c.words[:1] in (["for"], ["select"], ["read"]):
                self._own |= {self._key(w) for w in c.words[1:]}
            else:
                self._own |= {self._key(found[1]) for found in map(_ASSIGNED.match, c.words[c.words[:1] in (["export"], ["local"], ["readonly"]) :][:1]) if found}
        self._note_jobs(commands)
        self._finds_git = self._finds_git or any(self._finds_gits_files(c) for c in commands)
        if self._depth >= _DEEP:
            raise _Unclear
        self._depth += 1
        try:
            for c in commands:
                yield from self._command(c)
        finally:
            self._depth -= 1

    def _note_jobs(self, commands: list[_Command]) -> None:
        others: set[str] = set()  # they hold something else, at least for a while
        for c in commands:
            words = c.words[next((n for n, w in enumerate(c.words) if w not in _KEYWORDS), 0) :]
            if words[:1] in (["for"], ["select"]):
                (self._jobs if words[3:] and all(_is_a_job(w, self._jobs) for w in words[3:]) else others).update(words[1:2])
                continue
            if words[:1] in (["read"], ["mapfile"], ["readarray"], ["printf"], ["getopts"]):
                others.update(words[1:])
            for word in words:
                found = _ASSIGNED.match(word)
                if found:
                    (self._jobs if _is_a_job(word[found.end() :], self._jobs) else others).add(found[1])
        self._jobs -= others

    def _command(self, c: _Command) -> Iterator[str]:
        for name in c.files:
            yield from self._path(name)
        words, at = c.words, 0
        while at < len(words):
            if words[at] in _KEYWORDS:
                at += 1
            elif words[at] == "function":
                at += 2
            elif _ASSIGNED.match(words[at]):
                yield from self._looked_at(words[at])
                at += 1
            else:
                break
        words = words[at:]
        if words[:1] == ["case"]:
            raise _Unclear
        if words[:1] in (["for"], ["select"]):
            for word in words[3:]:
                yield from self._path(word)
        elif words:
            yield from self._run(words, c)

    def _run(self, words: list[str], c: _Command, fed: bool = False) -> Iterator[str]:
        """The reasons against one program with its arguments. ``fed``: it gets names of files from another one."""
        word, args = words[0], words[1:]
        name = _program(word)
        if re.match(r"https?://", word, re.I):  # `uv run https://…`
            yield NETWORK
            return
        if "$" in name or "`" in name or _SOME.search(word) and word not in ("[", "[["):
            yield OUTSIDE  # nobody can say what that starts
            return
        if re.search(r"[/\\]", word):
            yield from self._where_it_lies(word)
        if args == ["--version"] or args == ["--help"]:
            return
        if name in _EVERYDAY and self._is_the_projects(word):
            for a in args:
                yield from self._path(a)
            return
        for other in self._leads_to(word):
            if other != name and not (_PYTHON.fullmatch(other) and _PYTHON.fullmatch(name)):
                yield from self._run([other, *args], c, fed)
        if name.startswith("git-"):
            name, args = "git", [name[4:], *args]

        if name in ("eval", "trap"):
            yield from self.text(" ".join(args) if name == "eval" else " ".join(args[:1]))
            return
        if name == "watch":  # it gives its arguments to a shell
            yield from self.text(" ".join(_after_options(args, _set("-n --interval -q --equexit"))))
            return
        if name == "script":  # it runs a command line, or a shell, and writes down what that prints
            options, rest = _options(args, "cBEIOTmo", _set("--command --log-in --log-out --log-io --log-timing --echo --logging-format --output-limit"))
            commands = [value for o, value in options if o in ("-c", "--command")]
            if not commands:
                yield SHELL
            for command in commands:
                yield from self.text(command)
            for a in (*rest, *(value for o, value in options if o not in ("-c", "--command"))):
                yield from self._path(a)
            return
        inner = self._started(name, args)
        if inner is not None:
            tail = next((n for n, (a, b) in enumerate(zip(reversed(args), reversed(inner))) if a != b), min(len(args), len(inner)))
            for a in args[: len(args) - tail]:  # its own words
                yield from self._looked_at(a) if name in _LOOKS_AT else self._path(a)
            if name == "env" and any(a == "-S" or a.startswith("--split-string") for a in args):
                yield from self.text(" ".join(re.sub(r"^--split-string=?", "", a) for a in args if a != "-S"))
            elif inner:
                yield from self._run(inner, c, fed or name == "xargs")
            elif name == "env":
                yield SECRETS
            return
        if name in _SHELLS:
            yield from self._shell(args, c)
            return
        if _PYTHON.fullmatch(name) or name == "-":  # `uv run -`
            yield from self._python(args if name != "-" else words, c, fed)
            return

        yield from self._by_name(name, args, fed)
        if self._finds_git and _changes_in_place(name, args) and (fed or any(a.startswith("$") for a in self._files(name, args))):
            yield GIT_FOLDER
        if name in _FOLLOWS and any(self._a_link_below_leads_out(top) for top in self._followed(name, args)):
            yield OUTSIDE
        if name in _OTHER_INTERPRETERS:
            yield from self._script_of(args, c)
            return
        if self._secrets_near and name in _READERS and self._prints_secrets(name, args, c, fed):
            yield SECRETS
        if name == "git" and {"show", "cat-file"} & set(args) and self._puts_back(args, c.files):
            yield DISCARDS
        if name == "find":
            yield from self._find(args, c)
        if name.endswith("awk"):
            yield from self._script(" ".join(a for a in args if "{" in a), python=False)
        if name in _TEXT_ONLY and not c.used or name == "tr":
            return
        for a in self._files(name, args):
            reasons = self._looked_at(a) if name in _LOOKS_AT or _A_SETTING.match(a) else self._path(a)
            yield from (why for why in reasons if not (why == SECRETS and name in _NAMES_ONLY))

    def _puts_back(self, args: list[str], files: list[str]) -> bool:
        """`git show HEAD:a.py > a.py`"""
        committed = {self._same(os.path.normpath(a.partition(":")[2])) for a in args if ":" in a}
        return any(self._same(os.path.normpath(name)) in committed for name in files)

    def _by_name(self, name: str, args: list[str], fed: bool) -> Iterator[str]:
        """The reasons that lie in what a program is for."""
        rest = [a for a in args if not a.startswith("-")]
        if name == "git":
            why = _git(args, "checkout" in args and any(not self._leads_out(a) and os.path.exists(os.path.join(self._root, a)) for a in rest))
            if why:
                yield why
            if self._secrets_near and "grep" in args and {"--no-index", "--untracked"} & set(args):
                yield SECRETS
        elif name in _OTHER_SHELLS or _CMDLET.fullmatch(name):
            yield SHELL
        elif name in _REACHES_BEYOND or name == "kill" and (fed or _ends_others(args, self._jobs)) or name == "fuser" and any(re.match(r"-\w*k|--kill", a) for a in args):
            yield BEYOND
        elif name in _NETWORK_PROGRAMS or name == "openssl" and args[:1] == ["s_client"] or name == "deno" and any(re.match(r"https?://", a, re.I) for a in rest):
            yield NETWORK
        elif name in ("source", ".") and rest[:1] == ["$()"]:
            yield SHELL
        elif name == "patch" and any(a == "--reverse" or re.fullmatch(r"-[A-Za-z]*R[A-Za-z]*", a) for a in args):
            yield DISCARDS
        elif name == "dotenv":
            yield SECRETS
        elif _packages(name, args):
            yield PACKAGES
        elif name in ("rm", "unlink"):
            flags = {letter for a in args if re.match(r"-\w", a) for letter in a[1:]} | {a for a in args if a.startswith("--")}
            if fed or flags & {"r", "R", "d", "--recursive", "--dir"} or len(rest) > _MANY or any(_SOME.search(a) or "$" in a for a in rest):
                yield DELETES
        elif name in ("rmdir", "rd", "del", "erase", "shred", "rimraf", "trash", "trash-put", "trash-empty", "trash-rm"):
            yield DELETES
        elif name == "robocopy" and {"/mir", "/purge", "/mov", "/move"} & {a.lower() for a in args}:
            yield DELETES
        elif name == "ps" and re.fullmatch(r"[A-Za-z]*e[A-Za-z]*", "".join(args[:1])):
            yield SECRETS  # `ps eww` shows the environment of every program, `ps -e` does not
        elif name == "printenv" or not args and name in ("set", "export", "declare", "typeset") or name in ("export", "declare", "typeset") and not rest:
            yield SECRETS
        elif name == "cd" and not args:
            yield OUTSIDE  # to the home folder

    def _started(self, name: str, args: list[str]) -> list[str] | None:
        """The program that this one starts, with its arguments. None when it starts none."""
        if name in _STARTERS:
            if name == "command" and args[:1] in (["-v"], ["-V"]):
                return None
            rest = _after_options(args, _STARTERS[name])
            if name == "flock" and rest[1:2] in (["-c"], ["--command"]):
                return ["sh", "-c", *rest[2:]]
            if name in _FIRST_AN_ARGUMENT:
                return rest[1:]
            while name == "env" and rest and (rest[0] == "-" or _ASSIGNED.match(rest[0])):
                rest = rest[1:]
            return rest
        if name == "uv":
            rest = _after_options(args, _UV_OPTIONS)
            if rest[:1] != ["run"]:
                return None
            if any(a in ("-m", "--module") for a in rest[1 : len(rest) - len(_after_options(rest[1:], _UV_RUN_OPTIONS))]):
                return ["python", "-m", *_after_options(rest[1:], _UV_RUN_OPTIONS)]
            return self._from_the_environment(_after_options(rest[1:], _UV_RUN_OPTIONS))
        if name in _RUNNERS and args[:1] == ["run"]:
            return self._from_the_environment(_after_options(args[1:], frozenset()))
        if name == "dotenv" and {"run", "--"} & set(args):
            return _after_options(args[min(args.index(a) for a in ("run", "--") if a in args) + 1 :], frozenset())
        if name in ("npx", "pnpm", "npm", "yarn", "bun"):
            rest = args if name == "npx" else args[1:] if args[:1] in (["exec"], ["x"]) else None
            if rest is None:
                return None
            rest = _after_options(rest, _NPM_OPTIONS)
            if name == "npx" and any(a in ("-p", "-c", "--call") or a.startswith("--package") for a in args[: len(args) - len(rest)]):
                return None
            return rest if rest and self._in_project(rest[0]) else None
        return None

    def _from_the_environment(self, words: list[str]) -> list[str]:
        """`uv run script` starts the project's own `script`, if its environment has one."""
        if words and words[0] in _EVERYDAY:
            for own in (f".venv/bin/{words[0]}", f".venv/Scripts/{words[0]}.exe"):
                if self._is_the_projects(own):
                    return [own, *words[1:]]
        return words

    def _is_the_projects(self, program: str) -> bool:
        """Whether this names a file of the project's own, which is no link to a program from elsewhere."""
        if not re.search(r"[/\\]", program) or self._leads_out(program) or any(self._leads_to(program)):
            return False
        return any(os.path.isfile(os.path.join(place, program)) for place in self._places)

    def _in_project(self, program: str) -> bool:
        if not re.fullmatch(r"[\w.\-]+", program):
            return False
        try:
            below = [entry.path for entry in os.scandir(self._root) if entry.is_dir(follow_symlinks=os.name == "nt")]
        except OSError:
            below = []
        return any(os.path.isfile(os.path.join(place, "node_modules", ".bin", program + end)) for place in (*self._places, *below) for end in ("", ".cmd"))

    # ---- programs that run a text ----

    def _shell(self, args: list[str], c: _Command) -> Iterator[str]:
        at, letters = 0, ""
        while at < len(args) and args[at][:1] in ("-", "+") and args[at] not in ("-", "--"):
            letters += args[at][1:] if not args[at].startswith("--") else ""
            at += 2 if re.fullmatch(r"[-+]\w*[oO]\w*|--rcfile|--init-file", args[at]) and "c" not in args[at][1:] else 1
        rest = args[at + 1 :] if args[at : at + 1] in (["-"], ["--"]) else args[at:]
        if "c" in letters:
            if not rest:
                raise _Unclear
            yield from self.text(rest[0])
            rest = rest[1:]
        elif not rest or "s" in letters:
            given = _given(c)
            if given is not None:
                yield from self.text(given)
            elif c.before is not None:
                yield SHELL  # what it runs comes out of another program
        elif rest[0] == "$()":  # `bash <(…)`
            yield SHELL
        for a in rest:
            yield from self._path(a)

    def _python(self, args: list[str], c: _Command, fed: bool) -> Iterator[str]:
        at = 0
        while at < len(args):
            word = args[at]
            if not word.startswith("-") or word in ("-", "--"):
                break
            at += 1
            found = None if word.startswith("--") else re.fullmatch(r"-([^cmWXQ]*)([cmWXQ])(.*)", word, re.S)
            if found is None:
                at += word == "--check-hash-based-pycs"
                continue
            value = found[3]
            if not value:
                value = args[at] if at < len(args) else ""
                at += 1
            if found[2] == "m" and value in _EVERYDAY:  # a module, and not the program of that name
                for a in args[at:]:
                    yield from self._path(a)
                return
            if found[2] == "m":
                yield from self._run([value or "-", *args[at:]], c, fed) if value else ()
                return
            if found[2] == "c":
                yield from self._script(value, python=True)
                for a in args[at:]:
                    yield from self._path(a)
                return
        if args[at : at + 1] in ([], ["-"]):
            given = _given(c)
            if given is not None:
                yield from self._script(given, python=True)
        elif _program(args[at]) == "setup.py" and {"install", "develop"} & set(args[at:]):
            yield PACKAGES
        for a in args[at:]:
            yield from self._path(a)

    def _script_of(self, args: list[str], c: _Command) -> Iterator[str]:
        """The scripts that node, perl and the like get in an argument or as their input."""
        at = 0
        if args[:1] == ["eval"]:
            yield from self._script(" ".join(args[1:]), python=False)
            return
        while at < len(args) and args[at].startswith("-") and args[at] != "-":
            word = args[at]
            at += 1
            if word in ("--eval", "--print") or re.fullmatch(r"-[\w.]*[eEpr]", word):
                text = args[at] if at < len(args) else ""
                yield from self._script(f"print({text})" if word == "--print" or "p" in word[1:-1] + word[-1] else text, python=False)
                at += 1
            elif found := re.fullmatch(r"(?:--eval=|--print=|-e)(.+)", word, re.S):
                yield from self._script(found[1], python=False)
            else:
                yield from self._path(word)
        if args[at : at + 1] in ([], ["-"]) and (given := _given(c)) is not None:
            yield from self._script(given, python=False)
        for a in args[at:]:
            yield from self._path(a)

    def _script(self, text: str, *, python: bool) -> Iterator[str]:
        """The reasons against a script. It is searched, not understood."""
        if _SCRIPT_REACHES.search(text):
            yield BEYOND
        if _SCRIPT_NETWORK.search(text) or not python and _SCRIPT_FETCH.search(text):
            yield NETWORK
        if _SCRIPT_DELETES.search(text) or not python and _SCRIPT_DELETES_TOO.search(text):
            yield DELETES
        if _SCRIPT_PACKAGES.search(text):
            yield PACKAGES
        if _SCRIPT_ENVIRONMENT.search(text) or any(_SECRET.search(found[1].lower()) for found in _SCRIPT_SECRET.finditer(text)):
            yield SECRETS
        if _SCRIPT_GIT_FOLDER.search(text):
            yield GIT_FOLDER
        text = _SCRIPT_ROUTE.sub(r"\1", text)
        names = self._away_in_script(text) | {found[0][1:-1] for found in _SCRIPT_NAME.finditer(text) if self._lies_here(found[1])}
        if _SCRIPT_HOME.search(text) or any(OUTSIDE in self._looked_at(n.replace("\\\\", "\\"), whole=True) for n in names):
            yield OUTSIDE
        if _SCRIPT_STARTS.search(text):
            yield from self._started_by_script(text)

    def _started_by_script(self, text: str) -> Iterator[str]:
        words: list[str] = []
        for found in _SCRIPT_STRING.finditer(text):
            words.append(found[2])
            if found[3] is not None:  # the next string belongs to the same list
                continue
            command, words = words, []
            try:
                if len(command) == 1:
                    yield from self.text(command[0])
                else:
                    yield from self._run(["python", *command] if command[0].startswith("-") else command, _Command())
            except _Unclear:
                continue  # a string that is no command

    # ---- searches ----

    def _find(self, args: list[str], c: _Command) -> Iterator[str]:
        if "-delete" in args:
            yield DELETES
        names = [args[n + 1] for n, a in enumerate(args[:-1]) if a in ("-name", "-iname") and args[max(0, n - 1)] not in ("!", "-not")]
        for n, a in enumerate(args):
            if a in _FIND_STARTS:
                until = next((m for m in range(n + 1, len(args)) if args[m] in (";", "+")), len(args))
                inner = [w for w in args[n + 1 : until] if w != "{}"]
                if inner:
                    yield from self._run(inner, _Command(before=_Command(words=["find", *args[:n]])), fed=True)
                    if _program(inner[0]) in _READERS and any(re.search(r"env", name, re.I) and _fits_a_secret(name) for name in names):
                        yield SECRETS

    def _followed(self, name: str, args: list[str]) -> list[str]:
        """The folders in which this search goes through links by itself; none when it was not told to."""
        letter, word = _FOLLOWS[name]
        if name == "find":
            first, tops = _find_looks_in(args)
            return tops or ["."] if letter in first or word in args else []
        options, rest = _options(args, _PATTERN_FIRST.get(name, "eEtdjSc"), _PATTERN_LONG)
        if not {letter, word} & {o for o, _value in options}:
            return []
        return (list(self._files(name, args)) if name in _PATTERN_FIRST else rest[1:]) or ["."]

    def _a_link_below_leads_out(self, top: str) -> bool:
        top = _FILLED_IN.sub(lambda _m: self._root, re.split(r"[^/\\]*[*?\[{]", top)[0] or ".")
        left = [] if self._leads_out(top) else [os.path.join(place, top) for place in self._places]
        while left:
            try:
                entries = list(os.scandir(left.pop()))
            except OSError:  # it is a file, or not there
                continue
            self._seen_below += len(entries)
            for entry in entries:
                if entry.is_symlink() or entry.is_junction():
                    self._seen_below += 10
                    if OUTSIDE in self._looked_at(entry.path, whole=True):
                        return True
                elif entry.is_dir(follow_symlinks=False):
                    left.append(entry.path)
            if self._seen_below > _BELOW:
                raise _Unclear
        return False

    def _finds_gits_files(self, c: _Command) -> bool:
        """Whether this is a search through a whole repository that does not leave `.git` out."""
        words = c.words[next((n for n, w in enumerate(c.words) if w not in _KEYWORDS), 0) :]
        name, args = _program(words[0]) if words else "", words[1:]
        if name != "find" and name not in _GREP and name != "rg" or any(".git" in a for a in args):
            return False
        if name == "find":
            wanted = [args[n + 1] for n, a in enumerate(args[:-1]) if a in ("-name", "-iname") and args[max(0, n - 1)] not in ("!", "-not")]
            tops = _find_looks_in(args)[1]
        else:
            options, _rest = _options(args, _PATTERN_FIRST[name], _PATTERN_LONG)
            given = [o for o, _value in options]
            if name == "rg" and not {"--hidden", "-."} & set(given) and given.count("-u") < 2 or name != "rg" and not {"-r", "-R", "--recursive", "--dereference-recursive"} & set(given):
                return False
            wanted = [value for o, value in options if o in ("-g", "--glob", "--include") and not value.startswith("!")]
            tops = list(self._files(name, args))
        if wanted and not any(fnmatchcase(one, p) for one in _IN_GITS_FOLDER for p in wanted):
            return False
        return any(not self._leads_out(top) and os.path.exists(os.path.join(self._places[-1], top, ".git")) for top in tops or ["."])

    def _prints_secrets(self, name: str, args: list[str], c: _Command, fed: bool) -> bool:
        """Whether this could print what is in a `.env` file somewhere in the folder. Only asked when there is one."""
        if fed and not self._gives_no_secret(c.before):
            return True
        options, rest = _options(args, _PATTERN_FIRST.get(name, ""), _PATTERN_LONG)
        given = {o for o, _value in options}
        if name in _PATTERN_FIRST and not given & (_GIVES_PATTERN | _NAMES_FILE | {"--files"}):
            rest = rest[1:]
        if name in _PATTERN_FIRST and given & _ONLY_NAMES and name not in ("sed", "jq") and not name.endswith("awk"):
            return False
        if any(_SOME.search(a) and _fits_a_secret(a) for a in rest):  # `grep KEY *`
            return True
        values = [value.lower() for o, value in options if o in ("-g", "--glob", "--iglob", "--include")]
        only = [v for v in values if not v.startswith("!")]
        without = [v[1:] for v in values if v.startswith("!")] + [value for o, value in options if o in ("--exclude", "--ignore")]
        if only and not any(_fits_a_secret(p) for p in only) or _leaves_secrets_out(without) or name == "rg" and given & {"-t", "--type"}:
            return False
        if name in _GREP:
            return bool(given & {"-r", "-R", "--recursive", "--dereference-recursive"} or ("-d", "recurse") in options or ("--directories", "recurse") in options)
        if name in ("rg", "ag", "ack"):
            if not rest and c.before is not None:
                return False  # it searches what it is given
            return not rest or not all(self._is_file(a) for a in rest)
        return False

    def _is_file(self, name: str) -> bool:
        """Whether this names a file, or would name one: it may not be there yet."""
        path = os.path.join(self._root, name)
        return not self._leads_out(name) and (os.path.isfile(path) or not os.path.isdir(path) and re.search(r"\w\.\w+$", name) is not None)

    @staticmethod
    def _gives_no_secret(before: _Command | None) -> bool:
        """Whether the names that this one prints are surely not those of `.env` files."""
        words = before.words if before is not None else []
        name = _program(words[0]) if words else ""
        if name == "find":
            wanted = [(words[n + 1], words[n - 1] in ("!", "-not")) for n, a in enumerate(words[:-1]) if a in ("-name", "-iname")]
            only = [p for p, but in wanted if not but]
            return bool(only) and not any(_fits_a_secret(p) for p in only) or _leaves_secrets_out(p for p, but in wanted if but)
        if name == "rg" or name in _GREP:  # it may name one: `rg -l KEY | xargs cat`
            return not set(words) & _ONLY_NAMES or _leaves_secrets_out(w.lstrip("!") for w in words)
        return name in ("git", "echo", "printf")  # judged by themselves

    # ---- paths ----

    def _files(self, name: str, args: list[str]) -> Iterator[str]:
        """The arguments that can be names of files."""
        if name in _PATTERN_FIRST or name == "git" and "grep" in args[:3]:
            letters, args = (_PATTERN_FIRST[name], args) if name != "git" else ("efABCmO", args[args.index("grep") + 1 :])
            options, rest = _options(args, letters, _PATTERN_LONG)
            given = {o for o, _value in options}
            yield from (value for o, value in options if o in _NAMES_FILE and name != "jq" or value and o.startswith("--") and o not in _PATTERN_LONG)
            yield from rest if given & (_GIVES_PATTERN | _NAMES_FILE | {"--files"}) else rest[1:]
            return
        skip = False
        for a in args:
            if skip:
                skip = False
            elif a in _NOT_FILES or a == _SEPARATOR.get(name) or name == "find" and a in _FIND_PATTERNS or name in ("tree", "ls", "diff") and a in ("-I", "-x"):
                skip = True
            elif _EXCLUDES.match(a) or a.partition("=")[0] in _NOT_FILES or name in _SEPARATOR and a.startswith(_SEPARATOR[name]) or name == "git" and a[:2] in ("-S", "-G"):
                continue
            else:
                yield a

    # What differs on Linux: `_JudgeOnLinux` has its own of these.

    @staticmethod
    def _key(variable: str) -> str:
        return variable.upper()

    @staticmethod
    def _same(name: str) -> str:
        return name.lower()

    def _go_to(self, folder: str) -> None:
        self._places.append(os.path.join(self._root, folder))

    def _where_it_lies(self, program: str) -> Iterator[str]:
        """The reasons against the place of a program that is given with its folder."""
        yield from self._path(program)

    def _leads_to(self, program: str) -> Iterable[str]:
        """The names of the programs that a link leads to."""
        return ()

    def _looked_at(self, word: str, whole: bool = False) -> Iterator[str]:
        """As `_path`, for a word that is not written to. ``whole``: it is a name, and not a word that may hold one."""
        if not whole:
            yield from self._path(word)
        elif self._leads_out(word):
            yield OUTSIDE

    def _away_in_script(self, text: str) -> set[str]:
        """The strings in a script that may lead out."""
        return {found[2] for found in _SCRIPT_AWAY.finditer(text)}

    # The same on both.

    def _path(self, word: str) -> Iterator[str]:
        """The reasons against a word, if it is the name of a file or holds one."""
        if _ESCAPES.fullmatch(word):
            return
        word = _URL.sub(" ", word)
        low = re.sub(r"(?<=[^/\\. ])[. ]+(?=$|[/\\])", "", word.lower())  # Windows drops dots and blanks at the end of a name
        if _SECRET.search(low) or re.match(r"(?:.*[/\\])?\.[^/\\]*$", low) and _SOME.search(low) and _fits_a_secret(low):
            yield SECRETS
        if _IN_GIT_FOLDER.search(low):
            yield GIT_FOLDER
        if any(self._leads_out(name) for name in self._candidates(word)):
            yield OUTSIDE

    def _candidates(self, word: str) -> Iterator[str]:
        after_sign = _AFTER_SIGN.fullmatch(word)
        if after_sign is not None:
            yield after_sign[1]
        elif not word.startswith("-"):
            yield word
        for n, found in enumerate(_AWAY.finditer(word)):
            if n >= 50:
                raise _Unclear
            if found.end():
                yield word[found.end() : found.end() + 1000]

    def _lies_here(self, first: str) -> bool:
        """Whether one of the places has something of this name, which might be a link."""
        for place in self._places:
            if place not in self._names:
                try:
                    self._names[place] = {n.lower() for n in os.listdir(place)}
                except OSError:
                    self._names[place] = set()
            if first.lower() in self._names[place]:
                return True
        return False

    def _leads_out(self, name: str) -> bool:
        asked = name, len(self._places)
        if asked not in self._out:
            self._out[asked] = self._look_where(name)
        return self._out[asked]

    def _look_where(self, name: str) -> bool:
        for found in _VARIABLE.finditer(name):
            key = self._key(next(g for g in found.groups() if g))
            if key in _HOMES:
                return True
            if key in self._own or key in ("PWD", "CD"):
                continue
            value = os.environ.get(key, "")
            if re.match(r"[A-Za-z]:[\\/]", value) and ";" not in value:
                if found.start() or not self._leads_out(value + name[found.end() :]):
                    return found.start() > 0
                return True
        name = _FILLED_IN.sub(lambda _m: self._root, name)  # nobody can say what that is, but `..` behind it leads out
        if re.match(r"~[\w.-]*(?:[/\\]|$)", name) and (name == "~" or re.search(r"[/\\]", name)):
            return True
        if drive := re.match(r"/([A-Za-z])(?=/|$)", name):
            name = f"{drive[1]}:/{name[3:]}"
        elif re.match(r"/tmp(?=/|$)", name):
            name = tempfile.gettempdir() + name[4:]
        elif name.startswith(("/", "\\\\")):
            return re.fullmatch(r"/dev/(?:null|std(?:in|out|err)|tty|fd/\d+)", name) is None
        elif re.match(r"[A-Za-z]:(?![/\\])", name):  # bash has eaten the backslash
            name = f"{name[:2]}/{name[2:]}"
        if os.path.isabs(name) or name.startswith("\\"):
            return self._is_out(os.path.join(self._root, name))
        plain = os.path.normpath(name)
        first = plain.split(os.sep)[0]
        if first == "..":
            return True
        return self._lies_here(first) and any(self._is_out(os.path.join(place, plain)) for place in self._places)

    def _is_out(self, path: str) -> bool:
        if os.path.splitdrive(path)[0].lower() not in self._drives:
            return True  # without a look, which can take long on a drive of the network
        full = self._real(path)
        return not any(full == top or full.startswith(top.rstrip(os.sep) + os.sep) for top in self._inside)

    def _real(self, path: str) -> str:
        """Where a path leads, through links and short names. Each folder on the way is looked at once."""
        drive, rest = os.path.splitdrive(os.path.normpath(path))
        at = drive + os.sep
        real, there = at.lower(), True
        for name in rest.split(os.sep):
            if not name:
                continue
            at = os.path.join(at, name)
            if at not in self._looked:
                known = os.path.join(real, name.lower())
                if there:
                    try:
                        link = os.lstat(at).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    except OSError:
                        there = False
                    else:
                        known = os.path.realpath(at).lower() if link or "~" in name else known
                self._looked[at] = known, there
            real, there = self._looked[at]
        return real


class _JudgeOnLinux(_Judge):
    """The same with the paths of Linux. Links are followed one after the other, as the kernel does it, and never looked at
    outside, where a drive of the network may not answer."""

    def __init__(self, root: Path, secrets_near: bool) -> None:
        self._secrets_near = secrets_near
        self._root = os.path.realpath(root)
        temp = os.path.abspath(tempfile.gettempdir())
        self._tops = (self._root, os.path.realpath(temp))  # no links on the way to these
        # opencode's folder counts only where it is: anybody could have made a link there that leads elsewhere
        self._inside = [self._root, os.path.join(self._tops[1], "opencode")]
        self._ways = [*self._inside, os.path.abspath(root), os.path.join(temp, "opencode")]  # as they may be written
        self._places = [self._root]
        self._links: dict[str, str | None] = {}  # path -> what the link there says
        self._names: dict[str, set[str]] = {}
        self._own: set[str] = set()
        self._jobs: set[str] = set()
        self._finds_git = False
        self._seen_below = 0
        self._out: dict[tuple[str, int], bool] = {}
        self._at_the_top: set[str] | None = None
        self._looked_for = 0  # how many places a pattern was looked for in
        self._depth = 0

    @staticmethod
    def _key(variable: str) -> str:
        return variable

    @staticmethod
    def _same(name: str) -> str:
        return name

    def _go_to(self, folder: str) -> None:
        folder = _FILLED_IN.sub(lambda _m: self._root, folder)
        for place in list(self._places):  # one `cd` may follow another
            for to in (os.path.join(place, folder), os.path.normpath(os.path.join(place, folder))):  # a shell takes `..` from the name, other programs from where a link leads
                if to not in self._places and not self._is_out(to) and os.path.isdir(to):
                    self._places.append(to)

    def _where_it_lies(self, program: str) -> Iterator[str]:
        """The program itself may be a link that leads out: `.venv/bin/python` always is one. Its folder may not."""
        yield from (why for why in self._path(program) if why != OUTSIDE)
        yield from (why for why in self._path(program.rpartition("/")[0] + "/") if why == OUTSIDE)

    def _leads_to(self, program: str) -> Iterable[str]:
        names: dict[str, None] = {}
        program = _FILLED_IN.sub(lambda _m: self._root, program)
        for place in self._places if "/" in program else ():
            at = os.path.join(place, program)
            for _ in range(_LINKS):
                link = None if self._is_out(os.path.dirname(at)) else self._link(at)
                if link is None:
                    break
                at = os.path.join(os.path.dirname(at), link)
                names[_program(at)] = None
        return names

    def _looked_at(self, word: str, whole: bool = False) -> Iterator[str]:
        after_sign = None if whole else _AFTER_SIGN.fullmatch(word)
        name = after_sign[1] if after_sign else word
        folder, _, own = name.rpartition("/")
        of_an_environment = folder and _PYTHON.fullmatch(own) and not self._leads_out(folder) and any(map(_PYTHON.fullmatch, self._leads_to(name)))
        yield from (why for why in super()._looked_at(word, whole) if why != OUTSIDE or not of_an_environment)

    def _away_in_script(self, text: str) -> set[str]:
        names = {found[2] for found in _SCRIPT_AWAY_ON_LINUX.finditer(text)}
        return {n for n in names if not n.startswith("/") or self._is_at_the_top(n)} | {found[2] for found in _SCRIPT_OPENS.finditer(text)}

    def _is_at_the_top(self, name: str) -> bool:
        """Whether there is a folder like the first of this path. Without one it leads nowhere: `"/api/users"`."""
        if self._at_the_top is None:
            self._at_the_top = set(os.listdir("/"))
        first = re.match(r"/+([\w.+-]*)", name)
        return first is not None and first[1] in self._at_the_top

    def _candidates(self, word: str) -> Iterator[str]:
        after_sign = _AFTER_SIGN.fullmatch(word)
        if after_sign is not None:
            yield after_sign[1]
        elif not word.startswith("-"):
            yield word
        many = 0
        for found in _AWAY_ON_LINUX.finditer(word):
            name = word[found.end() : found.end() + 1000]
            if not found.end() or name.startswith("/") and found[0][-1] != "=" and not found[0].startswith("-") and not self._is_at_the_top(name):
                continue
            many += 1
            if many > 50:
                raise _Unclear
            yield name

    def _look_where(self, name: str) -> bool:
        if len(names := _spelled_out(name)) > 1:
            return any(self._leads_out(one) for one in names)
        for found in _VARIABLE.finditer(name):
            key = found[1] or found[2]
            if key in _HOMES:
                return True
            value = os.environ.get(key or "", "")
            if key != "PWD" and key not in self._own and value.startswith("/") and ":" not in value:
                return found.start() > 0 or self._leads_out(value + name[found.end() :])
        name = _FILLED_IN.sub(lambda _m: self._root, name)  # nobody can say what that is, but `..` behind it leads out
        if re.match(r"~(?:[A-Za-z_+-][\w.-]*)?(?:/|$)", name):
            return True
        if name.startswith("/"):
            return _NO_FILE.fullmatch(name) is None and self._is_out(name)
        if os.path.normpath(name).split("/")[0] == "..":
            return True
        first = next((part for part in name.split("/") if part not in ("", ".")), "")
        return (self._lies_here(first) or _SOME.search(first) is not None) and any(self._is_out(os.path.join(place, name)) for place in self._places)

    def _is_out(self, path: str) -> bool:
        if len(path) > _LONGEST:
            return True
        at, followed = "/", 0
        for top in self._tops:
            if path.startswith(top + "/"):
                at, path = top, path[len(top) :]
                break
        left = path.split("/")[::-1]
        while left:
            part = left.pop()
            if part in ("", "."):
                continue
            if part == "..":
                at = os.path.dirname(at)
                continue
            if _SOME.search(part) and self._lies_inside(at) and (names := self._fitting(at, part)):
                return any(self._is_out("/".join([at, one, *reversed(left)])) for one in names)
            at = f"{at}/{part}" if at != "/" else f"/{part}"
            if not self._is_on_a_way(at):
                return True
            link = self._link(at)
            if link is not None:
                followed += 1
                if followed > _LINKS:
                    return True
                at = "/" if link.startswith("/") else os.path.dirname(at)
                left += link.split("/")[::-1]
        return not self._lies_inside(at)

    def _fitting(self, folder: str, pattern: str) -> list[str]:
        """What a shell puts in the place of a pattern: `s*` for `src`. Nothing when there is a file of that very name, or none that fits."""
        self._looked_for += 1
        if self._looked_for > _FITS or self._link(f"{folder}/{pattern}") is not None:
            return []
        try:
            names = os.listdir(folder)
        except OSError:
            return []
        return [] if pattern in names else [n for n in names if fnmatchcase(n, pattern) and (n[0] != "." or pattern[0] == ".") and not _SOME.search(n)]

    def _lies_inside(self, path: str) -> bool:
        return any(path == top or path.startswith(top + "/") for top in self._inside)

    def _is_on_a_way(self, path: str) -> bool:
        """Whether this is inside, or on the way there."""
        return any(path == way or path.startswith(way + "/") or way.startswith(path + "/") for way in self._ways)

    def _link(self, path: str) -> str | None:
        if path not in self._links:
            try:
                self._links[path] = os.readlink(path)
            except OSError:  # it is none, or nothing is there
                self._links[path] = None
        return self._links[path]


def _given(c: _Command) -> str | None:
    """The text a program gets as its input, when the command line holds it."""
    if c.given is not None:
        return c.given
    before = c.before
    if before is None or not before.words:
        return None
    name, args = _program(before.words[0]), before.words[1:]
    if name in ("echo", "printf"):
        return " ".join(a for a in args if not re.fullmatch(r"-[neE]+", a)).replace("\\n", "\n")
    return before.given if name == "cat" and not [a for a in args if a != "-"] else None
