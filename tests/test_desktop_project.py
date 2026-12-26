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


def test_earthworks_validation():
    draft = ProjectDraft(EXAMPLES / "portals.json")
    portals = draft.config["portals"]
    with pytest.raises(ValueError, match="중복"):
        draft.set_earthworks(0, [portals[0], portals[0]], None)
    with pytest.raises(ValueError, match="Box"):
        draft.set_earthworks(0, [], {})
    assert draft.config["portals"] == portals
    with pytest.raises(ValueError, match="접근부"):
        draft.check_earthworks(draft.tunnels[0], 1020, 1100)


@pytest.mark.parametrize("example", ["portals.json", "cut-and-cover.json"])
def test_earthworks_dialog(tmp_path, monkeypatch, example):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication
    from rail_tunnel_modeler.desktop_editor import ProjectEditor, EarthworksDialog

    app = QApplication.instance() or QApplication([])
    editor = ProjectEditor(EXAMPLES / example, None)
    dialog = EarthworksDialog(editor.draft, 0, editor)
    box = example == "cut-and-cover.json"
    cut = dialog.box if box else dialog.portals[0].cut
    assert cut.isChecked()
    cut.benches.setText("6/1, 5/1")
    with pytest.raises(ValueError, match="소단"):
        cut.value()
    cut.benches.setText("4/1, 8/1.2")
    cut.form.fields["left"][0].setText("0.6")
    dialog.accept()
    target = tmp_path / example
    monkeypatch.setattr(editor, "_destination", lambda: target)
    editor._save()
    model = _project(target)
    assert len(model.cut_and_cover) == int(box)
    assert len(model.portals) == (0 if box else 2)
    draft = ProjectDraft(target)
    reopened = EarthworksDialog(draft, 0, editor)
    value = (reopened.box if box else reopened.portals[0].cut).value()
    assert value["slope_hv"]["left"] == 0.6
    assert len(value["benches"]) == 2
    reopened.box.setChecked(False)
    for page in reopened.portals:
        page.setChecked(False)
    reopened.accept()
    assert not draft.config["portals"]
    assert "cut_and_cover" not in draft.tunnels[0]
    app.processEvents()


def test_new_portal_without_terrain(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication
    from rail_tunnel_modeler.desktop_earthworks import EarthworksDialog

    app = QApplication.instance() or QApplication([])
    draft = ProjectDraft(EXAMPLES / "terrain-tin.json")
    draft.set_terrain(None, None, None)
    dialog = EarthworksDialog(draft, 0, None)
    dialog.portals[0].setChecked(True)
    dialog.reject()
    assert "portals" not in draft.config
    dialog = EarthworksDialog(draft, 0, None)
    dialog.portals[1].setChecked(True)
    dialog.accept()
    target = tmp_path / "wall.json"
    draft.write(target)
    assert len(_project(target).portals) == 1
    assert draft.config["portals"][0]["end"] == "end"
    app.processEvents()


def test_auxiliary_checks_after_main_edit():
    from rail_tunnel_modeler.landxml import LandXML

    draft = ProjectDraft(EXAMPLES / "auxiliaries.json")
    xml = LandXML(EXAMPLES / "crossing.xml")
    items = draft.config["auxiliaries"]
    draft.check_auxiliaries(items, xml)
    with pytest.raises(ValueError, match="고유"):
        draft.check_auxiliaries([dict(items[0], name="Main")], xml)
    with pytest.raises(ValueError, match="diameters"):
        draft.check_auxiliaries([dict(items[-1], inner_diameter_m=4)], xml)
    draft.tunnels[0]["start_station"] = 1020
    with pytest.raises(ValueError, match="station"):
        draft.check_auxiliaries(items, xml)


def test_auxiliary_manager_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from rail_tunnel_modeler.desktop_editor import ProjectEditor
    from rail_tunnel_modeler.desktop_auxiliaries import AuxiliaryDialog, AuxiliaryManager

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(str(args[-1])))
    editor = ProjectEditor(EXAMPLES / "auxiliaries.json", None)
    draft = editor.draft
    manager = AuxiliaryManager(draft, editor._xml(), "Main", editor)
    for i in range(5):
        dialog = AuxiliaryDialog(manager, i)
        dialog.name.setText(f"Edited {i}")
        dialog.accept()
    manager.accept()
    target = tmp_path / "copy.json"
    monkeypatch.setattr(editor, "_destination", lambda: target)
    editor._save()
    assert len(_project(target).tunnels) == 6
    saved = ProjectDraft(target).config["auxiliaries"]
    assert saved[0]["name"] == "Edited 0"
    assert Path(saved[0]["section"]) == EXAMPLES / "gallery-box.json"
    manager = AuxiliaryManager(draft, editor._xml(), "Main", editor)
    manager._remove()
    dialog = AuxiliaryDialog(manager, None)
    dialog.name.setText("New shaft")
    dialog.kind.setCurrentIndex(dialog.kind.findData("escape_shaft"))
    dialog.station.setText("1015")
    dialog.end[2].setText("25")
    for field, value in zip(dialog.box + dialog.diameters, ["6", "6", "20", "2", "3"]):
        field.setText(value)
    dialog.accept()
    assert manager.items[-1]["type"] == "escape_shaft"
    assert "section" not in manager.items[-1]
    manager.reject()
    assert draft.config["auxiliaries"] == saved
    app.processEvents()
