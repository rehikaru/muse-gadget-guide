"""The two per-user LaunchAgents of the macOS version, and the launchctl commands for them.

* local.musegadget.gadget     bash <repo>/musegadget-mac.sh run   (the gadget, connected to Muse)
* local.musegadget.frontdesk  bash ~/frontdesk/front.sh --serve   (front.sh's worker; its own
                              --install is for Windows only)

Both start when the owner logs in (RunAtLoad, gui/<uid> domain), start again
if they end with an error or a signal (KeepAlive SuccessfulExit=false), at
most once a minute (ThrottleInterval 60), and write their output to
~/.musegadget/logs. The keys are launchd.plist(5)'s.

deploy/macos/launch-agents.sh calls this, and runs launchctl itself:
  python -m gadget.mac_launchd plist <gadget|frontdesk>   print the plist (XML)
  python -m gadget.mac_launchd path  <gadget|frontdesk>   print where it goes (~/Library/LaunchAgents/...)
  python -m gadget.mac_launchd label <gadget|frontdesk>   print its label
Nothing here runs launchctl or writes a file.
"""

from __future__ import annotations

import os
import plistlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABELS = {"gadget": "local.musegadget.gadget", "frontdesk": "local.musegadget.frontdesk"}
THROTTLE_S = 60
BASH = "/bin/bash"


def home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def state_dir() -> Path:
    return Path(os.environ.get("MUSEGADGET_STATE_DIR") or home() / ".musegadget")


def front_sh() -> Path:
    return Path(os.environ.get("MUSEGADGET_FRONT_SH") or home() / "frontdesk" / "front.sh")


def shims_dir(root: Path = ROOT) -> Path:
    """timeout and sha256sum for front.sh (deploy/macos/setup.sh puts them here)."""
    return root / ".venv" / "shims"


def agent_path(root: Path = ROOT) -> str:
    """PATH for both agents: macOS's own folders, the shims, Claude Code (~/.local/bin), Homebrew."""
    parts = ["/usr/bin", "/bin", "/usr/sbin", "/sbin", str(shims_dir(root)), str(home() / ".local" / "bin"),
             "/opt/homebrew/bin", "/usr/local/bin"]
    return ":".join(parts)


def plist_path(name: str) -> Path:
    return home() / "Library" / "LaunchAgents" / f"{LABELS[name]}.plist"


def agent(name: str, root: Path = ROOT) -> dict:
    """The LaunchAgent property list for ``name`` ("gadget" or "frontdesk")."""
    logs = state_dir() / "logs"
    env = {"PATH": agent_path(root)}
    if name == "gadget":
        program = [BASH, str(root / "musegadget-mac.sh"), "run"]
        workdir = root
        log = logs / "launchd-gadget.log"
        env["PYTHONUNBUFFERED"] = "1"
        # SSL_CERT_FILE: the CA bundle mac_tls checks; the service must use the same one as doctor
        for key in ("MUSEGADGET_STATE_DIR", "MUSEGADGET_FRONT_SH", "MUSEGADGET_BASH", "SSL_CERT_FILE"):
            if os.environ.get(key):
                env[key] = os.environ[key]
    elif name == "frontdesk":
        program = [BASH, str(front_sh()), "--serve"]
        workdir = front_sh().parent
        log = logs / "frontdesk.log"
    else:
        raise ValueError(f"unknown agent: {name}")
    return {
        "Label": LABELS[name],
        "ProgramArguments": program,
        "WorkingDirectory": str(workdir),
        "EnvironmentVariables": env,
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": THROTTLE_S,
        "ProcessType": "Standard",
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
    }


def render(name: str, root: Path = ROOT) -> bytes:
    return plistlib.dumps(agent(name, root), fmt=plistlib.FMT_XML, sort_keys=False)


def _name(which: str) -> str:
    if which in LABELS:
        return which
    raise SystemExit(f"gadget か frontdesk を指定します（{which}）")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 2 and args[0] == "plist":
        sys.stdout.buffer.write(render(_name(args[1])))
        return 0
    if len(args) == 2 and args[0] == "path":
        print(plist_path(_name(args[1])))
        return 0
    if len(args) == 2 and args[0] == "label":
        print(LABELS[_name(args[1])])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
