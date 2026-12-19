from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)


ROOT = Path(__file__).resolve().parents[1]
ICO_PATH = ROOT / "assets" / "app.ico"


def draw_icon() -> QImage:
    image = QImage(256, 256, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    gradient = QLinearGradient(QPointF(20, 20), QPointF(230, 236))
    gradient.setColorAt(0.0, QColor("#38bdf8"))
    gradient.setColorAt(0.55, QColor("#2563eb"))
    gradient.setColorAt(1.0, QColor("#1e3a8a"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(QRectF(12, 12, 232, 232), 52, 52)

    painter.setBrush(QColor(255, 255, 255, 38))
    painter.drawEllipse(QRectF(29, 29, 198, 198))

    center = QPointF(128, 128)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#ffffff"))
    for angle in (0, 120, 240):
        painter.save()
        painter.translate(center)
        painter.rotate(angle)
        path = QPainterPath()
        path.moveTo(-14, -20)
        path.cubicTo(-54, -68, -32, -104, 15, -88)
        path.cubicTo(42, -77, 39, -35, 19, -8)
        path.closeSubpath()
        painter.drawPath(path)
        painter.restore()

    painter.setBrush(QColor("#0f3b91"))
    painter.drawEllipse(QRectF(99, 99, 58, 58))
    painter.setPen(QPen(QColor("#bfdbfe"), 4))
    painter.setBrush(QColor("#dbeafe"))
    painter.drawEllipse(QRectF(111, 111, 34, 34))
    painter.end()
    return image


def encode_png(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError("Could not encode icon PNG")
    return bytes(buffer.data())


def write_ico(png: bytes, ico_path: Path) -> None:
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)
    ico_path.write_bytes(header + entry + png)


def main() -> None:
    ICO_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_ico(encode_png(draw_icon()), ICO_PATH)
    print(ICO_PATH)


if __name__ == "__main__":
    main()
