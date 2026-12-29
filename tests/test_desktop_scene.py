from pathlib import Path

import numpy as np
import pytest

from rail_tunnel_modeler.cli import _project


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_scene_controls(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    pytest.importorskip("pyvistaqt")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from rail_tunnel_modeler.desktop_window import ReviewWindow

    app = QApplication.instance() or QApplication([])
    window = ReviewWindow(off_screen=True)
    try:
        project = _project(EXAMPLES / "terrain-tin.json")
        window._show_project(project)
        assert window.view_ready, window.details.toPlainText()
        window._update_actions()
        scene = window.scene
        actor = scene.objects["터널 외곽", "Main"][0]
        window._pick(actor)
        assert window.tabs.currentWidget() == scene
        assert "표고" in scene.info.text()
        scene.opacity.setValue(48)
        assert actor.GetProperty().GetOpacity() == pytest.approx(0.48)
        scene.tree.currentItem().setCheckState(0, Qt.CheckState.Unchecked)
        assert not actor.GetVisibility()
        scene._fit(scene.tree.currentItem())
        assert actor.GetVisibility()
        window.terrain_action.trigger()
        assert not any(a.GetVisibility() for a in window.terrain_actors)
        scene.set_terrain(True)
        assert window.terrain_action.isChecked()
        scene.pages.setCurrentIndex(1)
        panel = scene.profiles
        panel.resize(410, 500)
        assert not panel.grab().isNull()
        assert "outer" in panel.cross.lines and "inner" in panel.cross.lines
        assert "토피" in panel.summary.text()
        panel.jump(1041)
        assert panel.long.cursor == pytest.approx(1041)
        scene.pages.setCurrentIndex(0)
        scene.section()
        scene.station.setValue(1056)
        scene.section()
        assert window.plotter.camera.parallel_projection
        mapper = actor.GetMapper()
        assert mapper.GetNumberOfClippingPlanes() == 1
        plane = mapper.GetClippingPlanes().GetItem(0)
        center, _ = project.tunnels[0].alignment.at(1056)
        np.testing.assert_allclose(plane.GetOrigin(), center - project.report["model_origin_enz_m"])
        np.testing.assert_allclose(plane.GetNormal(), [1, 0, 0], atol=1e-8)
        for action in window.views:
            action.trigger()
            assert mapper.GetNumberOfClippingPlanes() == 0
        scene.section()
        window._reset_camera()
        assert not window.plotter.camera.parallel_projection
        assert mapper.GetNumberOfClippingPlanes() == 0
        scene.clear()
        window.plotter.clear()
        window._show_project(_project(EXAMPLES / "auxiliaries.json"))
        assert window.view_ready, window.details.toPlainText()
        scene.route.setCurrentIndex(4)
        scene.section()
        np.testing.assert_allclose(window.plotter.camera.direction, [0, 0, -1])
        scene.move_to()
        assert not window.plotter.camera.parallel_projection
    finally:
        window.close()
        app.processEvents()
