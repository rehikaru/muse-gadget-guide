"""Tests run with no Bluetooth adapter, no Muse and no network.

Every test gets its own state folder and its own front.sh: a fake one (the
``env`` fixture) or the real frontdesk/front.sh with tests/stub/claude
(the ``real_front`` fixture in test_real_front.py). The real state folder
(~/.musegadget) is never used: MUSEGADGET_STATE_DIR points at a temp folder
before anything is imported.
"""

from __future__ import annotations

import os
import sys
import tempfile
import textwrap
from pathlib import Path

os.environ["MUSEGADGET_STATE_DIR"] = tempfile.mkdtemp(prefix="musegadget-test-state-")
for _key in ("MUSEGADGET_FRONT_SH", "MUSEGADGET_BASH", "MUSEGADGET_SDK_TOKEN"):
    os.environ.pop(_key, None)

import pytest  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gadget import _bootstrap  # noqa: E402

_bootstrap.setup()

from gadget.settings import default_bash  # noqa: E402

BASH = Path(os.environ.get("TEST_BASH") or default_bash())

FAKE_FRONT = textwrap.dedent(r"""
    #!/usr/bin/env bash
    # Fake front.sh for the unit tests: records each call, never calls an AI.
    HERE="$(dirname "$0")"
    printf '%s\n' "$*" >> "$HERE/calls.log"
    THREAD="$1"
    if [ "$2" = "--quick" ]; then
      BODY="$(cat)"
      printf '%s' "$BODY" > "$HERE/last-body.txt"
      case "$BODY" in
        *SLOW*) sleep 30 & wait ;;
        *CRASH*) echo "boom on purpose" >&2; exit 7 ;;
        *WRONG*) printf '@@ERROR\nうまく受け付けられませんでした。理由\n'; exit 2 ;;
        *LONG*) printf '@@JOB: %s\n調べています。少し待ってください。\n' "${4:-h0123}"; exit 0 ;;
      esac
      printf 'ANSWER: %s\n' "$BODY"
      exit 0
    fi
    if [ "$2" = "--result" ]; then
      st="$HERE/jobs/$THREAD/$3/state"
      [ -f "$st" ] || { printf '@@NOJOB: %s\n番号 %s の頼みは見つかりません\n' "$3" "$3"; exit 0; }
      case "$(cat "$st")" in
        done) printf '答え: %s\n' "$3" ;;
        failed:*) printf '@@FAILED: %s\nうまくいきませんでした。%s\n' "$3" "$(cut -d: -f2- "$st")" ;;
        *) printf '@@JOB: %s\n' "$3" ;;
      esac
      exit 0
    fi
    exit 2
""").lstrip()


class Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.state = tmp / "state"
        self.frontdesk = tmp / "home" / "frontdesk"
        self.front = self.frontdesk / "front.sh"
        self.jobs = self.frontdesk / "jobs"

    def calls(self) -> list[str]:
        log = self.frontdesk / "calls.log"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def body(self) -> str:
        return (self.frontdesk / "last-body.txt").read_text(encoding="utf-8")

    def job(self, thread: str, job: str, state: str, request: str = "secret request text") -> Path:
        d = self.jobs / thread / job
        d.mkdir(parents=True, exist_ok=True)
        (d / "req").write_text(request, encoding="utf-8")
        (d / "out").write_text("secret answer text", encoding="utf-8")
        (d / "state").write_text(state + "\n", encoding="utf-8", newline="\n")
        return d

    def alive(self, on: bool = True) -> None:
        f = self.frontdesk / "serve.alive"
        if on:
            f.touch()
        else:
            f.unlink(missing_ok=True)


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path)
    e.state.mkdir()
    e.frontdesk.mkdir(parents=True)
    e.front.write_text(FAKE_FRONT, encoding="utf-8", newline="\n")
    monkeypatch.setenv("MUSEGADGET_STATE_DIR", str(e.state))
    monkeypatch.setenv("MUSEGADGET_FRONT_SH", str(e.front))
    monkeypatch.setenv("MUSEGADGET_BASH", str(BASH))
    return e
