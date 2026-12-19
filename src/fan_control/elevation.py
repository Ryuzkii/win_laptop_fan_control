from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path


def is_administrator() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _shell_execute_runas(executable: str, parameters: str, directory: str) -> bool:
    shell_execute = ctypes.windll.shell32.ShellExecuteW
    shell_execute.argtypes = [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_int,
    ]
    shell_execute.restype = ctypes.c_void_p
    result = shell_execute(None, "runas", executable, parameters, directory, 1)
    return int(result or 0) > 32


def relaunch_as_administrator() -> bool:
    if getattr(sys, "frozen", False):
        executable = sys.executable
        parameters = subprocess.list2cmdline(sys.argv[1:])
        directory = str(Path(executable).resolve().parent)
    else:
        executable = sys.executable
        parameters = subprocess.list2cmdline(
            ["-m", "fan_control.app", *sys.argv[1:]]
        )
        directory = str(Path.cwd())
    return _shell_execute_runas(executable, parameters, directory)
