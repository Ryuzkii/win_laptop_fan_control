from __future__ import annotations

import logging
import os
import sys


def main() -> int:
    from fan_control.logging_setup import configure_logging, install_exception_hooks

    log_path = configure_logging()
    install_exception_hooks()
    logger = logging.getLogger("fan_control.app")
    logger.info("Starting ThinkBook Fan Control; log file=%s", log_path)

    from fan_control.elevation import is_administrator, relaunch_as_administrator

    skip_elevation = (
        "--skip-elevation" in sys.argv
        or os.environ.get("FAN_CONTROL_SKIP_ELEVATION") == "1"
    )
    if not skip_elevation and not is_administrator():
        # The packaged executable also has requireAdministrator in its manifest.
        # This runtime path covers source launches and unsupported hosts.
        logger.info("Administrator rights required; requesting UAC elevation")
        if relaunch_as_administrator():
            print(f"UAC elevation requested. Log file: {log_path}")
            return 0
        logger.error("UAC elevation was cancelled or failed")
    logger.info("Administrator status: %s", is_administrator())

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from fan_control.resources import resource_path
    from fan_control.ui import MainWindow
    from fan_control.wmi import LenovoWmiBackend

    app = QApplication(sys.argv)
    app.setApplicationName("ThinkBookFanControl")
    app.setOrganizationName("ThinkBookFanControl")
    app.setStyle("Fusion")

    icon_path = resource_path("assets/app.ico")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow(LenovoWmiBackend())
    if icon_path.is_file():
        window.setWindowIcon(QIcon(str(icon_path)))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
