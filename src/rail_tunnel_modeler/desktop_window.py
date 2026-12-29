"""Native project, report and 3D review window."""

from concurrent.futures import CancelledError
from functools import partial
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QKeySequence
from PySide6.QtWidgets import (QFileDialog, QHeaderView, QLabel, QMainWindow, QPlainTextEdit,
                               QProgressBar, QSplitter, QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from pyvistaqt import QtInteractor

from .cli import _project, _write_glb, _write_report
from .deliverables import write_dxf, write_excel
from .desktop_editor import ProjectEditor
from .desktop_report import ISSUE_STATUSES, STATUS_LABELS, review_rows
from .desktop_scene import ScenePanel
from .viewer import populate_scene


class ReviewTask(QThread):
    completed = Signal(object)
    failed = Signal(str)
    progress = Signal(int, str)
    cancelled = Signal()

    def __init__(self, operation, parent, computing=False):
        super().__init__(parent)
        self.operation = operation
        self.computing = computing

    def run(self):
        try:
            if self.computing:
                result = self.operation(progress=self.progress.emit, cancelled=self.isInterruptionRequested)
            else:
                result = self.operation()
            self.completed.emit(result)
        except CancelledError:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)


class ReviewWindow(QMainWindow):
    def __init__(self, max_step=2.0, *, off_screen=None):
        super().__init__()
        self.setWindowTitle("Rail Tunnel Modeler · 지맥")
        self.resize(1320, 830)
        self.setMinimumSize(780, 540)
        self.max_step = max_step
        self.project_path = None
        self.project = None
        self.task = None
        self.pending_close = False
        self.model_cache = {}
        self.terrain_actors = []
        self.view_ready = False
        self.rows = []
        self.marker = None

        toolbar = QToolBar("프로젝트", self)
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(toolbar)
        self.new_action = self._action(toolbar, "새 프로젝트", self._new_project, QKeySequence.StandardKey.New)
        self.open_action = self._action(toolbar, "프로젝트 열기", self._choose_project, QKeySequence.StandardKey.Open)
        self.edit_action = self._action(toolbar, "프로젝트 편집", self._edit_project)
        self.reload_action = self._action(toolbar, "다시 계산", self._reload, "Ctrl+R")
        toolbar.addSeparator()
        self.cancel_action = self._action(toolbar, "계산 취소", self._cancel)
        self.report_action = self._action(toolbar, "JSON 저장", self._save_report)
        self.glb_action = self._action(toolbar, "GLB 저장", self._save_glb)
        self.exports = self.menuBar().addMenu("설계 결과 내보내기")
        self._action(self.exports, "Excel 검토표·수량", self._excel)
        self._action(self.exports, "DXF 전체 평면도", partial(self._dxf, "plan"))
        self.profile_action = self._action(self.exports, "DXF 선택 터널 종단면도", partial(self._dxf, "profile"))
        self.section_action = self._action(self.exports, "DXF 선택 측점 횡단면도", partial(self._dxf, "section"))
        toolbar.addSeparator()
        self.terrain_action = self._action(toolbar, "지형 표시", self._terrain_visible)
        self.terrain_action.setCheckable(True)
        self.terrain_action.setShortcut("T")
        self.reset_action = self._action(toolbar, "전체 보기", self._reset_camera)

        self.views = [self._action(toolbar, label, partial(self._view, method))
                      for label, method in (("평면", "view_xy"), ("정면", "view_xz"), ("측면", "view_yz"),
                                            ("등각", "view_isometric"))]

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        self.setCentralWidget(splitter)

        reports = QWidget()
        layout = QVBoxLayout(reports)
        layout.setContentsMargins(12, 12, 12, 12)
        self.title = QLabel("프로젝트 JSON을 열어 검토를 시작하세요.")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["검토 항목", "판정", "결과"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(self._select_row)
        self.tree.itemActivated.connect(self._focus_row)
        self.tabs = QTabWidget()
        review = QWidget()
        review_layout = QVBoxLayout(review)
        review_layout.setContentsMargins(0, 0, 0, 0)
        review_layout.addWidget(self.tree, 1)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlaceholderText("항목을 선택하면 측점과 좌표를 확인할 수 있습니다.")
        self.details.setMaximumHeight(155)
        review_layout.addWidget(self.details)
        self.tabs.addTab(review, "검토 결과")
        self.scene = ScenePanel(self)
        self.tabs.addTab(self.scene, "객체 · 측점")
        layout.addWidget(self.tabs)
        splitter.addWidget(reports)

        self.plotter = QtInteractor(splitter, off_screen=off_screen, auto_update=False)
        self.plotter.set_background("#18242d")
        if self.plotter.iren is not None:
            self.plotter.enable_mesh_picking(callback=self._pick, use_actor=True, show=False,
                                              show_message=False, left_clicking=False)
        splitter.addWidget(self.plotter)
        splitter.setSizes([465, 855])
        splitter.setStretchFactor(1, 1)
        self.progress = QProgressBar()
        self.progress.setFixedWidth(180)
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().showMessage("준비")
        self._update_actions()

    def _action(self, toolbar, label, handler, shortcut=None):
        action = QAction(label, self)
        action.triggered.connect(handler)
        if shortcut:
            action.setShortcut(shortcut)
        toolbar.addAction(action)
        return action

    def _update_actions(self):
        idle = self.task is None
        computing = not idle and self.task.computing
        self.cancel_action.setVisible(computing)
        self.cancel_action.setEnabled(computing)
        self.progress.setVisible(computing)
        loaded = idle and self.project is not None
        self.open_action.setEnabled(idle)
        self.new_action.setEnabled(idle)
        self.edit_action.setEnabled(idle and self.project_path is not None)
        self.reload_action.setEnabled(idle and self.project_path is not None)
        for action in (self.report_action, self.glb_action):
            action.setEnabled(loaded)
        for action in self.views:
            action.setEnabled(loaded and self.view_ready)
        self.exports.setEnabled(loaded)
        self.profile_action.setEnabled(loaded and self.view_ready)
        self.section_action.setEnabled(loaded and self.view_ready)
        self.reset_action.setEnabled(loaded and self.view_ready)
        self.terrain_action.setEnabled(loaded and bool(self.terrain_actors))

    def _cancel(self):
        if self.task and self.task.computing:
            self.task.requestInterruption()
            self.cancel_action.setEnabled(False)
            self.statusBar().showMessage("계산 취소 중…")

    def _cancelled(self):
        self.statusBar().showMessage("계산 취소됨 · 다시 계산으로 재시도할 수 있습니다.")

    def _progress(self, percent, message):
        if self.task and not self.task.isInterruptionRequested():
            self.progress.setValue(percent)
            self.statusBar().showMessage(message)

    def _start(self, message, operation, on_success, *, computing=False):
        self.statusBar().showMessage(message)
        task = ReviewTask(operation, self, computing)
        self.progress.setValue(0)
        task.progress.connect(self._progress)
        task.cancelled.connect(self._cancelled)
        task.completed.connect(on_success)
        task.failed.connect(self._failed)
        task.finished.connect(self._finished)
        self.task = task
        self._update_actions()
        task.start()

    def _finished(self):
        self.task.deleteLater()
        self.task = None
        self._update_actions()
        if self.pending_close:
            QTimer.singleShot(0, self.close)

    def _failed(self, message):
        self.statusBar().showMessage("작업 실패")
        self.tabs.setCurrentIndex(0)
        self.details.setPlainText(message)

    def _choose_project(self):
        folder = str(self.project_path.parent) if self.project_path else str(Path.cwd())
        name, _ = QFileDialog.getOpenFileName(self, "프로젝트 열기", folder, "프로젝트 JSON (*.json)")
        if name:
            self.open_project(Path(name))

    def _reload(self):
        if self.project_path is not None:
            self.open_project(self.project_path)

    def _new_project(self):
        self._edit_inputs(None)

    def _edit_project(self):
        self._edit_inputs(self.project_path)

    def _edit_inputs(self, path):
        try:
            editor = ProjectEditor(path, self)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            self._failed(str(exc))
            return
        if editor.exec():
            self.open_project(editor.saved_path)

    def open_project(self, path):
        if self.task is not None:
            return
        if self.project_path != path.resolve():
            self.model_cache.clear()
        self.project_path = path.resolve()
        self.project = None
        self.tree.clear()
        self.details.clear()
        self.terrain_actors = []
        self.view_ready = False
        self.rows = []
        self.marker = None
        self.scene.clear()
        self.tabs.setCurrentIndex(0)
        self.plotter.disable_parallel_projection()
        self.plotter.clear()
        self.title.setText(self.project_path.name)
        self.title.setToolTip(str(self.project_path))
        self._start("모델 생성 및 간섭 검토 중…",
                    partial(_project, self.project_path, max_step=self.max_step, cache=self.model_cache),
                    self._show_project, computing=True)

    def _show_project(self, project):
        self.project = project
        self.rows = review_rows(project.report)
        groups = {}
        for index, row in enumerate(self.rows):
            if row.group not in groups:
                groups[row.group] = QTreeWidgetItem(self.tree, [row.group])
            item = QTreeWidgetItem(groups[row.group], [row.name, STATUS_LABELS[row.status], row.value])
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            item.setToolTip(0, row.name)
            if row.status in ISSUE_STATUSES:
                item.setForeground(1, QBrush(QColor("#bd342e")))
        self.tree.expandAll()
        concerns = sum(row.status in ISSUE_STATUSES for row in self.rows)
        self.statusBar().showMessage(f"검토 {len(self.rows)}건 · 확인 필요 {concerns}건")
        try:
            self.terrain_actors = populate_scene(self.plotter, project, overlay=False, objects=self.scene.objects)
            self.scene.populate()
            self.plotter.reset_camera()
        except Exception as exc:
            self.terrain_actors = []
            self._failed(f"3D 표시 오류\n{exc}")
        else:
            self.view_ready = True
        self.terrain_action.setChecked(bool(self.terrain_actors))

    def _row(self, item):
        index = None if item is None else item.data(0, Qt.ItemDataRole.UserRole)
        return None if index is None else self.rows[index]

    def _select_row(self, item, _previous):
        row = self._row(item)
        self.details.setPlainText(row.details if row else "")

    def _focus_row(self, item, _column=0):
        row = self._row(item)
        if not self.view_ready or row is None or row.point is None:
            return
        self.scene.unclip()
        point = np.asarray(row.point) - self.project.report["model_origin_enz_m"]
        camera = self.plotter.camera
        direction = np.asarray(camera.position) - camera.focal_point
        if self.marker is not None:
            self.plotter.remove_actor(self.marker, reset_camera=False, render=False)
        self.marker = self.plotter.add_points(point.reshape(1, 3), color="#ffcf67", point_size=19,
                                              render_points_as_spheres=True, reset_camera=False)
        camera.focal_point = tuple(point)
        camera.position = tuple(point + direction)
        self.plotter.reset_camera_clipping_range()
        self.plotter.render()

    def _pick(self, actor):
        for key, actors in self.scene.objects.items():
            if any(a is actor for a in actors):
                self.tabs.setCurrentWidget(self.scene)
                self.scene.pages.setCurrentIndex(0)
                self.scene.tree.setCurrentItem(self.scene.items[key])
                return

    def _terrain_visible(self, visible):
        self.scene.set_terrain(visible)

    def _view(self, method, checked=False):
        self.scene.unclip()
        if method != "view_isometric":
            self.plotter.enable_parallel_projection()
        getattr(self.plotter, method)()

    def _reset_camera(self):
        self.scene.unclip()
        self.plotter.reset_camera()

    def _save_report(self):
        self._save("JSON 보고서 저장", "JSON 보고서 (*.json)", ".json", _write_report, "-report")

    def _excel(self):
        self._save("Excel 검토표·수량", "Excel (*.xlsx)", ".xlsx", write_excel, "-review")

    def _dxf(self, view, checked=False):
        name, station = None, None
        title = "DXF 전체 평면도"
        suffix = f"-{view}"
        if view != "plan":
            index = self.scene.route.currentIndex()
            tunnel = self.project.tunnels[index]
            name = tunnel.name
            suffix += f"-{index+1}"
            title = f"DXF 종단면도 · {name}"
            if view == "section":
                station = float(np.clip(self.scene.station.value(), tunnel.stations[0], tunnel.stations[-1]))
                title = f"DXF 횡단면도 · {name} · {station:.4f} m"
                suffix += f"-{station:.4f}"
        writer = partial(write_dxf, view=view, tunnel=name, station=station)
        self._save(title, "DXF (*.dxf)", ".dxf", writer, suffix)

    def _save_glb(self):
        self._save("GLB 모델 저장", "GLB 모델 (*.glb)", ".glb", _write_glb)

    def _save(self, title, file_filter, suffix, write, stem_suffix=""):
        if self.project is None or self.task is not None:
            return
        root = next((folder for folder in self.project_path.parents if (folder / ".git").exists()),
                    self.project_path.parent)
        folder = root / "outputs"
        try:
            folder.mkdir(exist_ok=True)
        except OSError:
            folder = self.project_path.parent
        start = folder / (self.project_path.stem + stem_suffix + suffix)
        name, _ = QFileDialog.getSaveFileName(self, title, str(start), file_filter)
        if not name:
            return
        path = Path(name)
        if not path.suffix:
            path = path.with_suffix(suffix)
        self._start("파일 저장 중…", partial(write, path, self.project), self._saved)

    def _saved(self, _):
        self.statusBar().showMessage("저장 완료")

    def closeEvent(self, event):
        if self.task is not None:
            self.pending_close = True
            self._cancel()
            self.statusBar().showMessage("작업이 끝나면 창을 닫습니다.")
            event.ignore()
            return
        self.plotter.close()
        super().closeEvent(event)
