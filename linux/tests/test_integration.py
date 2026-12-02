from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"


def test_simulated_ad_is_detected(tmp_path: Path) -> None:
    if shutil.which("dbus-run-session") is None:
        pytest.skip("dbus-run-session is not available")

    script = textwrap.dedent(
        f"""
        set -e
        "{sys.executable}" -m warpstream simulate-ad \
            --duration 2 --track-duration 1 >sim.log 2>&1 &
        SIM=$!
        sleep 0.3
        "{sys.executable}" -m warpstream run --dry-run --duration 5 \
            --player-name org.mpris.MediaPlayer2.spotify.test >run.log 2>&1 || true
        kill "$SIM" 2>/dev/null || true
        wait "$SIM" 2>/dev/null || true
        """
    )

    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC)
    result = subprocess.run(
        ["dbus-run-session", "--", "bash", "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )

    run_log = (tmp_path / "run.log").read_text(encoding="utf-8")
    assert "Ad detected" in run_log, f"stderr:\n{result.stderr}\nrun.log:\n{run_log}"
    assert "[dry-run]" in run_log
