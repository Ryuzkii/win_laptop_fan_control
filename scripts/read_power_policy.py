from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fan_control import (  # noqa: E402
    LenovoPerformanceModeService,
    LenovoPowerLimitService,
    LenovoWmiBackend,
)
from fan_control.elevation import is_administrator  # noqa: E402


def main() -> int:
    try:
        if not is_administrator():
            print("Administrator rights are required.", file=sys.stderr)
            return 2
        mode = LenovoPerformanceModeService().get_state()
        backend = LenovoWmiBackend()
        raw_capabilities = backend.read_capability_data_01()
        limits = LenovoPowerLimitService(backend).read_current()
        payload = {
            "performance_mode": {
                "value": mode.mode.value,
                "display_name": mode.mode.display_name,
                "setting": mode.setting,
                "dispatcher_version": mode.dispatcher_version,
            },
            "power_limits": [item.as_dict() for item in limits],
            "capability_data_01": raw_capabilities,
        }
        output = ROOT / "power-policy-current.json"
        output.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        print(f"Saved: {output}")
        return 0
    except Exception:
        detail = traceback.format_exc()
        (ROOT / "power-policy-error.txt").write_text(detail, encoding="utf-8")
        print(detail, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
