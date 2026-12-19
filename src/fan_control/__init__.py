"""Public API for the ThinkBook Windows fan controller."""

from .core import (
    FAN_DEFINITIONS,
    ChannelStatus,
    FanControlError,
    FanSnapshot,
    LenovoFanService,
    MachineInfo,
    OperationResult,
)
from .wmi import LenovoWmiBackend
from .performance import (
    LenovoPerformanceModeService,
    PerformanceMode,
    PerformanceModeError,
    PerformanceModeState,
)
from .power_limits import LenovoPowerLimitService, PowerLimitValue
from .flip_timing import (
    FlipTimingError,
    FlipTimingState,
    NvFlipTimingService,
)

__all__ = [
    "FAN_DEFINITIONS",
    "ChannelStatus",
    "FanControlError",
    "FanSnapshot",
    "LenovoFanService",
    "LenovoWmiBackend",
    "LenovoPerformanceModeService",
    "LenovoPowerLimitService",
    "MachineInfo",
    "OperationResult",
    "PerformanceMode",
    "PerformanceModeError",
    "PerformanceModeState",
    "PowerLimitValue",
    "FlipTimingError",
    "FlipTimingState",
    "NvFlipTimingService",
]
