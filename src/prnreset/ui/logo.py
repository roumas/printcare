# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""The PrintCare logo, drawn with QPainter.

A rounded square in the application's gradient (indigo to teal), a white
printer with its sheet, and an ink drop carrying a cross on its front:
printing, ink, and care. Drawn rather than shipped as a picture, so it is
sharp at every size, from the 16 px window icon to the PDF header.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
)

__all__ = ["draw_logo", "logo_icon", "logo_image", "logo_pixmap", "save_logo", "wordmark_html"]

INDIGO = QColor("#4f46e5")
VIOLET = QColor("#7c3aed")
TEAL = QColor("#14b8a6")
WHITE = QColor("#ffffff")

#: Sizes of the window icon (Windows picks the closest one).
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _drop(center_x: float, top: float, height: float) -> QPainterPath:
    """An ink drop: a point at the top, round at the bottom."""
    radius = height * 0.36
    bottom_center = QPointF(center_x, top + height - radius)
    path = QPainterPath(QPointF(center_x, top))
    path.cubicTo(
        QPointF(center_x + radius * 0.25, top + height * 0.28),
        QPointF(center_x + radius, bottom_center.y() - radius * 0.55),
        QPointF(center_x + radius, bottom_center.y()),
    )
    path.arcTo(
        QRectF(center_x - radius, bottom_center.y() - radius, radius * 2, radius * 2), 0, -180
    )
    path.cubicTo(
        QPointF(center_x - radius, bottom_center.y() - radius * 0.55),
        QPointF(center_x - radius * 0.25, top + height * 0.28),
        QPointF(center_x, top),
    )
    return path


def draw_logo(painter: QPainter, rect: QRectF) -> None:
    """Paint the logo in the largest square that fits ``rect``."""
    side = min(rect.width(), rect.height())
    x0 = rect.center().x() - side / 2
    y0 = rect.center().y() - side / 2

    def at(x: float, y: float) -> QPointF:
        return QPointF(x0 + x * side, y0 + y * side)

    def box(x: float, y: float, w: float, h: float) -> QRectF:
        return QRectF(x0 + x * side, y0 + y * side, w * side, h * side)

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)

    # The tile.
    gradient = QLinearGradient(at(0, 0), at(1, 1))
    gradient.setColorAt(0.0, INDIGO)
    gradient.setColorAt(0.55, VIOLET)
    gradient.setColorAt(1.0, TEAL)
    painter.setBrush(gradient)
    painter.drawRoundedRect(box(0, 0, 1, 1), side * 0.22, side * 0.22)
    # A soft light at the top left.
    shine = QLinearGradient(at(0, 0), at(0, 0.6))
    shine.setColorAt(0.0, QColor(255, 255, 255, 60))
    shine.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.setBrush(shine)
    painter.drawRoundedRect(box(0, 0, 1, 1), side * 0.22, side * 0.22)

    # The sheet coming out of the top, then the printer body.
    painter.setBrush(QColor(255, 255, 255, 215))
    painter.drawRoundedRect(box(0.31, 0.17, 0.38, 0.26), side * 0.03, side * 0.03)
    painter.setBrush(WHITE)
    painter.drawRoundedRect(box(0.17, 0.36, 0.66, 0.36), side * 0.09, side * 0.09)
    # Output slot.
    painter.setBrush(QColor(79, 70, 229, 120))
    painter.drawRoundedRect(box(0.27, 0.66, 0.46, 0.035), side * 0.015, side * 0.015)

    # The ink drop with its cross, on the front of the printer.
    drop = _drop(x0 + 0.5 * side, y0 + 0.385 * side, 0.27 * side)
    drop_gradient = QLinearGradient(at(0.5, 0.38), at(0.5, 0.66))
    drop_gradient.setColorAt(0.0, TEAL)
    drop_gradient.setColorAt(1.0, INDIGO)
    painter.setBrush(drop_gradient)
    painter.drawPath(drop)
    painter.setBrush(WHITE)
    arm, thickness = 0.105, 0.034
    painter.drawRoundedRect(
        box(0.5 - thickness / 2, 0.555 - arm / 2, thickness, arm), side * 0.01, side * 0.01
    )
    painter.drawRoundedRect(
        box(0.5 - arm / 2, 0.555 - thickness / 2, arm, thickness), side * 0.01, side * 0.01
    )
    painter.restore()


def logo_image(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    draw_logo(painter, QRectF(0, 0, size, size))
    painter.end()
    return image


def logo_pixmap(size: int, device_ratio: float = 1.0) -> QPixmap:
    pixmap = QPixmap.fromImage(logo_image(round(size * device_ratio)))
    pixmap.setDevicePixelRatio(device_ratio)
    return pixmap


def logo_icon() -> QIcon:
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(QPixmap.fromImage(logo_image(size)))
    return icon


def save_logo(target: Path, size: int = 512) -> Path:
    """Write the logo as a picture (PNG, or ICO with several sizes)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() == ".ico":
        logo_icon().pixmap(QSize(256, 256)).save(str(target), "ICO")
    else:
        logo_image(size).save(str(target))
    return target


def wordmark_html(base: str = "#ffffff", accent: str = "#5eead4") -> str:
    """The name as rich text: "Print" in the text colour, "Care" in the accent."""
    return f"<span style='color:{base};'>Print</span><span style='color:{accent};'>Care</span>"
