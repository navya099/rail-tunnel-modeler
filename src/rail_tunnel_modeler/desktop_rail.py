"""Edit track envelopes and facility boxes for one main segment."""

from math import isfinite

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout,
)

from .rail_clearance import rail_profile


def _buttons(dialog, layout):
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)


def _number(field):
    try:
        value = float(field.text())
        if isfinite(value):
            return value
    except ValueError:
        pass
    field.setFocus()
    raise ValueError("선택한 칸에 유효한 숫자를 입력하세요.")


def _fields(form, label, values):
    row = QHBoxLayout()
    fields = [QLineEdit(str(value)) for value in values]
    for field in fields:
        row.addWidget(field)
    form.addRow(label, row)
    return fields


class ProfileBox(QGroupBox):
    def __init__(self, title, spec, optional=False):
        super().__init__(title)
        self.original = spec or {}
        form = QFormLayout(self)
        self.cant = QLineEdit(str(self.original.get("cant_deg", 0)))
        self.points = QPlainTextEdit()
        self.points.setPlaceholderText("한 줄에 오른쪽 거리, 높이 (m)")
        self.points.setPlainText("\n".join(f"{x}, {y}" for x, y in self.original.get("outline", [])))
        form.addRow("캔트 (°)", self.cant)
        form.addRow(self.points)
        if optional:
            self.setCheckable(True)
            self.setChecked(spec is not None)

    def value(self):
        try:
            outline = [list(map(float, line.replace(",", " ").split()))
                       for line in self.points.toPlainText().splitlines() if line.strip()]
            spec = dict(self.original, outline=outline, cant_deg=_number(self.cant))
            rail_profile(spec)
        except ValueError as exc:
            raise ValueError(f"{self.title()} 윤곽은 교차하지 않는 다각형으로 3점 이상 입력하세요. "
                             "캔트는 -90°보다 크고 90°보다 작아야 합니다.") from exc
        return spec


class RailDialog(QDialog):
    def __init__(self, manager, group, index=None):
        super().__init__(manager)
        self.manager, self.group, self.index = manager, group, index
        self.original = spec = {} if index is None else manager.data[group][index]
        track = group == "clearances"
        self.setWindowTitle("궤도 한계" if track else "철도시설물")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(manager.host_label))
        form = QFormLayout()
        layout.addLayout(form)
        self.name = QLineEdit(spec.get("name", ""))
        form.addRow("이름", self.name)
        if track:
            self.range_fields = _fields(form, "시작 / 종료 측점 (m)",
                                         [spec.get(k, "") for k in ("start_station", "end_station")])
            for field, text in zip(self.range_fields, ("본선 시점", "본선 종점")):
                field.setPlaceholderText(text)
            self.offset = _fields(form, "궤도 오른쪽 / RL 위 (m)",
                                  [spec.get(k, 0) for k in ("track_offset_m", "vertical_track_offset_m")])
            layout.addWidget(QLabel("궤도 중심과 레일면 기준으로 오른쪽 거리와 높이(m)를 한 줄에 한 점씩 입력하세요."))
            row = QHBoxLayout()
            self.gauge = ProfileBox("건축한계", spec.get("gauge"))
            self.vehicle = ProfileBox("차량 포락체", spec.get("vehicle"), optional=True)
            row.addWidget(self.gauge)
            row.addWidget(self.vehicle)
            layout.addLayout(row)
        else:
            self.station = QLineEdit(str(spec.get("station", "")))
            form.addRow("중심 측점 (m)", self.station)
            self.offset = _fields(form, "중심 오른쪽 / 선형 표고 위 (m)", spec.get("offset_m", [0, 0]))
            self.size = _fields(form, "선형 방향 길이 / 폭 / 높이 (m)", spec.get("size_m", [""] * 3))
        _buttons(self, layout)

    def value(self):
        spec = dict(self.original, name=self.name.text().strip(), tunnel=self.manager.host)
        if not spec["name"]:
            raise ValueError("이름을 입력하세요.")
        offsets = list(map(_number, self.offset))
        if self.group == "clearances":
            for key, field in zip(("start_station", "end_station"), self.range_fields):
                spec.pop(key, None)
                if field.text().strip():
                    spec[key] = _number(field)
            spec["track_offset_m"], spec["vertical_track_offset_m"] = offsets
            spec["gauge"] = self.gauge.value()
            spec.pop("vehicle", None)
            if self.vehicle.isChecked():
                spec["vehicle"] = self.vehicle.value()
        else:
            spec.update(station=_number(self.station), offset_m=offsets, size_m=list(map(_number, self.size)))
        return spec

    def accept(self):
        try:
            spec = self.value()
            items = self.manager.data[self.group].copy()
            if self.index is None:
                items.append(spec)
            else:
                items[self.index] = spec
            others = [item for item in items if item is not spec]
            if any(item["name"] == spec["name"] for item in others):
                raise ValueError("같은 본선에 같은 종류의 이름이 이미 있습니다.")
            start, end = self.manager.limits
            if self.group == "facilities":
                if not start <= spec["station"] <= end:
                    raise ValueError("시설물 중심 측점은 본선 구간 안에 있어야 합니다.")
                if min(spec["size_m"]) <= 0:
                    raise ValueError("시설물 길이, 폭, 높이는 모두 0보다 커야 합니다.")
            elif not start <= spec.get("start_station", start) < spec.get("end_station", end) <= end:
                raise ValueError("본선 구간 안에서 시작 측점이 종료 측점보다 작아야 합니다.")
            candidate = {self.group: [spec]}
            if self.group == "facilities":
                candidate["clearances"] = self.manager.data["clearances"]
            self.manager.draft.check_rail(candidate)
        except ValueError as exc:
            QMessageBox.warning(self, "입력 확인", str(exc))
            return
        self.manager.data[self.group] = items
        super().accept()


class RailManager(QDialog):
    def __init__(self, draft, segment, parent):
        super().__init__(parent)
        self.draft = draft
        self.host = segment["name"]
        self.limits = float(segment["start_station"]), float(segment["end_station"])
        self.host_label = f"{self.host}  ·  {segment['start_station']} ~ {segment['end_station']} m"
        self.setWindowTitle("한계 및 철도시설물")
        self.resize(650, 360)
        self.data = {key: [s for s in draft.config.get(key, []) if s["tunnel"] == self.host]
                     for key in ("clearances", "facilities")}
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(self.host_label))
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["종류", "이름", "측점 (m)", "차량 포락체"])
        self.table.itemDoubleClicked.connect(self._edit)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        for title, handler in (("궤도 추가", lambda: self._open("clearances")),
                               ("시설물 추가", lambda: self._open("facilities")),
                               ("편집", self._edit), ("제거", self._remove)):
            button = QPushButton(title)
            button.clicked.connect(handler)
            row.addWidget(button)
        layout.addLayout(row)
        _buttons(self, layout)
        self._populate()

    def _populate(self, selected=0):
        self.table.clear()
        for spec in self.data["clearances"]:
            stations = f"{spec.get('start_station', '시점')} ~ {spec.get('end_station', '종점')}"
            QTreeWidgetItem(self.table, ["궤도", spec["name"], stations, "적용" if "vehicle" in spec else "없음"])
        for spec in self.data["facilities"]:
            QTreeWidgetItem(self.table, ["시설물", spec["name"], str(spec["station"]), ""])
        for col in range(3):
            self.table.resizeColumnToContents(col)
        self.table.setCurrentItem(self.table.topLevelItem(min(selected, self.table.topLevelItemCount() - 1)))

    def _selection(self):
        row = self.table.indexOfTopLevelItem(self.table.currentItem())
        n = len(self.data["clearances"])
        return ("clearances", row) if row < n else ("facilities", row - n)

    def _edit(self):
        if self.table.currentItem():
            self._open(*self._selection())

    def _open(self, group, index=None):
        if group == "facilities" and not self.data["clearances"]:
            QMessageBox.warning(self, "입력 확인", "먼저 궤도와 건축한계를 추가하세요.")
            return
        if RailDialog(self, group, index).exec():
            row = len(self.data[group]) - 1 if index is None else index
            self._populate(row + (len(self.data["clearances"]) if group == "facilities" else 0))

    def _remove(self):
        group, index = self._selection()
        if index < 0:
            return
        if group == "clearances" and len(self.data[group]) == 1 and self.data["facilities"]:
            QMessageBox.warning(self, "입력 확인", "마지막 궤도를 제거하려면 시설물을 먼저 제거하세요.")
            return
        del self.data[group][index]
        self._populate()

    def accept(self):
        try:
            self.draft.check_rail(self.data)
        except ValueError as exc:
            QMessageBox.warning(self, "입력 확인", str(exc))
            return
        for key, items in self.data.items():
            others = [s for s in self.draft.config.get(key, []) if s["tunnel"] != self.host]
            self.draft.config[key] = others + items
        super().accept()
