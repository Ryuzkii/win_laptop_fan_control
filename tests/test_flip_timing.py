from __future__ import annotations

import subprocess

import pytest

from fan_control.flip_timing import (
    FlipTimingError,
    NvFlipTimingService,
)


class FakeLogmanRunner:
    def __init__(self, *, start_succeeds: bool = True) -> None:
        self.start_succeeds = start_succeeds
        self.running = False
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(args)
        command = args[0]
        if command == "query":
            code = 0 if self.running else 1
            return subprocess.CompletedProcess(args, code, b"", b"")
        if command == "start":
            if not self.start_succeeds:
                return subprocess.CompletedProcess(args, 1, b"", b"boom")
            self.running = True
            return subprocess.CompletedProcess(args, 0, b"", b"")
        if command == "stop":
            self.running = False
            return subprocess.CompletedProcess(args, 0, b"", b"")
        return subprocess.CompletedProcess(args, 0, b"", b"")


def test_ensure_running_starts_real_time_session_when_missing() -> None:
    runner = FakeLogmanRunner()
    service = NvFlipTimingService(
        administrator_check=lambda: True,
        runner=runner,
    )

    assert service.ensure_running() is True
    assert service.is_running() is True

    assert runner.calls[0][0] == "query"
    assert runner.calls[1][0] == "start"
    assert "-rt" in runner.calls[1]
    assert "-ets" in runner.calls[1]


def test_ensure_running_is_noop_when_already_running() -> None:
    runner = FakeLogmanRunner()
    service = NvFlipTimingService(
        administrator_check=lambda: True,
        runner=runner,
    )
    assert service.ensure_running() is True
    assert service.ensure_running() is True
    assert [call[0] for call in runner.calls].count("start") == 1


def test_ensure_running_requires_administrator() -> None:
    service = NvFlipTimingService(
        administrator_check=lambda: False,
        runner=FakeLogmanRunner(),
    )
    with pytest.raises(FlipTimingError, match="管理员"):
        service.ensure_running()


def test_ensure_running_raises_when_start_fails() -> None:
    runner = FakeLogmanRunner(start_succeeds=False)
    service = NvFlipTimingService(
        administrator_check=lambda: True,
        runner=runner,
    )
    with pytest.raises(FlipTimingError, match="无法启动"):
        service.ensure_running()


def test_stop_disables_session() -> None:
    runner = FakeLogmanRunner()
    service = NvFlipTimingService(
        administrator_check=lambda: True,
        runner=runner,
    )
    service.ensure_running()

    assert service.stop() is True
    assert service.is_running() is False
    assert runner.calls[-1][0] == "query"
