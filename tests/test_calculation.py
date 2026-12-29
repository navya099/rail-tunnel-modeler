from concurrent.futures import CancelledError
from pathlib import Path

import numpy as np
import pytest

from rail_tunnel_modeler.cli import _project
from rail_tunnel_modeler.desktop_project import ProjectDraft


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_selective_mesh_reuse(tmp_path):
    draft = ProjectDraft(EXAMPLES / "section-transition.json")
    path = tmp_path / "model.json"
    draft.write(path)
    cache = {}
    first = _project(path, cache=cache)
    draft.tunnels[0]["sections"][0]["station"] += 1
    draft.write(path)
    second = _project(path, cache=cache)
    assert second.tunnels[0].outer is not first.tunnels[0].outer
    assert second.tunnels[1].outer is first.tunnels[1].outer
    assert second.tunnels[1].alignment is not first.tunnels[1].alignment
    assert second.report == _project(path).report
    third = _project(path, cache=cache, max_step=4)
    assert all(t.outer is not s.outer for t, s in zip(third.tunnels, second.tunnels))


def test_clearance_recomputed_and_cancel_is_atomic():
    path = EXAMPLES / "obstacles.json"
    cache = {}
    first = _project(path, cache=cache)
    old = cache["Main"]
    stages = []
    with pytest.raises(CancelledError):
        _project(path, cache=cache, max_step=1, progress=lambda n, msg: stages.append(n),
                 cancelled=lambda: bool(stages) and stages[-1] >= 55)
    assert cache["Main"] is old
    assert stages == sorted(stages) and 100 not in stages
    stages.clear()
    result = _project(path, cache=cache, progress=lambda n, msg: stages.append(n))
    assert stages[0] == 0 and stages[-1] == 100
    assert first.tunnels[0].outer is result.tunnels[0].outer
    assert first.report == result.report


def test_terrain_batches_keep_geometry():
    pytest.importorskip("pyvista")
    from rail_tunnel_modeler.viewer import _terrain_batches
    tile = _project(EXAMPLES / "terrain-tin.json").terrain.tiles[0]
    shifted = tile.copy().apply_translation([50, 0, 0])
    tiles = [tile, shifted, tile]
    batches = list(_terrain_batches(tiles, limit=2 * len(tile.faces)))
    assert len(batches) == 2
    triangles = np.concatenate([b.points[b.regular_faces] for b in batches])
    np.testing.assert_allclose(triangles, np.concatenate([t.triangles for t in tiles]))


def test_desktop_cancel_and_retry(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    pytest.importorskip("pyvistaqt")
    from threading import Event
    from PySide6.QtWidgets import QApplication
    from rail_tunnel_modeler.desktop_window import ReviewWindow

    app = QApplication.instance() or QApplication([])
    window = ReviewWindow(off_screen=True)
    ready, resume = Event(), Event()
    received = []

    def operation(progress, cancelled):
        progress(25, "test")
        ready.set()
        resume.wait(5)
        return _project(EXAMPLES / "obstacles.json", progress=progress, cancelled=cancelled)

    try:
        window._start("test", operation, received.append, computing=True)
        assert ready.wait(5)
        app.processEvents()
        assert window.progress.value() == 25
        window.cancel_action.trigger()
        resume.set()
        assert window.task.wait(10000)
        app.processEvents()
        assert not received and window.task is None
        assert "취소" in window.statusBar().currentMessage()
        assert not window.cancel_action.isVisible()
        window._start("test", operation, received.append, computing=True)
        assert window.task.wait(10000)
        app.processEvents()
        assert len(received) == 1 and window.progress.value() == 100
    finally:
        resume.set()
        window.close()
