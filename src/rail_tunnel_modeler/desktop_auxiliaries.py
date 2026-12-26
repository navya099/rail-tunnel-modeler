"""Desktop editing for attached galleries and shafts."""

from math import isfinite
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout,
)

from .auxiliaries import SHAFT_TYPES

LABELS = {"inclined_gallery": "경사갱", "equipment_gallery": "기재갱", "branch": "분기터널",
          "escape_shaft": "대피수직구", "ventilation_shaft": "환기수직구"}


def _number(field, label):
    try:
        value = float(field.text())
        if isfinite(value):
            return value
    except ValueError:
        pass
    field.setFocus()
    raise ValueError(f"{label}에 유효한 숫자를 입력하세요.")


def _buttons(dialog, layout):
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)


def _row(form, label, fields):
    row = QHBoxLayout()
    for field in fields:
        row.addWidget(field)
    form.addRow(label, row)
    return row


class AuxiliaryDialog(QDialog):
    def __init__(self, manager, index):
        super().__init__(manager)
        self.manager, self.index = manager, index
        self.setWindowTitle("부속 갱 추가" if index is None else "부속 갱 편집")
        self.resize(580, 420)
        spec = self.original = {} if index is None else manager.items[index]
        connection = spec.get("connection", {})
        layout = QVBoxLayout(self)
        form = self.form = QFormLayout()
        layout.addLayout(form)
        self.name = QLineEdit(spec.get("name", ""))
        self.kind = QComboBox()
        for key, label in LABELS.items():
            if not spec or (key in SHAFT_TYPES) == (spec["type"] in SHAFT_TYPES):
                self.kind.addItem(label, key)
        self.kind.setCurrentIndex(self.kind.findData(spec.get("type", "inclined_gallery")))
        form.addRow("이름", self.name)
        form.addRow("형식", self.kind)
        self.host = QComboBox()
        for tunnel in manager.draft.tunnels:
            self.host.addItem(f"{tunnel['name']}  ({tunnel['start_station']} ~ {tunnel['end_station']} m)",
                              tunnel["name"])
        self.host.setCurrentIndex(self.host.findData(connection.get("tunnel", manager.default_host)))
        form.addRow("접속 본선", self.host)
        self.station = QLineEdit(str(connection.get("station", "")))
        form.addRow("연속 측점 (m)", self.station)
        self.offset = [QLineEdit(str(v)) for v in connection.get("offset_m", [0, 0])]
        _row(form, "오프셋 · 오른쪽 / 표고 (m)", self.offset)
        self.box = [QLineEdit(str(v)) for v in connection.get("allow_overlap_box_m", [""] * 3)]
        _row(form, "겹침 허용 전폭 · 동 / 북 / 높이 (m)", self.box)
        self.end = [QLineEdit(str(v)) for v in spec.get("end_enz_m", ["", "", spec.get("end_elevation_m", "")])]
        self.horizontal = _row(form, "종점 동 / 북 (m)", self.end[:2])
        form.addRow("종점 표고 (m)", self.end[2])
        self.diameters = [QLineEdit(str(spec.get(key, ""))) for key in ("inner_diameter_m", "outer_diameter_m")]
        self.shaft_size = _row(form, "내경 / 외경 (m)", self.diameters)
        self.section_start = form.rowCount()
        self.section = QLineEdit(spec.get("section", ""))
        self.section.setReadOnly(True)
        browse = QPushButton("찾기")
        browse.clicked.connect(self._browse)
        self.snapshot = QSpinBox()
        self.snapshot.setRange(0, 2147483647)
        self.snapshot.setValue(spec.get("snapshot_index", 0))
        self.datum = QComboBox()
        self.datum.addItems(["FL", "RL"])
        self.datum.setCurrentText(spec.get("datum", "FL"))
        if "sections" in spec:
            form.addRow("단면", QLabel("기존 단면 전이 유지"))
        else:
            _row(form, "단면 JSON", [self.section, browse])
            form.addRow("스냅샷 번호", self.snapshot)
        form.addRow("단면 기준", self.datum)
        self.kind.currentIndexChanged.connect(self._refresh)
        self._refresh()
        _buttons(self, layout)

    def _refresh(self):
        shaft = self.kind.currentData() in SHAFT_TYPES
        self.form.setRowVisible(self.horizontal, not shaft)
        self.form.setRowVisible(self.shaft_size, shaft)
        for row in range(self.section_start, self.form.rowCount()):
            self.form.setRowVisible(row, not shaft)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "단면 선택", self.section.text(), "JSON (*.json)")
        if path:
            self.section.setText(path)
            self.snapshot.setValue(0)

    def value(self):
        spec = dict(self.original, name=self.name.text().strip(), type=self.kind.currentData())
        spec["connection"] = dict(spec.get("connection", {}), tunnel=self.host.currentData(),
                                  station=_number(self.station, "연속 측점"),
                                  offset_m=[_number(f, "오프셋") for f in self.offset],
                                  allow_overlap_box_m=[_number(f, "겹침 허용 전폭") for f in self.box])
        if spec["type"] in SHAFT_TYPES:
            spec.update(end_elevation_m=_number(self.end[2], "종점 표고"),
                        inner_diameter_m=_number(self.diameters[0], "내경"),
                        outer_diameter_m=_number(self.diameters[1], "외경"))
        else:
            spec.update(end_enz_m=[_number(f, "종점 좌표") for f in self.end], datum=self.datum.currentText())
            if "sections" not in spec:
                if not Path(self.section.text()).is_file():
                    raise ValueError("단면 JSON 파일을 선택하세요.")
                spec.update(section=self.section.text(), snapshot_index=self.snapshot.value())
        return spec

    def accept(self):
        try:
            spec = self.value()
            items = self.manager.items.copy()
            if self.index is None:
                items.append(spec)
            else:
                items[self.index] = spec
            self.manager.draft.check_auxiliaries(items, self.manager.xml, only=spec)
        except (ValueError, KeyError, TypeError, OSError, IndexError) as exc:
            QMessageBox.warning(self, "입력 확인", str(exc))
            return
        self.manager.items = items
        super().accept()


class AuxiliaryManager(QDialog):
    def __init__(self, draft, xml, default_host, parent):
        super().__init__(parent)
        self.draft, self.xml, self.default_host = draft, xml, default_host
        self.items = draft.config.get("auxiliaries", []).copy()
        self.setWindowTitle("부속 갱 및 수직구")
        self.resize(720, 360)
        layout = QVBoxLayout(self)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["이름", "형식", "접속 본선", "측점 (m)", "종점 표고 (m)"])
        self.table.itemDoubleClicked.connect(self._edit)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        for label, handler in (("추가", self._add), ("편집", self._edit), ("제거", self._remove)):
            button = QPushButton(label)
            button.clicked.connect(handler)
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        _buttons(self, layout)
        self._populate(0)

    def _populate(self, index):
        self.table.clear()
        for spec in self.items:
            conn = spec["connection"]
            z = spec["end_elevation_m"] if spec["type"] in SHAFT_TYPES else spec["end_enz_m"][2]
            QTreeWidgetItem(self.table, [spec["name"], LABELS[spec["type"]], conn["tunnel"],
                                        str(conn["station"]), str(z)])
        for col in range(4):
            self.table.resizeColumnToContents(col)
        self.table.setCurrentItem(self.table.topLevelItem(min(index, len(self.items) - 1)))

    def _add(self):
        if AuxiliaryDialog(self, None).exec():
            self._populate(len(self.items) - 1)

    def _edit(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index >= 0 and AuxiliaryDialog(self, index).exec():
            self._populate(index)

    def _remove(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index >= 0:
            del self.items[index]
            self._populate(index)

    def accept(self):
        self.draft.config["auxiliaries"] = self.items
        super().accept()
