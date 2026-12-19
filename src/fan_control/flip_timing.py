from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from typing import Callable

from .elevation import is_administrator


logger = logging.getLogger(__name__)


# Real-time ETW session that enables NVIDIA's driver-side flip timing
# provider. Enabling it moves nvlddmkm onto the timestamped flip scheduling
# path that avoids the periodic missed-vblank stutter on the hybrid
# (external GPU -> internal panel) present pipeline.
SESSION_NAME = "NvFlipTiming"
PROVIDER_GUID = "{AE4F8626-8265-40D1-A70B-11B64240E8E9}"
PROVIDER_KEYWORDS = "0xffffffffffffffff"
PROVIDER_LEVEL = "5"

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class FlipTimingError(RuntimeError):
    """The NVIDIA-DD-External session could not be controlled."""


@dataclass(frozen=True)
class FlipTimingState:
    running: bool
    session_name: str = SESSION_NAME


def _decode(data: bytes) -> str:
    if not data:
        return ""
    for encoding in ("utf-8", "gbk", "mbcs"):
        try:
            return data.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace").strip()


def _run_logman(args: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["logman.exe", *args],
        capture_output=True,
        creationflags=_CREATE_NO_WINDOW,
    )


class NvFlipTimingService:
    """Start, verify and stop the NVIDIA-DD-External ETW session."""

    def __init__(
        self,
        *,
        administrator_check: Callable[[], bool] = is_administrator,
        runner: Callable[[list[str]], subprocess.CompletedProcess[bytes]]
        | None = None,
    ) -> None:
        self._is_administrator = administrator_check
        self._runner = runner or _run_logman

    def _require_admin(self) -> None:
        if not self._is_administrator():
            raise FlipTimingError("启用 NVIDIA 翻页计时需要管理员权限。")

    def is_running(self) -> bool:
        result = self._runner(["query", SESSION_NAME, "-ets"])
        return result.returncode == 0

    def get_state(self) -> FlipTimingState:
        return FlipTimingState(running=self.is_running())

    def ensure_running(self) -> bool:
        self._require_admin()
        if self.is_running():
            return True

        result = self._runner(
            [
                "start",
                SESSION_NAME,
                "-p",
                PROVIDER_GUID,
                PROVIDER_KEYWORDS,
                PROVIDER_LEVEL,
                "-rt",
                "-ets",
            ]
        )
        if result.returncode != 0:
            detail = _decode(result.stderr) or _decode(result.stdout)
            raise FlipTimingError(
                f"无法启动 {SESSION_NAME} 会话：{detail}"
            )

        if not self.is_running():
            raise FlipTimingError(
                f"{SESSION_NAME} 已提交启动，但查询不到运行状态。"
            )

        logger.info("NVIDIA-DD-External flip timing session started")
        return True

    def stop(self) -> bool:
        self._runner(["stop", SESSION_NAME, "-ets"])
        running = self.is_running()
        if running:
            raise FlipTimingError(f"无法停止 {SESSION_NAME} 会话。")
        logger.info("NVIDIA-DD-External flip timing session stopped")
        return True
