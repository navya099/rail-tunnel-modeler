from pathlib import Path

import pytest

from rail_tunnel_modeler.landxml import LandXML

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    qt = pytest.importorskip("PySide6.QtWidgets")
    return qt.QApplication.instance() or qt.QApplication([])


def test_plan_click_and_apply(app, monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from rail_tunnel_modeler.desktop_editor import SegmentDialog, AlignmentDialog

    segment = SegmentDialog(LandXML(EXAMPLES / "crossing.xml"), {}, None)
    dialog = AlignmentDialog(segment)
    assert dialog.routes.topLevelItemCount() == 2
    assert dialog.ok.isEnabled()
    dialog.routes.setCurrentItem(dialog.routes.topLevelItem(1))
    assert dialog.selection == ("Upper", "Design")
    assert not dialog.grab().isNull()
    xy = dialog.plan.screen_points().mean(axis=0)
    QTest.mouseClick(dialog.plan, Qt.MouseButton.LeftButton, pos=QPoint(*map(round, xy)))
    assert float(dialog.start.text()) == pytest.approx(2050, abs=1)
    dialog.profile.selected.emit(2080)
    assert dialog.ok.isEnabled()
    assert dialog.plan.ends[1] == 2080
    monkeypatch.setattr(AlignmentDialog, "exec", lambda self: 1)
    monkeypatch.setattr("rail_tunnel_modeler.desktop_editor.AlignmentDialog", lambda *args: dialog)
    segment._inspect()
    assert segment.alignment.currentText() == "Upper"
    assert segment.end.text() == dialog.end.text()


def test_profile_and_crs_validation(app, tmp_path):
    from rail_tunnel_modeler.desktop_editor import SegmentDialog, AlignmentDialog

    text = (EXAMPLES / "crossing.xml").read_text().replace(
        "<Alignments>", '<CoordinateSystem epsgCode="5179"/><Alignments>'
    ).replace("<PVI>1000 0</PVI><PVI>1100 0</PVI>",
              '<PVI>1010 0</PVI><ParaCurve length="20">1050 4</ParaCurve><PVI>1090 0</PVI>')
    file = tmp_path / "alignment.xml"
    file.write_text(text)
    segment = SegmentDialog(LandXML(file), {}, None)
    assert not AlignmentDialog(segment, "EPSG:5186").ok.isEnabled()
    dialog = AlignmentDialog(segment, "5179")
    assert dialog.grades.topLevelItem(0).text(2) == "100.000"
    assert dialog.grades.topLevelItem(1).text(3) == "20.0"
    assert dialog.profile.lines["grade"][:, :, 1].max() == pytest.approx(3.5)
    assert dialog.plan.ends == (1010, 1090)
    dialog.start.setText("1009")
    assert not dialog.ok.isEnabled()
    dialog.start.setText("1080")
    dialog.end.setText("1079")
    assert not dialog.ok.isEnabled()
    dialog.reject()
    assert segment.start.text() == "1010.0"


def test_curve_preview_and_invalid_profile_recovery(app, tmp_path):
    from rail_tunnel_modeler.desktop_editor import SegmentDialog, AlignmentDialog

    text = (EXAMPLES / "crossing.xml").read_text().replace(
        '<Line length="100"><Start>450000 250000</Start><End>450000 250100</End></Line>',
        '<Curve length="157.079632679" radius="100" rot="ccw">'
        '<Start>0 0</Start><Center>100 0</Center><End>100 100</End></Curve>'
    ).replace('<Line length="100"><Start>449950 250050</Start><End>450050 250050</End></Line>',
              '<Spiral length="40" radiusStart="INF" radiusEnd="100" rot="ccw" spiType="clothoid">'
              '<Start>0 0</Start><End>2.659057311 39.840296023</End></Spiral>')
    file = tmp_path / "curve.xml"
    file.write_text(text)
    segment = SegmentDialog(LandXML(file), {}, None)
    dialog = AlignmentDialog(segment)
    assert dialog.elements.topLevelItem(0).text(0) == "원곡선"
    assert dialog.elements.topLevelItem(0).text(4) == "100.00"
    dialog.routes.setCurrentItem(dialog.routes.topLevelItem(1))
    assert dialog.elements.topLevelItem(0).text(0) == "완화곡선"
    assert dialog.high == 2040
    assert len(dialog.plan.plan[0]) > 2
    file.write_text(text.replace("<PVI>1100 0</PVI>", ""))
    segment = SegmentDialog(LandXML(file), {}, None)
    dialog = AlignmentDialog(segment)
    assert not dialog.ok.isEnabled()
    dialog.routes.setCurrentItem(dialog.routes.topLevelItem(1))
    assert dialog.ok.isEnabled()
