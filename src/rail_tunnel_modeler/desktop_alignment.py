"""Inspect LandXML plan elements and grades before choosing a tunnel interval."""

from math import ceil

import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal, QSignalBlocker
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QLineEdit, QSplitter, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .desktop_profiles import Drawing, _segments
from .terrain import _check_crs, _epsg, _xml_crs


ELEMENTS = {"Line": ("직선", "#89baff"), "Curve": ("원곡선", "#ffbe66"),
            "Spiral": ("완화곡선", "#44dab3")}


def _table(labels):
    table = QTreeWidget()
    table.setHeaderLabels(labels)
    table.setRootIsDecorated(False)
    table.setAlternatingRowColors(True)
    return table


def _radius(k):
    return f"{1 / abs(k):.2f}" if k else "∞"


def _plan(axis, kinds):
    # Bound graphical sampling by angular change, independent of the modelling step.
    points, stations, colors = [], [], []
    for start, element, kind in zip(axis.limits, axis.elements, kinds):
        turn = element.length * max(abs(element.k_start), abs(element.k_end))
        count = max(1, min(2048, ceil(turn / np.deg2rad(2))))
        for offset in np.linspace(0, element.length, count, endpoint=False):
            points.append(element.at(offset)[0])
            stations.append(start + offset)
            colors.append(ELEMENTS[kind][1])
    return np.vstack([*points, axis.elements[-1].end]), np.r_[stations, axis.limits[-1]], colors


def _profile(axis, low, high):
    p = axis.profile
    stations = {low, high, *(s for s in p.breakpoints() if low < s < high)}
    for i, length in p.curves.items():
        left = p.stations[i] - length / 2
        stations.update(s for s in np.linspace(left, left + length, 33) if low < s < high)
    x = np.array(sorted(stations))
    z = np.array([p.at(s) for s in x])
    margin = max(0.5, np.ptp(z) / 10)
    return _segments(x, z), (low, high, z.min() - margin, z.max() + margin)


class PlanView(QWidget):
    selected = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(330, 150)
        self.plan = None
        self.ends = ()

    def screen_points(self):
        points = self.plan[0]
        center = (points.min(axis=0) + points.max(axis=0)) / 2
        size = np.array([self.width(), self.height()])
        scale = min((size - 56) / np.maximum(np.ptp(points, axis=0), 1e-9))
        return (points - center) * [scale, -scale] + size / 2

    def mousePressEvent(self, event):
        if self.plan is None or event.button() != Qt.MouseButton.LeftButton:
            return
        points = self.screen_points()
        stations = self.plan[1]
        delta = np.diff(points, axis=0)
        offset = np.array(event.position().toTuple()) - points[:-1]
        u = np.clip((offset * delta).sum(axis=1) / np.maximum((delta * delta).sum(axis=1), 1e-20), 0, 1)
        distance = np.linalg.norm(offset - u[:, None] * delta, axis=1)
        i = distance.argmin()
        if distance[i] <= 16:
            self.selected.emit(float(stations[i] + u[i] * (stations[i+1] - stations[i])))

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#18242d"))
        if self.plan is not None:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            points = self.screen_points()
            _, stations, colors = self.plan
            p.setPen(QColor("white"))
            p.drawText(10, 18, "↑ N")
            for a, b, color in zip(points, points[1:], colors):
                p.setPen(QPen(QColor(color), 3))
                p.drawLine(QPointF(*a), QPointF(*b))
            for station, text, color in zip(self.ends, ("시", "종"), ("#98e789", "#ff8484")):
                center = QPointF(*(np.interp(station, stations, column) for column in points.T))
                p.setPen(QColor(color))
                p.setBrush(QColor(color))
                p.drawEllipse(center, 5, 5)
                p.drawText(center + QPointF(5, -7), text)
        p.end()


class AlignmentDialog(QDialog):
    def __init__(self, segment, project_crs=None):
        super().__init__(segment)
        self.setWindowTitle("LandXML 선형 검토 · 연속 측점 (m)")
        self.resize(990, 700)
        self.xml = segment.xml
        self.axis = None
        self.initial = (segment.alignment.currentText(), segment.profile.currentData())
        self.original = (segment.start.text(), segment.end.text())
        layout = QVBoxLayout(self)
        self.error = None
        try:
            code = _xml_crs(self.xml)
            _check_crs(code, _epsg(project_crs))
            crs = code or "EPSG 미지정 · 원본 좌표계 확인 필요"
        except ValueError as exc:
            crs = self.error = str(exc)
        layout.addWidget(QLabel(f"LandXML · 미터 단위 · {crs}"))
        split = QSplitter()
        layout.addWidget(split, 1)
        self.routes = _table(["평면선형", "종단선형", "연장 (m)"])
        split.addWidget(self.routes)
        right = QWidget()
        split.addWidget(right)
        split.setSizes([310, 680])
        charts = QVBoxLayout(right)
        charts.setContentsMargins(4, 0, 0, 0)
        charts.addWidget(QLabel("평면 · 동 / 북   |   직선 파랑 · 원곡선 주황 · 완화곡선 초록"))
        self.plan = PlanView()
        charts.addWidget(self.plan, 2)
        charts.addWidget(QLabel("종단 · 연속 측점 / 표고 (m) · 평면과 종단의 공통 범위"))
        self.profile = Drawing(True)
        charts.addWidget(self.profile, 1)
        tabs = QTabWidget()
        self.elements = _table(["요소", "시점", "종점", "길이 (m)", "반경 (m)", "회전"])
        self.grades = _table(["PVI 측점", "PVI 표고 (m)", "다음 접선 구배 (‰)", "종곡선 길이 (m)"])
        tabs.addTab(self.elements, "평면 제원")
        tabs.addTab(self.grades, "종단 제원")
        charts.addWidget(tabs, 1)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.mode = QComboBox()
        self.mode.addItems(["클릭으로 시점 지정", "클릭으로 종점 지정"])
        row.addWidget(self.mode)
        self.start, self.end = QLineEdit(), QLineEdit()
        for text, field in (("시점", self.start), ("종점", self.end)):
            row.addWidget(QLabel(text))
            row.addWidget(field)
            field.textChanged.connect(self._mark)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("구간 적용")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        self.plan.selected.connect(self._pick)
        self.profile.selected.connect(self._pick)
        current = None
        for node in self.xml.root.findall("./Alignments/Alignment"):
            name = node.get("name")
            profiles = node.findall("./Profile/ProfAlign")
            for profile in profiles or [None]:
                key = profile.get("name") if profile is not None else None
                title = (key or "기본") if profile is not None else "없음"
                item = QTreeWidgetItem(self.routes, [name or "(이름 없음)", title, node.get("length", "—")])
                item.setData(0, Qt.ItemDataRole.UserRole, (name, key))
                if (name, key) == self.initial:
                    current = item
        self.routes.currentItemChanged.connect(self._load)
        self.status.setText("선형을 선택하세요.")
        self.ok.setEnabled(False)
        self.routes.setCurrentItem(current or self.routes.topLevelItem(0))
        if not self.routes.topLevelItemCount():
            self.status.setText("평면선형이 없습니다.")

    def _load(self, item):
        self.axis = None
        self.ok.setEnabled(False)
        self.elements.clear()
        self.grades.clear()
        self.plan.plan = None
        self.plan.ends = ()
        self.profile.lines = {}
        self.plan.update()
        self.profile.update()
        self.start.clear()
        self.end.clear()
        if item is None:
            return
        name, key = item.data(0, Qt.ItemDataRole.UserRole)
        try:
            if not name:
                raise ValueError("평면선형 이름이 없습니다.")
            axis = self.xml.alignment(name, key)
            low = max(axis.limits[0], axis.profile.stations[0])
            high = min(axis.limits[-1], axis.profile.stations[-1])
            if high - low <= 1e-7:
                raise ValueError("평면과 종단의 공통 측점 범위가 없습니다.")
            kinds = [e.tag for n in self.xml.root.findall("./Alignments/Alignment") if n.get("name") == name
                     for e in n.find("CoordGeom")]
            self.plan.plan = _plan(axis, kinds)
            line, bounds = _profile(axis, low, high)
            self.profile.set_lines({"grade": line}, bounds)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            self.status.setText(f"선형 확인 필요 · {exc}")
            return
        self.axis, self.selection = axis, (name, key)
        self.plan.update()
        self.low, self.high = low, high
        item.setText(2, f"{axis.limits[-1]-axis.limits[0]:.3f}")
        for i, element in enumerate(axis.elements):
            radius = _radius(element.k_start)
            if element.k_start != element.k_end:
                radius += " → " + _radius(element.k_end)
            k = element.k_start or element.k_end
            turn = ("좌" if k > 0 else "우") if k else "—"
            QTreeWidgetItem(self.elements, [ELEMENTS[kinds[i]][0], f"{axis.limits[i]:.3f}",
                            f"{axis.limits[i+1]:.3f}", f"{element.length:.3f}", radius, turn])
        p = axis.profile
        for i, (s, z) in enumerate(zip(p.stations, p.elevations)):
            grade = f"{p.grades[i]*1000:.3f}" if i < len(p.grades) else "—"
            QTreeWidgetItem(self.grades, [f"{s:.3f}", f"{z:.3f}", grade, str(p.curves.get(i, "—"))])
        self.mode.setCurrentIndex(0)
        start, end = self.original if self.selection == self.initial else (str(low), str(high))
        with QSignalBlocker(self.start), QSignalBlocker(self.end):
            self.start.setText(start)
            self.end.setText(end)
        self._mark()

    def _pick(self, station):
        if not self.low - 1e-7 <= station <= self.high + 1e-7:
            self.status.setText(f"종단선형 범위 밖입니다. {self.low:.3f} ~ {self.high:.3f} m 안에서 선택하세요.")
            return
        field = self.start if self.mode.currentIndex() == 0 else self.end
        field.setText(str(min(self.high, max(self.low, round(station, 3)))))
        self.mode.setCurrentIndex(1 - self.mode.currentIndex())

    def _mark(self):
        if self.axis is None:
            return
        self.ok.setEnabled(False)
        self.plan.ends = ()
        self.profile.intervals = ()
        try:
            if not self.start.text() or not self.end.text():
                raise ValueError("시점과 종점을 지정하세요.")
            start, end = float(self.start.text()), float(self.end.text())
            if not (self.low <= start < end <= self.high):
                raise ValueError("시점과 종점의 순서와 범위를 확인하세요.")
            self.axis.validate_range(start, end)
            self.profile.intervals = [(start, end, "", True)]
            self.plan.ends = (start, end)
            shown = self.axis.displayed_station
            message = f"표기 측점 {shown(start):.3f} ~ {shown(end):.3f} m · 연장 {end-start:.3f} m"
            self.ok.setEnabled(self.error is None)
        except ValueError as exc:
            message = str(exc)
        self.status.setText(f"사용 범위 {self.low:.3f} ~ {self.high:.3f} m · {message}")
        self.plan.update()
        self.profile.update()
