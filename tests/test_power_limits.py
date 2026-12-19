from __future__ import annotations

from fan_control.power_limits import LenovoPowerLimitService


class FakePowerLimitBackend:
    def __init__(self) -> None:
        self.current = {
            0x01020000: 35000,
            0x01010000: 55000,
            0x020A0000: 90000,
            0x02020000: 105000,
        }

    def read_capability_data_01(self) -> list[dict[str, int]]:
        return [
            {
                "feature_id": feature_id,
                "capability": 7,
                "default": 30000,
                "minimum": 5000,
                "maximum": 150000,
                "step": 1000,
            }
            for feature_id in self.current
        ] + [
            {
                "feature_id": 0x01040000,  # CPU temperature, not a power limit
                "capability": 7,
                "default": 0,
                "minimum": 0,
                "maximum": 100,
                "step": 1,
            }
        ]

    def get_feature_value(self, feature_id: int) -> int:
        return self.current[feature_id]


def test_reads_cpu_and_gpu_power_limit_values() -> None:
    limits = LenovoPowerLimitService(FakePowerLimitBackend()).read_current()
    by_id = {item.feature_id: item for item in limits}
    assert set(by_id) == {
        0x01010000,
        0x01020000,
        0x02020000,
        0x020A0000,
    }
    assert by_id[0x01020000].device == "CPU"
    assert by_id[0x01020000].current == 35000
    assert by_id[0x02020000].device == "GPU"
    assert by_id[0x02020000].current == 105000
    assert by_id[0x02020000].maximum == 150000
