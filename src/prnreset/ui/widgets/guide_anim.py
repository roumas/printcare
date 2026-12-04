# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""Small explanatory animations for the maintenance guides.

Each animation is a short loop drawn with QPainter on a fixed 400 x 220
canvas, scaled to the widget. They show what happens inside the machine,
which a photo cannot: the head parking on its cap while the pump sucks the
ink, a nozzle pattern with gaps then complete, a tank filling up, a waste
pad soaking up ink before it is replaced, a sheet pulled out slowly.

They carry no text, so they need no translation; the guide says the words.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QHideEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
    QShowEvent,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

__all__ = ["ANIMATIONS", "GuideAnimation"]

W, H = 400.0, 220.0
INKS = (QColor("#06b6d4"), QColor("#db2777"), QColor("#facc15"), QColor("#1f2937"))
PAPER = QColor("#f8fafc")
LINE = QColor("#94a3b8")
GOOD = QColor("#22c55e")
BAD = QColor("#ef4444")
METAL = QColor("#475569")
BODY = QColor("#334155")
PAD = QColor("#e7d9b5")


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def _ease(x: float) -> float:
    x = _clamp(x)
    return x * x * (3 - 2 * x)


def _span(p: float, start: float, end: float) -> float:
    """Progress of ``p`` inside ``[start, end]``, eased, 0..1."""
    return _ease((p - start) / (end - start))


def _lerp(a: float, b: float, k: float) -> float:
    return a + (b - a) * k


def _check(painter: QPainter, center: QPointF, radius: float, alpha: float = 1.0) -> None:
    color = QColor(GOOD)
    color.setAlphaF(alpha)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawEllipse(center, radius, radius)
    painter.setPen(QPen(QColor(255, 255, 255, int(255 * alpha)), radius * 0.28))
    x, y = center.x(), center.y()
    painter.drawPolyline(
        QPolygonF(
            [
                QPointF(x - radius * 0.45, y),
                QPointF(x - radius * 0.1, y + radius * 0.35),
                QPointF(x + radius * 0.5, y - radius * 0.35),
            ]
        )
    )


def _alert(painter: QPainter, center: QPointF, size: float, alpha: float) -> None:
    color = QColor(BAD)
    color.setAlphaF(_clamp(alpha))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    x, y = center.x(), center.y()
    painter.drawPolygon(
        QPolygonF([QPointF(x, y - size), QPointF(x + size, y + size), QPointF(x - size, y + size)])
    )
    painter.setPen(QPen(QColor(255, 255, 255, int(255 * _clamp(alpha))), size * 0.22))
    painter.drawLine(QPointF(x, y - size * 0.35), QPointF(x, y + size * 0.35))
    painter.drawPoint(QPointF(x, y + size * 0.72))


def _paper(painter: QPainter, rect: QRectF) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 70))
    painter.drawRoundedRect(rect.translated(3, 4), 4, 4)
    painter.setBrush(PAPER)
    painter.drawRoundedRect(rect, 4, 4)


# ------------------------------------------------------------ the animations


def _nozzle_check(painter: QPainter, t: float) -> None:
    """A nozzle pattern printed twice: with gaps, then complete."""
    period = 6.0
    p = (t % period) / period
    clogged = int(t // period) % 2 == 0
    _paper(painter, QRectF(60, 22, 280, 182))
    head_x = 70 + 255 * _span(p, 0.05, 0.7)
    missing = {(1, 3), (1, 4), (3, 6), (0, 1)}
    for block, ink in enumerate(INKS):
        x0 = 82 + block * 64
        for column in range(8):
            for row in range(6):
                x = x0 + column * 6.5
                if x > head_x or (clogged and (block, column) in missing and row % 3 != 0):
                    continue
                y = 52 + row * 22 + column * 2.2
                painter.setPen(QPen(ink, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                painter.drawLine(QPointF(x, y), QPointF(x + 5, y))
    # The carriage running over the sheet.
    if p < 0.72:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(BODY)
        painter.drawRoundedRect(QRectF(head_x - 14, 10, 28, 18), 4, 4)
        for index, ink in enumerate(INKS):
            painter.setBrush(ink)
            painter.drawRect(QRectF(head_x - 11 + index * 6, 24, 4, 3))
    reveal = _span(p, 0.75, 0.85)
    if reveal > 0:
        if clogged:
            painter.setPen(QPen(BAD, 2.2, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for gap_block, gap_column in ((1, 3.5), (3, 6.0), (0, 1.0)):
                center = QPointF(82 + gap_block * 64 + gap_column * 6.5 + 2, 110 + gap_column * 2.2)
                painter.drawEllipse(center, 8 * reveal, 44 * reveal)
            _alert(painter, QPointF(318, 186), 11 * reveal, reveal)
        else:
            _check(painter, QPointF(318, 184), 14 * reveal, reveal)


def _tube_point(s: float) -> QPointF:
    """A point along the tube: cap -> pump -> waste pad."""
    path = ((300, 142), (300, 168), (300, 176), (210, 176), (150, 176))
    lengths = [math.dist(path[i], path[i + 1]) for i in range(len(path) - 1)]
    target = _clamp(s) * sum(lengths)
    for (a, b), length in zip(itertools.pairwise(path), lengths, strict=True):
        if target <= length:
            k = target / length if length else 0
            return QPointF(_lerp(a[0], b[0], k), _lerp(a[1], b[1], k))
        target -= length
    return QPointF(*path[-1])


def _head(painter: QPainter, x: float, y: float) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(BODY)
    painter.drawRoundedRect(QRectF(x, y, 90, 44), 6, 6)
    for index, ink in enumerate(INKS):
        painter.setBrush(ink if index < 3 else QColor("#0b1220"))
        painter.drawRoundedRect(QRectF(x + 8 + index * 20, y + 6, 15, 24), 3, 3)
    painter.setBrush(QColor("#0f172a"))
    painter.drawRect(QRectF(x + 6, y + 40, 78, 4))  # the nozzle plate


def _head_cleaning(painter: QPainter, t: float) -> None:
    """The head parks on its cap, the pump sucks ink, the wiper wipes."""
    period = 7.0
    p = (t % period) / period
    # Rail and frame.
    painter.setPen(QPen(LINE, 2))
    painter.drawLine(QPointF(40, 64), QPointF(360, 64))
    painter.setPen(QPen(METAL, 2))
    painter.drawLine(QPointF(30, 196), QPointF(370, 196))
    # Waste pad, soaking up ink as the pump runs.
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(PAD)
    painter.drawRoundedRect(QRectF(50, 168, 110, 22), 4, 4)
    soak = 0.25 + 0.5 * _span(p, 0.3, 0.75)
    stain = QColor(40, 30, 60, 170)
    painter.setBrush(stain)
    painter.drawRoundedRect(QRectF(150 - 100 * soak, 170, 100 * soak, 18), 4, 4)
    # Tube and pump.
    painter.setPen(QPen(QColor("#64748b"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawPolyline(QPolygonF([QPointF(300, 142), QPointF(300, 176), QPointF(150, 176)]))
    pumping = 0.3 <= p <= 0.72
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#1e293b"))
    painter.drawEllipse(QPointF(255, 176), 14, 14)
    painter.setPen(QPen(QColor("#94a3b8"), 2.5))
    spin = t * 9 if pumping else 0
    for arm in range(3):
        angle = spin + arm * math.tau / 3
        painter.drawLine(
            QPointF(255, 176), QPointF(255 + 11 * math.cos(angle), 176 + 11 * math.sin(angle))
        )
    if pumping:
        local = (p - 0.3) / 0.42
        painter.setPen(Qt.PenStyle.NoPen)
        for drop in range(7):
            s = (local * 2.2 + drop / 7) % 1.0
            painter.setBrush(INKS[drop % 4] if drop % 4 != 3 else QColor("#475569"))
            painter.drawEllipse(_tube_point(s), 3.2, 3.2)
    # Capping station.
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(METAL)
    painter.drawRoundedRect(QRectF(250, 118, 100, 24), 6, 6)
    painter.setBrush(QColor("#1e293b"))
    painter.drawRoundedRect(QRectF(260, 118, 80, 10), 3, 3)
    # Wiper blade, raised while the head passes over it.
    wipe = _span(p, 0.72, 0.76) * (1 - _span(p, 0.86, 0.9))
    painter.setBrush(QColor("#cbd5e1"))
    painter.drawRoundedRect(QRectF(232, 132 - 22 * wipe, 6, 22 * wipe + 6), 2, 2)
    # The head: travels to the cap, drops onto it, wipes, goes home.
    if p < 0.25:
        x = _lerp(60, 255, _span(p, 0.02, 0.25))
        y = 70.0
    elif p < 0.72:
        x = 255.0
        y = 70 + 4 * _span(p, 0.25, 0.3)
    elif p < 0.86:
        x = _lerp(255, 185, _span(p, 0.76, 0.86))
        y = 70.0
    else:
        x = _lerp(185, 60, _span(p, 0.88, 1.0))
        y = 70.0
    _head(painter, x, y)


def _alignment(painter: QPainter, t: float) -> None:
    """Bars printed going and coming back, brought into line."""
    period = 5.0
    p = (t % period) / period
    _paper(painter, QRectF(60, 22, 280, 182))
    offset = 9.0 * (1 - _span(p, 0.15, 0.6))
    painter.setPen(Qt.PenStyle.NoPen)
    for index in range(12):
        x = 82 + index * 21
        painter.setBrush(QColor("#1e293b"))
        painter.drawRect(QRectF(x, 40, 6, 62))
        painter.setBrush(QColor("#4338ca"))
        painter.drawRect(QRectF(x + offset, 106, 6, 62))
        if offset > 1.5:
            painter.setPen(QPen(QColor(239, 68, 68, int(200 * offset / 9)), 1.2))
            painter.drawLine(QPointF(x + 3, 102), QPointF(x + offset + 3, 106))
            painter.setPen(Qt.PenStyle.NoPen)
    done = _span(p, 0.65, 0.75)
    if done > 0:
        green = QColor(GOOD)
        green.setAlphaF(done)
        painter.setPen(QPen(green, 2.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(74, 34, 254, 140), 6, 6)
        _check(painter, QPointF(318, 186), 13 * done, done)


def _ink_refill(painter: QPainter, t: float) -> None:
    """A bottle pours into a tank until the upper line."""
    period = 6.0
    p = (t % period) / period
    ink = INKS[int(t // period) % 4]
    if ink == INKS[3]:
        ink = QColor("#111827")
    tank = QRectF(170, 92, 64, 100)
    # The printer side and the tank.
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(BODY)
    painter.drawRoundedRect(QRectF(60, 80, 280, 122), 10, 10)
    painter.setBrush(QColor(148, 163, 184, 60))
    painter.drawRoundedRect(tank, 6, 6)
    level = _lerp(0.22, 0.9, _span(p, 0.25, 0.75))
    liquid = QRectF(
        tank.left() + 4,
        tank.bottom() - 4 - (tank.height() - 8) * level,
        tank.width() - 8,
        (tank.height() - 8) * level,
    )
    painter.setBrush(ink)
    painter.drawRoundedRect(liquid, 4, 4)
    for y, color in ((tank.top() + 12, GOOD), (tank.bottom() - 14, BAD)):
        painter.setPen(QPen(color, 2))
        painter.drawLine(QPointF(tank.left() - 8, y), QPointF(tank.left() + 10, y))
    painter.setPen(QPen(QColor("#cbd5e1"), 2))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(tank, 6, 6)
    # The bottle comes down, empties, goes away.
    arrive = _span(p, 0.02, 0.2)
    leave = _span(p, 0.78, 0.9)
    bottle_y = _lerp(-90, 10, arrive) - 100 * leave
    if leave < 1:
        cx = tank.center().x()
        body = QRectF(cx - 20, bottle_y, 40, 66)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#e2e8f0"))
        painter.drawRoundedRect(body, 8, 8)
        remaining = 1 - _span(p, 0.25, 0.75)
        painter.setBrush(ink)
        painter.drawRoundedRect(
            QRectF(
                body.left() + 4, body.top() + 4, body.width() - 8, (body.height() - 8) * remaining
            ),
            5,
            5,
        )
        painter.setBrush(QColor("#94a3b8"))
        painter.drawRect(QRectF(cx - 6, body.bottom(), 12, 14))
        if 0.22 < p < 0.76:
            painter.setBrush(ink)
            top = body.bottom() + 14
            painter.drawRect(QRectF(cx - 2, top, 4, liquid.top() - top))
    # The cap, back on at the end.
    closing = _span(p, 0.88, 0.98)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#64748b"))
    cap_x = _lerp(250, tank.center().x() - 14, closing)
    cap_y = _lerp(70, tank.top() - 8, closing)
    painter.drawRoundedRect(QRectF(cap_x, cap_y, 28, 10), 3, 3)
    if closing >= 1:
        _check(painter, QPointF(300, 182), 12)


def _waste_pad(painter: QPainter, t: float) -> None:
    """The pad soaks up ink until full; it is replaced, then the counter reset."""
    period = 8.0
    p = (t % period) / period
    painter.setPen(QPen(QColor("#64748b"), 2))
    painter.setBrush(QColor(51, 65, 85, 120))
    painter.drawRoundedRect(QRectF(40, 40, 320, 150), 12, 12)
    fill = _lerp(0.25, 1.0, _span(p, 0.0, 0.45))
    if p >= 0.85:
        fill = 1 - _span(p, 0.86, 0.98)  # the reset, after the new pad
    elif p >= 0.7:
        fill = 1.0
    # The gauge (the counter).
    gauge = QRectF(60, 56, 150, 14)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0f172a"))
    painter.drawRoundedRect(gauge, 7, 7)
    color = GOOD if fill < 0.6 else (QColor("#f59e0b") if fill < 0.9 else BAD)
    painter.setBrush(color)
    painter.drawRoundedRect(QRectF(gauge.left(), gauge.top(), gauge.width() * fill, 14), 7, 7)
    painter.setPen(QColor("#e2e8f0"))
    font = painter.font()
    font.setPixelSize(13)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(QRectF(218, 52, 60, 22), Qt.AlignmentFlag.AlignVCenter, f"{fill * 100:.0f} %")
    if 0.45 <= p < 0.56 and int(t * 6) % 2 == 0:
        _alert(painter, QPointF(300, 63), 10, 1)
    # Cap and tube feeding the pad.
    painter.setPen(QPen(QColor("#64748b"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(QPointF(320, 92), QPointF(320, 132))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(METAL)
    painter.drawRoundedRect(QRectF(296, 82, 48, 14), 4, 4)
    if p < 0.45:
        for drop in range(3):
            s = (t * 1.4 + drop / 3) % 1.0
            painter.setBrush(INKS[drop])
            painter.drawEllipse(QPointF(320, _lerp(100, 140, s)), 3, 3)
    # The pad: old one out, new one in.
    out = _span(p, 0.56, 0.7)
    new_in = _span(p, 0.7, 0.84)
    pad = QRectF(70, 142, 250, 30)
    if p < 0.7:
        moved = pad.translated(0, 70 * out)
        painter.setBrush(PAD)
        painter.drawRoundedRect(moved, 5, 5)
        soak = _span(p, 0.0, 0.45) if p < 0.45 else 1.0
        stain = QColor(45, 30, 70, 200)
        painter.setBrush(stain)
        width = moved.width() * (0.3 + 0.7 * soak)
        painter.drawRoundedRect(QRectF(moved.right() - width, moved.top() + 2, width, 26), 5, 5)
    else:
        painter.setBrush(PAD)
        painter.drawRoundedRect(pad.translated(-330 * (1 - new_in), 0), 5, 5)
        if p > 0.97:
            _check(painter, QPointF(340, 170), 11)


def _roller(painter: QPainter, t: float) -> None:
    """A cloth wipes a turning roller until the dust is gone."""
    period = 5.0
    p = (t % period) / period
    dirt = 1 - _span(p, 0.1, 0.85)
    center = QPointF(200, 120)
    radius = 52.0
    gradient = QLinearGradient(QPointF(200, 68), QPointF(200, 172))
    gradient.setColorAt(0, QColor("#94a3b8"))
    gradient.setColorAt(1, QColor("#475569"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawEllipse(center, radius, radius)
    painter.setBrush(QColor("#1e293b"))
    painter.drawEllipse(center, 10, 10)
    angle = t * 2.2
    for mark in range(10):
        a = angle + mark * math.tau / 10
        point = QPointF(
            center.x() + math.cos(a) * radius * 0.78, center.y() + math.sin(a) * radius * 0.78
        )
        painter.setBrush(QColor(30, 41, 59, 160))
        painter.drawEllipse(point, 2.2, 2.2)
        if dirt > 0.02 and mark % 2 == 0:
            spot = QPointF(
                center.x() + math.cos(a + 0.2) * radius * 0.95,
                center.y() + math.sin(a + 0.2) * radius * 0.95,
            )
            painter.setBrush(QColor(20, 14, 8, int(190 * dirt)))
            painter.drawEllipse(spot, 7, 4)
    # Dust leaving.
    for speck in range(8):
        s = (t * 0.8 + speck / 8) % 1.0
        alpha = int(150 * dirt * (1 - s))
        if alpha <= 0:
            continue
        painter.setBrush(QColor(120, 100, 80, alpha))
        painter.drawEllipse(QPointF(150 + speck * 14 + s * 20, 60 - s * 40), 2, 2)
    # The cloth, moving back and forth over the top.
    sway = math.sin(t * 5.5) * 26
    cloth = QPainterPath()
    cloth.addRoundedRect(QRectF(150 + sway, 52, 100, 26), 10, 10)
    painter.setBrush(QColor("#93c5fd"))
    painter.drawPath(cloth)
    painter.setPen(QPen(QColor("#60a5fa"), 1.5, Qt.PenStyle.DotLine))
    painter.drawLine(QPointF(160 + sway, 66), QPointF(240 + sway, 66))
    if dirt < 0.05:
        _check(painter, QPointF(320, 180), 12)


def _paper_jam(painter: QPainter, t: float) -> None:
    """A stuck sheet pulled out slowly, in the direction it travels."""
    period = 6.0
    p = (t % period) / period
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(BODY)
    painter.drawRoundedRect(QRectF(60, 60, 220, 120), 14, 14)
    painter.setBrush(QColor("#0f172a"))
    painter.drawRect(QRectF(268, 112, 14, 16))
    pull = _span(p, 0.25, 0.85)
    shift = 170 * pull
    wave = 9 * (1 - pull)
    fade = 1 - _span(p, 0.86, 0.95)
    if fade > 0:
        sheet = QPolygonF()
        for index in range(15):
            x = 170 + index * 10 + shift
            y = 120 + (wave if index % 2 else -wave) * (1 if index < 10 else 0.4)
            sheet.append(QPointF(x, y - 3))
        for index in reversed(range(15)):
            x = 170 + index * 10 + shift
            y = 120 + (wave if index % 2 else -wave) * (1 if index < 10 else 0.4)
            sheet.append(QPointF(x, y + 3))
        color = QColor(PAPER)
        color.setAlphaF(fade)
        painter.setBrush(color)
        painter.save()
        painter.setClipRect(QRectF(272, 0, W, H))
        painter.drawPolygon(sheet)
        painter.restore()
        # The part still inside, seen through the machine.
        painter.save()
        painter.setClipRect(QRectF(60, 60, 212, 120))
        inside = QColor(PAPER)
        inside.setAlphaF(0.35 * fade)
        painter.setBrush(inside)
        painter.drawPolygon(sheet)
        painter.restore()
        # The two hands holding the sheet.
        hand = QColor("#fbbf24")
        hand.setAlphaF(fade)
        painter.setBrush(hand)
        grip = max(292.0, 300 + shift)
        painter.drawEllipse(QPointF(grip, 110 + wave * 0.3), 7, 7)
        painter.drawEllipse(QPointF(grip, 130 - wave * 0.3), 7, 7)
    if p < 0.25:
        _alert(painter, QPointF(170, 120), 16, 0.5 + 0.5 * math.sin(t * 8))
    elif p < 0.85:
        painter.setPen(QPen(QColor("#5eead4"), 2, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(300, 88), QPointF(370, 88))
        painter.drawLine(QPointF(370, 88), QPointF(362, 82))
        painter.drawLine(QPointF(370, 88), QPointF(362, 94))
    else:
        _check(painter, QPointF(170, 120), 16 * _span(p, 0.86, 0.92))


def _toner(painter: QPainter, t: float) -> None:
    """The door opens, the cartridge comes out, is rocked, goes back."""
    period = 7.0
    p = (t % period) / period
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(BODY)
    painter.drawRoundedRect(QRectF(150, 50, 200, 140), 14, 14)
    painter.setBrush(QColor("#0f172a"))
    painter.drawRect(QRectF(150, 82, 14, 76))
    opened = _span(p, 0.02, 0.14) * (1 - _span(p, 0.84, 0.96))
    # Cartridge position: out to the left, rocked, back in.
    out = _span(p, 0.15, 0.32) * (1 - _span(p, 0.62, 0.8))
    x = _lerp(170, 40, out)
    rocking = 0.36 <= p <= 0.6
    rock = math.sin(t * 13) * 10 if rocking else 0.0
    painter.save()
    painter.translate(x + 75 + rock, 120)
    painter.rotate(rock * 0.5)
    painter.setBrush(QColor("#111827"))
    painter.drawRoundedRect(QRectF(-75, -22, 150, 44), 8, 8)
    painter.setBrush(QColor("#16a34a"))
    painter.drawRoundedRect(QRectF(-62, 12, 124, 9), 4, 4)
    painter.setBrush(QColor("#374151"))
    painter.drawRoundedRect(QRectF(-70, -18, 26, 14), 4, 4)
    painter.restore()
    if rocking:
        painter.setPen(QPen(QColor("#5eead4"), 2))
        painter.drawLine(QPointF(70, 182), QPointF(150, 182))
        for tip, direction in ((70, 1), (150, -1)):
            painter.drawLine(QPointF(tip, 182), QPointF(tip + 7 * direction, 177))
            painter.drawLine(QPointF(tip, 182), QPointF(tip + 7 * direction, 187))
        painter.setPen(Qt.PenStyle.NoPen)
        for grain in range(10):
            s = (t * 1.5 + grain / 10) % 1.0
            painter.setBrush(QColor(15, 23, 42, int(160 * (1 - s))))
            painter.drawEllipse(QPointF(x + 30 + grain * 10, 145 + s * 22), 1.6, 1.6)
    # The front door, hinged at the bottom.
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#475569"))
    top = QPointF(150 - 92 * math.sin(opened * 1.4), 190 - 92 * math.cos(opened * 1.4))
    door = QPolygonF([QPointF(150, 190), top, top + QPointF(-10, 0), QPointF(140, 190)])
    painter.drawPolygon(door)
    if p > 0.96:
        _check(painter, QPointF(320, 70), 12)


def _cartridge(painter: QPainter, t: float) -> None:
    """A compatible cartridge clicks into the carriage; its chip is read,
    the printer asks once, OK is pressed, and it prints."""
    period = 7.5
    p = (t % period) / period
    painter.setPen(Qt.PenStyle.NoPen)
    # Printer body and the carriage rail.
    painter.setBrush(BODY)
    painter.drawRoundedRect(QRectF(40, 120, 260, 80), 14, 14)
    painter.setBrush(METAL)
    painter.drawRect(QRectF(52, 112, 236, 8))
    # The carriage with four slots.
    painter.setBrush(QColor("#1e293b"))
    painter.drawRoundedRect(QRectF(90, 60, 168, 62), 8, 8)
    colors = (INKS[3], INKS[0], INKS[1], INKS[2])
    for index, color in enumerate(colors):
        x = 98 + index * 40
        if index == 0:
            continue  # the new cartridge, drawn below
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(x, 66, 32, 50), 5, 5)
        painter.setBrush(QColor(255, 255, 255, 60))
        painter.drawRect(QRectF(x + 5, 70, 5, 40))
    # The compatible cartridge comes down into the first slot.
    down = _span(p, 0.04, 0.24)
    y = _lerp(-60, 66, down)
    # A light outline keeps the black cartridge visible on the dark scene.
    painter.setPen(QPen(QColor("#94a3b8"), 1.5))
    painter.setBrush(QColor("#111827"))
    painter.drawRoundedRect(QRectF(98, y, 32, 50), 5, 5)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(255, 255, 255, 60))
    painter.drawRect(QRectF(103, y + 4, 5, 40))
    # Its chip: gold, glowing while it is read.
    reading = 0.26 <= p <= 0.4
    glow = 0.5 + 0.5 * math.sin(t * 14) if reading else 0.0
    painter.setBrush(QColor("#d4a017"))
    painter.drawRect(QRectF(118, y + 30, 9, 12))
    if reading:
        painter.setBrush(QColor(250, 204, 21, int(110 * glow)))
        painter.drawEllipse(QPointF(122.5, y + 36), 14, 14)
    # The panel: a question, the OK button pressed, then a check.
    painter.setBrush(QColor("#0f172a"))
    panel = QRectF(310, 40, 76, 58)
    painter.drawRoundedRect(panel, 8, 8)
    asking = 0.42 <= p < 0.7
    if asking:
        _alert(painter, QPointF(348, 62), 12, _span(p, 0.42, 0.48))
    button = QRectF(326, 108, 44, 22)
    pressed = 0.6 <= p < 0.68
    painter.setBrush(QColor("#22c55e") if pressed else QColor("#475569"))
    painter.drawRoundedRect(button.adjusted(0, 2 if pressed else 0, 0, 0), 6, 6)
    painter.setPen(QPen(QColor("#f8fafc"), 2))
    painter.drawText(button, Qt.AlignmentFlag.AlignCenter, "OK")
    painter.setPen(Qt.PenStyle.NoPen)
    if 0.52 <= p < 0.68:
        # A finger comes to press OK.
        reach = _span(p, 0.52, 0.6)
        painter.setBrush(QColor("#fcd9b6"))
        tip = QPointF(_lerp(392, 352, reach), _lerp(170, 124, reach))
        painter.drawEllipse(tip, 7, 7)
        painter.drawRoundedRect(QRectF(tip.x() - 6, tip.y(), 12, 34), 6, 6)
    if p >= 0.7:
        _check(painter, QPointF(348, 69), 14, _span(p, 0.7, 0.75))
        # And it prints.
        out = _span(p, 0.74, 0.95)
        sheet = QRectF(120, 170 + out * 14, 110, 26 + out * 18)
        _paper(painter, sheet)
        for line, color in enumerate(INKS):
            if out * 4 > line:
                painter.setBrush(color)
                painter.drawRect(
                    QRectF(130, sheet.y() + 8 + line * 7, 90 * min(1.0, out * 4 - line), 4)
                )


def _idle(painter: QPainter, t: float) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(BODY)
    painter.drawRoundedRect(QRectF(120, 80, 160, 80), 14, 14)
    pulse = 0.5 + 0.5 * math.sin(t * 2.5)
    painter.setBrush(QColor(94, 234, 212, int(120 + 135 * pulse)))
    painter.drawEllipse(QPointF(258, 100), 5, 5)


ANIMATIONS: dict[str, Callable[[QPainter, float], None]] = {
    "nozzle_check": _nozzle_check,
    "head_cleaning": _head_cleaning,
    "alignment": _alignment,
    "ink_refill": _ink_refill,
    "waste_pad": _waste_pad,
    "roller": _roller,
    "paper_jam": _paper_jam,
    "toner": _toner,
    "cartridge": _cartridge,
}


class GuideAnimation(QWidget):
    """Plays one animation in a loop, while it is visible."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("guideAnimation")
        self.setMinimumSize(QSize(320, 176))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._kind = ""
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.update)
        #: Fixed time for screenshots and tests; ``None`` runs the clock.
        self.frozen_time: float | None = None

    def sizeHint(self) -> QSize:
        return QSize(480, 264)

    def heightForWidth(self, width: int) -> int:
        return int(width * H / W)

    def hasHeightForWidth(self) -> bool:
        return True

    @property
    def kind(self) -> str:
        return self._kind

    def set_kind(self, kind: str) -> None:
        if kind != self._kind:
            self._kind = kind
            self._clock.restart()
            self.update()

    def showEvent(self, event: QShowEvent) -> None:
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        background = QLinearGradient(rect.topLeft(), rect.bottomRight())
        background.setColorAt(0, QColor("#111827"))
        background.setColorAt(1, QColor("#1e1b4b"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(background)
        painter.drawRoundedRect(rect, 14, 14)
        scale = min(rect.width() / W, rect.height() / H)
        painter.translate(rect.center().x() - W * scale / 2, rect.center().y() - H * scale / 2)
        painter.scale(scale, scale)
        t = self.frozen_time if self.frozen_time is not None else self._clock.elapsed() / 1000
        ANIMATIONS.get(self._kind, _idle)(painter, t)
        painter.end()
