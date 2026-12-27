"""Edit project inputs while preserving the existing JSON schema."""

import json
import os
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile

from .auxiliaries import place_auxiliary, shaft_section
from .cli import _rail_inputs, _section_keyframes
from .rail_clearance import facility_inputs, rail_profile, track_offsets, track_range
from .section_core.constants import TunnelType
from .sections import read_section
from .terrain import terrain_inputs


def _file_fields(config):
    yield config, "landxml"
    if config.get("terrain"):
        yield config["terrain"], "path"
    for obstacle in config.get("obstacles", []):
        if "glb" in obstacle:
            yield obstacle["glb"], "path"
    for segment in (*config["tunnels"], *config.get("auxiliaries", [])):
        for section in segment.get("sections", [segment]):
            yield section, "section"


def _references(config, name):
    for group in ("clearances", "facilities", "portals"):
        yield from (entry for entry in config.get(group, []) if entry.get("tunnel") == name)
    for item in config.get("auxiliaries", []):
        connection = item.get("connection", {})
        if connection.get("tunnel") == name:
            yield connection


class ProjectDraft:
    def __init__(self, path=None):
        self.config = {"tunnels": []}
        if path is None:
            return
        self.config = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(self.config.get("tunnels"), list):
            raise ValueError("프로젝트에 유효한 본선 구간 목록이 필요합니다.")
        for owner, field in _file_fields(self.config):
            if field in owner:
                owner[field] = str((path.parent / owner[field]).resolve())

    @property
    def tunnels(self):
        return self.config["tunnels"]

    def check_auxiliaries(self, items, xml, only=None):
        hosts = {segment["name"]: segment for segment in self.tunnels}
        names = set(hosts)
        axes = {}
        for spec in items:
            name = spec["name"]
            if not name or name in names:
                raise ValueError("본선과 부속 갱 전체에서 고유한 이름을 입력하세요.")
            names.add(name)
            if only is not None and spec is not only:
                continue
            host = spec["connection"]["tunnel"]
            if host not in hosts:
                raise ValueError(f"{name}의 접속 본선을 선택하세요.")
            segment = hosts[host]
            if host not in axes:
                axes[host] = xml.alignment(segment["alignment"], segment.get("profile"))
            limits = float(segment["start_station"]), float(segment["end_station"])
            axis, _ = place_auxiliary(spec, axes[host], limits)
            if axis.vertical:
                shaft_section(spec)
            else:
                _section_keyframes(spec, Path.cwd(), set(), 0, axis.length)

    def check_rail(self, config):
        tracks, facilities = _rail_inputs(config, {t["name"] for t in self.tunnels})
        for segment in self.tunnels:
            name = segment["name"]
            limits = float(segment["start_station"]), float(segment["end_station"])
            for spec in tracks.get(name, {}).values():
                track_range(spec, *limits)
                track_offsets(spec)
                rail_profile(spec["gauge"])
                if "vehicle" in spec:
                    rail_profile(spec["vehicle"])
            for spec in facilities.get(name, {}).values():
                facility_inputs(spec, *limits)

    def set_terrain(self, spec, landxml_path, xml):
        if spec is None:
            if (any(t.get("cut_and_cover") is not None for t in self.tunnels)
                    or any(p.get("approach_cut") is not None for p in self.config.get("portals", []))):
                raise ValueError("개착 굴착 또는 갱문 절토 설정에 지형이 필요합니다.")
            self.config.pop("terrain", None)
            return
        terrain_inputs(spec, landxml_path.parent, landxml_path, xml)
        self.config["terrain"] = spec

    def set_earthworks(self, index, portals, excavation):
        segment = self.tunnels[index]
        others = [p for p in self.config.get("portals", []) if p["tunnel"] != segment["name"]]
        combined = others + portals
        if len({p["name"] for p in combined}) != len(combined):
            raise ValueError("갱문 이름이 중복됩니다.")
        if excavation is not None:
            self._check_box(segment)
            segment["cut_and_cover"] = excavation
        else:
            segment.pop("cut_and_cover", None)
        self.config["portals"] = combined

    @staticmethod
    def _check_box(segment):
        for entry in segment.get("sections", [segment]):
            section = read_section(Path(entry["section"]), entry.get("snapshot_index", 0))
            if section.kind != TunnelType.BOX:
                raise ValueError("개착 굴착은 구간 전체에 Box 단면이 필요합니다.")

    def check_earthworks(self, segment, lower, upper):
        if "cut_and_cover" in segment:
            self._check_box(segment)
        for portal in self.config.get("portals", []):
            if portal["tunnel"] != segment["name"] or "approach_cut" not in portal:
                continue
            length = float(portal["approach_cut"]["length_m"])
            if portal["end"] == "start":
                outside = float(segment["start_station"]) - length < lower
            else:
                outside = float(segment["end_station"]) + length > upper
            if outside:
                raise ValueError(f"{portal['name']} 접근부가 평면·종단선형 범위를 벗어납니다.")

    def save_tunnel(self, segment, index=None):
        name = segment["name"]
        if (any(item["name"] == name for i, item in enumerate(self.tunnels) if i != index)
                or any(item["name"] == name for item in self.config.get("auxiliaries", []))):
            raise ValueError(f"이미 사용 중인 이름입니다. {name}")
        if index is None:
            self.tunnels.append(segment)
            return
        previous = self.tunnels[index]["name"]
        if previous != name:
            for reference in _references(self.config, previous):
                reference["tunnel"] = name
        self.tunnels[index] = segment

    def remove_tunnel(self, index):
        name = self.tunnels[index]["name"]
        if next(_references(self.config, name), None) is not None:
            raise ValueError(f"{name}에 연결된 부속 갱, 시설물, 한계 또는 갱문이 있습니다.")
        del self.tunnels[index]

    def write(self, destination):
        config = deepcopy(self.config)
        destination = destination.resolve()
        temp = None
        for owner, field in _file_fields(config):
            if field not in owner:
                continue
            source = Path(owner[field]).resolve()
            if source == destination:
                raise ValueError("프로젝트는 입력 파일과 다른 경로에 저장해야 합니다.")
            try:
                owner[field] = Path(os.path.relpath(source, destination.parent)).as_posix()
            except ValueError:
                owner[field] = str(source)
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                                    suffix=".tmp", delete=False) as file:
                temp = Path(file.name)
                json.dump(config, file, ensure_ascii=False, indent=2, allow_nan=False)
                file.write("\n")
            temp.replace(destination)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
