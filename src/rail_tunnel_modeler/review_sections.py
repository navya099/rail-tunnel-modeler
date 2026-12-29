"""Longitudinal samples and transverse cuts of the displayed model, in metres."""

import numpy as np
from trimesh import Trimesh
from trimesh.intersections import mesh_plane

from .terrain_profile import TerrainSections


class ReviewSections:
    def __init__(self, project, tunnel):
        self.project = project
        self.tunnel = tunnel
        self.origin = np.asarray(project.report["model_origin_enz_m"])
        self.checks = [c for c in project.report.get("obstacle_checks", []) if c["tunnel"] == tunnel.name]
        self.terrain = TerrainSections(project.terrain.tiles) if project.terrain else None
        self.stations = tunnel.stations
        self.grade = tunnel.centers[:, 2] + self.origin[2]
        # _sweep stores one contiguous vertex ring per sampled station.
        rings = tunnel.outer.vertices.reshape(len(self.stations), -1, 3)
        self.crown = np.max(rings[:, :, 2], axis=1) + self.origin[2]
        self.ground = np.array([self.elevation(p) for p in tunnel.centers])

    def elevation(self, point):
        z = self.terrain.elevation_at(point[:2]) if self.terrain else None
        return np.nan if z is None else z + self.origin[2]

    def section(self, station, point, direction):
        """Return line segments in right-offset and absolute elevation coordinates."""
        right = np.array([direction[1], -direction[0], 0.])
        lines = {}

        def cut(key, mesh):
            # A cap at the end of a sweep can lie entirely on the negative side.
            segments = mesh_plane(mesh, direction, point)
            if not len(segments):
                segments = mesh_plane(mesh, -direction, point)
            if len(segments):
                offsets = (segments - point) @ right
                lines.setdefault(key, []).append(np.stack(
                    (offsets, segments[:, :, 2] + self.origin[2]), axis=-1))

        # Isolate the relevant sweep strip so a returning curve cannot affect cover.
        index = int(np.clip(np.searchsorted(self.stations, station, side="right") - 1,
                            0, len(self.stations) - 2))

        def strip(mesh):
            size = len(mesh.vertices) // len(self.stations)
            cap = (len(mesh.faces) - 2 * size * (len(self.stations) - 1)) // 2
            first = cap + index * 2 * size
            return Trimesh(vertices=mesh.vertices[index * size:(index + 2) * size],
                           faces=mesh.faces[first:first + 2 * size] - index * size, process=False)

        cut("outer", strip(self.tunnel.outer))
        for part in self.tunnel.inner:
            cut("inner", strip(part))
        for shape in self.project.rail_shapes:
            if shape.tunnel == self.tunnel.name:
                cut(shape.kind, shape.mesh)
        for obstacle in self.project.obstacles:
            for mesh in obstacle.meshes:
                cut("obstacle", mesh)
        return {key: np.concatenate(parts) for key, parts in lines.items()}
