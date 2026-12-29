"""Edit and preview station-based main tunnel sections."""

from pathlib import Path

import numpy as np
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .cli import _section_keyframes
from .desktop_fields import _buttons, _number
from .desktop_profiles import Drawing
from .loft import section_samples
from .section_layout import assignments, validate_layout, with_assignments


INPUT_ERRORS = (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError)


class AssignmentDialog(QDialog):
    def __init__(self, layout, index, duplicate=False):
        super().__init__(layout)
        self.setWindowTitle("단면 지정")
        self.editor, self.index = layout, None if duplicate else index
        self.original = {} if index is None else layout.entries[index]
        form = QFormLayout(self)
        self.station = QLineEdit("" if duplicate else str(self.original.get("station", "")))
        form.addRow("연속 측점 (m)", self.station)
        self.path = QLineEdit(self.original.get("section", ""))
        self.path.setReadOnly(True)
        row = QHBoxLayout()
        row.addWidget(self.path)
        browse = QPushButton("찾기")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        form.addRow("단면 JSON", row)
        self.snapshot = QSpinBox()
        self.snapshot.setRange(0, 2147483647)
        self.snapshot.setValue(self.original.get("snapshot_index", 0))
        form.addRow("스냅샷 번호 (0부터)", self.snapshot)
        if "outer_boundary" in self.original:
            form.addRow(QLabel("기존 사용자 지정 외곽을 유지합니다."))
        buttons = QHBoxLayout()
        form.addRow(buttons)
        _buttons(self, buttons)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "단면 선택", self.path.text(), "단면 JSON (*.json)")
        if path:
            self.path.setText(path)
            self.snapshot.setValue(0)

    def accept(self):
        try:
            station = _number(self.station)
            if not self.editor.start <= station <= self.editor.end:
                raise ValueError("본선 구간 안의 측점을 입력하세요.")
            if any(abs(e["station"] - station) <= 1e-7 for i, e in enumerate(self.editor.entries)
                   if i != self.index):
                raise ValueError("이미 지정된 측점입니다.")
            if not self.path.text():
                raise ValueError("단면 JSON을 선택하세요.")
            entry = dict(self.original, station=station, section=str(Path(self.path.text()).resolve()),
                         snapshot_index=self.snapshot.value())
            self.editor.frames([entry])
        except INPUT_ERRORS as exc:
            QMessageBox.warning(self, "단면 입력 확인", str(exc))
            return
        if self.index is None:
            self.editor.entries.append(entry)
        else:
            self.editor.entries[self.index] = entry
        self.editor.entries.sort(key=lambda e: e["station"])
        self.editor.populate(self.editor.entries.index(entry))
        super().accept()


class SectionLayoutDialog(QDialog):
    def __init__(self, segment, parent):
        super().__init__(parent)
        self.segment = segment
        self.entries = assignments(segment)
        self.start, self.end = float(segment["start_station"]), float(segment["end_station"])
        self.setWindowTitle(f"단면 배치 · {segment['name']} · {self.start} ~ {self.end} m")
        self.resize(760, 620)
        layout = QVBoxLayout(self)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["연속 측점 (m)", "단면 JSON", "스냅샷", "형식"])
        self.table.itemDoubleClicked.connect(self._edit)
        self.table.currentItemChanged.connect(self._select)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        for name, action in (("추가", self._add), ("복제", self._duplicate), ("편집", self._edit), ("제거", self._remove)):
            button = QPushButton(name)
            button.clicked.connect(action)
            row.addWidget(button)
        row.addStretch()
        row.addWidget(QLabel("미리보기 측점"))
        self.station = QDoubleSpinBox()
        self.station.setDecimals(4)
        self.station.setRange(self.start, self.end)
        self.station.setKeyboardTracking(False)
        self.station.valueChanged.connect(self.preview)
        row.addWidget(self.station)
        layout.addLayout(row)
        layout.addWidget(QLabel("지정 측점 사이는 선형 보간합니다. 양 끝은 가장 가까운 단면을 유지합니다."))
        layout.addWidget(QLabel(f"주황색 외곽 · 흰색 내공 · {segment['datum']} 기준 (m)"))
        self.view = Drawing(False)
        layout.addWidget(self.view, 2)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        _buttons(self, layout)
        self.populate(0)

    def frames(self, entries):
        spec = with_assignments(self.segment, entries)
        return _section_keyframes(spec, Path.cwd(), set(), self.start, self.end)

    def populate(self, selected):
        self.keyframes = None
        try:
            self.keyframes = self.frames(self.entries)
        except INPUT_ERRORS as exc:
            self.message.setText(str(exc))
        with QSignalBlocker(self.table):
            self.table.clear()
            for i, entry in enumerate(self.entries):
                kind = self.keyframes[i].kind.value if self.keyframes else "확인 필요"
                item = QTreeWidgetItem(self.table, [str(entry["station"]), Path(entry["section"]).name,
                                                    str(entry.get("snapshot_index", 0)), kind])
                item.setToolTip(1, entry["section"])
            for column in range(3):
                self.table.resizeColumnToContents(column)
            self.table.setCurrentItem(self.table.topLevelItem(selected))
        self._select()

    def _select(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index >= 0:
            with QSignalBlocker(self.station):
                self.station.setValue(self.entries[index]["station"])
            self.preview()

    def _add(self):
        AssignmentDialog(self, None).exec()

    def _duplicate(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index >= 0:
            AssignmentDialog(self, index, duplicate=True).exec()

    def _edit(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index >= 0:
            AssignmentDialog(self, index).exec()

    def _remove(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index >= 0 and len(self.entries) > 1:
            del self.entries[index]
            self.populate(min(index, len(self.entries)-1))
        elif len(self.entries) == 1:
            self.message.setText("단면이 하나 이상 필요합니다. 기존 단면을 편집하세요.")

    def preview(self):
        self.view.lines = {}
        self.view.update()
        if not self.keyframes:
            return
        try:
            parts = section_samples(self.keyframes, [self.station.value()])
        except INPUT_ERRORS as exc:
            self.message.setText(str(exc))
            return
        lines = {"outer": [], "inner": []}
        for i, part in enumerate(parts):
            for ring in part[0]:
                lines["outer" if i == 0 else "inner"].append(np.stack((ring, np.roll(ring, -1, axis=0)), axis=1))
        x, y = parts[0][0][0].T
        self.view.set_lines({k: np.concatenate(v) for k, v in lines.items()},
                            (x.min()-1, x.max()+1, y.min()-1, y.max()+1))
        self.message.setText(f"외곽 폭 {np.ptp(x):.3f} m · 높이 {np.ptp(y):.3f} m · 내공 {len(parts)-1}개")

    def accept(self):
        try:
            candidate = with_assignments(self.segment, self.entries)
            validate_layout(candidate, self.frames(self.entries))
        except INPUT_ERRORS as exc:
            QMessageBox.warning(self, "단면 배치 확인", str(exc))
            return
        self.segment = candidate
        super().accept()
