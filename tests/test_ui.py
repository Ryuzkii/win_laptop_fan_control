from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QSlider

from fan_control.core import ChannelStatus, FanSnapshot, MachineInfo, make_safe_range
from fan_control.performance import PerformanceMode, PerformanceModeState
from fan_control.ui import MainWindow


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def make_channel(
    channel_id: int,
    current: int,
    minimum: int,
    maximum: int,
    effective_maximum: int | None = None,
):
    safe = make_safe_range(minimum, effective_maximum or maximum)
    return ChannelStatus(
        channel=channel_id,
        name=f"FAN{channel_id}",
        feature_id=0x04030000 + channel_id,
        supported=True,
        can_read=True,
        can_write=True,
        current_rpm=current,
        firmware_min_rpm=minimum,
        firmware_max_rpm=maximum,
        safe_min_rpm=safe.minimum,
        safe_max_rpm=safe.maximum,
        range_valid=safe.valid,
    )


class UiBackend:
    def __init__(self):
        self.channels = (
            make_channel(1, 2800, 2300, 5500, 6400),
            make_channel(2, 3100, 2400, 5800, 6400),
        )
        self.writes = []

    def read_status(self):
        return FanSnapshot(
            datetime.now(),
            MachineInfo(model="21LD", bios_version="NJCN59WW"),
            self.channels,
        )

    def write_feature(self, feature_id: int, value: int) -> None:
        self.writes.append((feature_id, value))
        updated = []
        for channel in self.channels:
            if channel.feature_id == feature_id and value > 0:
                channel = replace(channel, current_rpm=value)
            updated.append(channel)
        self.channels = tuple(updated)


class UiPerformanceService:
    def __init__(self):
        self.mode = PerformanceMode.PERFORMANCE
        self.calls = []

    def get_state(self):
        return self._state(self.mode)

    def set_mode(self, mode):
        self.calls.append(mode)
        self.mode = mode
        return self._state(mode)

    @staticmethod
    def _state(mode):
        setting = {
            PerformanceMode.INTELLIGENT: 0,
            PerformanceMode.QUIET: 1,
            PerformanceMode.PERFORMANCE: 3,
            PerformanceMode.GEEK: 4,
        }[mode]
        return PerformanceModeState(
            mode=mode,
            setting=setting,
            setting_v=3,
            dispatcher_version=8193,
            fn_capability=0x1A,
            hardware_capability=0x30,
            supported_modes=tuple(PerformanceMode),
        )


def test_indicator_layout_uses_one_slider_and_mode_buttons(qapp):
    backend = UiBackend()
    performance = UiPerformanceService()
    window = MainWindow(backend, performance_service=performance)
    window.refresh_all()

    assert len(window.findChildren(QSlider)) == 1
    assert window.readings_label.text() == "2800 / 3100 RPM"
    assert window.target_slider.minimum() == 24
    assert window.target_slider.maximum() == 64
    assert window.speed_label.text() == "3,000 RPM"
    assert window.range_label.text() == "范围：2,400 - 6,400 RPM"
    assert not window.target_slider.isEnabled()
    assert window.auto_button.isEnabled()
    assert window.manual_button.isEnabled()

    assert len(window.performance_buttons) == 4
    assert [button.text() for button in window.performance_buttons.values()] == [
        "智能",
        "安静",
        "性能",
        "极客",
    ]
    assert window.performance_buttons[PerformanceMode.PERFORMANCE].property("active")
    window.performance_buttons[PerformanceMode.QUIET].click()
    qapp.processEvents()
    assert performance.calls == [PerformanceMode.QUIET]
    assert window.performance_buttons[PerformanceMode.QUIET].property("active")
    assert window.performance_status_label.text() == "当前：安静"

    window.manual_button.click()
    qapp.processEvents()
    assert window._mode == "manual"
    assert window.target_slider.isEnabled()
    assert backend.writes[:2] == [(0x04030001, 3000), (0x04030002, 3000)]

    window.target_slider.setValue(64)
    window.target_slider.sliderReleased.emit()
    qapp.processEvents()
    assert backend.writes[-2:] == [(0x04030001, 6400), (0x04030002, 6400)]
    assert "已确认手动目标" in window.status_label.text()

    window.auto_button.click()
    qapp.processEvents()
    assert backend.writes[-2:] == [(0x04030001, 0), (0x04030002, 0)]
    assert window._mode == "automatic"
    assert not window.target_slider.isEnabled()
    window.close()
