from pathlib import Path

import numpy as np
import pytest

from rail_tunnel_modeler.cli import _project
from rail_tunnel_modeler.review_sections import ReviewSections


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def section_at(data, station):
    center, angle = data.tunnel.alignment.at(station)
    return data.section(station, center - data.origin, np.array([np.cos(angle), np.sin(angle), 0]))


def test_profile_matches_box_report():
    project = _project(EXAMPLES / "cut-and-cover.json")
    data = ReviewSections(project, project.tunnels[0])
    rows = project.report["cut_and_cover"][0]["sections"]
    np.testing.assert_allclose(data.ground - data.crown, [s["cover_m"] for s in rows])
    for row in (rows[0], rows[len(rows)//2], rows[-1]):
        lines = section_at(data, row["internal_station_m"])
        assert lines["outer"][:, :, 1].max() == pytest.approx(row["box_top_elevation_m"])


def test_track_limits_and_facility():
    project = _project(EXAMPLES / "rail-clearance.json")
    data = ReviewSections(project, project.tunnels[0])
    assert np.isnan(data.ground).all()
    assert set(section_at(data, 1015)) == {"inner", "outer"}
    assert set(section_at(data, 1045)) == {"inner", "outer", "facility", "gauge", "vehicle"}
    assert "facility" not in section_at(data, 1046.5)


def test_obstacle_nearest_station():
    project = _project(EXAMPLES / "obstacles.json")
    data = ReviewSections(project, project.tunnels[0])
    assert len(data.checks) == 3
    assert "obstacle" in section_at(data, data.checks[0]["internal_station_m"])
