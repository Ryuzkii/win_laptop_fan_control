from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Protocol

from .core import FanControlError, decode_capability


CPU_PROFILE_NAMES = {
    (0x01, 0x02, 0x00): "CPU PL1 SPL（持续功耗）",
    (0x01, 0x02, 0x01): "CPU PL1 SPL（交叉负载）",
    (0x01, 0x01, 0x00): "CPU PL2 SPPT（慢速加速）",
    (0x01, 0x01, 0x01): "CPU PL2 SPPT（交叉负载）",
    (0x01, 0x03, 0x00): "CPU PL3 FPPT（快速加速）",
    (0x01, 0x03, 0x01): "CPU PL3 FPPT（交叉负载）",
    (0x01, 0x07, 0x00): "CPU PL1 TAU（时间窗口）",
    (0x01, 0x09, 0x00): "CPU PL4 IPL（瞬时功耗）",
    (0x01, 0x09, 0x01): "CPU PL4 IPL（交叉负载）",
    (0x01, 0x06, 0x00): "CPU 交叉负载功耗限制",
}

GPU_PROFILE_NAMES = {
    (0x02, 0x0A, 0x00): "GPU NVIDIA BPL（基础功耗）",
    (0x02, 0x02, 0x00): "GPU NVIDIA CTGP（可配置图形功耗）",
    (0x02, 0x01, 0x00): "GPU NVIDIA PPAB（性能感知加速）",
    (0x02, 0x0B, 0x00): "GPU 到 CPU Dynamic Boost 上限",
    (0x02, 0x04, 0x00): "GPU 交流供电功耗偏移",
    (0x02, 0x08, 0x00): "GPU 功耗模式选择",
}

PROFILE_NAMES = {**CPU_PROFILE_NAMES, **GPU_PROFILE_NAMES}


@dataclass(frozen=True)
class PowerLimitValue:
    feature_id: int
    name: str
    device: str
    thermal_mode: int
    current: int
    default: int
    minimum: int
    maximum: int
    step: int
    valid: bool
    readable: bool
    writable: bool
    error: str = ""

    @property
    def feature_id_hex(self) -> str:
        return f"0x{self.feature_id:08X}"

    def as_dict(self) -> dict[str, object]:
        result = asdict(self)
        result["feature_id_hex"] = self.feature_id_hex
        return result


class PowerLimitBackend(Protocol):
    def read_capability_data_01(self) -> list[dict[str, int]]: ...

    def get_feature_value(self, feature_id: int) -> int: ...


class LenovoPowerLimitService:
    """Read configured CPU/GPU power limits from Lenovo Capability Data 01."""

    def __init__(self, backend: PowerLimitBackend) -> None:
        self.backend = backend

    def read_current(self) -> tuple[PowerLimitValue, ...]:
        try:
            records = self.backend.read_capability_data_01()
        except Exception as error:
            if isinstance(error, FanControlError):
                raise
            raise FanControlError(f"读取 Lenovo 功耗能力表失败：{error}") from error

        limits: list[PowerLimitValue] = []
        for record in records:
            feature_id = int(record["feature_id"])
            device_id = (feature_id >> 24) & 0xFF
            feature_slot = (feature_id >> 16) & 0xFF
            thermal_mode = (feature_id >> 8) & 0xFF
            type_id = feature_id & 0xFF
            name = PROFILE_NAMES.get((device_id, feature_slot, type_id))
            if name is None:
                continue
            flags = decode_capability(int(record.get("capability", 0)))
            current = int(record.get("default", 0))
            read_error = ""
            if flags.valid and flags.can_read:
                try:
                    current = self.backend.get_feature_value(feature_id)
                except Exception as error:
                    read_error = str(error)
            limits.append(
                PowerLimitValue(
                    feature_id=feature_id,
                    name=name,
                    device="CPU" if device_id == 0x01 else "GPU",
                    thermal_mode=thermal_mode,
                    current=current,
                    default=int(record.get("default", 0)),
                    minimum=int(record.get("minimum", 0)),
                    maximum=int(record.get("maximum", 0)),
                    step=int(record.get("step", 0)),
                    valid=flags.valid,
                    readable=flags.can_read,
                    writable=flags.can_write,
                    error=read_error,
                )
            )
        return tuple(sorted(limits, key=lambda item: (item.device, item.feature_id)))
