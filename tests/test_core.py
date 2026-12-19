from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import pytest

from fan_control.core import (
    ChannelStatus,
    FanControlError,
    FanSnapshot,
    LenovoFanService,
    MachineInfo,
    decode_capability,
    make_safe_range,
    normalize_target,
    resolve_effective_fan_maximum,
)


def channel(
    channel_id: int = 1,
    *,
    can_write: bool = True,
    minimum: int | None = 2300,
    maximum: int | None = 5500,
    current: int | None = 2800,
) -> ChannelStatus:
    safe = make_safe_range(minimum, maximum)
    return ChannelStatus(
        channel=channel_id,
        name=f"FAN{channel_id}",
        feature_id=0x04030000 + channel_id,
        supported=True,
        can_read=True,
        can_write=can_write,
        current_rpm=current,
        firmware_min_rpm=minimum,
        firmware_max_rpm=maximum,
        safe_min_rpm=safe.minimum,
        safe_max_rpm=safe.maximum,
        range_valid=safe.valid,
    )


class FakeBackend:
    def __init__(self, channels: tuple[ChannelStatus, ...], fail_id: int | None = None):
        self.channels = channels
        self.fail_id = fail_id
        self.writes: list[tuple[int, int]] = []

    def snapshot(self) -> FanSnapshot:
        return FanSnapshot(
            timestamp=datetime.now(),
            machine=MachineInfo(model="21LD", bios_version="NJCN59WW"),
            channels=self.channels,
        )

    def read_status(self) -> FanSnapshot:
        return self.snapshot()

    def write_feature(self, feature_id: int, value: int) -> None:
        self.writes.append((feature_id, value))
        if feature_id == self.fail_id:
            raise RuntimeError("injected failure")
        updated: list[ChannelStatus] = []
        for item in self.channels:
            if item.feature_id == feature_id and value > 0:
                item = replace(item, current_rpm=value)
            updated.append(item)
        self.channels = tuple(updated)


def test_capability_flags_and_rpm_rounding() -> None:
    flags = decode_capability(7)
    assert flags.valid and flags.can_read and flags.can_write
    assert not decode_capability(3).can_write
    safe = make_safe_range(1234, 5678)
    assert (safe.minimum, safe.maximum, safe.valid) == (1300, 5600, True)
    assert normalize_target(3150) == 3100


def test_6400_ceiling_is_limited_to_the_verified_machine_and_bios() -> None:
    verified = MachineInfo("LENOVO", "21LD", "21LD", "NJCN59WW")
    assert resolve_effective_fan_maximum(verified, 1, 5500) == 6400
    assert resolve_effective_fan_maximum(verified, 2, 5800) == 6400

    other_bios = replace(verified, bios_version="NJCN60WW")
    other_model = replace(verified, model="21MA")
    assert resolve_effective_fan_maximum(other_bios, 1, 5500) == 5500
    assert resolve_effective_fan_maximum(other_model, 2, 5800) == 5800


def test_manual_target_is_applied_to_both_channels() -> None:
    backend = FakeBackend(
        (channel(1), channel(2, minimum=2400, maximum=5800, current=3100))
    )
    service = LenovoFanService(backend)

    result = service.set_manual(3050)

    assert result.effective_rpm == 3000
    assert [write[1] for write in backend.writes] == [3000, 3000]


def test_upper_target_is_clipped_to_each_channel_maximum() -> None:
    backend = FakeBackend(
        (channel(1), channel(2, minimum=2400, maximum=5800, current=3100))
    )
    service = LenovoFanService(backend)

    result = service.set_manual(5800)

    assert [write.target_rpm for write in result.writes] == [5500, 5800]
    assert [write.clipped for write in result.writes] == [True, False]
    assert backend.writes == [(0x04030001, 5500), (0x04030002, 5800)]


def test_verified_6400_ceiling_is_sent_to_both_channels() -> None:
    backend = FakeBackend(
        (
            replace(channel(1), safe_max_rpm=6400),
            replace(
                channel(2, minimum=2400, maximum=5800, current=3100),
                safe_max_rpm=6400,
            ),
        )
    )
    result = LenovoFanService(backend).set_manual(6400)

    assert [write.target_rpm for write in result.writes] == [6400, 6400]
    assert [write.clipped for write in result.writes] == [False, False]
    assert backend.writes == [(0x04030001, 6400), (0x04030002, 6400)]


def test_independent_fan_targets_are_sent_together() -> None:
    backend = FakeBackend(
        (channel(1), channel(2, minimum=2400, maximum=5800, current=3100))
    )
    result = LenovoFanService(backend).set_manual_targets({1: 3200, 2: 4600})
    assert [write.target_rpm for write in result.writes] == [3200, 4600]
    assert result.effective_rpm is None


def test_partial_manual_write_rolls_back_changed_channel() -> None:
    backend = FakeBackend(
        (channel(1), channel(2, current=3100)),
        fail_id=0x04030002,
    )
    service = LenovoFanService(backend)

    with pytest.raises(FanControlError, match="恢复为自动模式"):
        service.set_manual(3000)

    assert backend.writes == [(0x04030001, 3000), (0x04030002, 3000), (0x04030001, 0)]


def test_out_of_range_and_read_only_channels_never_write() -> None:
    out_of_range = FakeBackend((channel(1, minimum=2300, maximum=5500),))
    with pytest.raises(FanControlError, match="低于安全下限"):
        LenovoFanService(out_of_range).set_manual(2000)
    assert out_of_range.writes == []

    read_only = FakeBackend((channel(1, can_write=False),))
    with pytest.raises(FanControlError, match="未报告有效"):
        LenovoFanService(read_only).set_manual(3000)
    assert read_only.writes == []


def test_automatic_restore_writes_zero_to_every_writable_channel() -> None:
    backend = FakeBackend((channel(1), channel(2)))
    LenovoFanService(backend).set_automatic()
    assert backend.writes == [(0x04030001, 0), (0x04030002, 0)]
