from pathlib import Path

import ezdxf
import numpy as np
from openpyxl import load_workbook
import pytest

from rail_tunnel_modeler.cli import _project, main
from rail_tunnel_modeler.deliverables import write_dxf, write_excel

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def drawing(path):
    doc = ezdxf.readfile(path)
    assert doc.units == ezdxf.units.M
    assert not doc.audit().errors
    return doc.modelspace()


def test_excel_and_profile(tmp_path):
    project = _project(EXAMPLES / "cut-and-cover.json")
    book_path, cad = tmp_path / "q.xlsx", tmp_path / "p.dxf"
    write_excel(book_path, project)
    book = load_workbook(book_path)
    summary = book["형식별 집계"]
    assert summary["A2"].value == "BOX"
    assert summary["B2"].value == 40
    assert summary["C2"].value == pytest.approx(project.tunnels[0].outer.volume)
    rows = list(book["측점별 제원"].values)[1:]
    report = project.report["cut_and_cover"][0]["sections"]
    assert [r[-1] for r in rows] == pytest.approx([r["cover_m"] for r in report])
    write_dxf(cad, project, view="profile")
    space = drawing(cad)
    ground = space.query('LWPOLYLINE[layer=="ground"]')[0]
    np.testing.assert_allclose(ground.get_points("xy"), [(r[2], r[-2]) for r in rows])


def test_rail_section_and_checks(tmp_path):
    cad, xlsx = tmp_path / "section.dxf", tmp_path / "rail.xlsx"
    main([str(EXAMPLES / "rail-clearance.json"), "--drawing", "section", "--station", "1045",
          "--dxf", str(cad), "--xlsx", str(xlsx)])
    layers = {e.dxf.layer for e in drawing(cad)}
    assert {"outer", "inner", "gauge", "vehicle", "facility"} <= layers
    book = load_workbook(xlsx)
    assert book["측점별 제원"]["M2"].value is None
    rows = list(book["간섭검토"].values)[1:]
    assert len(rows) == 8
    assert any(row[0] == "차량" and row[4] == pytest.approx(0.028) for row in rows)


def test_plan_and_excel_pair(tmp_path):
    project = _project(EXAMPLES / "section-transition.json")
    cad, xlsx = tmp_path / "plan.dxf", tmp_path / "pair.xlsx"
    write_dxf(cad, project, view="plan")
    axes = drawing(cad).query('LWPOLYLINE[layer=="axis"]')
    assert len(axes) == 2
    assert axes[0].get_points("xy")[0] == pytest.approx((250010, 450000))
    write_excel(xlsx, project)
    book = load_workbook(xlsx)
    assert sum(row[1] for row in list(book["형식별 집계"].values)[1:]) == pytest.approx(160)
    assert book["간섭검토"].max_row == 3
    with pytest.raises(ValueError):
        write_dxf(cad, project, view="profile")
    with pytest.raises(ValueError):
        write_dxf(cad, project, view="section", tunnel="2-Arch", station=0)
    assert len(drawing(cad).query('LWPOLYLINE[layer=="axis"]')) == 2


def test_excel_plain_text_and_obstacle(tmp_path):
    project = _project(EXAMPLES / "obstacles.json")
    project.tunnels[0].name = "=1+1"
    target = tmp_path / "safe.xlsx"
    write_excel(target, project)
    book = load_workbook(target)
    assert book["측점별 제원"]["A2"].data_type == "s"
    assert book["간섭검토"]["E2"].value == pytest.approx(0.86223809)
    assert book["간섭검토"]["F2"].value == 1
    with pytest.raises(ValueError):
        write_excel(EXAMPLES / "obstacles.json", project)


def test_shaft_and_input_protection(tmp_path):
    project = _project(EXAMPLES / "auxiliaries.json")
    shaft = next(t for t in project.tunnels if t.vertical)
    cad = tmp_path / "shaft.dxf"
    write_dxf(cad, project, view="section", tunnel=shaft.name, station=1)
    contours = drawing(cad).query("LWPOLYLINE")
    assert len(contours) == 2 and all(c.closed for c in contours)
    assert np.ptp(np.array(contours[0].get_points("xy"))[:, 0]) == pytest.approx(2.5)
    target = tmp_path / "aux.xlsx"
    write_excel(target, project)
    rows = list(load_workbook(target)["형식별 집계"].values)[1:]
    assert sum(r[1] for r in rows) == pytest.approx(sum(t.stations[-1]-t.stations[0] for t in project.tunnels))
    project.source_files.add(cad.resolve())
    with pytest.raises(ValueError):
        write_dxf(cad, project, view="plan")
    assert len(drawing(cad).query("LWPOLYLINE")) == 2
