"""Visibility, object inspection and station navigation for the desktop scene."""

import numpy as np
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton,
                               QSlider, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)
from vtkmodules.vtkCommonDataModel import vtkPlane

from .desktop_profiles import ProfilePanel
from .landxml import Alignment


def station_frame(tunnel, station, origin):
    axis = tunnel.alignment
    if isinstance(axis, Alignment):
        center, angle = axis.at(station, from_left=station == tunnel.stations[-1])
    else:
        center, angle = axis.at(station)
    if tunnel.vertical:
        return center - origin, np.array([0., 0., -1.]), (0, 1, 0)
    return center - origin, np.array([np.cos(angle), np.sin(angle), 0.]), (0, 0, 1)


class ScenePanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.objects = {}
        self.items = {}
        main = QVBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        self.pages = QTabWidget()
        main.addWidget(self.pages, 1)
        objects = QWidget()
        self.pages.addTab(objects, "객체")
        self.profiles = ProfilePanel(self)
        self.pages.addTab(self.profiles, "종·횡단면")
        layout = QVBoxLayout(objects)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["객체", "형상 수"])
        self.tree.currentItemChanged.connect(self._describe)
        self.tree.itemChanged.connect(self._visibility)
        self.tree.itemDoubleClicked.connect(self._fit)
        layout.addWidget(self.tree)
        row = QHBoxLayout()
        row.addWidget(QLabel("불투명도"))
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.valueChanged.connect(self._opacity)
        self.percent = QLabel()
        row.addWidget(self.opacity)
        row.addWidget(self.percent)
        layout.addLayout(row)
        self.info = QLabel()
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.info)
        self.route = QComboBox()
        self.route.currentIndexChanged.connect(self._range)
        main.addWidget(self.route)
        row = QHBoxLayout()
        self.station = QDoubleSpinBox()
        self.station.setDecimals(4)
        self.station.setSuffix(" m")
        row.addWidget(QLabel("연속 측점"))
        row.addWidget(self.station)
        for title, handler in (("이동", self.move_to), ("단면 절단", self.section), ("절단 해제", self.unclip)):
            button = QPushButton(title)
            button.clicked.connect(handler)
            row.addWidget(button)
        main.addLayout(row)
        self.pages.currentChanged.connect(self._refresh_profile)
        self.station.setKeyboardTracking(False)
        self.station.valueChanged.connect(self._refresh_profile)
        self.clear()

    @property
    def plotter(self):
        return self.window.plotter

    def clear(self):
        self.setEnabled(False)
        self.pages.setCurrentIndex(0)
        self.profiles.clear()
        self.tree.clear()
        self.route.clear()
        self.objects.clear()
        self.items.clear()
        self.info.clear()
        self.opacity.setEnabled(False)
        self.percent.clear()

    def populate(self):
        groups = {}
        with QSignalBlocker(self.tree):
            for (group, name), actors in self.objects.items():
                if group not in groups:
                    groups[group] = QTreeWidgetItem(self.tree, [group])
                item = QTreeWidgetItem(groups[group], [name, str(len(actors))])
                item.setCheckState(0, Qt.CheckState.Checked)
                item.setData(0, Qt.ItemDataRole.UserRole, (group, name))
                self.items[group, name] = item
        self.tree.expandAll()
        self.tree.resizeColumnToContents(0)
        for tunnel in self.window.project.tunnels:
            self.route.addItem(f"{tunnel.name}  ({tunnel.stations[0]:.3f} ~ {tunnel.stations[-1]:.3f} m)")
        self.setEnabled(True)

    def _actors(self, item):
        key = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        return self.objects[tuple(key)] if key else []

    def _visibility(self, item):
        visible = item.checkState(0) == Qt.CheckState.Checked
        for actor in self._actors(item):
            actor.SetVisibility(visible)
        if item.parent() and item.parent().text(0) == "지형":
            self.window.terrain_action.setChecked(visible)
        self.plotter.render()

    def set_terrain(self, visible):
        for (group, _), item in self.items.items():
            if group == "지형":
                item.setCheckState(0, Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)

    def _opacity(self, value):
        self.percent.setText(f"{value}%")
        for actor in self._actors(self.tree.currentItem()):
            actor.GetProperty().SetOpacity(value / 100)
        self.plotter.render()

    def _bounds(self, actors):
        bounds = np.array([a.GetBounds() for a in actors]).reshape(-1, 3, 2)
        return bounds[:, :, 0].min(axis=0), bounds[:, :, 1].max(axis=0)

    def _describe(self, item):
        actors = self._actors(item)
        self.opacity.setEnabled(bool(actors))
        self.info.clear()
        self.percent.clear()
        if not actors:
            return
        value = round(actors[0].GetProperty().GetOpacity() * 100)
        with QSignalBlocker(self.opacity):
            self.opacity.setValue(value)
        self.percent.setText(f"{value}%")
        lower, upper = self._bounds(actors)
        origin = self.window.project.report["model_origin_enz_m"]
        self.info.setText("\n".join(f"{label}   {a:.3f} ~ {b:.3f} m"
                                    for label, a, b in zip(("동", "북", "표고"), lower + origin, upper + origin)))

    def _fit(self, item):
        actors = self._actors(item)
        if actors:
            self.unclip()
            item.setCheckState(0, Qt.CheckState.Checked)
            self.plotter.reset_camera(bounds=np.column_stack(self._bounds(actors)).ravel().tolist())

    def _range(self, index):
        if index >= 0:
            stations = self.window.project.tunnels[index].stations
            with QSignalBlocker(self.station):
                self.station.setRange(stations[0], stations[-1])
                self.station.setValue((stations[0] + stations[-1]) / 2)
            self._refresh_profile()

    def _refresh_profile(self):
        if self.pages.currentIndex() == 1 and self.route.currentIndex() >= 0:
            self.section()

    def unclip(self):
        for actors in self.objects.values():
            for actor in actors:
                actor.GetMapper().RemoveAllClippingPlanes()
        self.plotter.disable_parallel_projection()
        self.plotter.render()

    def move_to(self):
        self._navigate(False)

    def section(self):
        self._navigate(True)

    def _navigate(self, clip):
        project = self.window.project
        tunnel = project.tunnels[self.route.currentIndex()]
        station = np.clip(self.station.value(), tunnel.stations[0], tunnel.stations[-1])
        point, direction, up = station_frame(tunnel, station, project.report["model_origin_enz_m"])
        if self.pages.currentIndex() == 1:
            panel = self.profiles
            if panel.data is None or panel.data.tunnel is not tunnel:
                panel.load(project, tunnel)
            panel.draw(station, point, direction)
        self.unclip()
        if self.window.marker is not None:
            self.plotter.remove_actor(self.window.marker, reset_camera=False, render=False)
            self.window.marker = None
        if clip:
            plane = vtkPlane()
            plane.SetOrigin(point)
            plane.SetNormal(direction)
            for actors in self.objects.values():
                for actor in actors:
                    actor.GetMapper().AddClippingPlane(plane)
            self.plotter.enable_parallel_projection()
            self.plotter.camera.parallel_scale = 15
            position = point - 60 * direction
        else:
            position = point + np.array([30., -30., 25.])
            up = (0, 0, 1)
        self.plotter.camera_position = [tuple(position), tuple(point), up]
        self.plotter.reset_camera_clipping_range()
        self.plotter.render()
        displayed = tunnel.alignment.displayed_station(station)
        self.window.statusBar().showMessage(f"{tunnel.name} · 연속 측점 {station:.3f} m · 표기 측점 {displayed:.3f} m")
