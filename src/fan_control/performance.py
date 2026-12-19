from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Protocol

from .core import FanControlError
from .elevation import is_administrator


DISPATCHER_VERSION_MINIMUM = 8192
SERVICE_NAME = "LenovoProcessManagement"
REGISTRY_KEY = (
    r"SYSTEM\CurrentControlSet\Services\LenovoProcessManagement"
    r"\Performance\PowerSlider"
)


class PerformanceModeError(FanControlError):
    """A Lenovo performance-mode query or switch failed."""


class PerformanceMode(str, Enum):
    INTELLIGENT = "intelligent"
    QUIET = "quiet"
    PERFORMANCE = "performance"
    GEEK = "geek"

    @property
    def display_name(self) -> str:
        return {
            PerformanceMode.INTELLIGENT: "智能",
            PerformanceMode.QUIET: "安静",
            PerformanceMode.PERFORMANCE: "性能",
            PerformanceMode.GEEK: "极客",
        }[self]


MODE_BY_SETTING = {
    0: PerformanceMode.INTELLIGENT,
    1: PerformanceMode.QUIET,
    3: PerformanceMode.PERFORMANCE,
    4: PerformanceMode.GEEK,
}

CONTROL_BY_MODE = {
    PerformanceMode.INTELLIGENT: 163,
    PerformanceMode.QUIET: 164,
    PerformanceMode.PERFORMANCE: 165,
    PerformanceMode.GEEK: 172,
}

DEFAULT_SUPPORTED_MODES = (
    PerformanceMode.INTELLIGENT,
    PerformanceMode.QUIET,
    PerformanceMode.PERFORMANCE,
)


@dataclass(frozen=True)
class PerformanceModeState:
    mode: PerformanceMode
    setting: int
    setting_v: int | None
    dispatcher_version: int
    fn_capability: int
    hardware_capability: int
    supported_modes: tuple[PerformanceMode, ...] = DEFAULT_SUPPORTED_MODES


class RegistryBackend(Protocol):
    def read_value(self, name: str) -> int | None: ...

    def send_service_control(self, command: int) -> None: ...


class WindowsDispatcherBackend:
    """Read Lenovo Dispatcher state and send user-defined service controls."""

    def read_value(self, name: str) -> int | None:
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                REGISTRY_KEY,
                0,
                winreg.KEY_READ,
            ) as key:
                value, _value_type = winreg.QueryValueEx(key, name)
                return int(value)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise PerformanceModeError(
                f"无法读取联想 Dispatcher 注册表值 {name}：{error}"
            ) from error

    def send_service_control(self, command: int) -> None:
        try:
            import win32service
        except ImportError as error:
            raise PerformanceModeError("缺少 pywin32，无法切换性能模式。") from error

        manager = None
        service = None
        try:
            manager = win32service.OpenSCManager(
                None,
                None,
                win32service.SC_MANAGER_CONNECT,
            )
            service = win32service.OpenService(
                manager,
                SERVICE_NAME,
                win32service.SERVICE_USER_DEFINED_CONTROL,
            )
            win32service.ControlService(service, int(command))
        except Exception as error:
            raise PerformanceModeError(
                f"向 {SERVICE_NAME} 发送控制消息 {command} 失败：{error}"
            ) from error
        finally:
            if service is not None:
                win32service.CloseServiceHandle(service)
            if manager is not None:
                win32service.CloseServiceHandle(manager)


class LenovoPerformanceModeService:
    """Read and switch the ThinkBook Fn+Q ITS/MMC performance mode."""

    def __init__(
        self,
        backend: RegistryBackend | None = None,
        *,
        administrator_check: Callable[[], bool] = is_administrator,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.backend = backend or WindowsDispatcherBackend()
        self._is_administrator = administrator_check
        self._clock = clock
        self._sleep = sleep

    def get_state(self) -> PerformanceModeState:
        version = self.backend.read_value("Version")
        if version is None:
            raise PerformanceModeError(
                "未找到 Lenovo Dispatcher PowerSlider 状态；此机型可能不支持 ITS 模式。"
            )
        if version < DISPATCHER_VERSION_MINIMUM:
            raise PerformanceModeError(
                f"Dispatcher 版本 {version} 过旧，当前接口仅支持版本 3 及以上。"
            )

        capability = self.backend.read_value("ITS_FN_Capability") or 0
        hardware_capability = self.backend.read_value("ITS_HW_Capability") or 0
        setting = self.backend.read_value("ITS_CurrentSetting")
        setting_v = self.backend.read_value("ITS_CurrentSettingV")
        use_versioned = bool(capability & 0x10)
        raw_setting = setting_v if use_versioned and setting_v is not None else setting
        if raw_setting is None or raw_setting not in MODE_BY_SETTING:
            raise PerformanceModeError(
                f"无法识别 Lenovo ITS 当前模式值：{raw_setting}"
            )
        mode = MODE_BY_SETTING[raw_setting]
        supports_geek = bool(hardware_capability & 0x20) or mode is PerformanceMode.GEEK
        supported = (
            (*DEFAULT_SUPPORTED_MODES, PerformanceMode.GEEK)
            if supports_geek
            else DEFAULT_SUPPORTED_MODES
        )
        return PerformanceModeState(
            mode=mode,
            setting=raw_setting,
            setting_v=setting_v,
            dispatcher_version=version,
            fn_capability=capability,
            hardware_capability=hardware_capability,
            supported_modes=supported,
        )

    def set_mode(
        self,
        mode: PerformanceMode | str,
        *,
        timeout: float = 3.0,
        poll_interval: float = 0.2,
    ) -> PerformanceModeState:
        try:
            target = PerformanceMode(mode)
        except ValueError as error:
            raise PerformanceModeError(f"未知性能模式：{mode}") from error
        if not self._is_administrator():
            raise PerformanceModeError("切换性能模式需要管理员权限。")

        current = self.get_state()
        if target not in current.supported_modes:
            raise PerformanceModeError(
                f"当前固件未确认支持“{target.display_name}”模式。"
            )
        command = CONTROL_BY_MODE[target]
        self.backend.send_service_control(command)

        deadline = self._clock() + timeout
        while True:
            state = self.get_state()
            if state.mode == target:
                return state
            if self._clock() >= deadline:
                raise PerformanceModeError(
                    f"已发送“{target.display_name}”控制命令，但 {timeout:g} 秒内"
                    f"状态仍为“{state.mode.display_name}”。"
                )
            self._sleep(poll_interval)
