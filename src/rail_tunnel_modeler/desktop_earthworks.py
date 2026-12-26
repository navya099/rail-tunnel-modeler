"""Per-segment portal and excavation controls."""

from math import isfinite

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QLabel,
    QLineEdit, QMessageBox, QTabWidget, QVBoxLayout,
)


class Dimensions(QFormLayout):
    def __init__(self):
        super().__init__()
        self.fields = {}

    def add(self, key, label, value, rule="positive"):
        field = QLineEdit(str(value))
        self.addRow(label, field)
        self.fields[key] = field, label, rule

    def values(self):
        result = {}
        for key, (field, label, rule) in self.fields.items():
            try:
                value = float(field.text())
                if not isfinite(value):
                    raise ValueError
            except ValueError:
                raise ValueError(f"{label}에 유효한 숫자를 입력하세요.") from None
            if rule == "positive" and value <= 0:
                raise ValueError(f"{label}은 0보다 커야 합니다.")
            if rule == "nonnegative" and value < 0:
                raise ValueError(f"{label}은 음수일 수 없습니다.")
            result[key] = value
        return result


class CutForm(QGroupBox):
    def __init__(self, spec, box=False):
        super().__init__("개착 굴착 적용 (전 구간 Box 단면)" if box else "접근부 절토 적용")
        self.setCheckable(True)
        self.setChecked(spec is not None)
        self.box = box
        self.original = spec = spec or {}
        form = self.form = Dimensions()
        self.setLayout(form)
        if box:
            left, right = spec.get("working_space_m", [1, 1])
            form.add("left_space", "좌측 작업 여유 폭 (m)", left, "nonnegative")
            form.add("right_space", "우측 작업 여유 폭 (m)", right, "nonnegative")
            form.add("overdig_m", "추가 굴착 깊이 (m)", spec.get("overdig_m", 0), "nonnegative")
        else:
            form.add("length_m", "접근부 길이 (m)", spec.get("length_m", 10))
            form.add("bottom_width_m", "바닥 폭 (m)", spec.get("bottom_width_m", 16))
            form.add("toe_offset_m", "사면 시작점 표고 보정 (m)", spec.get("toe_offset_m", 0), "signed")
        for side, label in (("left", "좌측"), ("right", "우측")):
            form.add(side, f"{label} 사면 기울기 (H/V)", spec.get("slope_hv", {}).get(side, 1))
        form.add("max_run_m", "최대 수평 탐색 거리 (m)", spec.get("max_run_m", 30))
        self.benches = QLineEdit(", ".join(f"{b['rise_m']}/{b['width_m']}" for b in spec.get("benches", [])))
        self.benches.setPlaceholderText("예) 5/1.2, 10/1.2")
        form.addRow("소단 누적 높이/폭 (m)", self.benches)
        form.addRow(QLabel("소단은 사면 시작점부터 높이순으로 입력합니다. 비우면 소단이 없습니다."))

    def value(self):
        if not self.isChecked():
            return None
        data = self.form.values()
        data["slope_hv"] = {side: data.pop(side) for side in ("left", "right")}
        if self.box:
            data["working_space_m"] = [data.pop("left_space"), data.pop("right_space")]
        benches = []
        previous = 0
        if self.benches.text().strip():
            for pair in self.benches.text().split(","):
                try:
                    rise, width = map(float, pair.split("/"))
                except ValueError:
                    raise ValueError("소단을 높이/폭 형식으로 입력하세요. 예) 5/1, 10/1") from None
                if not (isfinite(rise) and isfinite(width) and rise > previous and width > 0):
                    raise ValueError("소단 높이와 폭은 양수이고 누적 높이는 증가해야 합니다.")
                benches.append(dict(rise_m=rise, width_m=width))
                previous = rise
        return {**self.original, **data, "benches": benches}


class PortalForm(QGroupBox):
    def __init__(self, tunnel, end, spec):
        super().__init__("갱문 적용")
        self.setCheckable(True)
        self.setChecked(spec is not None)
        self.original = spec or {}
        self.tunnel, self.end = tunnel, end
        self.name = QLineEdit(self.original.get("name", f"{tunnel}-{end}"))
        self.form = Dimensions()
        self.form.addRow("갱문 이름", self.name)
        self.form.add("wall_margin_m", "외곽 여유 (m)", self.original.get("wall_margin_m", 0.5))
        self.form.add("wall_thickness_m", "벽체 두께 (m)", self.original.get("wall_thickness_m", 0.8))
        self.cut = CutForm(self.original.get("approach_cut"))
        layout = QVBoxLayout(self)
        layout.addLayout(self.form)
        layout.addWidget(self.cut)

    def value(self):
        if not self.isChecked():
            return None
        name = self.name.text().strip()
        if not name:
            raise ValueError("갱문 이름을 입력하세요.")
        result = dict(self.original, **self.form.values(), name=name, tunnel=self.tunnel, end=self.end)
        result.pop("approach_cut", None)
        cut = self.cut.value()
        if cut is not None:
            result["approach_cut"] = cut
        return result


class EarthworksDialog(QDialog):
    def __init__(self, draft, index, parent):
        super().__init__(parent)
        self.draft, self.index = draft, index
        segment = draft.tunnels[index]
        name = segment["name"]
        self.setWindowTitle(f"갱문 및 개착 설정 · {name}")
        layout = QVBoxLayout(self)
        tabs = self.tabs = QTabWidget()
        layout.addWidget(tabs)
        existing = {p["end"]: p for p in draft.config.get("portals", []) if p["tunnel"] == name}
        self.portals = []
        for end, title in (("start", "시점 갱문"), ("end", "종점 갱문")):
            page = PortalForm(name, end, existing.get(end))
            tabs.addTab(page, title)
            self.portals.append(page)
        self.box = CutForm(segment.get("cut_and_cover"), box=True)
        tabs.addTab(self.box, "개착터널")
        layout.addWidget(QLabel("절토와 개착 굴착에는 지형이 필요합니다. 적용 체크를 해제하면 해당 설정이 삭제됩니다."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        values = []
        try:
            for i, page in enumerate([*self.portals, self.box]):
                values.append(page.value())
            portals = [p for p in values[:2] if p]
            self.draft.set_earthworks(self.index, portals, values[2])
        except (ValueError, OSError, KeyError, TypeError) as exc:
            if len(values) < 3:
                self.tabs.setCurrentIndex(i)
            QMessageBox.warning(self, "입력 확인", str(exc))
            return
        super().accept()
