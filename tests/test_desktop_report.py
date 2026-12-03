from pathlib import Path

import pytest

from rail_tunnel_modeler.cli import _project, _write_glb, _write_report
from rail_tunnel_modeler.desktop_report import review_rows

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_review_rows_keep_witness_station_and_world_position():
    project = _project(EXAMPLES / "obstacles.json")
    road, rail, pipe = review_rows(project.report)
    assert [row.status for row in (road, rail, pipe)] == ["below_clearance", "contact_or_overlap", "clear"]
    assert road.value == "0.862 m"
    assert "기준 이격 1.000 m" in road.details
    assert road.point == project.report["obstacle_checks"][0]["tunnel_point_enz_m"]


def test_report_rows_focus_on_the_centerline_at_minimum_cover():
    project = _project(EXAMPLES / "cut-and-cover.json")
    row, = review_rows(project.report)
    sections = project.report["cut_and_cover"][0]["sections"]
    minimum = min(sections, key=lambda section: section["cover_m"])
    assert row.status == "modeled"
    assert row.point == minimum["centerline_point_enz_m"]
    assert f"{minimum['cover_m']:,.3f} m" == row.value


def test_desktop_exports_cannot_overwrite_input_files():
    project = _project(EXAMPLES / "crossing.json")
    with pytest.raises(ValueError, match="overwrite an input file"):
        _write_report(EXAMPLES / "natm.json", project)
    with pytest.raises(ValueError, match="overwrite an input file"):
        _write_glb(EXAMPLES / "crossing.xml", project)
