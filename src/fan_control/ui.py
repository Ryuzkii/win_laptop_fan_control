from __future__ import annotations

import logging
import time

from PySide6.QtCore import QUrl, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .core import (
    RPM_STEP,
    FanBackend,
    FanControlError,
    FanSnapshot,
    LenovoFanService,
)
from .elevation import is_administrator
from .flip_timing import FlipTimingError, NvFlipTimingService
from .logging_setup import get_log_path
from .performance import (
    LenovoPerformanceModeService,
    PerformanceMode,
    PerformanceModeState,
)


logger = logging.getLogger(__name__)


APP_STYLE = """
QMainWindow, QWidget#appRoot {
    background: #eef2f7;
}
QWidget {
    color: #172033;
    font-family: "Microsoft YaHei UI";
    font-size: 13px;
}
QLabel#titleLabel {
    font-size: 21px;
    font-weight: 700;
    color: #111827;
}
QLabel#machineLabel, QLabel#mutedLabel {
    color: #718096;
    font-size: 12px;
}
QFrame#card {
    background: #ffffff;
    border: 1px solid #dfe6ef;
    border-radius: 11px;
}
QLabel#fanTitle {
    color: #1f2937;
    font-size: 16px;
    font-weight: 700;
}
QLabel#readingsLabel {
    color: #0f172a;
    font-family: "Cascadia Mono", "Microsoft YaHei UI";
    font-size: 15px;
    font-weight: 700;
}
QLabel#speedLabel {
    color: #172033;
    font-family: "Cascadia Mono", "Microsoft YaHei UI";
    min-width: 92px;
    font-size: 13px;
    font-weight: 700;
}
QLabel#rangeLabel {
    color: #718096;
    font-size: 11px;
}
QLabel#statusLabel {
    color: #64748b;
    font-size: 12px;
}
QPushButton {
    min-height: 20px;
    padding: 7px 12px;
    border: 1px solid #d5deea;
    border-radius: 7px;
    background: #ffffff;
    color: #475569;
    font-weight: 600;
}
QPushButton:hover {
    background: #f8fafc;
    border-color: #b7c4d5;
}
QPushButton:disabled {
    color: #a7b1c0;
    background: #edf1f6;
    border-color: #e2e8f0;
}
QPushButton#modeButton {
    min-width: 42px;
    padding: 5px 9px;
    border-radius: 6px;
    background: #f8fafc;
    color: #475569;
}
QPushButton#modeButton[active="true"] {
    background: #3584e4;
    border-color: #3584e4;
    color: #ffffff;
    font-weight: 700;
}
QPushButton#performanceButton {
    min-width: 42px;
    padding: 5px 8px;
    border-radius: 6px;
    background: #f8fafc;
    color: #475569;
}
QPushButton#performanceButton[active="true"] {
    background: #3584e4;
    border-color: #3584e4;
    color: #ffffff;
    font-weight: 700;
}
QSlider::groove:horizontal {
    height: 5px;
    border-radius: 2px;
    background: #cbd5e1;
}
QSlider::sub-page:horizontal {
    height: 5px;
    border-radius: 2px;
    background: #3584e4;
}
QSlider::handle:horizontal {
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border: 2px solid #ffffff;
    border-radius: 8px;
    background: #3584e4;
}
QSlider::handle:horizontal:disabled {
    background: #94a3b8;
}
QSlider::sub-page:horizontal:disabled {
    background: #94a3b8;
}
QFrame#footerCard {
    background: #e7eef8;
    border: 1px solid #d5e1f2;
    border-radius: 9px;
}
"""


class MainWindow(QMainWindow):
    def __init__(
        self,
        backend: FanBackend,
        performance_service: LenovoPerformanceModeService | None = None,
    ) -> None:
        super().__init__()
        self.service = LenovoFanService(backend)
        self.performance_service = (
            performance_service or LenovoPerformanceModeService()
        )
        self.flip_timing_service = NvFlipTimingService()
        self._snapshot: FanSnapshot | None = None
        self._range: tuple[int, int] | None = None
        self._sync_guard = False
        self._mode = "unknown"  # unknown, automatic, manual
        self._pending = False
        self._applied_targets: dict[int, int] | None = None
        self._verification_deadline: float | None = None
        self._verification_done = True
        self._last_refresh_error: str | None = None
        self._performance_state: PerformanceModeState | None = None
        self._performance_pending = False
        self._last_performance_error: str | None = None
        self.performance_buttons: dict[PerformanceMode, QPushButton] = {}
        self._flip_desired = True
        self._flip_running: bool | None = None
        self._last_flip_error: str | None = None

        self.setWindowTitle("ThinkBook 风扇控制")
        self.setMinimumSize(540, 430)
        self.resize(620, 430)
        self._build_ui()
        self.setStyleSheet(APP_STYLE)

        self.commit_timer = QTimer(self)
        self.commit_timer.setSingleShot(True)
        self.commit_timer.setInterval(250)
        self.commit_timer.timeout.connect(self._commit_manual_target)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(1500)
        self.refresh_timer.timeout.connect(self.refresh_all)
        self.refresh_timer.start()
        QTimer.singleShot(0, self.refresh_all)

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 4, 2)
        heading = QVBoxLayout()
        heading.setSpacing(1)
        title = QLabel("ThinkBook 风扇控制")
        title.setObjectName("titleLabel")
        self.machine_label = QLabel("正在读取联想机型与固件信息…")
        self.machine_label.setObjectName("machineLabel")
        heading.addWidget(title)
        heading.addWidget(self.machine_label)
        header.addLayout(heading)
        header.addStretch(1)
        self.permission_badge = QLabel()
        self._set_badge(
            self.permission_badge,
            "管理员权限" if is_administrator() else "未提权",
            "#047857" if is_administrator() else "#b45309",
            "#d1fae5" if is_administrator() else "#fef3c7",
        )
        header.addWidget(self.permission_badge, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(header)

        performance_card = QFrame()
        performance_card.setObjectName("card")
        performance_layout = QHBoxLayout(performance_card)
        performance_layout.setContentsMargins(13, 8, 10, 8)
        performance_layout.setSpacing(6)
        performance_title = QLabel("性能模式")
        performance_title.setObjectName("fanTitle")
        self.performance_status_label = QLabel("读取中")
        self.performance_status_label.setObjectName("mutedLabel")
        performance_layout.addWidget(performance_title)
        performance_layout.addWidget(self.performance_status_label)
        performance_layout.addStretch(1)
        for mode in PerformanceMode:
            button = QPushButton(mode.display_name)
            button.setObjectName("performanceButton")
            button.setEnabled(False)
            button.clicked.connect(
                lambda _checked=False, selected=mode:
                    self._switch_performance_mode(selected)
            )
            self.performance_buttons[mode] = button
            performance_layout.addWidget(button)
        outer.addWidget(performance_card)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 13, 14, 13)
        card_layout.setSpacing(10)

        readings_row = QHBoxLayout()
        fan_title = QLabel("笔记本风扇")
        fan_title.setObjectName("fanTitle")
        self.readings_label = QLabel("-- / -- RPM")
        self.readings_label.setObjectName("readingsLabel")
        readings_row.addWidget(fan_title)
        readings_row.addStretch(1)
        readings_row.addWidget(self.readings_label)
        card_layout.addLayout(readings_row)

        controls_row = QHBoxLayout()
        controls_row.setSpacing(6)
        self.auto_button = QPushButton("自动")
        self.auto_button.setObjectName("modeButton")
        self.auto_button.clicked.connect(self._choose_automatic)
        self.manual_button = QPushButton("手动")
        self.manual_button.setObjectName("modeButton")
        self.manual_button.clicked.connect(self._choose_manual)
        controls_row.addWidget(self.auto_button)
        controls_row.addWidget(self.manual_button)

        slider_column = QVBoxLayout()
        slider_column.setSpacing(2)
        self.target_slider = QSlider(Qt.Orientation.Horizontal)
        self.target_slider.setSingleStep(1)
        self.target_slider.setPageStep(5)
        self.target_slider.setMinimumWidth(190)
        self.target_slider.valueChanged.connect(self._slider_changed)
        self.target_slider.sliderReleased.connect(self._slider_released)
        slider_column.addWidget(self.target_slider)
        self.range_label = QLabel("范围：--")
        self.range_label.setObjectName("rangeLabel")
        slider_column.addWidget(self.range_label)
        controls_row.addLayout(slider_column, 1)

        self.speed_label = QLabel("-- RPM")
        self.speed_label.setObjectName("speedLabel")
        self.speed_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        controls_row.addWidget(self.speed_label)
        card_layout.addLayout(controls_row)

        self.status_label = QLabel("等待读取风扇状态…")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setWordWrap(True)
        card_layout.addWidget(self.status_label)
        outer.addWidget(card)

        flip_card = QFrame()
        flip_card.setObjectName("card")
        flip_layout = QHBoxLayout(flip_card)
        flip_layout.setContentsMargins(13, 8, 10, 8)
        flip_layout.setSpacing(6)
        flip_title = QLabel("NVIDIA 翻页计时")
        flip_title.setObjectName("fanTitle")
        flip_title.setToolTip(
            "启用 NVIDIA-DD-External 翻页计时，修复混合显卡"
            "（外接 GPU → 内置屏幕）路径的周期性卡顿。"
        )
        self.flip_status_label = QLabel("检测中…")
        self.flip_status_label.setObjectName("mutedLabel")
        flip_layout.addWidget(flip_title)
        flip_layout.addWidget(self.flip_status_label)
        flip_layout.addStretch(1)
        self.flip_toggle_button = QPushButton("停用")
        self.flip_toggle_button.setObjectName("performanceButton")
        self.flip_toggle_button.clicked.connect(self._toggle_flip_timing)
        flip_layout.addWidget(self.flip_toggle_button)
        outer.addWidget(flip_card)

        outer.addStretch(1)
        footer = QFrame()
        footer.setObjectName("footerCard")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 7, 8, 7)
        self.footer_label = QLabel("固件不提供当前自动/手动状态回读")
        self.footer_label.setObjectName("mutedLabel")
        footer_layout.addWidget(self.footer_label, 1)
        refresh_button = QPushButton("刷新")
        refresh_button.setFixedWidth(70)
        refresh_button.clicked.connect(self.refresh_all)
        footer_layout.addWidget(refresh_button)
        log_button = QPushButton("查看日志")
        log_button.setFixedWidth(84)
        log_button.clicked.connect(self.open_log_file)
        footer_layout.addWidget(log_button)
        outer.addWidget(footer)

        self._update_mode_controls()

    @staticmethod
    def _set_badge(
        label: QLabel, text: str, color: str, background: str
    ) -> None:
        label.setText(text)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet(
            f"color: {color}; background: {background}; border-radius: 7px;"
            "padding: 4px 8px; font-size: 11px; font-weight: 700;"
        )

    def _set_card_status(self, text: str, color: str = "#64748b") -> None:
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {color}; font-size: 12px;")

    def _set_mode_button(self, button: QPushButton, active: bool) -> None:
        button.setProperty("active", active)
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()

    def _update_mode_controls(self) -> None:
        self._set_mode_button(self.auto_button, self._mode == "automatic")
        self._set_mode_button(self.manual_button, self._mode == "manual")
        writable = self._range is not None
        self.auto_button.setEnabled(writable and not self._pending)
        self.manual_button.setEnabled(writable and not self._pending)
        self.target_slider.setEnabled(
            writable and self._mode == "manual" and not self._pending
        )

    def _set_slider_rpm(self, rpm: int) -> None:
        if self._range is None:
            return
        minimum, maximum = self._range
        normalized = max(
            minimum,
            min(maximum, int(round(rpm / RPM_STEP)) * RPM_STEP),
        )
        self._sync_guard = True
        try:
            self.target_slider.setValue(normalized // RPM_STEP)
        finally:
            self._sync_guard = False
        self.speed_label.setText(f"{normalized:,} RPM")

    def _slider_changed(self, value: int) -> None:
        if self._sync_guard:
            return
        rpm = int(value) * RPM_STEP
        self.speed_label.setText(f"{rpm:,} RPM")
        if self._mode == "manual" and not self._pending:
            self._verification_deadline = None
            self._verification_done = True
            self._set_card_status("目标已修改，停止拖动后自动应用。", "#92400e")
            self.commit_timer.start()

    def _slider_released(self) -> None:
        if self._mode == "manual" and not self._pending:
            self.commit_timer.stop()
            self._commit_manual_target()

    def _choose_manual(self) -> None:
        if self._range is None or self._pending:
            return
        self._mode = "manual"
        self._update_mode_controls()
        self._commit_manual_target()

    def _choose_automatic(self) -> None:
        if self._range is None or self._pending:
            return
        self.commit_timer.stop()
        self._set_automatic()

    def _begin_pending(self) -> None:
        self._pending = True
        self._update_mode_controls()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

    def _end_pending(self) -> None:
        self._pending = False
        QApplication.restoreOverrideCursor()
        self._update_mode_controls()

    def _commit_manual_target(self) -> None:
        if self._pending or self._mode != "manual" or self._range is None:
            return
        target = int(self.target_slider.value()) * RPM_STEP
        self._begin_pending()
        try:
            result = self.service.set_manual(target)
        except Exception as error:
            self._show_error("手动调速失败", error)
            self._end_pending()
            return
        self._end_pending()

        self._applied_targets = {
            item.channel: item.target_rpm for item in result.writes
        }
        self._verification_deadline = time.monotonic() + 10
        self._verification_done = False
        applied = " / ".join(
            f"FAN{channel} {value:,}"
            for channel, value in sorted(self._applied_targets.items())
        )
        clipped = any(item.clipped for item in result.writes)
        suffix = "（已按通道上限裁切）" if clipped else ""
        self._set_card_status(
            f"已提交：{applied} RPM{suffix}，正在验证实际转速…",
            "#92400e",
        )
        self.refresh_status()

    def _set_automatic(self) -> None:
        self._begin_pending()
        try:
            self.service.set_automatic()
        except Exception as error:
            self._show_error("恢复自动调速失败", error)
            self._end_pending()
            return
        self._end_pending()
        self._mode = "automatic"
        self._applied_targets = None
        self._verification_deadline = None
        self._verification_done = True
        self._update_mode_controls()
        self._set_card_status("已向两个风扇提交自动控制命令。", "#166534")
        self.refresh_status()

    def _update_verification(self, snapshot: FanSnapshot) -> None:
        if (
            self._mode != "manual"
            or self._applied_targets is None
            or self._verification_deadline is None
            or self._verification_done
        ):
            return
        current = {
            channel.channel: channel.current_rpm
            for channel in snapshot.channels
            if channel.channel in self._applied_targets
        }
        if current and all(value is not None for value in current.values()):
            confirmed = all(
                abs(int(value) - self._applied_targets[channel]) <= 400
                for channel, value in current.items()
                if value is not None
            )
            if confirmed:
                self._verification_done = True
                summary = " / ".join(
                    f"FAN{channel} {target:,}"
                    for channel, target in sorted(self._applied_targets.items())
                )
                self._set_card_status(
                    f"已确认手动目标：{summary} RPM。",
                    "#166534",
                )
                return
        if time.monotonic() >= self._verification_deadline:
            self._verification_done = True
            self._set_card_status(
                "命令已提交，但 10 秒内未确认全部风扇达到目标（允许 ±400 RPM）。",
                "#b45309",
            )

    def _update_performance_buttons(self) -> None:
        state = self._performance_state
        supported = set(state.supported_modes) if state is not None else set()
        for mode, button in self.performance_buttons.items():
            button.setEnabled(
                not self._performance_pending and mode in supported
            )
            self._set_mode_button(
                button,
                state is not None and state.mode is mode,
            )

    def refresh_performance_mode(self) -> None:
        try:
            state = self.performance_service.get_state()
        except Exception as error:
            message = str(error)
            if message != self._last_performance_error:
                logger.exception("Performance mode refresh failed")
                self._last_performance_error = message
            self._performance_state = None
            self.performance_status_label.setText("不可用")
            self.performance_status_label.setStyleSheet(
                "color: #b91c1c; font-size: 12px;"
            )
            self._update_performance_buttons()
            return
        self._last_performance_error = None
        self._performance_state = state
        self.performance_status_label.setText(
            f"当前：{state.mode.display_name}"
        )
        self.performance_status_label.setStyleSheet(
            "color: #166534; font-size: 12px;"
        )
        self._update_performance_buttons()

    def _switch_performance_mode(self, mode: PerformanceMode) -> None:
        if self._performance_pending:
            return
        self._performance_pending = True
        self._update_performance_buttons()
        self.performance_status_label.setText(
            f"正在切换到{mode.display_name}…"
        )
        self.performance_status_label.setStyleSheet(
            "color: #92400e; font-size: 12px;"
        )
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            state = self.performance_service.set_mode(mode)
        except Exception as error:
            logger.error(
                "Switch performance mode to %s failed: %s",
                mode.value,
                error,
                exc_info=(type(error), error, error.__traceback__),
            )
            QApplication.restoreOverrideCursor()
            self._performance_pending = False
            self.refresh_performance_mode()
            QMessageBox.warning(self, "切换性能模式失败", str(error))
            return
        QApplication.restoreOverrideCursor()
        self._performance_pending = False
        self._performance_state = state
        self._last_performance_error = None
        self.performance_status_label.setText(
            f"当前：{state.mode.display_name}"
        )
        self.performance_status_label.setStyleSheet(
            "color: #166534; font-size: 12px;"
        )
        self._update_performance_buttons()
        self._set_card_status(
            f"性能模式已切换为“{state.mode.display_name}”。",
            "#166534",
        )

    def refresh_all(self) -> None:
        self.refresh_performance_mode()
        self.refresh_flip_timing()
        self.refresh_status()

    def refresh_flip_timing(self) -> None:
        if not self._flip_desired:
            self._flip_running = False
            self.flip_status_label.setText("已停用")
            self.flip_status_label.setStyleSheet(
                "color: #64748b; font-size: 12px;"
            )
            self.flip_toggle_button.setText("启用")
            self.flip_toggle_button.setEnabled(True)
            return

        try:
            if not self.flip_timing_service.is_running():
                self.flip_timing_service.ensure_running()
            running = self.flip_timing_service.is_running()
        except Exception as error:
            message = str(error)
            if message != self._last_flip_error:
                logger.exception("NVIDIA flip timing refresh failed")
                self._last_flip_error = message
            self._flip_running = False
            self.flip_status_label.setText("启动失败")
            self.flip_status_label.setStyleSheet(
                "color: #b91c1c; font-size: 12px;"
            )
            self.flip_toggle_button.setText("重试")
            self.flip_toggle_button.setEnabled(True)
            return

        self._last_flip_error = None
        self._flip_running = running
        if running:
            self.flip_status_label.setText("已开启 · NVIDIA-DD-External")
            self.flip_status_label.setStyleSheet(
                "color: #166534; font-size: 12px;"
            )
            self.flip_toggle_button.setText("停用")
            self.flip_toggle_button.setEnabled(True)
        else:
            self.flip_status_label.setText("未开启")
            self.flip_status_label.setStyleSheet(
                "color: #b45309; font-size: 12px;"
            )
            self.flip_toggle_button.setText("启用")
            self.flip_toggle_button.setEnabled(True)

    def _toggle_flip_timing(self) -> None:
        self.flip_toggle_button.setEnabled(False)
        try:
            if self._flip_desired:
                self.flip_timing_service.stop()
                self._flip_desired = False
            else:
                self._flip_desired = True
                self.flip_timing_service.ensure_running()
        except Exception as error:
            logger.exception("Toggle NVIDIA flip timing failed")
            QMessageBox.warning(self, "NVIDIA 翻页计时", str(error))
        finally:
            self.refresh_flip_timing()

    def refresh_status(self) -> None:
        try:
            snapshot = self.service.get_status()
        except FanControlError as error:
            message = str(error)
            if message != self._last_refresh_error:
                logger.exception("Fan status refresh failed")
                self._last_refresh_error = message
            self._range = None
            self._snapshot = None
            self.readings_label.setText("-- / -- RPM")
            self._set_card_status(f"{message}（日志：{get_log_path()}）", "#b91c1c")
            self._update_mode_controls()
            return

        self._last_refresh_error = None
        self._snapshot = snapshot
        machine = snapshot.machine
        self.machine_label.setText(
            f"{machine.manufacturer} {machine.model}  |  BIOS {machine.bios_version}"
        )
        readings = [
            str(channel.current_rpm) if channel.current_rpm is not None else "--"
            for channel in snapshot.channels
        ]
        self.readings_label.setText(" / ".join(readings) + " RPM")

        writable = [
            channel
            for channel in snapshot.channels
            if channel.can_write and channel.range_valid
        ]
        if writable:
            minimum = max(int(channel.safe_min_rpm) for channel in writable)
            maximum = max(int(channel.safe_max_rpm) for channel in writable)
            range_changed = self._range != (minimum, maximum)
            self._range = (minimum, maximum)
            self.target_slider.setRange(
                minimum // RPM_STEP,
                maximum // RPM_STEP,
            )
            clip_note = ""
            lower_maximum = min(int(channel.safe_max_rpm) for channel in writable)
            if maximum > lower_maximum:
                clip_note = f" · 高值按通道上限裁切（最低 {lower_maximum:,}）"
            self.range_label.setText(
                f"范围：{minimum:,} - {maximum:,} RPM{clip_note}"
            )
            if self._mode != "manual" or range_changed:
                values = [
                    channel.current_rpm
                    for channel in writable
                    if channel.current_rpm is not None
                ]
                average = sum(values) / len(values) if values else minimum
                self._set_slider_rpm(round(average))
        else:
            self._range = None
            self.range_label.setText("范围：不可用")

        if self._mode == "manual" and self._range is not None:
            rpm = int(self.target_slider.value()) * RPM_STEP
            self.speed_label.setText(f"{rpm:,} RPM")
        self._update_mode_controls()
        self._update_verification(snapshot)
        if self._mode == "automatic":
            self._set_card_status("固件自动调速已启用。", "#166534")
        elif self._mode == "unknown":
            self._set_card_status("请选择“自动”或“手动”；手动模式通过滑块调速。")
        self.footer_label.setText(
            f"固件不提供模式回读  |  刷新于 {snapshot.timestamp.strftime('%H:%M:%S')}"
        )

    def _show_error(self, title: str, error: Exception) -> None:
        logger.error(
            "%s: %s",
            title,
            error,
            exc_info=(type(error), error, error.__traceback__),
        )
        self._set_card_status(str(error), "#b91c1c")
        QMessageBox.warning(self, title, str(error))

    def open_log_file(self) -> None:
        log_path = get_log_path()
        if not log_path.exists():
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.touch(exist_ok=True)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_path))):
            QMessageBox.information(
                self,
                "风扇控制日志",
                f"无法调用默认文本编辑器。\n日志路径：\n{log_path}",
            )

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._mode != "manual":
            event.accept()
            return
        answer = QMessageBox.question(
            self,
            "恢复自动风扇控制？",
            "手动调速仍然生效。退出前是否恢复固件自动控制？",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            event.ignore()
            return
        if answer == QMessageBox.StandardButton.Yes:
            try:
                self.service.set_automatic()
            except Exception as error:
                logger.error(
                    "Restore automatic on close failed: %s",
                    error,
                    exc_info=(type(error), error, error.__traceback__),
                )
                QMessageBox.warning(
                    self,
                    "恢复自动调速失败",
                    f"无法恢复自动控制，程序将保持打开：\n{error}",
                )
                event.ignore()
                return
        self._mode = "automatic"
        event.accept()
