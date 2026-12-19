from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


RPM_STEP = 100


@dataclass(frozen=True)
class FanDefinition:
    channel: int
    name: str
    feature_id: int


FAN_DEFINITIONS = (
    FanDefinition(1, "FAN1", 0x04030001),
    FanDefinition(2, "FAN2", 0x04030002),
)


class FanControlError(RuntimeError):
    """A safe, user-facing fan-control failure."""


@dataclass(frozen=True)
class MachineInfo:
    manufacturer: str = "LENOVO"
    model: str = "Unknown"
    product: str = "Unknown"
    bios_version: str = "Unknown"


@dataclass(frozen=True)
class VerifiedFanLimitProfile:
    manufacturer: str
    model: str
    bios_version: str
    channel_maxima: tuple[tuple[int, int], ...]


# The firmware reports conservative limits on this machine. A controlled
# out-of-range write showed that both fans can sustain 6400 RPM. Keep this
# override tied to the verified machine and BIOS so other systems retain the
# ranges declared by their own firmware.
VERIFIED_FAN_LIMIT_PROFILES = (
    VerifiedFanLimitProfile(
        manufacturer="LENOVO",
        model="21LD",
        bios_version="NJCN59WW",
        channel_maxima=((1, 6400), (2, 6400)),
    ),
)


def _same_identity_value(actual: str, expected: str) -> bool:
    return actual.strip().casefold() == expected.casefold()


def resolve_effective_fan_maximum(
    machine: MachineInfo,
    channel: int,
    firmware_maximum: int | None,
) -> int | None:
    """Return the verified ceiling for a known machine, else the firmware value."""
    if firmware_maximum is None:
        return None
    for profile in VERIFIED_FAN_LIMIT_PROFILES:
        if not (
            _same_identity_value(machine.manufacturer, profile.manufacturer)
            and _same_identity_value(machine.model, profile.model)
            and _same_identity_value(machine.bios_version, profile.bios_version)
        ):
            continue
        for configured_channel, maximum_rpm in profile.channel_maxima:
            if configured_channel == channel:
                return maximum_rpm
    return firmware_maximum


@dataclass(frozen=True)
class CapabilityFlags:
    valid: bool
    can_read: bool
    can_write: bool


def decode_capability(mask: int) -> CapabilityFlags:
    return CapabilityFlags(
        valid=bool(mask & 1),
        can_read=bool(mask & 2),
        can_write=bool(mask & 4),
    )


@dataclass(frozen=True)
class SafeRange:
    minimum: int | None
    maximum: int | None
    valid: bool


def make_safe_range(minimum: int | None, maximum: int | None) -> SafeRange:
    if minimum is None or maximum is None:
        return SafeRange(None, None, False)
    safe_minimum = ((minimum + RPM_STEP - 1) // RPM_STEP) * RPM_STEP
    safe_maximum = (maximum // RPM_STEP) * RPM_STEP
    return SafeRange(
        safe_minimum,
        safe_maximum,
        safe_minimum > 0 and safe_minimum <= safe_maximum,
    )


def normalize_target(rpm: int) -> int:
    return (rpm // RPM_STEP) * RPM_STEP


@dataclass(frozen=True)
class ChannelStatus:
    channel: int
    name: str
    feature_id: int
    supported: bool
    can_read: bool
    can_write: bool
    current_rpm: int | None
    firmware_min_rpm: int | None
    firmware_max_rpm: int | None
    safe_min_rpm: int | None
    safe_max_rpm: int | None
    range_valid: bool
    read_error: str = ""

    @property
    def feature_id_hex(self) -> str:
        return f"0x{self.feature_id:08X}"


@dataclass(frozen=True)
class FanSnapshot:
    timestamp: datetime
    machine: MachineInfo
    channels: tuple[ChannelStatus, ...]


@dataclass(frozen=True)
class FanWrite:
    channel: int
    name: str
    feature_id: int
    target_rpm: int
    clipped: bool = False


@dataclass(frozen=True)
class OperationResult:
    success: bool
    requested_rpm: int | None
    effective_rpm: int | None
    writes: tuple[FanWrite, ...]


class FanBackend(Protocol):
    def read_status(self) -> FanSnapshot: ...

    def write_feature(self, feature_id: int, value: int) -> None: ...


class LenovoFanService:
    def __init__(self, backend: FanBackend) -> None:
        self.backend = backend

    def get_status(self) -> FanSnapshot:
        try:
            return self.backend.read_status()
        except FanControlError:
            raise
        except Exception as error:
            raise FanControlError(f"读取联想风扇 WMI 失败：{error}") from error

    def _plan(
        self,
        snapshot: FanSnapshot,
        requested_rpm: int | None,
        automatic: bool,
        channels: set[int] | None,
    ) -> list[FanWrite]:
        selected: list[FanWrite] = []
        for channel in snapshot.channels:
            if channels is not None and channel.channel not in channels:
                continue
            if not channel.can_write:
                if channels is not None:
                    raise FanControlError(
                        f"{channel.name} 未报告有效的写入能力，已拒绝操作。"
                    )
                continue
            if automatic:
                selected.append(
                    FanWrite(channel.channel, channel.name, channel.feature_id, 0)
                )
                continue
            assert requested_rpm is not None
            selected.append(self._target_for_channel(channel, requested_rpm))
        if not selected:
            raise FanControlError("固件没有报告可写的联想风扇通道。")
        return selected

    @staticmethod
    def _target_for_channel(channel: ChannelStatus, requested_rpm: int) -> FanWrite:
        if not channel.range_valid:
            raise FanControlError(f"{channel.name} 没有可用的安全转速范围。")
        assert channel.safe_min_rpm is not None
        assert channel.safe_max_rpm is not None
        normalized = normalize_target(requested_rpm)
        if normalized < channel.safe_min_rpm:
            raise FanControlError(
                f"{channel.name} 的目标 {requested_rpm} RPM 低于安全下限 "
                f"{channel.safe_min_rpm} RPM。"
            )
        clipped = normalized > channel.safe_max_rpm
        target = min(normalized, channel.safe_max_rpm)
        return FanWrite(
            channel.channel,
            channel.name,
            channel.feature_id,
            target,
            clipped=clipped,
        )

    def _build_manual_target_plan(
        self,
        snapshot: FanSnapshot,
        targets: dict[int, int],
    ) -> list[FanWrite]:
        plan: list[FanWrite] = []
        for channel in snapshot.channels:
            if channel.channel not in targets:
                continue
            if not channel.can_write:
                raise FanControlError(
                    f"{channel.name} 未报告有效的写入能力，已拒绝操作。"
                )
            plan.append(self._target_for_channel(channel, targets[channel.channel]))
        if not plan:
            raise FanControlError("固件没有报告可写的联想风扇通道。")
        return plan

    def _execute_manual_plan(
        self,
        plan: list[FanWrite],
        requested_rpm: int | None,
    ) -> OperationResult:
        changed: list[FanWrite] = []
        try:
            for item in plan:
                self.backend.write_feature(item.feature_id, item.target_rpm)
                changed.append(item)
        except Exception as error:
            rollback_errors: list[str] = []
            for item in changed:
                try:
                    self.backend.write_feature(item.feature_id, 0)
                except Exception as rollback_error:
                    rollback_errors.append(f"{item.name}: {rollback_error}")
            if rollback_errors:
                raise FanControlError(
                    f"手动调速失败：{error}；自动恢复也失败："
                    + "；".join(rollback_errors)
                ) from error
            raise FanControlError(
                f"手动调速失败，已把修改过的通道恢复为自动模式：{error}"
            ) from error

        targets = {item.target_rpm for item in plan}
        effective = next(iter(targets)) if len(targets) == 1 else None
        return OperationResult(True, requested_rpm, effective, tuple(plan))

    def set_manual(
        self,
        rpm: int,
        channels: set[int] | None = None,
    ) -> OperationResult:
        snapshot = self.get_status()
        selected = {
            channel.channel
            for channel in snapshot.channels
            if channels is None or channel.channel in channels
        }
        plan = self._build_manual_target_plan(
            snapshot,
            {channel: rpm for channel in selected},
        )
        return self._execute_manual_plan(plan, rpm)

    def set_manual_targets(self, targets: dict[int, int]) -> OperationResult:
        snapshot = self.get_status()
        plan = self._build_manual_target_plan(snapshot, targets)
        return self._execute_manual_plan(plan, None)

    def set_automatic(self, channels: set[int] | None = None) -> OperationResult:
        snapshot = self.get_status()
        plan = self._plan(snapshot, None, True, channels)
        errors: list[str] = []
        for item in plan:
            try:
                self.backend.write_feature(item.feature_id, 0)
            except Exception as error:
                errors.append(f"{item.name}: {error}")
        if errors:
            raise FanControlError("恢复自动调速失败：" + "；".join(errors))
        return OperationResult(True, None, None, tuple(plan))
