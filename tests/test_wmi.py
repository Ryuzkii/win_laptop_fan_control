from __future__ import annotations

from typing import Any

from fan_control.core import MachineInfo
from fan_control.wmi import (
    CAPABILITY_CLASS,
    FAN_TEST_CLASS,
    OTHER_METHOD_CLASS,
    LenovoWmiBackend,
)


class FakeSlot:
    def __init__(self, value: Any = None) -> None:
        self.Value = value


class FakeRecord:
    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self._slots = {name: FakeSlot(value) for name, value in (values or {}).items()}

    def Properties_(self, name: str) -> FakeSlot:
        if name not in self._slots:
            self._slots[name] = FakeSlot()
        return self._slots[name]


class FakeInputDefinition:
    def SpawnInstance_(self) -> FakeRecord:
        return FakeRecord()


class FakeMethodDefinition:
    InParameters = FakeInputDefinition()


class FakeMethodInstance:
    def __init__(self) -> None:
        self.current = {
            0x04030001: 2800,
            0x04030002: 3100,
        }
        self.writes: list[tuple[int, int]] = []

    def Methods_(self, _name: str) -> FakeMethodDefinition:
        return FakeMethodDefinition()

    def ExecMethod_(self, name: str, parameters: FakeRecord) -> FakeRecord | None:
        feature_id = int(parameters.Properties_("IDs").Value)
        if name == "GetFeatureValue":
            return FakeRecord({"value": self.current[feature_id]})
        value = int(parameters.Properties_("value").Value)
        self.writes.append((feature_id, value))
        if value > 0:
            self.current[feature_id] = value
        return None


class StubWmiBackend(LenovoWmiBackend):
    def __init__(self) -> None:
        super().__init__()
        self.method = FakeMethodInstance()

    def _class_instances(self, class_name: str) -> list[Any]:
        if class_name == CAPABILITY_CLASS:
            return [
                FakeRecord({"IDs": 0x04030001, "Capability": 7}),
                FakeRecord({"IDs": 0x04030002, "Capability": 7}),
            ]
        if class_name == FAN_TEST_CLASS:
            return [
                FakeRecord(
                    {
                        "FanId": (1, 2),
                        "FanMinSpeed": (2300, 2400),
                        "FanMaxSpeed": (5500, 5800),
                    }
                )
            ]
        if class_name == OTHER_METHOD_CLASS:
            return [self.method]
        raise AssertionError(f"Unexpected WMI class: {class_name}")

    def _machine_info(self) -> MachineInfo:
        return MachineInfo("LENOVO", "21LD", "21LD", "NJCN59WW")


def test_wmi_backend_reads_capabilities_ranges_and_current_speed() -> None:
    snapshot = StubWmiBackend().read_status()
    assert snapshot.machine.model == "21LD"
    assert [channel.current_rpm for channel in snapshot.channels] == [2800, 3100]
    assert [channel.firmware_max_rpm for channel in snapshot.channels] == [5500, 5800]
    assert [channel.safe_min_rpm for channel in snapshot.channels] == [2300, 2400]
    assert [channel.safe_max_rpm for channel in snapshot.channels] == [6400, 6400]


def test_wmi_backend_accepts_void_set_feature_result() -> None:
    backend = StubWmiBackend()
    backend.write_feature(0x04030001, 4000)
    backend.write_feature(0x04030002, 0)
    assert backend.method.writes == [(0x04030001, 4000), (0x04030002, 0)]
