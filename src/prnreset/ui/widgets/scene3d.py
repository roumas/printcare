# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 prn-reset-hub contributors

"""A small 3D scene for the welcome page, drawn with QPainter.

No OpenGL and no extra dependency. The printer is an all-in-one inkjet
built from bevelled boxes: a matte body, a scanner unit with a glossy lid,
a tilted control panel with its screen, a rear paper feeder, an ink-tank
block whose four inks show through a window, an output tray and feet.

Each face is rotated, lit (ambient, diffuse and a specular highlight),
projected in perspective, culled when it faces away, filled with a slight
vertical gradient that stands for ambient occlusion, and painted back to
front. Small parts lying on a big face (buttons, screen) are painted in a
later pass, since sorting whole faces by depth cannot place them.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPolygonF, QRadialGradient

__all__ = ["PrinterScene", "StarField", "bevel_box", "tilt_x"]

Vec = tuple[float, float, float]


def _norm(v: Vec) -> Vec:
    length = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / length, v[1] / length, v[2] / length)


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


#: Key light: up, left, in front. The view direction is +z.
LIGHT: Vec = _norm((-0.45, 0.7, 0.75))
#: Half vector between the light and the viewer, for the highlight.
HALF: Vec = _norm((LIGHT[0], LIGHT[1], LIGHT[2] + 1.0))
#: A cool rim light from behind on the right, for the silhouette.
RIM: Vec = _norm((0.8, 0.2, -0.5))

#: Distance from the camera to the centre of the model, in model units.
CAMERA = 9.0


@dataclass(frozen=True)
class Material:
    color: QColor
    #: Strength and tightness of the specular highlight.
    gloss: float = 0.12
    shininess: float = 18.0
    #: Emissive faces (screen, lights) ignore the lighting.
    glow: bool = False


@dataclass(frozen=True)
class Face:
    points: tuple[Vec, ...]
    normal: Vec
    material: Material
    #: Painting pass: 0 body, 1 parts lying on the body, 2 details on parts.
    layer: int = 0


def material(
    color: str,
    *,
    alpha: int = 255,
    gloss: float = 0.12,
    shininess: float = 18.0,
    glow: bool = False,
) -> Material:
    c = QColor(color)
    c.setAlpha(alpha)
    return Material(c, gloss, shininess, glow)


def bevel_box(
    center: Vec,
    size: Vec,
    mat: Material,
    *,
    bevel: float = 0.0,
    layer: int = 0,
) -> list[Face]:
    """A box with chamfered edges: 6 faces, 12 edge strips, 8 corners."""
    half = (size[0] / 2, size[1] / 2, size[2] / 2)
    r = max(0.0, min(bevel, *(h * 0.45 for h in half)))
    inner = (half[0] - r, half[1] - r, half[2] - r)
    faces: list[Face] = []

    def point(values: dict[int, float]) -> Vec:
        return (center[0] + values[0], center[1] + values[1], center[2] + values[2])

    for axis in range(3):
        u, v = (a for a in range(3) if a != axis)
        for sign in (-1, 1):
            pts = tuple(
                point({axis: sign * half[axis], u: su * inner[u], v: sv * inner[v]})
                for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1))
            )
            normal = [0.0, 0.0, 0.0]
            normal[axis] = float(sign)
            faces.append(Face(pts, (normal[0], normal[1], normal[2]), mat, layer))
    if r <= 0:
        return faces
    for i, j in ((0, 1), (0, 2), (1, 2)):
        k = 3 - i - j
        for si in (-1, 1):
            for sj in (-1, 1):
                pts = (
                    point({i: si * half[i], j: sj * inner[j], k: -inner[k]}),
                    point({i: si * half[i], j: sj * inner[j], k: inner[k]}),
                    point({i: si * inner[i], j: sj * half[j], k: inner[k]}),
                    point({i: si * inner[i], j: sj * half[j], k: -inner[k]}),
                )
                normal = [0.0, 0.0, 0.0]
                normal[i], normal[j] = float(si), float(sj)
                faces.append(Face(pts, _norm((normal[0], normal[1], normal[2])), mat, layer))
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                pts = (
                    point({0: sx * half[0], 1: sy * inner[1], 2: sz * inner[2]}),
                    point({0: sx * inner[0], 1: sy * half[1], 2: sz * inner[2]}),
                    point({0: sx * inner[0], 1: sy * inner[1], 2: sz * half[2]}),
                )
                faces.append(Face(pts, _norm((sx, sy, sz)), mat, layer))
    return faces


def tilt_x(faces: Iterable[Face], pivot: Vec, angle: float) -> list[Face]:
    """Rotate parts around a horizontal axis (a tilted panel, a feeder)."""
    c, s = math.cos(angle), math.sin(angle)

    def turn(p: Vec, *, translate: bool = True) -> Vec:
        x, y, z = p
        if translate:
            y, z = y - pivot[1], z - pivot[2]
        y, z = y * c - z * s, y * s + z * c
        if translate:
            y, z = y + pivot[1], z + pivot[2]
        return (x, y, z)

    return [
        replace(f, points=tuple(turn(p) for p in f.points), normal=turn(f.normal, translate=False))
        for f in faces
    ]


def _rotate(v: Vec, yaw: float, pitch: float) -> Vec:
    x, y, z = v
    cy, sy = math.cos(yaw), math.sin(yaw)
    x, z = x * cy + z * sy, -x * sy + z * cy
    cp, sp = math.cos(pitch), math.sin(pitch)
    y, z = y * cp - z * sp, y * sp + z * cp
    return (x, y, z)


def _lit(mat: Material, normal: Vec) -> QColor:
    if mat.glow:
        return mat.color
    diffuse = max(0.0, _dot(normal, LIGHT))
    specular = mat.gloss * max(0.0, _dot(normal, HALF)) ** mat.shininess
    rim = 0.18 * max(0.0, _dot(normal, RIM)) ** 2
    base = mat.color
    k = 0.32 + 0.78 * diffuse
    r = base.red() * k + 255 * specular + 120 * rim
    g = base.green() * k + 255 * specular + 140 * rim
    b = base.blue() * k + 255 * specular + 255 * rim
    color = QColor(min(255, int(r)), min(255, int(g)), min(255, int(b)))
    color.setAlpha(base.alpha())
    return color


def _ease_out(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


# ----------------------------------------------------------------- the model

BODY = material("#2b2f36", gloss=0.10, shininess=14)
BODY_DARK = material("#1c1f24", gloss=0.08)
SCANNER = material("#33373f", gloss=0.18, shininess=22)
LID = material("#3a3f48", gloss=0.55, shininess=60)
SEAM = material("#0d0f12", gloss=0.0)
TRIM = material("#4b5160", gloss=0.35, shininess=30)
PANEL = material("#23272e", gloss=0.30, shininess=40)
SCREEN = material("#0f2440", glow=True)
BUTTON = material("#5a6070", gloss=0.45, shininess=40)
PAPER = material("#f4f6fa", gloss=0.05)
FEEDER = material("#2f333b", gloss=0.2, shininess=24)
TANK_SHELL = material("#1b1e24", gloss=0.6, shininess=70)
TANK_WINDOW = material("#9aa5b8", alpha=70, gloss=0.9, shininess=90)
TRAY = material("#30343c", gloss=0.25, shininess=26)
FOOT = material("#111316")

#: Cyan, magenta, yellow, black.
INKS = ("#06b6d4", "#db2777", "#facc15", "#111827")
#: Tilt of the control panel, and its hinge.
PANEL_ANGLE = 0.42
PANEL_PIVOT: Vec = (0.0, 0.0, 1.0)


def _build_printer() -> list[Face]:
    faces: list[Face] = []
    # Body: matte charcoal, with a darker base band and four feet.
    faces += bevel_box((0, -0.18, 0), (3.0, 0.92, 2.0), BODY, bevel=0.09)
    faces += bevel_box((0, -0.66, 0.0), (2.94, 0.08, 1.94), BODY_DARK, bevel=0.03)
    for x in (-1.25, 1.25):
        for z in (-0.8, 0.8):
            faces += bevel_box((x, -0.74, z), (0.26, 0.08, 0.2), FOOT, bevel=0.02)
    # Scanner unit, the gap under it, and the glossy lid.
    faces += bevel_box((0, 0.29, -0.02), (2.98, 0.03, 1.96), SEAM)
    faces += bevel_box((0, 0.42, -0.02), (2.98, 0.24, 1.96), SCANNER, bevel=0.07)
    faces += bevel_box((0, 0.56, -0.06), (2.86, 0.05, 1.8), LID, bevel=0.025)
    faces += bevel_box((0, 0.545, 0.88), (1.1, 0.04, 0.06), TRIM, bevel=0.015, layer=1)

    # Rear feeder, tilted back, with a stack of paper.
    feeder = bevel_box((0, 0.95, -0.98), (1.9, 0.85, 0.05), FEEDER, bevel=0.02)
    feeder += bevel_box((0, 0.98, -0.93), (1.65, 0.72, 0.04), PAPER, layer=1)
    faces += tilt_x(feeder, (0, 0.55, -0.98), -0.32)

    # Control panel on the front left, tilted up, with screen and buttons.
    panel = bevel_box((-0.62, 0.13, 1.05), (1.25, 0.3, 0.1), PANEL, bevel=0.03, layer=1)
    panel += bevel_box((-0.88, 0.13, 1.105), (0.52, 0.2, 0.02), SCREEN, layer=2)
    for index in range(3):
        panel += bevel_box(
            (-0.42 + index * 0.17, 0.13, 1.11), (0.1, 0.1, 0.03), BUTTON, bevel=0.015, layer=2
        )
    faces += tilt_x(panel, PANEL_PIVOT, PANEL_ANGLE)

    # Front seam line and the output slot.
    faces += bevel_box((0, -0.06, 1.002), (2.7, 0.012, 0.01), SEAM, layer=1)
    faces += bevel_box((0.1, -0.33, 1.005), (1.9, 0.07, 0.02), SEAM, layer=1)

    # Ink tank block on the front right: four inks behind a smoked window.
    faces += bevel_box((1.17, -0.22, 1.1), (0.62, 0.76, 0.22), TANK_SHELL, bevel=0.05, layer=1)
    levels = (0.62, 0.45, 0.78, 0.34)
    for index, (ink, level) in enumerate(zip(INKS, levels, strict=True)):
        height = 0.56 * level
        faces += bevel_box(
            (0.96 + index * 0.14, -0.5 + height / 2, 1.215),
            (0.1, height, 0.02),
            material(ink, gloss=0.5, shininess=50),
            layer=2,
        )
    faces += bevel_box((1.17, -0.22, 1.235), (0.54, 0.62, 0.01), TANK_WINDOW, layer=2)

    # Output tray, pulled out, with its paper stop.
    faces += bevel_box((0.1, -0.46, 1.38), (1.8, 0.05, 0.78), TRAY, bevel=0.02, layer=1)
    faces += tilt_x(
        bevel_box((0.1, -0.38, 1.76), (1.2, 0.14, 0.02), TRAY, layer=1), (0, -0.44, 1.76), 0.35
    )
    return faces


def _on_panel(center: Vec, size: Vec, mat: Material) -> list[Face]:
    return tilt_x(bevel_box(center, size, mat, layer=2), PANEL_PIVOT, PANEL_ANGLE)


class PrinterScene:
    """The 3D printer, its printed sheet and an orbiting ring of lights."""

    def __init__(self) -> None:
        self._static = _build_printer()

    def _dynamic(self, t: float) -> list[Face]:
        faces: list[Face] = []
        # Power light, breathing.
        pulse = 0.5 + 0.5 * math.sin(t * 2.6)
        led = material("#5eead4", alpha=int(140 + 115 * pulse), glow=True)
        faces += _on_panel((-0.02, 0.13, 1.11), (0.06, 0.06, 0.03), led)
        # The screen: a status line and a light running along it.
        sweep = (t * 0.6) % 1.0
        faces += _on_panel(
            (-1.1 + 0.44 * sweep, 0.17, 1.118),
            (0.06, 0.03, 0.01),
            material("#38bdf8", alpha=210, glow=True),
        )
        faces += _on_panel(
            (-0.88, 0.08, 1.118), (0.4, 0.025, 0.01), material("#5eead4", alpha=200, glow=True)
        )
        # The printed sheet: slides out of the slot onto the tray, rests,
        # then fades and starts again.
        cycle = 4.6
        phase = (t % cycle) / cycle
        out = _ease_out(phase / 0.6)
        fade = 1.0 if phase < 0.82 else max(0.0, 1 - (phase - 0.82) / 0.18)
        if fade > 0.02:
            length = 1.05 * out
            z0 = 1.0
            y = -0.41
            faces += bevel_box(
                (0.1, y, z0 + length / 2),
                (1.3, 0.012, max(0.02, length)),
                material("#f8fafc", alpha=int(250 * fade), gloss=0.08),
                layer=1,
            )
            rows = ("#4f46e5", "#4f46e5", "#a855f7", "#0d9488")
            for row, color in enumerate(rows):
                line_z = z0 + 0.16 + row * 0.19
                if line_z < z0 + length - 0.06:
                    width = 0.95 - 0.2 * (row % 3)
                    faces += bevel_box(
                        (0.1 - (0.95 - width) / 2, y + 0.009, line_z),
                        (width, 0.004, 0.05),
                        material(color, alpha=int(230 * fade), glow=True),
                        layer=2,
                    )
        return faces

    def paint(
        self,
        painter: QPainter,
        area: QRectF,
        t: float,
        *,
        tilt: tuple[float, float] = (0.0, 0.0),
        intro: float = 1.0,
    ) -> None:
        """Draw the scene centred in ``area``.

        ``tilt`` is the pointer offset (-1..1 on each axis), ``intro`` goes
        from 0 to 1 during the entrance: the machine spins in and grows.
        """
        if area.width() < 120 or area.height() < 120:
            return
        entrance = _ease_out(intro)
        # Swing gently around a three-quarter view, so the front panel
        # always faces the viewer once the entrance is over.
        yaw = 0.3 * math.sin(t * 0.3) + 0.26 * tilt[0] - (1 - entrance) * math.tau * 0.75 - 0.45
        pitch = 0.36 + 0.05 * math.sin(t * 0.45) + 0.16 * tilt[1]
        # The model is about 3.4 units wide and 2.6 high once turned: fit
        # both, so a wide screen does not blow it up over the text.
        scale = min(area.width() / 4.1, area.height() / 3.6) * (0.55 + 0.45 * entrance)
        cx = area.center().x()
        cy = area.center().y() + math.sin(t * 1.1) * 5 + scale * 0.1

        def project(v: Vec) -> QPointF:
            factor = CAMERA / (CAMERA - v[2])
            return QPointF(cx + v[0] * scale * factor, cy - v[1] * scale * factor)

        # A wide coloured glow, then a soft contact shadow.
        floor_y = cy + scale * 0.95
        for radius_x, radius_y, color in (
            (scale * 2.4, scale * 0.5, QColor(99, 102, 241, int(90 * entrance))),
            (scale * 1.7, scale * 0.26, QColor(0, 0, 0, int(150 * entrance))),
        ):
            glow = QRadialGradient(QPointF(cx, floor_y), radius_x)
            glow.setColorAt(0.0, color)
            transparent = QColor(color)
            transparent.setAlpha(0)
            glow.setColorAt(1.0, transparent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(QPointF(cx, floor_y), radius_x, radius_y)

        ring_back, ring_front = self._ring(t, yaw, pitch, project, entrance)
        for point, radius, color in ring_back:
            painter.setBrush(color)
            painter.drawEllipse(point, radius, radius)

        drawn: list[tuple[int, float, QPolygonF, QColor, bool]] = []
        for face in (*self._static, *self._dynamic(t)):
            pts = [_rotate(p, yaw, pitch) for p in face.points]
            normal = _rotate(face.normal, yaw, pitch)
            count = len(pts)
            centroid = (
                sum(p[0] for p in pts) / count,
                sum(p[1] for p in pts) / count,
                sum(p[2] for p in pts) / count,
            )
            to_camera = (-centroid[0], -centroid[1], CAMERA - centroid[2])
            if _dot(normal, to_camera) <= 0:
                continue
            polygon = QPolygonF([project(p) for p in pts])
            color = _lit(face.material, normal)
            drawn.append((face.layer, centroid[2], polygon, color, face.material.glow))

        drawn.sort(key=lambda item: (item[0], item[1]))
        for _layer, _z, polygon, color, glow_face in drawn:
            bounds = polygon.boundingRect()
            if not glow_face and bounds.height() > 18:
                # A slight vertical gradient: lighter at the top, darker at
                # the bottom, as ambient occlusion would do.
                gradient = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
                gradient.setColorAt(0.0, color.lighter(108))
                gradient.setColorAt(1.0, color.darker(118))
                painter.setBrush(gradient)
            else:
                painter.setBrush(color)
            # A pen of the face colour closes the hairline seams between
            # neighbouring faces.
            painter.setPen(QPen(color, 0.7))
            painter.drawPolygon(polygon)

        painter.setPen(Qt.PenStyle.NoPen)
        for point, radius, color in ring_front:
            painter.setBrush(color)
            painter.drawEllipse(point, radius, radius)

    @staticmethod
    def _ring(
        t: float,
        yaw: float,
        pitch: float,
        project: Callable[[Vec], QPointF],
        entrance: float,
    ) -> tuple[list[tuple[QPointF, float, QColor]], list[tuple[QPointF, float, QColor]]]:
        """Lights on a ring around the machine, split behind / in front."""
        back: list[tuple[QPointF, float, QColor]] = []
        front: list[tuple[QPointF, float, QColor]] = []
        count = 48
        palette = (QColor("#5eead4"), QColor("#818cf8"), QColor("#c084fc"))
        for index in range(count):
            angle = index / count * math.tau + t * 0.3
            local = (
                math.cos(angle) * 2.6,
                -0.55 + math.sin(angle * 3 + t) * 0.05,
                math.sin(angle) * 2.3,
            )
            v = _rotate(local, yaw * 0.3, pitch)
            point = project(v)
            near = (v[2] + 2.6) / 5.2
            color = QColor(palette[index % 3])
            color.setAlpha(int((50 + 160 * near) * entrance))
            radius = 1.2 + 2.4 * near
            (front if v[2] > 0.6 else back).append((point, radius, color))
        return back, front


class StarField:
    """Stars drifting slowly towards the viewer, in depth."""

    def __init__(self, count: int = 140, seed: int = 11) -> None:
        rng = random.Random(seed)
        self._stars = [
            (
                rng.uniform(-1, 1),
                rng.uniform(-1, 1),
                rng.uniform(0.05, 1.0),
                rng.uniform(0, math.tau),
            )
            for _ in range(count)
        ]

    def paint(self, painter: QPainter, rect: QRectF, t: float) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        cx, cy = rect.center().x(), rect.center().y()
        spread = max(rect.width(), rect.height()) * 0.55
        for x, y, z0, phase in self._stars:
            z = 1.0 - ((1.0 - z0 + t * 0.03) % 0.95)
            px = cx + x / z * spread * 0.35
            py = cy + y / z * spread * 0.35
            if not rect.contains(QPointF(px, py)):
                continue
            near = 1.0 - z
            twinkle = 0.6 + 0.4 * math.sin(t * 2.0 + phase)
            painter.setBrush(QColor(199, 210, 254, int((40 + 180 * near) * twinkle)))
            radius = 0.6 + 2.2 * near * near
            painter.drawEllipse(QPointF(px, py), radius, radius)
