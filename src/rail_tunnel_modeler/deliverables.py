"""CAD drawings and spreadsheet quantities derived from the computed model."""

from bisect import bisect_right
from collections import defaultdict
from contextlib import contextmanager
from operator import itemgetter
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from .desktop_report import STATUS_LABELS
from .landxml import Alignment
from .review_sections import ReviewSections


@contextmanager
def _destination(path, project, suffix):
    path = Path(path)
    if path.suffix.lower() != suffix or path.resolve() in project.source_files:
        raise ValueError(f"입력 파일과 다른 {suffix} 저장 경로를 선택하세요.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=suffix, delete=False) as temp:
        staging = Path(temp.name)
    try:
        yield staging
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def _rings(tunnel):
    return tunnel.outer.vertices.reshape(len(tunnel.stations), -1, 3)


def _quantities(tunnel):
    """Outer envelope areas and horizontal widths, computed in local coordinates."""
    for ring, center in zip(_rings(tunnel), tunnel.centers):
        points = ring - center
        area = np.linalg.norm(np.cross(points, np.roll(points, -1, axis=0)).sum(axis=0)) / 2
        if tunnel.vertical:
            yield area, np.ptp(points[:, 0]), np.ptp(points[:, 1])
        else:
            xy = points[:, :2]
            direction = xy[np.argmax(np.linalg.norm(xy, axis=1))]
            yield area, np.ptp(xy @ (direction / np.linalg.norm(direction))), np.ptp(points[:, 2])


def _kind(types, station):
    i = bisect_right(types, station, key=itemgetter(0)) - 1
    kind = types[max(0, i)][1]
    if 0 <= i < len(types)-1 and station > types[i][0] and types[i+1][1] != kind:
        return f"{kind} → {types[i+1][1]}"
    return kind


def _checks(report):
    for c in report.get("checks", [report] if report["witnesses"] else []):
        for w in c["witnesses"]:
            other = next(v["tunnel"] for v in c["witnesses"] if v is not w)
            yield "터널", w["tunnel"], other, c, w
    for c in report.get("obstacle_checks", []):
        yield "지장물", c["tunnel"], c["obstacle"], c, dict(c, point_enz_m=c["tunnel_point_enz_m"])
    for c in report.get("rail_checks", []):
        kind = "건축한계" if c["envelope"] == "gauge" else "차량"
        yield kind, c["tunnel"], f"{c['track']} · {c.get('facility', '내공')}", c, c["location"] or {}


def write_excel(path, project):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook(write_only=True)

    def append(sheet, values, header=False):
        cells = []
        for value in values:
            if isinstance(value, (float, np.floating)):
                value = float(value) if np.isfinite(value) else None
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            if isinstance(value, float):
                cell.number_format = "#,##0.000"
            if header:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="174662")
            cells.append(cell)
        sheet.append(cells)

    def table(name, columns):
        sheet = book.create_sheet(name)
        sheet.freeze_panes = "B2"
        for i, title in enumerate(columns, 1):
            sheet.column_dimensions[get_column_letter(i)].width = max(20, len(title)*2+3)
        append(sheet, columns, True)
        return sheet

    with _destination(path, project, ".xlsx") as target:
        summary = table("형식별 집계", ["단면 형식", "연장 (m)", "개략 외곽 체적 (m³)"])
        stations = table("측점별 제원", ["터널", "단면 형식", "연속 측점 (m)", "표기 측점 (m)", "동 (m)", "북 (m)",
                                      "계획고 (m)", "외곽 폭 (m)", "높이·수직구 북측 폭 (m)", "외곽 면적 (m²)",
                                      "외곽 상단 (m)", "지형 표고 (m)", "토피 (m)"])
        checks = table("간섭검토", ["구분", "터널", "비교 대상", "판정", "최소 이격 (m)", "기준 (m)", "침범량 (m³)",
                                  "연속 측점 (m)", "표기 측점 (m)", "동 (m)", "북 (m)", "표고 (m)"])
        notes = table("산출 기준", ["항목", "내용"])
        notes.column_dimensions["B"].width = 110
        for row in [
            ("용도", "LOD 200 개념설계 검토용. 여굴·작업 여유·접속부 중복을 보정하지 않은 외곽 체적입니다."),
            ("연장 및 체적", "수평 연장(수직구는 수직거리) × 양 끝 외곽 단면적 평균. 서로 다른 형식 사이 전이는 별도 집계합니다."),
            ("토피", "표시 지형 중심선 표고 − 외곽 최고 표고. 지형 미확인 및 수직구는 공란입니다."),
            ("수직구", "접속점에서의 수직거리 기준. 외곽 폭과 높이 열에는 동서·남북 방향 폭을 기록합니다."),
            ("터널 간섭", "각 터널의 측점과 위치를 보여주기 위해 한 쌍을 양쪽 터널 기준으로 각각 기록합니다."),
            ("빈칸", "해당 없음 또는 미확인입니다. 0과 구분합니다."),
        ]:
            append(notes, row)
        totals = defaultdict(lambda: np.zeros(2))
        for t in project.tunnels:
            data = ReviewSections(project, t)
            previous = None
            for i, (s, (area, width, height)) in enumerate(zip(t.stations, _quantities(t))):
                if previous is not None:
                    start, a = previous
                    length = s - start
                    totals[_kind(t.section_types, (s+start)/2)] += (length, length*(a+area)/2)
                previous = s, area
                ground, top = data.ground[i], data.crown[i]
                append(stations, [t.name, _kind(t.section_types, s), s, t.alignment.displayed_station(s),
                                  *(t.centers[i] + data.origin), width, height, area,
                                  *([None]*3 if t.vertical else [top, ground, ground-top])])
        for name, values in totals.items():
            append(summary, [name, *values])
        for group, name, other, c, loc in _checks(project.report):
            append(checks, [group, name, other, STATUS_LABELS.get(c["result"], c["result"]),
                            c.get("minimum_clearance_m"), c.get("required_clearance_m"), c.get("outside_volume_m3"),
                            loc.get("internal_station_m"), loc.get("displayed_station_m"),
                            *loc.get("point_enz_m", [None]*3)])
        book.save(target)


def write_dxf(path, project, *, view, tunnel=None, station=None):
    import ezdxf
    from ezdxf import zoom

    doc = ezdxf.new("R2010", units=ezdxf.units.M)
    space = doc.modelspace()
    layers = {"axis": 4, "outer": 30, "inner": 7, "ground": 3, "gauge": 5,
              "vehicle": 6, "obstacle": 1, "facility": 2, "label": 7}
    for layer, color in layers.items():
        doc.layers.add(layer, color=color)

    def line(layer, points, closed=False):
        space.add_lwpolyline(points, close=closed, dxfattribs={"layer": layer})

    def label(text, point):
        space.add_text(text, height=0.6, dxfattribs={"layer": "label"}).set_placement(tuple(point))

    origin = np.asarray(project.report["model_origin_enz_m"])
    if view == "plan":
        for t in project.tunnels:
            centers = t.centers[:, :2] + origin[:2]
            rings = _rings(t)[:, :, :2] + origin[:2]
            label(t.name if t.vertical else f"{t.name} STA {t.stations[0]:.3f}", centers[0] + [0, 0.8])
            if t.vertical:
                line("outer", rings[0], True)
                continue
            line("axis", centers)
            label(f"STA {t.stations[-1]:.3f}", centers[-1] + [0, 0.8])
            tangent = np.gradient(centers, axis=0)
            right = tangent[:, ::-1] * [1, -1]
            distances = np.einsum("ijk,ik->ij", rings-centers[:, None], right)
            rows = np.arange(len(rings))
            line("outer", np.vstack((rings[rows, distances.argmin(axis=1)],
                                    rings[rows, distances.argmax(axis=1)][::-1])), True)
    else:
        matches = [t for t in project.tunnels if tunnel is None or t.name == tunnel]
        if len(matches) != 1:
            raise ValueError("종단·횡단면을 출력할 터널 하나를 선택하세요.")
        t = matches[0]
        data = ReviewSections(project, t)
        if view == "profile":
            for layer, values in (("axis", data.grade), ("outer", data.crown), ("ground", data.ground)):
                if t.vertical and layer != "axis":
                    continue
                valid = np.flatnonzero(np.isfinite(values))
                for indices in np.split(valid, np.flatnonzero(np.diff(valid) != 1)+1):
                    if len(indices) > 1:
                        line(layer, np.column_stack((t.stations[indices], values[indices])))
            label(f"{t.name} STA {t.stations[0]:.3f} - {t.stations[-1]:.3f}", (t.stations[0], min(data.grade)-3))
            for i in (0, -1):
                label(f"EL {data.grade[i]:.3f}", (t.stations[i], data.grade[i]-1))
        elif view == "section":
            if station is None or not t.stations[0] <= station <= t.stations[-1]:
                raise ValueError("횡단면 측점을 터널 범위 안에서 지정하세요.")
            if t.vertical:
                for layer, meshes in (("outer", [t.outer]), ("inner", t.inner)):
                    for mesh in meshes:
                        line(layer, mesh.vertices[:len(mesh.vertices)//2, :2] - t.centers[0, :2], True)
                bottom = _rings(t)[0, :, 1].min() - t.centers[0, 1]
            else:
                kwargs = {"from_left": station == t.stations[-1]} if isinstance(t.alignment, Alignment) else {}
                center, angle = t.alignment.at(station, **kwargs)
                direction = np.array([np.cos(angle), np.sin(angle), 0])
                lines = data.section(station, center-origin, direction)
                for layer, segments in lines.items():
                    for segment in segments:
                        line(layer, segment)
                if "outer" not in lines:
                    raise ValueError("이 측점에서 터널 외곽을 절단할 수 없습니다.")
                bottom = lines["outer"][:, :, 1].min()
            label(f"{t.name} STA {station:.3f}", (0, bottom-2))
        else:
            raise ValueError("Unknown DXF view")
    zoom.extents(space)
    with _destination(path, project, ".dxf") as target:
        doc.saveas(target)
