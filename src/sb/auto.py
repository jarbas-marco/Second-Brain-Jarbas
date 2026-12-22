"""Keeps the archive feeding itself: `sb sync --watch` as a service of the system, which starts with the machine and
comes back when it fails. It is a client of everything it uses, so it opens no port."""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from .config import REPO, Problem, home, secrets


def name() -> str:
    return f"{secrets()['project']}-sync"


def _command(every: int) -> list[str]:
    # The Python of this folder, not `uv run`: uv may want the network, and the machine may start without it.
    return [sys.executable, "-m", "sb.cli", "sync", "--watch", "--every", str(every)]


def unit(every: int) -> str:
    quoted = " ".join(
        '"' + part.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"' for part in _command(every)
    )
    return f"""[Unit]
Description=Second brain: reads every source and indexes what is new
StartLimitIntervalSec=0

[Service]
ExecStart={quoted}
WorkingDirectory={str(REPO).replace("%", "%%")}
Environment="SB_HOME={str(home()).replace("%", "%%")}"
Restart=always
RestartSec=15
Nice=10

[Install]
WantedBy=default.target
"""


def agent_plist(every: int) -> bytes:
    log = str(home() / "sync.log")
    return plistlib.dumps(
        {
            "Label": name(),
            "ProgramArguments": _command(every),
            "WorkingDirectory": str(REPO),
            "EnvironmentVariables": {"SB_HOME": str(home())},
            "RunAtLoad": True,
            "KeepAlive": True,
            "ThrottleInterval": 15,
            "LowPriorityIO": True,
            "StandardOutPath": log,
            "StandardErrorPath": log,
        }
    )


def _file() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "LaunchAgents" / f"{name()}.plist"
    return Path.home() / ".config" / "systemd" / "user" / f"{name()}.service"


def _run(*command: str, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(command, capture_output=True, text=True)
    if check and result.returncode:
        raise Problem(f"{' '.join(command[:3])} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result


def _service_manager() -> str:
    if sys.platform == "darwin":
        return "launchd"
    if shutil.which("systemctl"):
        os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        if _run("systemctl", "--user", "show-environment", check=False).returncode == 0:
            return "systemd"
    raise Problem("There is no systemd here to keep it running. Keep this command open instead: sb sync --watch")


def on(every: int) -> list[str]:
    """Installs and starts the service. Repeating it is safe. Returns what the person should know."""
    manager, file, notes = _service_manager(), _file(), []
    file.parent.mkdir(parents=True, exist_ok=True)
    if manager == "launchd":
        file.write_bytes(agent_plist(every))
        _run("launchctl", "bootout", f"gui/{os.getuid()}/{name()}", check=False)
        _run("launchctl", "bootstrap", f"gui/{os.getuid()}", str(file))
        return ["It starts when you log in."]
    file.write_text(unit(every))
    _run("systemctl", "--user", "daemon-reload")
    _run("systemctl", "--user", "enable", name())
    _run("systemctl", "--user", "restart", name())
    lingers = "Linger=yes" in _run("loginctl", "show-user", str(os.getuid()), "-p", "Linger", check=False).stdout
    if lingers:
        notes.append("It starts with the machine, even before you log in.")
    elif _run("loginctl", "enable-linger", check=False).returncode:
        notes.append("It starts when you log in. To start with the machine: sudo loginctl enable-linger $USER")
    else:
        notes.append(
            "It starts with the machine, even before you log in. For that it turned on loginctl enable-linger for your user."
        )
    if "microsoft" in os.uname().release.lower():
        notes.append("This is WSL: it only runs while Windows keeps WSL open.")
    return notes


def off() -> bool:
    file = _file()
    if not file.exists():
        return False
    if _service_manager() == "launchd":
        _run("launchctl", "bootout", f"gui/{os.getuid()}/{name()}", check=False)
        file.unlink()
    else:
        _run("systemctl", "--user", "disable", "--now", name(), check=False)
        file.unlink()
        _run("systemctl", "--user", "daemon-reload")
    return True


def installed() -> bool:
    return _file().exists()
