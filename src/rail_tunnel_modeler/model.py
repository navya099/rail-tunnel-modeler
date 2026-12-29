"""Sweep section boundaries and compare the resulting solids in 3D."""

from dataclasses import dataclass

import fcl
import numpy as np
import trimesh
from shapely import constrained_delaunay_triangles, orient_polygons
from shapely.geometry import Polygon

from .calculation import checkpoint, swept_geometry
from .loft import section_samples


def _cap(rings):
    polygon = Polygon(rings[0], rings[1:])
    vertex_index = {tuple(point): i for i, point in enumerate(np.vstack(rings))}
    cap = np.array([
        [vertex_index[point] for point in triangle.exterior.coords[:-1]]
        for triangle in orient_polygons(constrained_delaunay_triangles(polygon)).geoms
    ])
    if not len(cap):
        raise ValueError("Unable to triangulate section boundary")
    return cap


def _sweep(samples, centers, lateral, up):
    rings = samples[0]
    if all(frame is rings for frame in samples):
        section = np.vstack(rings)[None, :, :]
    else:
        section = np.stack([np.vstack(frame) for frame in samples])
    size = section.shape[1]
    vertices = (centers[:, None, :] + lateral[:, None, :] * section[:, :, :1]
                + up * section[:, :, 1:2])

    current = np.arange(size)
    following = current + 1
    start = 0
    for ring in rings:
        following[start + len(ring) - 1] = start
        start += len(ring)
    i, j = current, following
    sides = np.concatenate((np.column_stack((i, i + size, j)),
                            np.column_stack((j, i + size, j + size))))
    last = (len(centers) - 1) * size
    first_cap = _cap(rings)
    last_cap = first_cap if samples[-1] is rings else _cap(samples[-1])
    faces = np.empty((len(first_cap) + 2 * last + len(last_cap), 3), dtype=np.int64)
    faces[:len(first_cap)] = first_cap
    faces[-len(last_cap):] = last_cap[:, ::-1] + last
    # Fill contiguous strips in bounded blocks, without duplicating the full face array.
    strips = faces[len(first_cap):-len(last_cap)].reshape(-1, len(sides), 3)
    block = max(1, 65536 // len(sides))
    for start in range(0, len(strips), block):
        checkpoint()
        stop = min(start + block, len(strips))
        offsets = np.arange(start, stop)[:, None, None] * size
        np.add(sides, offsets, out=strips[start:stop])
    mesh = trimesh.Trimesh(vertices=vertices.reshape(-1, 3), faces=faces, process=False)
    if not mesh.is_volume:
        mesh.fix_normals()
    if not mesh.is_volume:
        raise ValueError("Unable to form a watertight, consistently oriented tunnel solid")
    return mesh


@dataclass
class Tunnel:
    name: str
    alignment: object
    stations: np.ndarray
    centers: np.ndarray
    inner: list[trimesh.Trimesh]
    outer: trimesh.Trimesh
    vertical: bool = False
    section_intervals: tuple = ()
    section_types: tuple = ()

    def station_at(self, point):
        axes = 3 if self.vertical else 2
        starts = self.centers[:-1, :axes]
        vectors = self.centers[1:, :axes] - starts
        delta = point[:axes] - starts
        lengths_sq = np.einsum("ij,ij->i", vectors, vectors)
        fractions = np.clip(np.einsum("ij,ij->i", delta, vectors) / lengths_sq, 0, 1)
        residual = delta - fractions[:, None] * vectors
        index = np.argmin(np.einsum("ij,ij->i", residual, residual))
        position = self.stations[index] + fractions[index] * (self.stations[index + 1] - self.stations[index])
        return float(position), float(self.alignment.displayed_station(position))


def build_tunnel(name, alignment, frame, keyframes, origin):
    min_x = min(keyframe.outer.bounds[0] for keyframe in keyframes)
    max_x = max(keyframe.outer.bounds[2] for keyframe in keyframes)
    check_horizontal_extent(name, alignment, frame[0], min_x, max_x)
    return sweep_tunnel(name, alignment, frame, keyframes, origin)


def check_horizontal_extent(name, alignment, stations, min_x, max_x):
    # At a tight curve the inside of an offset section can fold over itself.
    left = np.searchsorted(alignment.limits, stations[0], side="right") - 1
    right = np.searchsorted(alignment.limits, stations[-1], side="left")
    for element in alignment.elements[left:right]:
        for curvature in (element.k_start, element.k_end):
            if min(1 + curvature * min_x, 1 + curvature * max_x) <= 0:
                raise ValueError(f"{name}: section crosses the center of horizontal curvature")


def _lateral(headings):
    return np.column_stack((np.sin(headings), -np.cos(headings), np.zeros(len(headings))))


def sweep_profile(polygon, centers, headings):
    polygon = orient_polygons(polygon)
    rings = [np.asarray(ring.coords)[:-1] for ring in (polygon.exterior, *polygon.interiors)]
    return _sweep([rings] * len(centers), centers, _lateral(headings), np.array([0, 0, 1]))


def sweep_tunnel(name, axis, frame, keyframes, origin, *, vertical=False):
    stations, centers, headings = frame
    centers = centers - origin
    if vertical:
        lateral = np.broadcast_to([1, 0, 0], centers.shape)
        up = np.array([0, 1, 0])
    else:
        lateral = _lateral(headings)
        up = np.array([0, 0, 1])

    def build():
        outer, *inner = section_samples(keyframes, stations)
        return ([_sweep(part, centers, lateral, up) for part in inner],
                _sweep(outer, centers, lateral, up))

    inner, outer = swept_geometry(name, frame, keyframes, origin, vertical, build)
    return Tunnel(name, axis, stations, centers, inner, outer, vertical)


class CollisionIndex:
    def __init__(self, mesh):
        self.mesh = mesh
        shape = fcl.BVHModel()
        shape.beginModel(len(mesh.faces), len(mesh.vertices))
        shape.addSubModel(mesh.vertices, mesh.faces)
        shape.endModel()
        self.object = fcl.CollisionObject(shape)


def compare(first, second):
    return compare_solids(CollisionIndex(first.outer), CollisionIndex(second.outer))


def _plane_slice(triangle, origin, normal):
    distances = (triangle - origin) @ normal
    points = list(triangle[np.abs(distances) <= 1e-8])
    for i in range(3):
        j = (i + 1) % 3
        if distances[i] * distances[j] < 0:
            fraction = distances[i] / (distances[i] - distances[j])
            points.append(triangle[i] + fraction * (triangle[j] - triangle[i]))
    return np.asarray(points)


def _triangle_contact(first, second):
    a, b = [np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
            for triangle in (first, second)]
    norm_a, norm_b = np.linalg.norm(a), np.linalg.norm(b)
    if min(norm_a, norm_b) == 0:
        return None
    a, b = a / norm_a, b / norm_b
    line = np.cross(a, b)
    length = np.linalg.norm(line)
    if length <= 1e-10:
        if np.max(np.abs((second - first[0]) @ a)) > 1e-8:
            return None
        drop = int(np.argmax(np.abs(a)))
        kept = [i for i in range(3) if i != drop]
        intersection = Polygon(first[:, kept]).intersection(Polygon(second[:, kept]))
        if intersection.is_empty:
            return None
        point = np.empty(3)
        point[kept] = intersection.representative_point().coords[0]
        point[drop] = first[0, drop] - (point[kept] - first[0, kept]) @ a[kept] / a[drop]
        return point

    line /= length
    span_a = _plane_slice(first, second[0], b)
    span_b = _plane_slice(second, first[0], a)
    if not len(span_a) or not len(span_b):
        return None
    ta, tb = (span_a - first[0]) @ line, (span_b - first[0]) @ line
    low, high = max(ta.min(), tb.min()), min(ta.max(), tb.max())
    if low > high + 1e-8:
        return None
    return span_a[0] + line * ((low + high) / 2 - ta[0])


def compare_solids(first, second):
    a, b = first.object, second.object
    collision = fcl.CollisionResult()
    fcl.collide(a, b, fcl.CollisionRequest(num_max_contacts=8, enable_contact=True), collision)
    if collision.is_collision:
        # FCL can return a penetration witness away from the triangle intersection.
        for contact in collision.contacts:
            triangle_a = first.mesh.vertices[first.mesh.faces[contact.b1]]
            triangle_b = second.mesh.vertices[second.mesh.faces[contact.b2]]
            point = _triangle_contact(triangle_a, triangle_b)
            if point is not None:
                return "contact_or_overlap", 0.0, (point, point)
        raise ValueError("Could not locate the surface contact reported by the collision engine")

    # Surface queries miss a solid that lies wholly inside the other solid.
    for container, candidate in ((first.mesh, second.mesh), (second.mesh, first.mesh)):
        if (np.all(container.bounds[0] <= candidate.bounds[0])
                and np.all(container.bounds[1] >= candidate.bounds[1])
                and container.contains(candidate.vertices[:1])[0]):
            point = candidate.vertices[0]
            return "containment", 0.0, (point, point)

    result = fcl.DistanceResult()
    distance = fcl.distance(a, b, fcl.DistanceRequest(enable_nearest_points=True), result)
    points = np.asarray(result.nearest_points, dtype=float)
    if distance < 0 or not np.isfinite(distance) or points.shape != (2, 3) or not np.isfinite(points).all():
        raise ValueError("Could not compute minimum distance and witness points")
    return ("contact_or_overlap" if distance == 0 else "clear"), float(distance), points
