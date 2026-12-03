"""Convert existing engineering reports into desktop review rows."""

from dataclasses import dataclass


STATUS_LABELS = {
    "clear": "적합",
    "contact_or_overlap": "접촉·겹침",
    "containment": "포함 간섭",
    "unconnected": "미접속",
    "allowed_connection": "허용 접속",
    "below_clearance": "이격 미달",
    "intrusion": "침범",
    "modeled": "생성됨",
    "check_terrain": "지형 확인",
}
ISSUE_STATUSES = {"contact_or_overlap", "containment", "unconnected", "below_clearance", "intrusion", "check_terrain"}


@dataclass(frozen=True)
class ReviewRow:
    group: str
    name: str
    status: str
    value: str
    details: str
    point: list[float] | None = None


def _meters(value):
    return "–" if value is None else f"{value:,.3f} m"


def _station(value):
    return f"측점 {_meters(value)}"


def _coordinates(point):
    return "동·북·표고 " + " / ".join(f"{value:,.3f}" for value in point) + " m"


def review_rows(report):
    rows = []
    tunnel_checks = report.get("checks", [report] if report["witnesses"] else [])
    for check in tunnel_checks:
        witnesses = check["witnesses"]
        name = " · ".join(item["tunnel"] for item in witnesses)
        lines = [f"{item['tunnel']}  {_station(item['displayed_station_m'])}\n"
                 f"{_coordinates(item['point_enz_m'])}" for item in witnesses]
        distance = _meters(check["minimum_clearance_m"])
        rows.append(ReviewRow("터널 외곽 간섭", name, check["result"], distance,
                              "최소 이격 " + distance + "\n" + "\n".join(lines), witnesses[0]["point_enz_m"]))

    for check in report.get("obstacle_checks", []):
        point = check["tunnel_point_enz_m"]
        distance = _meters(check["minimum_clearance_m"])
        details = (f"최소 이격 {distance}\n기준 이격 {_meters(check['required_clearance_m'])}\n"
                   f"{_station(check['displayed_station_m'])}\n{_coordinates(point)}")
        rows.append(ReviewRow("외부 지장물", f"{check['tunnel']} · {check['obstacle']}",
                              check["result"], distance, details, point))

    for check in report.get("rail_checks", []):
        envelope = {"gauge": "건축한계", "vehicle": "차량"}[check["envelope"]]
        name = f"{check['tunnel']} · {check['track']} · {envelope}"
        if check["check"] == "facility_clearance":
            name += f" · {check['facility']}"
            value = _meters(check["minimum_clearance_m"])
            details = f"최소 이격 {value}"
        else:
            name += " · 내공"
            value = f"{check['outside_volume_m3']:,.3f} m³"
            details = f"내공 밖 부피 {value}"
        location = check["location"]
        point = None
        if location is not None:
            point = location["point_enz_m"]
            details += f"\n{_station(location['displayed_station_m'])}\n{_coordinates(point)}"
        rows.append(ReviewRow("철도시설물·한계", name, check["result"], value, details, point))

    for portal in report.get("portals", []):
        count = sum(item["result"] not in {"daylight", "no_cut"}
                    for side in portal.get("approach_cut", {}).values() for item in side)
        point = portal["point_enz_m"]
        position = _station(portal["displayed_station_m"])
        details = f"{portal['tunnel']} · {position}\n{_coordinates(point)}"
        if count:
            details += f"\n사면 교점 확인 필요 {count}개"
        rows.append(ReviewRow("갱문·굴착", portal["name"], "check_terrain" if count else "modeled",
                              position, details, point))

    for cut in report.get("cut_and_cover", []):
        sections = cut["sections"]
        missing = sum(section["cover_m"] is None for section in sections)
        unmatched = sum(item["result"] not in {"daylight", "no_cut"}
                        for side in cut["daylight"].values() for item in side)
        measured = [section for section in sections if section["cover_m"] is not None]
        value, details, point = "–", [], None
        if measured:
            minimum = min(measured, key=lambda item: item["cover_m"])
            value = _meters(minimum["cover_m"])
            details.append(f"최소 토피 {value} · {_station(minimum['displayed_station_m'])}")
            point = minimum["centerline_point_enz_m"]
        if missing or unmatched:
            details.append(f"토피 미확인 {missing}개 · 사면 교점 확인 필요 {unmatched}개")
        rows.append(ReviewRow("갱문·굴착", cut["tunnel"], "check_terrain" if missing or unmatched else "modeled",
                              value, "\n".join(details), point))
    return rows
