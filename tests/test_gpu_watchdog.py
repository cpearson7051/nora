"""Runs ops/gpu-watchdog/gpu-watchdog against fake nvidia-smi / systemctl / notify-send."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "ops" / "gpu-watchdog" / "gpu-watchdog"

FAKE_NVIDIA_SMI = """#!/usr/bin/env bash
t=$(cat "$FAKE_DIR/temp")
[[ "$t" == fail ]] && { echo "NVIDIA-SMI has failed" ; exit 9; }
echo "$t"
"""
FAKE_SYSTEMCTL = """#!/usr/bin/env bash
# usage: systemctl --user <verb> <unit>
echo "$2 $3" >> "$FAKE_DIR/calls"
case "$2" in
  is-active) s=$(cat "$FAKE_DIR/state"); echo "$s"; [[ "$s" == active ]] ;;
  stop) echo inactive > "$FAKE_DIR/state" ;;
  start) echo active > "$FAKE_DIR/state" ;;
esac
"""
FAKE_NOTIFY = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/notifications"
"""


class FakeGpu:
    """Fake GPU temperature and service state the stub commands read and write."""

    def __init__(self, root: Path):
        self.root = root
        self.fake = root / "fake"
        self.bin = root / "bin"
        self.mark = root / "state" / "stopped-by-watchdog"
        self.fake.mkdir()
        self.bin.mkdir()
        for name, body in (("nvidia-smi", FAKE_NVIDIA_SMI), ("systemctl", FAKE_SYSTEMCTL), ("notify-send", FAKE_NOTIFY)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)

    def set(self, temp, state: str):
        (self.fake / "temp").write_text(str(temp))
        (self.fake / "state").write_text(state)

    def run(self, *args: str) -> subprocess.CompletedProcess:
        env = {
            **os.environ,
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "FAKE_DIR": str(self.fake),
            "GPU_WATCHDOG_STATE_DIR": str(self.root / "state"),
            "GPU_WATCHDOG_SERVICE": "brain.service",
        }
        return subprocess.run([str(SCRIPT), *args], env=env, capture_output=True, text=True)

    def calls(self) -> list[str]:
        f = self.fake / "calls"
        return [c for c in f.read_text().splitlines() if not c.startswith("is-active")] if f.exists() else []

    def notifications(self) -> str:
        f = self.fake / "notifications"
        return f.read_text() if f.exists() else ""


@pytest.fixture
def gpu(tmp_path) -> FakeGpu:
    return FakeGpu(tmp_path)


def test_normal_temperature_does_nothing(gpu):
    gpu.set(65, "active")
    r = gpu.run("--once")
    assert r.returncode == 0 and r.stdout == ""
    assert gpu.calls() == []


def test_hot_gpu_stops_then_restarts_after_cooling(gpu):
    gpu.set(86, "active")
    r = gpu.run("--once")
    assert "stopping brain.service" in r.stdout
    assert gpu.calls() == ["stop brain.service"]
    assert gpu.mark.exists()
    assert "stopped brain.service" in gpu.notifications()

    gpu.set(78, "inactive")                      # cooler, but not cool enough
    gpu.run("--once")
    assert gpu.calls() == ["stop brain.service"]

    gpu.set(70, "inactive")
    r = gpu.run("--once")
    assert "starting brain.service" in r.stdout
    assert gpu.calls() == ["stop brain.service", "start brain.service"]
    assert not gpu.mark.exists()


def test_manual_stop_is_left_alone(gpu):
    gpu.set(90, "inactive")                      # you stopped it yourself
    gpu.run("--once")
    gpu.set(50, "inactive")
    gpu.run("--once")
    assert gpu.calls() == []


def test_unreadable_temperature_takes_no_action(gpu):
    gpu.set("fail", "active")
    r = gpu.run("--once")
    assert r.returncode == 1 and "could not read the GPU temperature" in r.stdout
    assert gpu.calls() == []


def test_status_reports_cooldown(gpu):
    gpu.set(88, "active")
    gpu.run("--once")
    gpu.set(80, "inactive")
    out = gpu.run("--status").stdout
    assert "GPU temperature: 80C" in out
    assert "brain.service: inactive" in out
    assert "Stopped by the watchdog" in out and "at 88C" in out


def test_rejects_resume_above_stop(gpu):
    gpu.set(60, "active")
    env_run = subprocess.run(
        [str(SCRIPT), "--once"],
        env={**os.environ, "GPU_WATCHDOG_STOP_AT": "70", "GPU_WATCHDOG_RESUME_AT": "75"},
        capture_output=True, text=True,
    )
    assert env_run.returncode == 2
