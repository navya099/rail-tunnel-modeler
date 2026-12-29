from pathlib import Path

import pytest

from rail_tunnel_modeler.cli import _project
from rail_tunnel_modeler.desktop_project import ProjectDraft
from rail_tunnel_modeler.section_layout import assignments, with_assignments


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_custom_boundary_round_trip():
    segment = {"start_station": 10, "section": "a.json", "snapshot_index": 1,
               "outer_boundary": [[1, 0], [3, 2], [0, 4]], "name": "Test"}
    entries = assignments(segment)
    transition = with_assignments(segment, [*entries, dict(entries[0], station=20)])
    assert "outer_boundary" not in transition
    assert with_assignments(transition, assignments(transition)[:1]) == segment


def test_layout_editor(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from rail_tunnel_modeler.desktop_sections import AssignmentDialog, SectionLayoutDialog

    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args[-1]))
    draft = ProjectDraft(EXAMPLES / "section-transition.json")
    draft.remove_tunnel(1)
    segment = draft.tunnels[0]
    single = with_assignments(segment, [dict(segment["sections"][0], station=1010.)])
    dialog = SectionLayoutDialog(single, None)
    end = AssignmentDialog(dialog, 0, duplicate=True)
    assert end.path.text() == str(EXAMPLES / "multi-arch.json")
    end.snapshot.setValue(1)
    end.station.setText("1010")
    end.accept()
    assert "이미" in errors.pop()
    end.station.setText("1073")
    end.accept()
    start = AssignmentDialog(dialog, 0)
    start.station.setText("1031")
    start.accept()
    dialog.station.setValue(1052)
    assert "28.400" in dialog.message.text()
    assert not dialog.grab().isNull()
    dialog.accept()
    assert not errors
    draft.save_tunnel(dialog.segment, 0)
    target = tmp_path / "copy.json"
    draft.write(target)
    project = _project(target)
    spans = project.tunnels[0].section_intervals
    assert [(a, b, change) for a, b, _, change in spans] == [
        (1010, 1031, False), (1031, 1073, True), (1073, 1090, False)]
    assert "#1" in spans[1][2]
    from types import SimpleNamespace
    from PySide6.QtWidgets import QDoubleSpinBox
    from rail_tunnel_modeler.desktop_profiles import ProfilePanel

    station = QDoubleSpinBox()
    station.setRange(1010, 1090)
    panel = ProfilePanel(SimpleNamespace(station=station, section=lambda: None))
    panel.load(project, project.tunnels[0])
    assert panel.layout_ranges.count() == 3
    panel.goto_interval(1)
    assert station.value() == 1052
    assert not panel.long.grab().isNull()
    reopened = SectionLayoutDialog(ProjectDraft(target).tunnels[0], None)
    incompatible = AssignmentDialog(reopened, 1)
    incompatible.snapshot.setValue(2)
    incompatible.accept()
    reopened.accept()
    assert "compartments" in errors.pop()
    reopened._remove()
    reopened.reject()
    assert len(draft.tunnels[0]["sections"]) == 2
    app.processEvents()


def test_box_only(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from rail_tunnel_modeler.desktop_sections import SectionLayoutDialog

    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args[-1]))
    segment = ProjectDraft(EXAMPLES / "cut-and-cover.json").tunnels[0]
    dialog = SectionLayoutDialog(segment, None)
    dialog.entries[0]["section"] = str(EXAMPLES / "natm.json")
    dialog.accept()
    assert "Box" in errors.pop()
    assert segment["section"].endswith("box.json")
    app.processEvents()
