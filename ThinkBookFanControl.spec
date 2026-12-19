# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
import sys


root = Path(SPECPATH)

# Conda keeps Python extension dependencies such as ffi-8.dll in Library/bin
# instead of next to the Python DLL. Bundle them explicitly so PyInstaller does
# not produce an executable whose _ctypes import fails at runtime.
conda_runtime_binaries = []
conda_library_bin = Path(sys.prefix) / "Library" / "bin"
if conda_library_bin.is_dir():
    for pattern in (
        "ffi-*.dll",
        "libcrypto-*.dll",
        "libssl-*.dll",
        "liblzma*.dll",
    ):
        conda_runtime_binaries.extend(
            (str(binary), ".") for binary in sorted(conda_library_bin.glob(pattern))
        )

a = Analysis(
    [str(root / "src" / "fan_control" / "app.py")],
    pathex=[str(root / "src")],
    binaries=conda_runtime_binaries,
    datas=[(str(root / "assets" / "app.ico"), "assets")],
    hiddenimports=["win32timezone"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ThinkBookFanControl",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(root / "assets" / "app.ico")],
    uac_admin=True,
)
