"""Project-wide external obstacle inputs."""

from pathlib import Path

import numpy as np
import trimesh
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .desktop_fields import _buttons, _fields, _number
from .obstacles import load_obstacles


KINDS = {"road_tunnel": "도로터널", "rail_tunnel": "철도터널", "utility": "관로 등 지장물", "structure": "구조물"}
SHAPES = {"box": "박스", "pipe": "관로", "glb": "GLB"}


def _clearance(field):
    value = _number(field)
    if value < 0:
        raise ValueError("기준 이격은 0 이상이어야 합니다.")
    return value


class ObstacleDialog(QDialog):
    def __init__(self, manager, index=None):
        super().__init__(manager)
        self.manager, self.index = manager, index
        spec = self.original = {} if index is None else manager.items[index]
        self.setWindowTitle("외부 지장물 추가" if index is None else "외부 지장물 편집")
        self.resize(610, 430)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.name = QLineEdit(spec.get("name", ""))
        self.kind, self.shape = QComboBox(), QComboBox()
        for key, label in KINDS.items():
            self.kind.addItem(label, key)
        self.kind.setCurrentIndex(self.kind.findData(spec.get("kind", "structure")))
        self.clearance = QLineEdit(str(spec.get("required_clearance_m", "")))
        self.clearance.setPlaceholderText("비우면 프로젝트 기준 적용")
        form.addRow("이름", self.name)
        form.addRow("분류", self.kind)
        form.addRow("개별 기준 이격 (m)", self.clearance)
        form.addRow("형상", self.shape)
        layout.addWidget(QLabel("좌표는 선형과 같은 좌표계와 표고 기준으로 입력하세요."))
        stack = QStackedWidget()
        layout.addWidget(stack)
        for key, label in SHAPES.items():
            self.shape.addItem(label, key)
            page = QWidget()
            stack.addWidget(page)
            getattr(self, "_build_" + key)(QFormLayout(page), spec.get(key, {}))
        self.shape.currentIndexChanged.connect(stack.setCurrentIndex)
        self.shape.setCurrentIndex(next((i for i, key in enumerate(SHAPES) if key in spec), 0))
        _buttons(self, layout)

    def _build_box(self, form, data):
        self.center = _fields(form, "중심 동 / 북 / 표고 (m)", data.get("center_enz_m", [""] * 3))
        self.size = _fields(form, "길이 / 폭 / 높이 (m)", data.get("size_m", [""] * 3))
        self.bearing = QLineEdit(str(data.get("bearing_deg", 0)))
        form.addRow("길이 방향 방위각 (북에서 시계방향 °)", self.bearing)

    def _build_pipe(self, form, data):
        self.diameter = QLineEdit(str(data.get("diameter_m", "")))
        self.points = QPlainTextEdit()
        self.points.setPlaceholderText("동, 북, 표고 순으로 한 줄에 한 점씩 입력")
        self.points.setPlainText("\n".join(", ".join(map(str, p)) for p in data.get("points_enz_m", [])))
        form.addRow("외경 (m)", self.diameter)
        form.addRow("중심선 좌표 (m)", self.points)

    def _build_glb(self, form, data):
        self.path = QLineEdit(data.get("path", ""))
        self.path.setReadOnly(True)
        browse = QPushButton("찾기")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.path)
        row.addWidget(browse)
        form.addRow("GLB 파일", row)
        self.origin = _fields(form, "원점 동 / 북 / 표고 (m)", data.get("origin_enz_m", [""] * 3))
        form.addRow(QLabel("GLB 축 X·Y·Z = 동·표고·남. 닫힌 솔리드 노드만 선택하세요."))
        self.all_nodes = QCheckBox("모든 형상 노드 사용")
        self.nodes = QListWidget()
        self.nodes.setMaximumHeight(125)
        self.all_nodes.toggled.connect(self.nodes.setDisabled)
        self.all_nodes.setChecked("nodes" not in data)
        form.addRow(self.all_nodes)
        form.addRow(self.nodes)
        self.loaded_path = None
        self.all_nodes.toggled.connect(self._toggle_nodes)
        for name in data.get("nodes", []):
            self._node(name, True)
        refresh = QPushButton("노드 목록 읽기")
        refresh.clicked.connect(self._read_nodes)
        form.addRow(refresh)

    def _node(self, name, checked):
        item = QListWidgetItem(name, self.nodes)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def _selected(self):
        return [self.nodes.item(i).text() for i in range(self.nodes.count())
                if self.nodes.item(i).checkState() == Qt.CheckState.Checked]

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "지장물 GLB", self.path.text(), "GLB (*.glb)")
        if path and path != self.path.text():
            self.path.setText(path)
            self.nodes.clear()
            self.loaded_path = None
            if not self.all_nodes.isChecked():
                self._read_nodes()

    def _toggle_nodes(self, checked):
        if not checked and self.loaded_path != self.path.text() and self.path.text():
            self._read_nodes()

    def _read_nodes(self):
        try:
            if not self.path.text():
                raise ValueError("GLB 파일을 먼저 선택하세요.")
            scene = trimesh.load_scene(Path(self.path.text()))
            names = sorted(scene.graph.nodes_geometry)
            if not names:
                raise ValueError("형상 노드가 없습니다.")
        except Exception as exc:
            QMessageBox.warning(self, "GLB 읽기 실패", str(exc))
            return
        selected = set(self._selected())
        self.nodes.clear()
        for name in names:
            self._node(name, name in selected)
        self.loaded_path = self.path.text()
        self.all_nodes.setChecked(False)

    def value(self):
        name = self.name.text().strip()
        if not name or any(s["name"] == name for i, s in enumerate(self.manager.items) if i != self.index):
            raise ValueError("중복되지 않는 지장물 이름을 입력하세요.")
        spec = dict(self.original, name=name, kind=self.kind.currentData())
        spec.pop("required_clearance_m", None)
        if self.clearance.text().strip():
            spec["required_clearance_m"] = _clearance(self.clearance)
        key = self.shape.currentData()
        for other in SHAPES:
            if other != key:
                spec.pop(other, None)
        data = spec[key] = spec.get(key, {}).copy()
        if key == "box":
            data.update(center_enz_m=list(map(_number, self.center)), size_m=list(map(_number, self.size)),
                        bearing_deg=_number(self.bearing))
        elif key == "pipe":
            try:
                points = [list(map(float, line.replace(",", " ").split()))
                          for line in self.points.toPlainText().splitlines() if line.strip()]
                if len(points) < 2 or any(len(p) != 3 for p in points):
                    raise ValueError
            except ValueError:
                raise ValueError("관로는 동, 북, 표고 순으로 두 점 이상 입력하세요.") from None
            data.update(points_enz_m=points, diameter_m=_number(self.diameter))
        else:
            path = Path(self.path.text())
            if not path.is_file() or path.suffix.lower() != ".glb":
                raise ValueError("GLB 파일을 선택하세요.")
            data.update(path=str(path.resolve()), origin_enz_m=list(map(_number, self.origin)))
            data.pop("nodes", None)
            if not self.all_nodes.isChecked():
                data["nodes"] = self._selected()
                if not data["nodes"]:
                    raise ValueError("사용할 노드를 선택하세요.")
        return spec

    def accept(self):
        try:
            spec = self.value()
            load_obstacles([spec], Path.cwd(), np.zeros(3))
        except Exception as exc:
            QMessageBox.warning(self, "지장물 입력 확인", str(exc))
            return
        if self.index is None:
            self.manager.items.append(spec)
        else:
            self.manager.items[self.index] = spec
        super().accept()


class ObstacleManager(QDialog):
    def __init__(self, draft, parent):
        super().__init__(parent)
        self.draft = draft
        self.items = draft.config.get("obstacles", []).copy()
        self.setWindowTitle("외부 지장물")
        self.resize(650, 370)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.default = QLineEdit(str(draft.config.get("obstacle_clearance_m", 0)))
        form.addRow("프로젝트 기준 이격 (m)", self.default)
        layout.addLayout(form)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["이름", "분류", "형상", "기준 이격 (m)"])
        self.table.itemDoubleClicked.connect(self._edit)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        for label, handler in (("추가", self._add), ("편집", self._edit), ("제거", self._remove)):
            button = QPushButton(label)
            button.clicked.connect(handler)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        _buttons(self, layout)
        self._populate(0)

    def _populate(self, selected):
        self.table.clear()
        for spec in self.items:
            shape = next((label for key, label in SHAPES.items() if key in spec), "미지정")
            QTreeWidgetItem(self.table, [spec["name"], KINDS.get(spec["kind"], spec["kind"]), shape,
                                         str(spec.get("required_clearance_m", "프로젝트 기준"))])
        for col in range(3):
            self.table.resizeColumnToContents(col)
        self.table.setCurrentItem(self.table.topLevelItem(min(selected, len(self.items) - 1)))

    def _add(self):
        if ObstacleDialog(self).exec():
            self._populate(len(self.items) - 1)

    def _edit(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index >= 0 and ObstacleDialog(self, index).exec():
            self._populate(index)

    def _remove(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index >= 0:
            del self.items[index]
            self._populate(index)

    def accept(self):
        try:
            default = _clearance(self.default)
        except ValueError as exc:
            QMessageBox.warning(self, "입력 확인", str(exc))
            return
        self.draft.config.update(obstacles=self.items, obstacle_clearance_m=default)
        super().accept()
