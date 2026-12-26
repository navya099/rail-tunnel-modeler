import json
from pathlib import Path

import pytest

from rail_tunnel_modeler.cli import _project
from rail_tunnel_modeler.desktop_project import ProjectDraft


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_save_as_keeps_sections_and_terrain_resolvable(tmp_path):
    draft = ProjectDraft(EXAMPLES / "portals.json")
    segment = {**draft.tunnels[0], "name": "Renamed tunnel"}
    draft.save_tunnel(segment, 0)

    target = tmp_path / "copy.json"
    draft.write(target)
    data = json.loads(target.read_text(encoding="utf-8"))
    assert (tmp_path / data["terrain"]["path"]).resolve() == EXAMPLES / "terrain-tin.xml"
    assert (tmp_path / data["tunnels"][0]["section"]).resolve() == EXAMPLES / "natm.json"
    assert all(portal["tunnel"] == "Renamed tunnel" for portal in data["portals"])
    assert len(_project(target).portals) == 2


def test_save_as_preserves_section_transitions(tmp_path):
    draft = ProjectDraft(EXAMPLES / "section-transition.json")
    target = tmp_path / "copy.json"
    draft.write(target)
    loaded = ProjectDraft(target)
    assert loaded.config == draft.config


def test_single_segment_project_can_be_saved_and_modeled(tmp_path):
    draft = ProjectDraft()
    draft.config["landxml"] = str(EXAMPLES / "crossing.xml")
    draft.save_tunnel(dict(name="Test", alignment="Lower", profile="Design", datum="FL",
                           start_station=1030, end_station=1040, section=str(EXAMPLES / "natm.json")))
    target = tmp_path / "single.json"
    draft.write(target)
    result = _project(target)
    assert len(result.tunnels) == 1
    assert result.report["result"] == "not_checked"


def test_draft_blocks_dangling_references_and_input_overwrite():
    draft = ProjectDraft(EXAMPLES / "portals.json")
    with pytest.raises(ValueError, match="연결된"):
        draft.remove_tunnel(0)
    with pytest.raises(ValueError, match="입력 파일"):
        draft.write(EXAMPLES / "natm.json")


@pytest.mark.parametrize("example", ["portals.json", "cut-and-cover.json"])
def test_cannot_remove_required_terrain(example):
    draft = ProjectDraft(EXAMPLES / example)
    with pytest.raises(ValueError, match="지형"):
        draft.set_terrain(None, None, None)
    assert draft.config["terrain"]


def test_terrain_form_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication, QFileDialog
    from rail_tunnel_modeler.desktop_editor import ProjectEditor

    app = QApplication.instance() or QApplication([])
    editor = ProjectEditor(EXAMPLES / "terrain-tin.json", None)
    form = editor.terrain
    assert form.value()["surface"] == "Existing ground"
    form.distance.setText("-1")
    with pytest.raises(ValueError, match="corridor"):
        editor.draft.set_terrain(form.value(), Path(editor.landxml.text()), editor._xml())
    form.distance.setText("20")
    form.mode.setCurrentIndex(3)
    dem = tmp_path / "ground.tif"
    dem.touch()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(dem), ""))
    form._browse()
    form.stride.setValue(4)
    assert "surface" not in form.value()
    assert form.value()["dem_stride"] == 4
    form.mode.setCurrentIndex(2)
    assert "dem_stride" not in form.value()
    target = tmp_path / "saved.json"
    monkeypatch.setattr(editor, "_destination", lambda: target)
    editor._save()
    assert _project(target).terrain is not None
    reopened = ProjectEditor(target, None)
    assert reopened.terrain.value() == form.value()
    reopened.terrain.mode.setCurrentIndex(0)
    reopened.draft.set_terrain(reopened.terrain.value(), None, None)
    assert "terrain" not in reopened.draft.config
    reopened.close()
    app.processEvents()
