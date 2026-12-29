"""Translate main-tunnel section assignments between project and review views."""

from pathlib import Path

from .loft import section_samples
from .section_core.constants import TunnelType


OPTIONS = ("section", "snapshot_index", "outer_boundary")


def assignments(segment):
    if "sections" in segment:
        return [dict(entry, station=float(entry["station"])) for entry in segment["sections"]]
    return [dict(station=float(segment["start_station"]),
                 **{key: segment[key] for key in OPTIONS if key in segment})]


def with_assignments(segment, entries):
    updated = {k: v for k, v in segment.items() if k not in (*OPTIONS, "sections")}
    if (len(entries) == 1 and entries[0]["station"] == float(segment["start_station"])
            and set(entries[0]) <= {*OPTIONS, "station"}):
        updated.update({k: v for k, v in entries[0].items() if k != "station"})
    else:
        updated["sections"] = entries
    return updated


def validate_layout(segment, frames):
    if "cut_and_cover" in segment and any(f.kind != TunnelType.BOX for f in frames):
        raise ValueError("개착 굴착에는 구간 전체에 Box 단면이 필요합니다.")
    positions = [f.station for f in frames]
    midpoints = [(a + b) / 2 for a, b in zip(positions, positions[1:])]
    section_samples(frames, sorted(positions + midpoints))


def intervals(segment, frames):
    entries = assignments(segment)
    labels = [f"{frame.kind.name} · {Path(entry['section']).name} #{entry.get('snapshot_index', 0)}"
              for frame, entry in zip(frames, entries)]
    bounds = [float(segment["start_station"]), *(f.station for f in frames), float(segment["end_station"])]
    result = []
    for i, (start, end) in enumerate(zip(bounds, bounds[1:])):
        if end <= start:
            continue
        left, right = max(0, i - 1), min(i, len(entries) - 1)
        transition = any(entries[left].get(k, 0 if k == "snapshot_index" else None) !=
                         entries[right].get(k, 0 if k == "snapshot_index" else None) for k in OPTIONS)
        label = labels[left] + (" → " + labels[right] if transition else "")
        result.append((start, end, label, transition))
    return tuple(result)
