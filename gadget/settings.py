"""Where front.sh and bash are.

Each value comes from, in order:
  1. an environment variable (MUSEGADGET_FRONT_SH, MUSEGADGET_BASH)
  2. config.json in the state folder: {"front_sh": "...", "bash": "..."}
  3. the default: ~/frontdesk/front.sh, and Git for Windows' bash on Windows
     (/bin/bash elsewhere)

front.sh's own layout is fixed by front.sh: <folder of front.sh>/jobs/<thread>/<id>/state
and <folder of front.sh>/serve.alive (touched every second while its worker runs).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

CONFIG_FILE = "config.json"
FRONT_ENV = "MUSEGADGET_FRONT_SH"
BASH_ENV = "MUSEGADGET_BASH"


def default_bash() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
        return Path(base) / "Git" / "bin" / "bash.exe"
    return Path("/bin/bash")


def default_front() -> Path:
    return Path.home() / "frontdesk" / "front.sh"


def _config() -> dict:
    from musegadget import config

    data = config.load_json(CONFIG_FILE)
    return data if isinstance(data, dict) else {}


class Settings:
    def __init__(self) -> None:
        conf = _config()

        def pick(env: str, key: str, default: Path) -> tuple[Path, str]:
            if os.environ.get(env):
                return Path(os.environ[env]), f"environment {env}"
            if isinstance(conf.get(key), str) and conf[key].strip():
                return Path(conf[key].strip()), f"{CONFIG_FILE} {key}"
            return default, "default"

        self.front, self.front_from = pick(FRONT_ENV, "front_sh", default_front())
        self.bash, self.bash_from = pick(BASH_ENV, "bash", default_bash())
        self.frontdesk = self.front.parent
        self.jobs = self.frontdesk / "jobs"
        self.alive = self.frontdesk / "serve.alive"
