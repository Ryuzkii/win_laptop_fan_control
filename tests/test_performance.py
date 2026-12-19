from __future__ import annotations

import pytest

from fan_control.performance import (
    LenovoPerformanceModeService,
    PerformanceMode,
    PerformanceModeError,
)


class FakeDispatcherBackend:
    def __init__(self, **values):
        self.values = {
            "Version": 8193,
            "ITS_FN_Capability": 0x1A,
            "ITS_HW_Capability": 0x10,
            "ITS_CurrentSetting": 3,
            "ITS_CurrentSettingV": 3,
        }
        self.values.update(values)
        self.commands: list[int] = []

    def read_value(self, name: str) -> int | None:
        return self.values.get(name)

    def send_service_control(self, command: int) -> None:
        self.commands.append(command)
        setting = {
            163: 0,
            164: 1,
            165: 3,
            172: 4,
        }.get(command)
        if setting is not None:
            self.values["ITS_CurrentSetting"] = setting
            self.values["ITS_CurrentSettingV"] = setting


def test_reads_current_fn_q_performance_mode() -> None:
    state = LenovoPerformanceModeService(
        FakeDispatcherBackend(), administrator_check=lambda: False
    ).get_state()
    assert state.mode is PerformanceMode.PERFORMANCE
    assert state.setting == 3
    assert state.dispatcher_version == 8193
    assert state.supported_modes == (
        PerformanceMode.INTELLIGENT,
        PerformanceMode.QUIET,
        PerformanceMode.PERFORMANCE,
    )


def test_uses_versioned_setting_when_capability_bit_is_set() -> None:
    backend = FakeDispatcherBackend(
        ITS_CurrentSetting=1,
        ITS_CurrentSettingV=3,
    )
    state = LenovoPerformanceModeService(
        backend, administrator_check=lambda: False
    ).get_state()
    assert state.mode is PerformanceMode.PERFORMANCE


@pytest.mark.parametrize(
    ("mode", "command", "setting"),
    [
        (PerformanceMode.INTELLIGENT, 163, 0),
        (PerformanceMode.QUIET, 164, 1),
        (PerformanceMode.PERFORMANCE, 165, 3),
    ],
)
def test_switches_mode_with_dispatcher_command_and_verifies(
    mode: PerformanceMode, command: int, setting: int
) -> None:
    backend = FakeDispatcherBackend(ITS_CurrentSetting=1, ITS_CurrentSettingV=1)
    service = LenovoPerformanceModeService(
        backend, administrator_check=lambda: True
    )
    state = service.set_mode(mode)
    assert state.mode is mode
    assert state.setting == setting
    assert backend.commands == [command]


def test_switching_requires_admin_and_unconfirmed_geek_mode() -> None:
    backend = FakeDispatcherBackend()
    non_admin = LenovoPerformanceModeService(
        backend, administrator_check=lambda: False
    )
    with pytest.raises(PerformanceModeError, match="管理员权限"):
        non_admin.set_mode(PerformanceMode.QUIET)

    admin = LenovoPerformanceModeService(
        backend, administrator_check=lambda: True
    )
    with pytest.raises(PerformanceModeError, match="未确认支持"):
        admin.set_mode(PerformanceMode.GEEK)
    assert backend.commands == []


def test_hardware_capability_enables_geek_mode_and_command_172() -> None:
    backend = FakeDispatcherBackend(ITS_HW_Capability=0x30)
    service = LenovoPerformanceModeService(
        backend, administrator_check=lambda: True
    )
    assert service.get_state().supported_modes[-1] is PerformanceMode.GEEK
    state = service.set_mode(PerformanceMode.GEEK)
    assert state.mode is PerformanceMode.GEEK
    assert backend.commands == [172]
