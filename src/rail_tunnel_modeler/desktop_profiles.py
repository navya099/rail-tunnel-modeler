"""Linked longitudinal and transverse drawings for the desktop scene."""

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal, QSignalBlocker
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QComboBox, QLabel, QVBoxLayout, QWidget

from .review_sections import ReviewSections


COLORS = {"grade": "#89baff", "ground": "#bed782", "outer": "#ffbe66", "inner": "#e2eff7",
          "gauge": "#44dab3", "vehicle": "#839cff", "facility": "#fa88c4", "obstacle": "#ff7068"}


class Drawing(QWidget):
    selected = Signal(float)

    def __init__(self, profile):
        super().__init__()
        self.profile = profile
        self.setMinimumHeight(125)
        self.lines = {}
        self.paths = {}
        self.markers = []
        self.intervals = ()
        self.cursor = None

    def set_lines(self, lines, bounds):
        self.paths.clear()
        self.lines = lines
        self.bounds = bounds
        self.update()

    def resizeEvent(self, event):
        self.paths.clear()
        super().resizeEvent(event)

    def mousePressEvent(self, event):
        if self.profile and self.lines and event.button() == Qt.MouseButton.LeftButton:
            x0, x1, _, _ = self.bounds
            fraction = (event.position().x() - 64) / (self.width() - 78)
            self.selected.emit(float(x0 + np.clip(fraction, 0, 1) * (x1 - x0)))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#18242d"))
        if not self.lines:
            painter.end()
            return
        x0, x1, z0, z1 = self.bounds
        area = QRectF(64, 14, self.width() - 78, self.height() - 39)
        sx, sz = area.width() / (x1 - x0), area.height() / (z1 - z0)
        if not self.profile:
            sx = sz = min(sx, sz)
            area.setWidth((x1 - x0) * sx)
            area.setHeight((z1 - z0) * sz)
            area.moveCenter(QPointF(self.width() / 2 + 25, self.height() / 2 - 5))

        def xy(x, z):
            return QPointF(area.left() + (x - x0) * sx, area.bottom() - (z - z0) * sz)

        for start, end, _, changing in self.intervals:
            color = QColor("#ffbe66" if changing else "#89baff")
            painter.fillRect(QRectF(xy(start, z1).x(), 3, (end-start)*sx, 7), color)
            painter.setPen(QColor("#18242d"))
            painter.drawLine(QPointF(xy(start, z1).x(), 3), QPointF(xy(start, z1).x(), 10))
        painter.setPen(QColor("#425565"))
        for t in (0, .5, 1):
            x, z = x0 + t * (x1 - x0), z0 + t * (z1 - z0)
            painter.drawLine(xy(x, z0), xy(x, z1))
            painter.drawLine(xy(x0, z), xy(x1, z))
        painter.setPen(QColor("#dde8f1"))
        for t in (0, .5, 1):
            x, z = x0 + t * (x1 - x0), z0 + t * (z1 - z0)
            painter.drawText(QRectF(0, xy(x0, z).y()-10, area.left()-5, 20),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{z:.1f}")
            label = f"{x:.1f}"
            width = painter.fontMetrics().horizontalAdvance(label)
            painter.drawText(QPointF(min(xy(x, z0).x()-width/2, self.width()-width-3),
                                      area.bottom()+18), label)
        painter.setClipRect(area.adjusted(-1, -1, 1, 1))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for key, segments in self.lines.items():
            if key not in self.paths:
                path = QPainterPath()
                for a, b in segments:
                    path.moveTo(xy(*a))
                    path.lineTo(xy(*b))
                self.paths[key] = path
            painter.setPen(QPen(QColor(COLORS[key]), 1.8))
            painter.drawPath(self.paths[key])
        for x in self.markers:
            painter.setPen(QPen(QColor(COLORS["obstacle"]), 1.5, Qt.PenStyle.DashLine))
            painter.drawLine(xy(x, z0), xy(x, z1))
        if self.cursor is not None:
            painter.setPen(QPen(QColor("white"), 1))
            painter.drawLine(xy(self.cursor, z0), xy(self.cursor, z1))
        painter.end()


def _segments(x, y):
    points = np.column_stack((x, y))
    segments = np.stack((points[:-1], points[1:]), axis=1)
    return segments[np.isfinite(segments).all(axis=(1, 2))]


def _legend(entries):
    label = QLabel("  ".join(f'<span style="background:#18242d;color:{COLORS[k]}"> {v} </span>'
                             for k, v in entries))
    label.setWordWrap(True)
    return label


class ProfilePanel(QWidget):
    def __init__(self, scene):
        super().__init__()
        self.scene = scene
        self.data = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.addWidget(_legend([("ground", "지형"), ("grade", "계획고"), ("outer", "외곽 상단"),
                                  ("obstacle", "지장물 최근접 측점")]))
        self.long = Drawing(True)
        self.long.selected.connect(self.jump)
        layout.addWidget(self.long, 1)
        self.layout_ranges = QComboBox()
        self.layout_ranges.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.layout_ranges.setMinimumContentsLength(16)
        self.layout_ranges.setToolTip("상단 띠  파랑은 일정 단면, 주황은 전이구간 · 선택하면 구간 중앙으로 이동")
        self.layout_ranges.activated.connect(self.goto_interval)
        layout.addWidget(self.layout_ranges)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.checks = QComboBox()
        self.checks.activated.connect(self.goto_check)
        layout.addWidget(self.checks)
        layout.addWidget(_legend([("outer", "외곽"), ("inner", "내공"), ("gauge", "건축한계"),
                                  ("vehicle", "차량"), ("facility", "시설물"), ("obstacle", "지장물")]))
        self.cross = Drawing(False)
        layout.addWidget(self.cross, 2)
        layout.addWidget(QLabel("가로축  종단 연속 측점 / 횡단 오른쪽 거리 · 세로축 표고 (m)"))

    def clear(self):
        self.data = None
        self.summary.clear()
        self.layout_ranges.clear()
        self.layout_ranges.hide()
        self.long.intervals = ()
        self.checks.clear()
        self.checks.hide()
        for view in (self.long, self.cross):
            view.paths.clear()
            view.lines = {}
            view.update()

    def load(self, project, tunnel):
        self.clear()
        if tunnel.vertical:
            self.summary.setText("수직구는 3D 단면 절단을 사용하세요.")
            return
        data = self.data = ReviewSections(project, tunnel)
        x = data.stations
        lines = {k: _segments(x, getattr(data, k)) for k in ("grade", "ground", "crown")}
        lines["outer"] = lines.pop("crown")
        z = np.r_[data.grade, data.ground, data.crown]
        self.long.intervals = tunnel.section_intervals
        self.layout_ranges.setVisible(bool(tunnel.section_intervals))
        for start, end, label, changing in tunnel.section_intervals:
            kind = "전이" if changing else "일정"
            self.layout_ranges.addItem(f"{kind} {start:.3f} ~ {end:.3f} m · {label}")
        self.long.markers = [c["internal_station_m"] for c in data.checks]
        self.long.set_lines(lines, (x[0], x[-1], np.nanmin(z)-1, np.nanmax(z)+1))
        self.checks.addItem("지장물 최소 이격 위치로 이동")
        self.checks.setVisible(bool(data.checks))
        for c in data.checks:
            self.checks.addItem(f"{c['obstacle']} · {c['internal_station_m']:.3f} m · "
                                f"최소 {c['minimum_clearance_m']:.3f} m / 기준 {c['required_clearance_m']:.3f} m")

    def goto_interval(self, index):
        start, end, *_ = self.long.intervals[index]
        self.jump((start + end) / 2)

    def goto_check(self, index):
        if index > 0:
            self.jump(self.long.markers[index-1])

    def jump(self, station):
        with QSignalBlocker(self.scene.station):
            self.scene.station.setValue(station)
        self.scene.section()

    def draw(self, station, point, direction):
        if self.data is None:
            return
        index = self.checks.currentIndex()
        if index > 0 and abs(self.long.markers[index - 1] - station) > 0.0001:
            self.checks.setCurrentIndex(0)
        for i, (_, end, _, _) in enumerate(self.long.intervals):
            if station < end or i == len(self.long.intervals) - 1:
                self.layout_ranges.setCurrentIndex(i)
                break
        self.long.cursor = station
        self.long.update()
        lines = self.data.section(station, point, direction)
        if "outer" not in lines:
            self.summary.setText("해당 측점에서 외곽을 찾지 못했습니다.")
            self.cross.lines = {}
            self.cross.update()
            return
        outer = lines["outer"].reshape(-1, 2)
        top = outer[:, 1].max()
        ground = self.data.elevation(point)
        grade = point[2] + self.data.origin[2]
        cover = f"지형 {ground:.3f} · 토피 {ground-top:.3f} m" if np.isfinite(ground) else "지형·토피 자료 없음"
        self.summary.setText(f"계획고 {grade:.3f} · 외곽 상단 {top:.3f} m\n{cover}")
        r = max(abs(outer[:, 0]).max(), (top - outer[:, 1].min()) / 2) + 3
        mid = (top + outer[:, 1].min()) / 2
        self.cross.set_lines(lines, (-r, r, mid-r, mid+r))
