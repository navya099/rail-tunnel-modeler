"""Native forms for the LandXML and main-tunnel inputs."""

from math import isfinite
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .desktop_alignment import AlignmentDialog
from .desktop_auxiliaries import AuxiliaryManager
from .desktop_earthworks import EarthworksDialog
from .desktop_obstacles import ObstacleManager
from .desktop_project import ProjectDraft
from .desktop_sections import SectionLayoutDialog
from .desktop_rail import RailManager
from .landxml import LandXML
from .sections import read_section


def _file_picker(field, button):
    layout = QHBoxLayout()
    field.setReadOnly(True)
    layout.addWidget(field, 1)
    layout.addWidget(button)
    return layout


def _error(dialog, error):
    QMessageBox.warning(dialog, "입력 확인", str(error))


class SegmentDialog(QDialog):
    def __init__(self, xml, segment, parent, project_crs=None):
        super().__init__(parent)
        self.project_crs = project_crs
        self.setWindowTitle("본선 구간")
        self.resize(570, 360)
        self.xml = xml
        self.original = segment.copy()
        self.segment = None
        self.alignments = {}
        for node in xml.root.findall("./Alignments/Alignment"):
            name = node.get("name")
            if name:
                self.alignments[name] = [part.get("name") for part in node.findall("./Profile/ProfAlign")]

        self.name = QLineEdit(segment.get("name", ""))
        self.alignment = QComboBox()
        self.alignment.addItems(self.alignments)
        self.profile = QComboBox()
        self.start = QLineEdit()
        self.end = QLineEdit()
        self.datum = QComboBox()
        self.datum.addItems(["FL", "RL"])
        self.datum.setCurrentText(segment.get("datum", "FL"))
        self.section = QLineEdit(segment.get("section", ""))
        browse = QPushButton("찾기")
        browse.clicked.connect(self._browse_section)
        self.snapshot = QSpinBox()
        self.snapshot.setRange(0, 2_147_483_647)
        self.snapshot.setValue(segment.get("snapshot_index", 0))
        self.hint = QLabel()
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)

        form = QFormLayout(self)
        form.addRow("이름", self.name)
        form.addRow("평면선형", self.alignment)
        form.addRow("종단선형", self.profile)
        inspect = QPushButton("선형 검토 및 구간 지정")
        inspect.clicked.connect(self._inspect)
        form.addRow(inspect)
        form.addRow("시작 측점 (m)", self.start)
        form.addRow("종료 측점 (m)", self.end)
        form.addRow(self.hint)
        form.addRow("기준 표고", self.datum)
        if "sections" in segment:
            form.addRow("단면", QLabel(f"기존 단면 전이 설정 {len(segment['sections'])}개"))
        else:
            form.addRow("단면 JSON", _file_picker(self.section, browse))
            form.addRow("스냅샷 번호 (0부터)", self.snapshot)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        if "alignment" in segment:
            self.alignment.setCurrentIndex(self.alignment.findText(segment["alignment"]))
        self._load_profiles(segment.get("profile"))
        if segment:
            self.start.setText(str(segment["start_station"]))
            self.end.setText(str(segment["end_station"]))
        self.alignment.currentIndexChanged.connect(self._alignment_changed)
        self.profile.currentIndexChanged.connect(self._default_stations)

    def _inspect(self):
        dialog = AlignmentDialog(self, self.project_crs)
        if dialog.exec():
            name, profile = dialog.selection
            self.alignment.setCurrentText(name)
            self._load_profiles(profile)
            self.start.setText(dialog.start.text())
            self.end.setText(dialog.end.text())

    def _alignment_changed(self):
        self._load_profiles()

    def _load_profiles(self, selected=None):
        self.profile.blockSignals(True)
        self.profile.clear()
        profiles = self.alignments.get(self.alignment.currentText(), [])
        for name in profiles:
            if name is not None or len(profiles) == 1:
                self.profile.addItem(name or "기본 종단선형", name)
        if selected is not None:
            self.profile.setCurrentIndex(self.profile.findData(selected))
        self.profile.blockSignals(False)
        self._default_stations()

    def _station_range(self):
        if self.profile.currentIndex() < 0:
            raise ValueError("LandXML 종단선형을 선택하세요.")
        axis = self.xml.alignment(self.alignment.currentText(), self.profile.currentData())
        return max(axis.limits[0], axis.profile.stations[0]), min(axis.limits[-1], axis.profile.stations[-1])

    def _default_stations(self):
        try:
            start, end = self._station_range()
        except (ValueError, KeyError, TypeError) as exc:
            self.hint.setText(str(exc))
            return
        self.hint.setText(f"입력 가능한 연속 측점  {start:.3f} – {end:.3f} m")
        self.start.setText(str(start))
        self.end.setText(str(end))

    def _browse_section(self):
        folder = str(Path(self.section.text()).parent) if self.section.text() else str(Path.cwd())
        file, _ = QFileDialog.getOpenFileName(self, "단면 JSON 열기", folder, "단면 JSON (*.json)")
        if file:
            self.section.setText(file)
            self.snapshot.setValue(0)

    def _apply(self):
        try:
            name = self.name.text().strip()
            if not name:
                raise ValueError("본선 구간 이름을 입력하세요.")
            low, high = self._station_range()
            start, end = float(self.start.text()), float(self.end.text())
            if not (all(map(isfinite, (start, end))) and low <= start < end <= high and end - start > 1e-7):
                raise ValueError(f"시작·종료 측점을 {low:.3f} – {high:.3f} m 안에 입력하세요.")
            segment = {**self.original, "name": name, "alignment": self.alignment.currentText(),
                       "start_station": start, "end_station": end, "datum": self.datum.currentText()}
            profile = self.profile.currentData()
            if profile is None:
                segment.pop("profile", None)
            else:
                segment["profile"] = profile
            if "sections" in segment:
                if any(not start <= float(entry["station"]) <= end for entry in segment["sections"]):
                    raise ValueError("단면 전이 측점이 본선 구간 안에 있어야 합니다.")
            else:
                if not self.section.text():
                    raise ValueError("단면 JSON을 선택하세요.")
                path = Path(self.section.text()).resolve()
                read_section(path, self.snapshot.value())
                segment.update(section=str(path), snapshot_index=self.snapshot.value())
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            _error(self, exc)
            return
        self.segment = segment
        self.accept()


class TerrainForm(QFormLayout):
    def __init__(self, editor, spec):
        super().__init__()
        self.editor = editor
        self.original = spec
        self.mode = QComboBox()
        self.mode.addItems(["사용 안 함", "선형 LandXML의 TIN", "별도 LandXML의 TIN", "DEM"])
        mode = 0 if not spec else 3 if spec["type"] == "dem" else 2 if spec.get("path") else 1
        self.mode.setCurrentIndex(mode)
        self.paths = {mode: spec.get("path", "")}
        self.path = QLineEdit()
        browse = QPushButton("찾기")
        browse.clicked.connect(self._browse)
        self.surface = QComboBox()
        self.crs = QLineEdit(str(spec.get("project_crs") or ""))
        self.crs.setPlaceholderText("비우면 LandXML에서 확인")
        self.distance = QLineEdit(str(spec.get("corridor_m", 50)))
        self.offset = QLineEdit(str(spec.get("vertical_offset_m", 0)))
        self.stride = QSpinBox()
        self.stride.setRange(1, 2147483647)
        self.stride.setValue(spec.get("dem_stride", 1))
        self.addRow("지형", self.mode)
        self.addRow("지형 파일", _file_picker(self.path, browse))
        self.addRow("Surface", self.surface)
        self.addRow("프로젝트 EPSG", self.crs)
        self.addRow("중심선 좌우 각 (m)", self.distance)
        self.addRow("표고 보정 (m)", self.offset)
        self.addRow("DEM 샘플 간격 (픽셀)", self.stride)
        self.mode.currentIndexChanged.connect(self._refresh)
        editor.landxml.textChanged.connect(self._alignment_changed)
        self._refresh()
        if mode in (1, 2) and spec.get("surface") is not None:
            self.surface.setCurrentIndex(self.surface.findData(spec["surface"]))

    def _alignment_changed(self):
        if self.mode.currentIndex() == 1:
            self._refresh()

    def _browse(self):
        mode = self.mode.currentIndex()
        filters = "DEM (*.tif *.tiff *.dem *.asc);;모든 파일 (*)" if mode == 3 else "LandXML (*.xml *.landxml)"
        file, _ = QFileDialog.getOpenFileName(self.editor, "지형 파일", self.path.text(), filters)
        if file:
            self.paths[mode] = file
            self._refresh()

    def _refresh(self):
        mode = self.mode.currentIndex()
        self.path.setText(self.paths.get(mode, ""))
        for row, visible in enumerate((mode >= 2, mode in (1, 2), mode > 0, mode > 0, mode > 0, mode == 3), 1):
            self.setRowVisible(row, visible)
        self.surface.clear()
        if mode not in (1, 2):
            return
        file = self.editor.landxml.text() if mode == 1 else self.path.text()
        if not file:
            return
        try:
            xml = LandXML(Path(file))
            for node in xml.root.findall("./Surfaces/Surface"):
                definition = node.find("Definition")
                if definition is not None and definition.get("surfType", "").upper() == "TIN":
                    self.surface.addItem(node.get("name", "(이름 없음)"), node.get("name"))
            if self.surface.count() != 1:
                self.surface.setCurrentIndex(-1)
        except (OSError, SyntaxError, ValueError) as exc:
            _error(self.editor, exc)

    def value(self):
        mode = self.mode.currentIndex()
        if not mode:
            return None
        spec = self.original.copy()
        for key in ("path", "surface", "dem_stride", "project_crs"):
            spec.pop(key, None)
        spec.update(type="dem" if mode == 3 else "landxml_surface",
                    corridor_m=float(self.distance.text()), vertical_offset_m=float(self.offset.text()))
        if self.crs.text().strip():
            spec["project_crs"] = self.crs.text().strip()
        if mode >= 2:
            if not Path(self.path.text()).is_file():
                raise ValueError("지형 파일을 선택하세요.")
            spec["path"] = self.path.text()
        if mode == 3:
            spec["dem_stride"] = self.stride.value()
        elif self.surface.currentIndex() < 0:
            raise ValueError("LandXML에서 사용할 TIN Surface를 선택하세요.")
        elif self.surface.currentData() is not None:
            spec["surface"] = self.surface.currentData()
        return spec


class ProjectEditor(QDialog):
    def __init__(self, project_path, parent):
        super().__init__(parent)
        self.setWindowTitle("프로젝트 편집" if project_path else "새 프로젝트")
        self.resize(820, 420)
        self.path = project_path
        self.saved_path = None
        self.draft = ProjectDraft(project_path)

        self.landxml = QLineEdit(self.draft.config.get("landxml", ""))
        browse = QPushButton("찾기")
        browse.clicked.connect(self._browse_landxml)
        source = QFormLayout()
        source.addRow("LandXML", _file_picker(self.landxml, browse))

        self.terrain = TerrainForm(self, self.draft.config.get("terrain") or {})
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(["본선 구간", "선형", "시작 측점 (m)", "종료 측점 (m)", "단면", "갱문 및 개착"])
        self.table.itemDoubleClicked.connect(self._edit_segment)

        actions = QHBoxLayout()
        for text, handler in (("구간 추가", self._add_segment), ("구간 편집", self._edit_segment),
                              ("구간 제거", self._remove_segment), ("단면 배치", self._sections),
                              ("갱문 및 개착 설정", self._earthworks),
                              ("부속 갱 및 수직구", self._auxiliaries), ("한계 및 철도시설물", self._rail)):
            button = QPushButton(text)
            button.clicked.connect(handler)
            actions.addWidget(button)
        actions.addStretch(1)

        self.footer = QLabel()
        self.footer.setTextFormat(Qt.TextFormat.PlainText)
        self.footer.setWordWrap(True)
        dialog_buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        save = dialog_buttons.addButton("저장 후 계산", QDialogButtonBox.ButtonRole.AcceptRole)
        save.clicked.connect(self._save)
        dialog_buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(source)
        layout.addLayout(self.terrain)
        layout.addWidget(self.table, 1)
        layout.addLayout(actions)
        summary = QHBoxLayout()
        summary.addWidget(self.footer, 1)
        obstacles = QPushButton("외부 지장물")
        obstacles.clicked.connect(self._obstacles)
        summary.addWidget(obstacles)
        layout.addLayout(summary)
        layout.addWidget(dialog_buttons)
        self._populate()

    def _populate(self, selected=0):
        self.table.clear()
        for segment in self.draft.tunnels:
            section = f"단면 {len(segment['sections'])}개" if "sections" in segment else Path(segment["section"]).name
            features = ["시점" if p["end"] == "start" else "종점"
                        for p in self.draft.config.get("portals", []) if p["tunnel"] == segment["name"]]
            if "cut_and_cover" in segment:
                features.append("개착")
            QTreeWidgetItem(self.table, [segment["name"], segment["alignment"], str(segment["start_station"]),
                                        str(segment["end_station"]), section, " · ".join(features)])
        self.table.setCurrentItem(self.table.topLevelItem(selected))
        for column in range(5):
            self.table.resizeColumnToContents(column)
        count = len(self.draft.config.get("auxiliaries", []))
        obstacles = len(self.draft.config.get("obstacles", []))
        self.footer.setText(f"본선 구간 {len(self.draft.tunnels)}개 · 부속 갱 및 수직구 {count}개 · 외부 지장물 {obstacles}개")

    def _obstacles(self):
        if ObstacleManager(self.draft, self).exec():
            self._populate(max(0, self.table.indexOfTopLevelItem(self.table.currentItem())))

    def _browse_landxml(self):
        folder = str(Path(self.landxml.text()).parent) if self.landxml.text() else str(Path.cwd())
        file, _ = QFileDialog.getOpenFileName(self, "LandXML 열기", folder, "LandXML (*.xml *.landxml)")
        if file:
            self.landxml.setText(file)

    def _xml(self):
        if not self.landxml.text():
            raise ValueError("LandXML 파일을 선택하세요.")
        return LandXML(Path(self.landxml.text()))

    def _add_segment(self):
        self._segment(None)

    def _edit_segment(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index >= 0:
            self._segment(index)

    def _segment(self, index):
        try:
            xml = self._xml()
            segment = {} if index is None else self.draft.tunnels[index]
            crs = self.terrain.crs.text().strip() if self.terrain.mode.currentIndex() else None
            dialog = SegmentDialog(xml, segment, self, crs or None)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.draft.save_tunnel(dialog.segment, index)
                self._populate(len(self.draft.tunnels) - 1 if index is None else index)
        except (OSError, ValueError, SyntaxError, KeyError, TypeError) as exc:
            _error(self, exc)

    def _sections(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index < 0:
            _error(self, "본선 구간을 먼저 선택하세요.")
            return
        dialog = SectionLayoutDialog(self.draft.tunnels[index], self)
        if dialog.exec():
            self.draft.save_tunnel(dialog.segment, index)
            self._populate(index)

    def _rail(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index < 0:
            _error(self, "본선 구간을 먼저 선택하세요.")
            return
        RailManager(self.draft, self.draft.tunnels[index], self).exec()

    def _auxiliaries(self):
        if not self.draft.tunnels:
            _error(self, "본선 구간을 먼저 추가하세요.")
            return
        index = max(0, self.table.indexOfTopLevelItem(self.table.currentItem()))
        try:
            host = self.draft.tunnels[index]["name"]
            if AuxiliaryManager(self.draft, self._xml(), host, self).exec():
                self._populate(index)
        except (OSError, ValueError, SyntaxError, KeyError, TypeError, IndexError) as exc:
            _error(self, exc)

    def _earthworks(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index < 0:
            _error(self, "본선 구간을 먼저 선택하세요.")
            return
        if EarthworksDialog(self.draft, index, self).exec():
            self._populate(index)

    def _remove_segment(self):
        index = self.table.indexOfTopLevelItem(self.table.currentItem())
        if index < 0:
            return
        try:
            self.draft.remove_tunnel(index)
            self._populate(max(0, index - 1))
        except ValueError as exc:
            _error(self, exc)

    def _destination(self):
        default = self.path or Path(self.landxml.text()).with_name("project.json")
        dialog = QFileDialog(self, "프로젝트 저장", str(default.parent), "프로젝트 JSON (*.json)")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix("json")
        dialog.selectFile(default.name)
        return Path(dialog.selectedFiles()[0]) if dialog.exec() else None

    def _save(self):
        try:
            xml = self._xml()
            if not self.draft.tunnels:
                raise ValueError("본선 구간을 하나 이상 추가하세요.")
            for segment in self.draft.tunnels:
                axis = xml.alignment(segment["alignment"], segment.get("profile"))
                start, end = float(segment["start_station"]), float(segment["end_station"])
                lower = max(axis.limits[0], axis.profile.stations[0])
                upper = min(axis.limits[-1], axis.profile.stations[-1])
                axis.validate_range(start, end)
                self.draft.check_earthworks(segment, lower, upper)
                if not lower <= start < end <= upper:
                    raise ValueError(f"{segment['name']} 구간의 측점을 확인하세요.")
            self.draft.check_rail(self.draft.config)
            self.draft.check_auxiliaries(self.draft.config.get("auxiliaries", []), xml)
            self.draft.set_terrain(self.terrain.value(), Path(self.landxml.text()), xml)
            path = self._destination()
            if path is None:
                return
            if path.suffix.lower() != ".json":
                raise ValueError("프로젝트 저장 경로에 .json 확장자를 사용하세요.")
            self.draft.config["landxml"] = str(Path(self.landxml.text()).resolve())
            self.draft.write(path)
            self.saved_path = path
        except (OSError, ValueError, SyntaxError, KeyError, TypeError, IndexError) as exc:
            _error(self, exc)
            return
        self.accept()
