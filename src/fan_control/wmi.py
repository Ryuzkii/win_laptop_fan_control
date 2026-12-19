from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from .core import (
    FAN_DEFINITIONS,
    CapabilityFlags,
    ChannelStatus,
    FanControlError,
    FanDefinition,
    FanSnapshot,
    MachineInfo,
    decode_capability,
    make_safe_range,
    resolve_effective_fan_maximum,
)


WMI_NAMESPACE = r"root\wmi"
OTHER_METHOD_CLASS = "LENOVO_OTHER_METHOD"
CAPABILITY_CLASS = "LENOVO_CAPABILITY_DATA_00"
FAN_TEST_CLASS = "LENOVO_FAN_TEST_DATA"
CAPABILITY_01_CLASS = "LENOVO_CAPABILITY_DATA_01"

logger = logging.getLogger(__name__)


def _property(obj: Any, name: str, default: Any = None) -> Any:
    try:
        return obj.Properties_(name).Value
    except Exception:
        return default


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (tuple, list)):
        return list(value)
    try:
        return list(value)
    except TypeError:
        return [value]


def _collection_items(collection: Any) -> list[Any]:
    return [collection.ItemIndex(index) for index in range(int(collection.Count))]


class LenovoWmiBackend:
    """Direct COM wrapper around the Lenovo Other Mode WMI classes."""

    def __init__(self) -> None:
        self._wmi: Any | None = None
        self._cimv2: Any | None = None
        self._method_instance: Any | None = None

    def _win32_com(self) -> Any:
        try:
            import win32com.client
        except ImportError as error:
            raise FanControlError("缺少 pywin32，无法访问联想 WMI。") from error
        return win32com.client

    def _connect_wmi(self) -> Any:
        if self._wmi is None:
            client = self._win32_com()
            locator = client.Dispatch("WbemScripting.SWbemLocator")
            logger.debug("Connecting to WMI namespace %s", WMI_NAMESPACE)
            self._wmi = locator.ConnectServer(".", WMI_NAMESPACE)
        return self._wmi

    def _connect_cimv2(self) -> Any:
        if self._cimv2 is None:
            client = self._win32_com()
            locator = client.Dispatch("WbemScripting.SWbemLocator")
            self._cimv2 = locator.ConnectServer(".", r"root\cimv2")
        return self._cimv2

    def _class_instances(self, class_name: str) -> list[Any]:
        cls = self._connect_wmi().Get(class_name)
        return _collection_items(cls.Instances_())

    def _other_method(self) -> Any:
        if self._method_instance is None:
            instances = self._class_instances(OTHER_METHOD_CLASS)
            if not instances:
                raise FanControlError("固件没有提供 LENOVO_OTHER_METHOD 实例。")
            self._method_instance = instances[0]
        return self._method_instance

    def _machine_info(self) -> MachineInfo:
        try:
            service = self._connect_cimv2()

            def first(query: str) -> Any | None:
                items = _collection_items(service.ExecQuery(query))
                return items[0] if items else None

            computer = first(
                "SELECT Manufacturer,Model FROM Win32_ComputerSystem"
            )
            product = first("SELECT Name FROM Win32_ComputerSystemProduct")
            bios = first("SELECT SMBIOSBIOSVersion FROM Win32_BIOS")
            return MachineInfo(
                manufacturer=str(_property(computer, "Manufacturer", "LENOVO")),
                model=str(_property(computer, "Model", "Unknown")),
                product=str(_property(product, "Name", "Unknown")),
                bios_version=str(
                    _property(bios, "SMBIOSBIOSVersion", "Unknown")
                ),
            )
        except Exception:
            return MachineInfo()

    def _capabilities(self) -> dict[int, CapabilityFlags]:
        result: dict[int, CapabilityFlags] = {}
        try:
            records = self._class_instances(CAPABILITY_CLASS)
        except Exception as error:
            raise FanControlError(
                f"无法读取 LENOVO_CAPABILITY_DATA_00：{error}"
            ) from error
        for record in records:
            feature_id = _property(record, "IDs")
            mask = _property(record, "Capability", 0)
            if feature_id is not None:
                result[int(feature_id)] = decode_capability(int(mask))
        return result

    def _fan_test_data(self) -> dict[int, tuple[int, int]]:
        ranges: dict[int, tuple[int, int]] = {}
        try:
            records = self._class_instances(FAN_TEST_CLASS)
        except Exception as error:
            raise FanControlError(
                f"无法读取 LENOVO_FAN_TEST_DATA：{error}"
            ) from error
        for record in records:
            ids = _as_list(_property(record, "FanId"))
            minimums = _as_list(_property(record, "FanMinSpeed"))
            maximums = _as_list(_property(record, "FanMaxSpeed"))
            for index, fan_id in enumerate(ids):
                if index >= len(minimums) or index >= len(maximums):
                    continue
                ranges[int(fan_id)] = (int(minimums[index]), int(maximums[index]))
        return ranges

    def _get_feature(self, feature_id: int) -> int:
        logger.debug("GetFeatureValue request: feature=0x%08X", feature_id)
        method = self._other_method()
        input_parameters = (
            method.Methods_("GetFeatureValue").InParameters.SpawnInstance_()
        )
        input_parameters.Properties_("IDs").Value = int(feature_id)
        result = method.ExecMethod_("GetFeatureValue", input_parameters)
        value = _property(result, "value")
        if value is None:
            raise FanControlError(
                f"GetFeatureValue 没有为 0x{feature_id:08X} 返回数值。"
            )
        logger.debug(
            "GetFeatureValue response: feature=0x%08X value=%s",
            feature_id,
            value,
        )
        return int(value)

    def get_feature_value(self, feature_id: int) -> int:
        """Read one Lenovo Other Mode feature value."""
        try:
            return self._get_feature(feature_id)
        except FanControlError:
            raise
        except Exception as error:
            raise FanControlError(
                f"GetFeatureValue 读取 0x{feature_id:08X} 失败：{error}"
            ) from error

    def read_capability_data_01(self) -> list[dict[str, int]]:
        """Read raw capability records used by CPU/GPU power-limit features."""
        try:
            records = self._class_instances(CAPABILITY_01_CLASS)
        except Exception as error:
            raise FanControlError(
                f"无法读取 {CAPABILITY_01_CLASS}：{error}"
            ) from error
        result: list[dict[str, int]] = []
        for record in records:
            feature_id = _property(record, "IDs")
            if feature_id is None:
                continue
            result.append(
                {
                    "feature_id": int(feature_id),
                    "capability": int(_property(record, "Capability", 0)),
                    "default": int(_property(record, "DefaultValue", 0)),
                    "minimum": int(_property(record, "MinValue", 0)),
                    "maximum": int(_property(record, "MaxValue", 0)),
                    "step": int(_property(record, "Step", 0)),
                }
            )
        return result

    def read_status(self) -> FanSnapshot:
        try:
            capabilities = self._capabilities()
            ranges = self._fan_test_data()
            self._other_method()
        except Exception as error:
            if isinstance(error, FanControlError):
                raise
            raise FanControlError(
                "联想 WMI 访问被拒绝。请确认程序以管理员身份运行。"
            ) from error

        machine = self._machine_info()
        channels: list[ChannelStatus] = []
        for definition in FAN_DEFINITIONS:
            channels.append(
                self._read_channel(definition, capabilities, ranges, machine)
            )
        return FanSnapshot(
            timestamp=datetime.now(),
            machine=machine,
            channels=tuple(channels),
        )

    def _read_channel(
        self,
        definition: FanDefinition,
        capabilities: dict[int, CapabilityFlags],
        ranges: dict[int, tuple[int, int]],
        machine: MachineInfo,
    ) -> ChannelStatus:
        flags = capabilities.get(
            definition.feature_id, CapabilityFlags(False, False, False)
        )
        minimum, maximum = ranges.get(definition.channel, (None, None))
        effective_maximum = resolve_effective_fan_maximum(
            machine,
            definition.channel,
            maximum,
        )
        safe_range = make_safe_range(minimum, effective_maximum)
        current_rpm: int | None = None
        read_error = ""
        if flags.valid and flags.can_read:
            try:
                current_rpm = self._get_feature(definition.feature_id)
            except Exception as error:
                read_error = str(error)
        status = ChannelStatus(
            channel=definition.channel,
            name=definition.name,
            feature_id=definition.feature_id,
            supported=flags.valid,
            can_read=flags.valid and flags.can_read,
            can_write=flags.valid and flags.can_write,
            current_rpm=current_rpm,
            firmware_min_rpm=minimum,
            firmware_max_rpm=maximum,
            safe_min_rpm=safe_range.minimum,
            safe_max_rpm=safe_range.maximum,
            range_valid=safe_range.valid,
            read_error=read_error,
        )
        logger.debug(
            "Fan capability: %s current=%s firmware_range=%s-%s "
            "effective_range=%s-%s read=%s write=%s error=%s",
            definition.name,
            current_rpm,
            minimum,
            maximum,
            safe_range.minimum,
            safe_range.maximum,
            flags.valid and flags.can_read,
            flags.valid and flags.can_write,
            read_error,
        )
        return status

    def write_feature(self, feature_id: int, value: int) -> None:
        logger.info(
            "SetFeatureValue request: feature=0x%08X value=%s",
            feature_id,
            value,
        )
        method = self._other_method()
        try:
            input_parameters = (
                method.Methods_("SetFeatureValue").InParameters.SpawnInstance_()
            )
            input_parameters.Properties_("IDs").Value = int(feature_id)
            input_parameters.Properties_("value").Value = int(value)
            # The Lenovo provider declares this method as void. A completed
            # COM call is therefore the acknowledgement; explicit false return
            # values are not available on this firmware.
            method.ExecMethod_("SetFeatureValue", input_parameters)
            logger.info(
                "SetFeatureValue accepted: feature=0x%08X value=%s",
                feature_id,
                value,
            )
        except Exception as error:
            raise FanControlError(
                f"SetFeatureValue 写入 0x{feature_id:08X}={value} 失败：{error}"
            ) from error
