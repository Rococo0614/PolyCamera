#!/usr/bin/env python3
"""Generate PolyCamera mechanical concept models and drawings.

The model is deliberately an envelope-level concept. All dimensions are in
millimetres. It is suitable for layout review, not fabrication release.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import struct
from collections import OrderedDict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Circle, Ellipse, Polygon, Rectangle
from mpl_toolkits.mplot3d.art3d import Poly3DCollection


HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = HERE / "polycamera_concept_v1.json"
DRAWINGS_DIR = HERE.parent / "drawings"

COLORS = {
    "base": "#303E46",
    "frame_support": "#496873",
    "frame": "#2E705E",
    "brace": "#68A38F",
    "camera_rail": "#355E73",
    "camera_station": "#6F8795",
    "camera": "#315F8D",
    "camera_lens": "#18354F",
    "ring_light": "#7A3E86",
    "light": "#D1812B",
    "light_optic": "#F0B44D",
    "light_bracket": "#A9672A",
    "mount": "#59636C",
    "controller_panel": "#4C535A",
    "stage": "#737B82",
    "turntable": "#4E5D66",
    "pedestal": "#4A5158",
}


def normalized(vector: np.ndarray) -> np.ndarray:
    length = float(np.linalg.norm(vector))
    if length <= 1e-12:
        raise ValueError("Cannot normalize a zero vector")
    return vector / length


def basis_perpendicular_to(direction: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    direction = normalized(direction)
    reference = np.array([0.0, 0.0, 1.0])
    if abs(float(np.dot(direction, reference))) > 0.9:
        reference = np.array([1.0, 0.0, 0.0])
    first = normalized(np.cross(direction, reference))
    second = normalized(np.cross(direction, first))
    return first, second


class MeshModel:
    def __init__(self) -> None:
        self.groups: OrderedDict[str, list[np.ndarray]] = OrderedDict()

    def add_triangle(self, group: str, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> None:
        self.groups.setdefault(group, []).append(np.array([a, b, c], dtype=float))

    def triangles(self) -> list[np.ndarray]:
        return [triangle for triangles in self.groups.values() for triangle in triangles]


def add_circle_tube(
    model: MeshModel,
    group: str,
    center: np.ndarray,
    plane_x: np.ndarray,
    plane_y: np.ndarray,
    major_radius: float,
    tube_radius: float,
    major_segments: int,
    tube_segments: int,
    start_angle: float = 0.0,
    end_angle: float = 2.0 * math.pi,
    cap_ends: bool = False,
) -> None:
    plane_x = normalized(plane_x)
    plane_y = normalized(plane_y)
    plane_normal = normalized(np.cross(plane_x, plane_y))
    angles = np.linspace(start_angle, end_angle, major_segments + 1)
    sections: list[list[np.ndarray]] = []

    for angle in angles:
        radial = math.cos(angle) * plane_x + math.sin(angle) * plane_y
        centerline = center + major_radius * radial
        section = []
        for index in range(tube_segments):
            phase = 2.0 * math.pi * index / tube_segments
            section.append(centerline + tube_radius * (math.cos(phase) * radial + math.sin(phase) * plane_normal))
        sections.append(section)

    for index in range(major_segments):
        current = sections[index]
        following = sections[index + 1]
        for side in range(tube_segments):
            next_side = (side + 1) % tube_segments
            model.add_triangle(group, current[side], following[side], following[next_side])
            model.add_triangle(group, current[side], following[next_side], current[next_side])

    if cap_ends:
        for section, angle, reverse in (
            (sections[0], start_angle, True),
            (sections[-1], end_angle, False),
        ):
            radial = math.cos(angle) * plane_x + math.sin(angle) * plane_y
            cap_center = center + major_radius * radial
            for side in range(tube_segments):
                next_side = (side + 1) % tube_segments
                if reverse:
                    model.add_triangle(group, cap_center, section[next_side], section[side])
                else:
                    model.add_triangle(group, cap_center, section[side], section[next_side])


def add_cylinder(
    model: MeshModel,
    group: str,
    start: np.ndarray,
    end: np.ndarray,
    radius: float,
    segments: int = 24,
) -> None:
    direction = normalized(end - start)
    first, second = basis_perpendicular_to(direction)
    start_ring = []
    end_ring = []
    for index in range(segments):
        angle = 2.0 * math.pi * index / segments
        offset = radius * (math.cos(angle) * first + math.sin(angle) * second)
        start_ring.append(start + offset)
        end_ring.append(end + offset)

    for index in range(segments):
        following = (index + 1) % segments
        model.add_triangle(group, start_ring[index], end_ring[index], end_ring[following])
        model.add_triangle(group, start_ring[index], end_ring[following], start_ring[following])
        model.add_triangle(group, start, start_ring[following], start_ring[index])
        model.add_triangle(group, end, end_ring[index], end_ring[following])


def oriented_box_corners(
    front_center: np.ndarray,
    outward: np.ndarray,
    width_axis: np.ndarray,
    height_axis: np.ndarray,
    width: float,
    height: float,
    depth: float,
) -> np.ndarray:
    outward = normalized(outward)
    width_axis = normalized(width_axis)
    height_axis = normalized(height_axis)
    corners = []
    for depth_offset in (0.0, depth):
        for height_sign, width_sign in ((-1, -1), (-1, 1), (1, 1), (1, -1)):
            corners.append(
                front_center
                + depth_offset * outward
                + width_sign * width * 0.5 * width_axis
                + height_sign * height * 0.5 * height_axis
            )
    return np.array(corners)


def add_oriented_box(
    model: MeshModel,
    group: str,
    front_center: np.ndarray,
    outward: np.ndarray,
    width_axis: np.ndarray,
    height_axis: np.ndarray,
    width: float,
    height: float,
    depth: float,
) -> None:
    corners = oriented_box_corners(front_center, outward, width_axis, height_axis, width, height, depth)

    faces = (
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    )
    for first, second, third, fourth in faces:
        model.add_triangle(group, corners[first], corners[second], corners[third])
        model.add_triangle(group, corners[first], corners[third], corners[fourth])


def add_axis_aligned_box(
    model: MeshModel,
    group: str,
    center: np.ndarray,
    size_x: float,
    size_y: float,
    size_z: float,
) -> None:
    add_oriented_box(
        model,
        group,
        center - np.array([0.0, 0.0, 0.5 * size_z]),
        np.array([0.0, 0.0, 1.0]),
        np.array([1.0, 0.0, 0.0]),
        np.array([0.0, 1.0, 0.0]),
        size_x,
        size_y,
        size_z,
    )


def add_box_between(
    model: MeshModel,
    group: str,
    start: np.ndarray,
    end: np.ndarray,
    section_width: float,
    section_height: float | None = None,
) -> None:
    direction = end - start
    length = float(np.linalg.norm(direction))
    if length <= 1e-12:
        raise ValueError("Cannot create a box between coincident points")
    width_axis, height_axis = basis_perpendicular_to(direction)
    add_oriented_box(
        model,
        group,
        start,
        direction,
        width_axis,
        height_axis,
        section_width,
        section_width if section_height is None else section_height,
        length,
    )


def add_annular_prism(
    model: MeshModel,
    group: str,
    center: np.ndarray,
    normal: np.ndarray,
    outer_radius: float,
    inner_radius: float,
    thickness: float,
    segments: int = 48,
) -> None:
    normal = normalized(normal)
    first, second = basis_perpendicular_to(normal)
    lower = center - 0.5 * thickness * normal
    upper = center + 0.5 * thickness * normal

    for index in range(segments):
        next_index = (index + 1) % segments
        angle = 2.0 * math.pi * index / segments
        next_angle = 2.0 * math.pi * next_index / segments
        radial = math.cos(angle) * first + math.sin(angle) * second
        next_radial = math.cos(next_angle) * first + math.sin(next_angle) * second
        lo_outer = lower + outer_radius * radial
        hi_outer = upper + outer_radius * radial
        lo_outer_next = lower + outer_radius * next_radial
        hi_outer_next = upper + outer_radius * next_radial
        lo_inner = lower + inner_radius * radial
        hi_inner = upper + inner_radius * radial
        lo_inner_next = lower + inner_radius * next_radial
        hi_inner_next = upper + inner_radius * next_radial

        model.add_triangle(group, lo_outer, hi_outer, hi_outer_next)
        model.add_triangle(group, lo_outer, hi_outer_next, lo_outer_next)
        model.add_triangle(group, lo_inner, hi_inner_next, hi_inner)
        model.add_triangle(group, lo_inner, lo_inner_next, hi_inner_next)
        model.add_triangle(group, hi_inner, hi_inner_next, hi_outer_next)
        model.add_triangle(group, hi_inner, hi_outer_next, hi_outer)
        model.add_triangle(group, lo_inner, lo_outer_next, lo_inner_next)
        model.add_triangle(group, lo_inner, lo_outer, lo_outer_next)


def light_position(radius: float, polar_deg: float, azimuth_deg: float) -> np.ndarray:
    polar = math.radians(polar_deg)
    azimuth = math.radians(azimuth_deg)
    return radius * np.array(
        [
            math.sin(polar) * math.cos(azimuth),
            math.sin(polar) * math.sin(azimuth),
            math.cos(polar),
        ]
    )


def module_axes(outward: np.ndarray, azimuth_deg: float) -> tuple[np.ndarray, np.ndarray]:
    azimuth = math.radians(azimuth_deg)
    width_axis = np.array([-math.sin(azimuth), math.cos(azimuth), 0.0])
    height_axis = normalized(np.cross(outward, width_axis))
    return width_axis, height_axis


def build_model(config: dict[str, float]) -> tuple[MeshModel, list[np.ndarray]]:
    model = MeshModel()
    optical_radius = float(config["optical_radius"])
    radius = float(config.get("frame_centerline_radius_mm", optical_radius))
    camera_radius = float(config.get("camera_effective_radius_mm", optical_radius))
    light_radius = float(config.get("light_effective_radius_mm", optical_radius))
    frame_radius = 0.5 * float(config["frame_tube_diameter"])
    brace_radius = 0.5 * float(config["brace_tube_diameter"])
    arc_segments = int(config["arc_segments"])
    ring_segments = int(config["ring_segments"])
    tube_sides = int(config["tube_sides"])

    origin = np.zeros(3)
    x_axis = np.array([1.0, 0.0, 0.0])
    y_axis = np.array([0.0, 1.0, 0.0])
    z_axis = np.array([0.0, 0.0, 1.0])
    apex_clearance = math.radians(float(config.get("apex_clearance_polar_angle_deg", 0.0)))
    light_angle = float(config["light_polar_angle_deg"])
    light_azimuths = [float(value) for value in config.get("light_azimuth_angles_deg", [0.0, 90.0, 180.0, 270.0])]
    light_frame_clearance = math.radians(float(config.get("light_frame_clearance_half_angle_deg", 0.0)))
    arch_azimuth = math.radians(float(config.get("frame_arch_azimuth_offset_deg", 0.0)))
    first_arch_axis = math.cos(arch_azimuth) * x_axis + math.sin(arch_azimuth) * y_axis
    second_arch_axis = -math.sin(arch_azimuth) * x_axis + math.cos(arch_azimuth) * y_axis

    def add_frame_arch(horizontal_axis: np.ndarray) -> None:
        if light_frame_clearance > 0.0:
            light_polar = math.radians(light_angle)
            exclusions = [
                (0.5 * math.pi - light_polar - light_frame_clearance, 0.5 * math.pi - light_polar + light_frame_clearance),
                (0.5 * math.pi + light_polar - light_frame_clearance, 0.5 * math.pi + light_polar + light_frame_clearance),
            ]
            if apex_clearance > 0.0:
                exclusions.append((0.5 * math.pi - apex_clearance, 0.5 * math.pi + apex_clearance))
            intervals = [(0.0, math.pi)]
            for exclusion_start, exclusion_end in exclusions:
                clipped_start = max(0.0, exclusion_start)
                clipped_end = min(math.pi, exclusion_end)
                updated_intervals = []
                for interval_start, interval_end in intervals:
                    if clipped_end <= interval_start or clipped_start >= interval_end:
                        updated_intervals.append((interval_start, interval_end))
                        continue
                    if clipped_start > interval_start:
                        updated_intervals.append((interval_start, clipped_start))
                    if clipped_end < interval_end:
                        updated_intervals.append((clipped_end, interval_end))
                intervals = updated_intervals

            for start_angle, end_angle in intervals:
                segment_length = end_angle - start_angle
                segment_count = max(4, int(round(arc_segments * segment_length / math.pi)))
                add_circle_tube(
                    model,
                    "frame",
                    origin,
                    horizontal_axis,
                    z_axis,
                    radius,
                    frame_radius,
                    segment_count,
                    tube_sides,
                    start_angle,
                    end_angle,
                    cap_ends=True,
                )
            return

        if apex_clearance <= 0.0:
            add_circle_tube(
                model,
                "frame",
                origin,
                horizontal_axis,
                z_axis,
                radius,
                frame_radius,
                arc_segments,
                tube_sides,
                0.0,
                math.pi,
                cap_ends=True,
            )
            return

        segment_length = 0.5 * math.pi - apex_clearance
        segment_count = max(8, int(round(arc_segments * segment_length / math.pi)))
        for start_angle, end_angle in (
            (0.0, 0.5 * math.pi - apex_clearance),
            (0.5 * math.pi + apex_clearance, math.pi),
        ):
            add_circle_tube(
                model,
                "frame",
                origin,
                horizontal_axis,
                z_axis,
                radius,
                frame_radius,
                segment_count,
                tube_sides,
                start_angle,
                end_angle,
                cap_ends=True,
            )

    add_circle_tube(
        model,
        "frame",
        origin,
        x_axis,
        y_axis,
        radius,
        frame_radius,
        ring_segments,
        tube_sides,
    )
    add_frame_arch(first_arch_axis)

    if bool(config.get("camera_rail_enabled", False)):
        rail_azimuth = math.radians(float(config.get("camera_rail_azimuth_deg", 45.0)))
        rail_horizontal = np.array([math.cos(rail_azimuth), math.sin(rail_azimuth), 0.0])
        rail_width_axis = np.array([-math.sin(rail_azimuth), math.cos(rail_azimuth), 0.0])
        rail_count = max(1, int(config.get("camera_rail_count", 1)))
        rail_spacing = float(config.get("camera_rail_spacing", 0.0))
        rail_offsets = np.linspace(-0.5 * rail_spacing, 0.5 * rail_spacing, rail_count) if rail_count > 1 else [0.0]
        rail_radius = 0.5 * float(config.get("camera_rail_tube_diameter", config["frame_tube_diameter"]))
        for rail_offset in rail_offsets:
            add_circle_tube(
                model,
                "camera_rail",
                float(rail_offset) * rail_width_axis,
                rail_horizontal,
                z_axis,
                radius,
                rail_radius,
                arc_segments,
                tube_sides,
                0.0,
                math.pi,
                cap_ends=True,
            )
        station_size = float(config.get("camera_station_plate_size", config.get("camera_mount_plate_size", 50.0)))
        station_thickness = float(config["module_mount_plate_thickness"])
        station_aperture = float(config.get("camera_station_aperture_diameter", 0.0))
        station_radial_offset = float(
            config.get("camera_station_radial_offset_mm", max(rail_radius, frame_radius) + 0.5 * station_thickness)
        )
        station_azimuth = float(config.get("camera_azimuth_deg", config.get("camera_rail_azimuth_deg", 45.0)))
        for station_polar in config.get("camera_station_polar_angles_deg", [0.0]):
            station_point = light_position(radius, float(station_polar), station_azimuth)
            station_outward = normalized(station_point)
            station_width_axis, station_height_axis = module_axes(station_outward, station_azimuth)
            if station_aperture > 0.0:
                add_annular_prism(
                    model,
                    "camera_station",
                    station_point + station_radial_offset * station_outward,
                    station_outward,
                    0.5 * station_size,
                    0.5 * station_aperture,
                    station_thickness,
                    64,
                )
            else:
                add_oriented_box(
                    model,
                    "camera_station",
                    station_point,
                    station_outward,
                    station_width_axis,
                    station_height_axis,
                    station_size,
                    station_size,
                    station_thickness,
                )
    add_frame_arch(second_arch_axis)
    if apex_clearance > 0.0:
        add_circle_tube(
            model,
            "frame",
            np.array([0.0, 0.0, radius * math.cos(apex_clearance)]),
            x_axis,
            y_axis,
            radius * math.sin(apex_clearance),
            frame_radius,
            ring_segments,
            tube_sides,
        )

    brace_angles = config.get("brace_polar_angles_deg", [light_angle])
    for brace_angle in brace_angles:
        brace_polar = math.radians(float(brace_angle))
        brace_center = np.array([0.0, 0.0, radius * math.cos(brace_polar)])
        brace_major_radius = radius * math.sin(brace_polar)
        if light_frame_clearance > 0.0 and abs(float(brace_angle) - light_angle) < 1e-9:
            sorted_azimuths = sorted(math.radians(value) % (2.0 * math.pi) for value in light_azimuths)
            for index, azimuth in enumerate(sorted_azimuths):
                following = sorted_azimuths[(index + 1) % len(sorted_azimuths)]
                if index == len(sorted_azimuths) - 1:
                    following += 2.0 * math.pi
                start_angle = azimuth + light_frame_clearance
                end_angle = following - light_frame_clearance
                if end_angle > start_angle:
                    segment_count = max(
                        4,
                        int(round(ring_segments * (end_angle - start_angle) / (2.0 * math.pi))),
                    )
                    add_circle_tube(
                        model,
                        "brace",
                        brace_center,
                        x_axis,
                        y_axis,
                        brace_major_radius,
                        brace_radius,
                        segment_count,
                        tube_sides,
                        start_angle,
                        end_angle,
                        cap_ends=True,
                    )
        else:
            add_circle_tube(
                model,
                "brace",
                brace_center,
                x_axis,
                y_axis,
                brace_major_radius,
                brace_radius,
                ring_segments,
                tube_sides,
            )

    if bool(config.get("fixed_camera_mount_enabled", False)):
        camera_polar = float(config.get("camera_polar_angle_deg", 0.0))
        if abs(camera_polar) > 1e-9:
            raise ValueError("The fixed apex camera mount requires camera_polar_angle_deg = 0")
        camera_azimuth = float(config.get("camera_azimuth_deg", 0.0))
        camera_reference = light_position(camera_radius, camera_polar, camera_azimuth)
        camera_outward = normalized(camera_reference)
        station_size = float(config.get("camera_station_plate_size", config.get("camera_mount_plate_size", 50.0)))
        station_aperture = float(config.get("camera_station_aperture_diameter", 0.0))
        station_thickness = float(config["module_mount_plate_thickness"])
        station_radial_offset = float(config.get("camera_station_radial_offset_mm", frame_radius + 0.5 * station_thickness))
        station_center = camera_reference + station_radial_offset * camera_outward
        add_annular_prism(
            model,
            "camera_station",
            station_center,
            camera_outward,
            0.5 * station_size,
            0.5 * station_aperture,
            station_thickness,
            64,
        )
        if apex_clearance <= 0.0:
            raise ValueError("The fixed apex camera mount requires a positive apex clearance")
        apex_ring_radius = radius * math.sin(apex_clearance)
        apex_ring_height = radius * math.cos(apex_clearance)
        station_anchor_radius = float(config.get("fixed_camera_station_anchor_radius_mm", 42.0))
        support_section = float(config.get("fixed_camera_support_section_mm", 14.0))
        support_count = int(config.get("fixed_camera_support_count", 4))
        for index in range(support_count):
            phase = 2.0 * math.pi * index / support_count + 0.25 * math.pi
            radial_xy = np.array([math.cos(phase), math.sin(phase), 0.0])
            ring_anchor = apex_ring_radius * radial_xy + apex_ring_height * z_axis
            station_anchor = station_center + station_anchor_radius * radial_xy - 0.5 * station_thickness * z_axis
            add_box_between(
                model,
                "camera_station",
                ring_anchor,
                station_anchor,
                support_section,
            )

    stage_top = -float(config["target_height_above_stage"])
    stage_thickness = float(config["stage_thickness"])
    add_cylinder(
        model,
        "stage",
        np.array([0.0, 0.0, stage_top - stage_thickness]),
        np.array([0.0, 0.0, stage_top]),
        0.5 * float(config["stage_diameter"]),
        48,
    )
    stage_bottom = stage_top - stage_thickness
    pedestal_top = stage_bottom
    if config.get("stage_mode") == "motorized_turntable":
        bearing_height = float(config["turntable_bearing_housing_height"])
        bearing_bottom = stage_bottom - bearing_height
        add_cylinder(
            model,
            "turntable",
            np.array([0.0, 0.0, bearing_bottom]),
            np.array([0.0, 0.0, stage_bottom]),
            0.5 * float(config["turntable_bearing_housing_diameter"]),
            48,
        )
        pedestal_top = bearing_bottom
    pedestal_height = float(config["pedestal_height"])
    pedestal_bottom = pedestal_top - pedestal_height
    if config.get("pedestal_shape", "round") == "square":
        add_oriented_box(
            model,
            "pedestal",
            np.array([0.0, 0.0, pedestal_bottom]),
            z_axis,
            x_axis,
            y_axis,
            float(config["pedestal_width"]),
            float(config["pedestal_depth"]),
            pedestal_height,
        )
        base_plate_size = float(config.get("base_plate_size", 0.0))
        base_plate_thickness = float(config.get("base_plate_thickness", 0.0))
        if base_plate_size > 0.0 and base_plate_thickness > 0.0:
            add_oriented_box(
                model,
                "pedestal",
                np.array([0.0, 0.0, pedestal_bottom - base_plate_thickness]),
                z_axis,
                x_axis,
                y_axis,
                base_plate_size,
                base_plate_size,
                base_plate_thickness,
            )
    else:
        add_cylinder(
            model,
            "pedestal",
            np.array([0.0, 0.0, pedestal_bottom]),
            np.array([0.0, 0.0, pedestal_top]),
            0.5 * float(config["pedestal_diameter"]),
            36,
        )

    if bool(config.get("unified_base_enabled", False)):
        base_outer_size = float(config["base_frame_outer_size_mm"])
        base_profile_width = float(config.get("base_extrusion_width_mm", 40.0))
        base_profile_height = float(config.get("base_extrusion_height_mm", 40.0))
        base_top_z = float(config["base_frame_top_z_mm"])
        if base_outer_size <= 3.0 * base_profile_width:
            raise ValueError("The unified base is too small for its extrusion width")

        stage_stack_bottom = pedestal_bottom
        if config.get("pedestal_shape", "round") == "square":
            stage_stack_bottom -= float(config.get("base_plate_thickness", 0.0))
        if abs(stage_stack_bottom - base_top_z) > 1e-6:
            raise ValueError(
                f"The fixed stage stack ends at z={stage_stack_bottom:g}, not the common base top z={base_top_z:g}"
            )

        base_half_center = 0.5 * (base_outer_size - base_profile_width)
        base_inner_span = base_outer_size - 2.0 * base_profile_width
        base_center_z = base_top_z - 0.5 * base_profile_height
        for y_value in (-base_half_center, base_half_center):
            add_axis_aligned_box(
                model,
                "base",
                np.array([0.0, y_value, base_center_z]),
                base_outer_size,
                base_profile_width,
                base_profile_height,
            )
        for x_value in (-base_half_center, base_half_center):
            add_axis_aligned_box(
                model,
                "base",
                np.array([x_value, 0.0, base_center_z]),
                base_profile_width,
                base_inner_span,
                base_profile_height,
            )

        if bool(config.get("base_center_cross_enabled", True)):
            add_axis_aligned_box(
                model,
                "base",
                np.array([0.0, 0.0, base_center_z]),
                base_inner_span,
                base_profile_width,
                base_profile_height,
            )
            split_cross_length = base_half_center - base_profile_width
            for y_value in (-0.5 * base_half_center, 0.5 * base_half_center):
                add_axis_aligned_box(
                    model,
                    "base",
                    np.array([0.0, y_value, base_center_z]),
                    base_profile_width,
                    split_cross_length,
                    base_profile_height,
                )

        foot_count = int(config.get("base_leveling_foot_count", 0))
        if foot_count not in (0, 4):
            raise ValueError("The concept generator currently supports zero or four leveling feet")
        if foot_count == 4:
            foot_offset = base_half_center - 0.5 * base_profile_width
            base_bottom_z = base_top_z - base_profile_height
            foot_stem_height = float(config.get("base_leveling_foot_stem_height_mm", 20.0))
            foot_stem_radius = 0.5 * float(config.get("base_leveling_foot_stem_diameter_mm", 24.0))
            foot_pad_radius = 0.5 * float(config.get("base_leveling_foot_pad_diameter_mm", 60.0))
            foot_pad_thickness = float(config.get("base_leveling_foot_pad_thickness_mm", 8.0))
            for x_sign in (-1.0, 1.0):
                for y_sign in (-1.0, 1.0):
                    stem_top = np.array([x_sign * foot_offset, y_sign * foot_offset, base_bottom_z])
                    stem_bottom = stem_top - foot_stem_height * z_axis
                    add_cylinder(model, "base", stem_bottom, stem_top, foot_stem_radius, 24)
                    add_cylinder(
                        model,
                        "base",
                        stem_bottom - foot_pad_thickness * z_axis,
                        stem_bottom,
                        foot_pad_radius,
                        32,
                    )

        if bool(config.get("frame_base_supports_enabled", False)):
            support_section = float(config.get("frame_support_primary_section_mm", 40.0))
            brace_section = float(config.get("frame_support_brace_section_mm", 25.0))
            node_plate_width = float(config.get("frame_support_node_plate_width_mm", 100.0))
            node_plate_height = float(config.get("frame_support_node_plate_height_mm", 80.0))
            node_plate_thickness = float(config.get("frame_support_node_plate_thickness_mm", 8.0))
            corner_anchor = base_half_center - 0.5 * base_profile_width
            side_anchor = base_half_center - 2.5 * base_profile_width
            support_azimuth_offset = float(config.get("frame_arch_azimuth_offset_deg", 0.0))
            for support_index in range(4):
                support_azimuth = math.radians(support_azimuth_offset + 90.0 * support_index)
                radial_xy = np.array([math.cos(support_azimuth), math.sin(support_azimuth), 0.0])
                tangent_xy = np.array([-math.sin(support_azimuth), math.cos(support_azimuth), 0.0])
                x_sign = 1.0 if radial_xy[0] >= 0.0 else -1.0
                y_sign = 1.0 if radial_xy[1] >= 0.0 else -1.0
                ring_node = radius * radial_xy
                plate_front = ring_node + 0.5 * node_plate_thickness * radial_xy
                add_oriented_box(
                    model,
                    "frame_support",
                    plate_front,
                    radial_xy,
                    tangent_xy,
                    z_axis,
                    node_plate_width,
                    node_plate_height,
                    node_plate_thickness,
                )
                node_outer = ring_node + 1.5 * node_plate_thickness * radial_xy
                corner_start = np.array([x_sign * corner_anchor, y_sign * corner_anchor, base_top_z])
                first_side_start = np.array([x_sign * side_anchor, y_sign * base_half_center, base_top_z])
                second_side_start = np.array([x_sign * base_half_center, y_sign * side_anchor, base_top_z])
                add_box_between(
                    model,
                    "frame_support",
                    corner_start,
                    node_outer - 8.0 * z_axis,
                    support_section,
                )
                add_box_between(
                    model,
                    "frame_support",
                    first_side_start,
                    node_outer - 30.0 * tangent_xy - 22.0 * z_axis,
                    brace_section,
                )
                add_box_between(
                    model,
                    "frame_support",
                    second_side_start,
                    node_outer + 30.0 * tangent_xy - 22.0 * z_axis,
                    brace_section,
                )

    if bool(config.get("controller_panel_enabled", False)):
        support_mode = str(config.get("controller_panel_support_mode", "frame"))
        panel_center = np.array(config.get("controller_panel_front_center_mm", [0.0, -336.0, -105.0]), dtype=float)
        panel_width = float(config.get("controller_panel_width_mm", 270.0))
        panel_height = float(config.get("controller_panel_height_mm", 70.0))
        panel_thickness = float(config.get("controller_panel_thickness_mm", 4.0))
        if support_mode == "distributed_base":
            if not bool(config.get("unified_base_enabled", False)):
                raise ValueError("Distributed controller panels require the unified base")
            controller_centers = config.get("vendor_spot_controller_centers_world_mm", [])
            controller_azimuths = config.get("vendor_spot_controller_outward_azimuths_deg", [])
            if len(controller_centers) != 4 or len(controller_azimuths) != 4:
                raise ValueError("Distributed controller panels require four centers and four outward azimuths")
            panel_mount_radius = float(config.get("controller_panel_mount_radius_mm", 340.0))
            panel_center_z = float(config.get("controller_panel_center_z_mm", -78.0))
            support_offset = float(config.get("controller_panel_support_offset_mm", 25.0))
            support_width = float(config.get("controller_panel_support_width_mm", 20.0))
            base_top_z = float(config["base_frame_top_z_mm"])
            base_profile_width = float(config.get("base_extrusion_width_mm", 40.0))
            base_half_center = 0.5 * (float(config["base_frame_outer_size_mm"]) - base_profile_width)
            support_top_z = panel_center_z + 0.5 * panel_height
            for azimuth_deg in controller_azimuths:
                azimuth_rad = math.radians(float(azimuth_deg))
                radial_xy = np.array([math.cos(azimuth_rad), math.sin(azimuth_rad), 0.0])
                tangent_xy = np.array([-math.sin(azimuth_rad), math.cos(azimuth_rad), 0.0])
                distributed_panel_center = panel_mount_radius * radial_xy + panel_center_z * z_axis
                add_oriented_box(
                    model,
                    "controller_panel",
                    distributed_panel_center,
                    radial_xy,
                    tangent_xy,
                    z_axis,
                    panel_width,
                    panel_height,
                    panel_thickness,
                )
                for tangent_sign in (-1.0, 1.0):
                    add_oriented_box(
                        model,
                        "controller_panel",
                        base_half_center * radial_xy
                        + tangent_sign * support_offset * tangent_xy
                        + base_top_z * z_axis,
                        z_axis,
                        tangent_xy,
                        radial_xy,
                        support_width,
                        base_profile_width,
                        support_top_z - base_top_z,
                    )
        else:
            panel_outward = np.array([0.0, -1.0, 0.0])
            panel_group = "controller_panel" if support_mode == "base" else "mount"
            add_oriented_box(
                model,
                panel_group,
                panel_center,
                panel_outward,
                x_axis,
                z_axis,
                panel_width,
                panel_height,
                panel_thickness,
            )
        if support_mode == "base":
            if not bool(config.get("unified_base_enabled", False)):
                raise ValueError("A base-mounted controller panel requires the unified base")
            support_x = float(config.get("controller_panel_support_x_mm", 105.0))
            support_width = float(config.get("controller_panel_support_width_mm", 20.0))
            base_top_z = float(config["base_frame_top_z_mm"])
            support_top_z = panel_center[2] + 0.5 * panel_height
            support_center_y = panel_center[1] + 0.5 * float(config.get("base_extrusion_width_mm", 40.0))
            for x_value in (-support_x, support_x):
                add_axis_aligned_box(
                    model,
                    "controller_panel",
                    np.array([x_value, support_center_y, 0.5 * (base_top_z + support_top_z)]),
                    support_width,
                    float(config.get("base_extrusion_width_mm", 40.0)),
                    support_top_z - base_top_z,
                )
        elif support_mode != "distributed_base":
            support_x = float(config.get("controller_panel_support_x_mm", 110.0))
            support_radius = 0.5 * float(config.get("controller_panel_support_diameter_mm", 10.0))
            ring_y = -math.sqrt(max(0.0, radius * radius - support_x * support_x))
            panel_top_z = panel_center[2] + 0.5 * panel_height
            for x_value in (-support_x, support_x):
                add_cylinder(
                    model,
                    "mount",
                    np.array([x_value, ring_y, 0.0]),
                    np.array([x_value, panel_center[1], panel_top_z]),
                    support_radius,
                    20,
                )

    pin_count = int(config.get("stage_locator_pin_count", 0))
    pin_circle_radius = float(config.get("stage_locator_pin_circle_radius", 0.0))
    pin_radius = 0.5 * float(config.get("stage_locator_pin_diameter", 0.0))
    pin_height = float(config.get("stage_locator_pin_height", 0.0))
    if pin_count > 0 and pin_radius > 0.0 and pin_height > 0.0:
        for index in range(pin_count):
            pin_angle = 2.0 * math.pi * index / pin_count
            pin_center = np.array(
                [pin_circle_radius * math.cos(pin_angle), pin_circle_radius * math.sin(pin_angle), stage_top]
            )
            add_cylinder(model, "mount", pin_center, pin_center + pin_height * z_axis, pin_radius, 20)

    fallback_mount_size = float(config.get("module_mount_plate_size", 64.0))
    camera_mount_size = float(config.get("camera_mount_plate_size", fallback_mount_size))
    light_mount_size = float(config.get("light_mount_plate_size", fallback_mount_size))
    mount_thickness = float(config["module_mount_plate_thickness"])
    camera_body_placeholder_enabled = bool(config.get("camera_body_placeholder_enabled", True))
    camera_lens_placeholder_enabled = bool(config.get("camera_lens_placeholder_enabled", True))
    ring_light_placeholder_enabled = bool(config.get("ring_light_placeholder_enabled", True))
    oblique_light_placeholders_enabled = bool(config.get("oblique_light_placeholders_enabled", True))
    legacy_module_mount_plates_enabled = bool(config.get("legacy_module_mount_plates_enabled", True))
    vendor_adapter_geometry_enabled = bool(config.get("vendor_adapter_geometry_enabled", False))
    camera_polar = float(config.get("camera_polar_angle_deg", 0.0))
    camera_azimuth = float(config.get("camera_azimuth_deg", 0.0))
    camera_reference = light_position(camera_radius, camera_polar, camera_azimuth)
    camera_outward = normalized(camera_reference)
    camera_width_axis, camera_height_axis = module_axes(camera_outward, camera_azimuth)
    camera_lens_length = float(config["camera_lens_length"])
    ring_axial_offset = float(config.get("ring_light_axial_offset", -0.5 * float(config["ring_light_thickness"])))
    ring_center = camera_reference + ring_axial_offset * camera_outward
    if ring_light_placeholder_enabled:
        add_annular_prism(
            model,
            "ring_light",
            ring_center,
            camera_outward,
            0.5 * float(config["ring_light_outer_diameter"]),
            0.5 * float(config["ring_light_inner_diameter"]),
            float(config["ring_light_thickness"]),
            64,
        )
    if camera_lens_placeholder_enabled:
        add_cylinder(
            model,
            "camera_lens",
            camera_reference,
            camera_reference + camera_lens_length * camera_outward,
            0.5 * float(config["camera_lens_diameter"]),
            36,
        )
    camera_mount_aperture = float(config.get("camera_mount_aperture_diameter", 0.0))
    if legacy_module_mount_plates_enabled or vendor_adapter_geometry_enabled:
        if camera_mount_aperture > 0.0:
            add_annular_prism(
                model,
                "mount",
                camera_reference + (camera_lens_length + 0.5 * mount_thickness) * camera_outward,
                camera_outward,
                0.5 * camera_mount_size,
                0.5 * camera_mount_aperture,
                mount_thickness,
                48,
            )
        else:
            add_oriented_box(
                model,
                "mount",
                camera_reference + camera_lens_length * camera_outward,
                camera_outward,
                camera_width_axis,
                camera_height_axis,
                camera_mount_size,
                camera_mount_size,
                mount_thickness,
            )
    if camera_body_placeholder_enabled:
        add_oriented_box(
            model,
            "camera",
            camera_reference + (camera_lens_length + mount_thickness) * camera_outward,
            camera_outward,
            camera_width_axis,
            camera_height_axis,
            float(config["camera_body_width"]),
            float(config["camera_body_height"]),
            float(config["camera_body_depth"]),
        )

    if vendor_adapter_geometry_enabled:
        station_thickness = float(config["module_mount_plate_thickness"])
        rail_radius = 0.5 * float(config.get("camera_rail_tube_diameter", config["frame_tube_diameter"]))
        station_radial_offset = float(
            config.get("camera_station_radial_offset_mm", max(rail_radius, frame_radius) + 0.5 * station_thickness)
        )
        station_inner_face = camera_reference + (station_radial_offset - 0.5 * station_thickness) * camera_outward
        station_outer_face = camera_reference + (station_radial_offset + 0.5 * station_thickness) * camera_outward
        camera_plate_inner_face = camera_reference + camera_lens_length * camera_outward
        standoff_radius = 0.5 * float(config.get("adapter_standoff_diameter_mm", 5.0))
        camera_standoff_offset = float(config.get("camera_adapter_standoff_radius_mm", 22.0))
        for phase_deg in (45.0, 135.0, 225.0, 315.0):
            phase = math.radians(phase_deg)
            transverse_offset = camera_standoff_offset * (
                math.cos(phase) * camera_width_axis + math.sin(phase) * camera_height_axis
            )
            add_cylinder(
                model,
                "mount",
                station_outer_face + transverse_offset,
                camera_plate_inner_face + transverse_offset,
                standoff_radius,
                20,
            )

        ring_rear_face = ring_center + 0.5 * float(config["ring_light_thickness"]) * camera_outward
        ring_standoff_offset = float(config.get("ring_adapter_standoff_offset_mm", 38.0))
        for height_sign in (-1.0, 1.0):
            transverse_offset = height_sign * ring_standoff_offset * camera_height_axis
            add_cylinder(
                model,
                "mount",
                ring_rear_face + transverse_offset,
                station_inner_face + transverse_offset,
                standoff_radius,
                20,
            )

    light_points = []
    for index, azimuth in enumerate(light_azimuths, start=1):
        point = light_position(light_radius, light_angle, azimuth)
        light_points.append(point)
        outward = normalized(point)
        width_axis, height_axis = module_axes(outward, azimuth)
        lens_length = float(config["light_lens_length"])
        if oblique_light_placeholders_enabled:
            add_cylinder(
                model,
                "light_optic",
                point,
                point + lens_length * outward,
                0.5 * float(config["light_aperture_diameter"]),
                30,
            )
            if legacy_module_mount_plates_enabled:
                add_oriented_box(
                    model,
                    "mount",
                    point + lens_length * outward,
                    outward,
                    width_axis,
                    height_axis,
                    light_mount_size,
                    light_mount_size,
                    mount_thickness,
                )
            add_oriented_box(
                model,
                "light",
                point + (lens_length + mount_thickness) * outward,
                outward,
                width_axis,
                height_axis,
                float(config["light_body_width"]),
                float(config["light_body_height"]),
                float(config["light_body_depth"]),
            )

        if vendor_adapter_geometry_enabled:
            plate_inner_face = point + float(config.get("light_vendor_mount_radial_offset_mm", 46.5)) * outward
            light_bracket_mode = str(config.get("light_bracket_mode", "frame_standoffs"))
            plate_group = "light_bracket" if light_bracket_mode == "base_triangulated" else "mount"
            add_oriented_box(
                model,
                plate_group,
                plate_inner_face,
                outward,
                width_axis,
                height_axis,
                light_mount_size,
                light_mount_size,
                mount_thickness,
            )
            if light_bracket_mode == "base_triangulated":
                if not bool(config.get("unified_base_enabled", False)):
                    raise ValueError("Base-mounted light brackets require the unified base")
                base_outer_size = float(config["base_frame_outer_size_mm"])
                base_profile_width = float(config.get("base_extrusion_width_mm", 40.0))
                base_half_center = 0.5 * (base_outer_size - base_profile_width)
                base_top_z = float(config["base_frame_top_z_mm"])
                radial_xy = normalized(np.array([point[0], point[1], 0.0]))
                mast_radius = base_half_center + float(config.get("light_bracket_mast_radial_offset_mm", 5.0))
                mast_tangent_offset = float(config.get("light_bracket_mast_tangent_offset_mm", 85.0))
                mast_top_z = float(config.get("light_bracket_mast_top_z_mm", 70.0))
                mast_tangent_width = float(config.get("light_bracket_mast_tangent_width_mm", 40.0))
                mast_radial_width = float(config.get("light_bracket_mast_radial_width_mm", 20.0))
                boom_section = float(config.get("light_bracket_boom_section_mm", 25.0))
                knee_section = float(config.get("light_bracket_knee_section_mm", 20.0))
                knee_start_z = float(config.get("light_bracket_knee_start_z_mm", -10.0))
                if mast_top_z <= base_top_z:
                    raise ValueError("The light bracket mast top must be above the base")
                plate_width_anchor = float(
                    config.get("light_bracket_plate_width_anchor_mm", 0.5 * light_mount_size)
                )
                plate_height_anchor = float(
                    config.get("light_bracket_plate_height_anchor_mm", 0.35 * light_mount_size)
                )
                plate_outer_face = plate_inner_face + mount_thickness * outward
                for tangent_sign in (-1.0, 1.0):
                    mast_xy = mast_radius * radial_xy + tangent_sign * mast_tangent_offset * width_axis
                    add_oriented_box(
                        model,
                        "light_bracket",
                        mast_xy + base_top_z * z_axis,
                        z_axis,
                        width_axis,
                        radial_xy,
                        mast_tangent_width,
                        mast_radial_width,
                        mast_top_z - base_top_z,
                    )
                    upper_anchor = mast_xy + mast_top_z * z_axis
                    upper_plate_anchor = (
                        plate_outer_face
                        + tangent_sign * plate_width_anchor * width_axis
                        + plate_height_anchor * height_axis
                    )
                    lower_anchor = mast_xy + knee_start_z * z_axis
                    lower_plate_anchor = (
                        plate_outer_face
                        + tangent_sign * plate_width_anchor * width_axis
                        - plate_height_anchor * height_axis
                    )
                    add_box_between(
                        model,
                        "light_bracket",
                        upper_anchor,
                        upper_plate_anchor,
                        boom_section,
                    )
                    add_box_between(
                        model,
                        "light_bracket",
                        lower_anchor,
                        lower_plate_anchor,
                        knee_section,
                    )
            else:
                strut_radius = 0.5 * float(config.get("light_adapter_strut_diameter_mm", 8.0))
                plate_anchor_offset = 0.4 * light_mount_size
                clearance_deg = float(config.get("light_frame_clearance_half_angle_deg", 0.0))
                for azimuth_sign, width_sign in ((-1.0, -1.0), (1.0, 1.0)):
                    frame_endpoint = light_position(radius, light_angle, azimuth + azimuth_sign * clearance_deg)
                    add_cylinder(
                        model,
                        "mount",
                        plate_inner_face + width_sign * plate_anchor_offset * width_axis,
                        frame_endpoint,
                        strut_radius,
                        20,
                    )
                for polar_sign, height_sign in ((-1.0, 1.0), (1.0, -1.0)):
                    frame_endpoint = light_position(radius, light_angle + polar_sign * clearance_deg, azimuth)
                    add_cylinder(
                        model,
                        "mount",
                        plate_inner_face + height_sign * plate_anchor_offset * height_axis,
                        frame_endpoint,
                        strut_radius,
                        20,
                    )

    return model, light_points


def triangle_normal(triangle: np.ndarray) -> np.ndarray:
    normal = np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
    length = float(np.linalg.norm(normal))
    return normal / length if length > 1e-12 else np.zeros(3)


def model_bounds(model: MeshModel) -> list[float]:
    triangles = model.triangles()
    if not triangles:
        return [0.0] * 6
    vertices = np.concatenate(triangles, axis=0)
    minimum = np.min(vertices, axis=0)
    maximum = np.max(vertices, axis=0)
    return [float(value) for value in np.concatenate((minimum, maximum))]


def build_generation_report(model: MeshModel, light_points: list[np.ndarray], config: dict[str, float]) -> dict[str, object]:
    report: dict[str, object] = {
        "design_id": str(config.get("design_id", "polycamera_concept")),
        "units": "mm",
        "engineering_status": str(config.get("structural_status", "layout_concept_only")),
        "triangle_count": len(model.triangles()),
        "group_triangle_counts": {group: len(triangles) for group, triangles in model.groups.items()},
        "bounds_mm": [round(value, 3) for value in model_bounds(model)],
        "light_positions_mm": [point.round(3).tolist() for point in light_points],
    }
    if not bool(config.get("unified_base_enabled", False)):
        return report

    optical_radius = float(config["optical_radius"])
    radius = float(config.get("frame_centerline_radius_mm", optical_radius))
    camera_radius = float(config.get("camera_effective_radius_mm", optical_radius))
    light_radius = float(config.get("light_effective_radius_mm", optical_radius))
    frame_radius = 0.5 * float(config["frame_tube_diameter"])
    brace_radius = 0.5 * float(config["brace_tube_diameter"])
    stage_top = -float(config["target_height_above_stage"])
    stage_stack_bottom = stage_top - float(config["stage_thickness"])
    if config.get("stage_mode") == "motorized_turntable":
        stage_stack_bottom -= float(config["turntable_bearing_housing_height"])
    stage_stack_bottom -= float(config["pedestal_height"])
    if config.get("pedestal_shape", "round") == "square":
        stage_stack_bottom -= float(config.get("base_plate_thickness", 0.0))
    base_top_z = float(config["base_frame_top_z_mm"])

    arch_azimuth = math.radians(float(config.get("frame_arch_azimuth_offset_deg", 0.0)))
    arch_axes = (
        np.array([math.cos(arch_azimuth), math.sin(arch_azimuth), 0.0]),
        np.array([-math.sin(arch_azimuth), math.cos(arch_azimuth), 0.0]),
    )
    arch_centerline_clearances = []
    for light_point in light_points:
        arch_centerline_clearances.append(
            min(abs(float(np.dot(light_point, np.cross(axis, np.array([0.0, 0.0, 1.0]))))) for axis in arch_axes)
        )
    minimum_arch_clearance = min(arch_centerline_clearances) if arch_centerline_clearances else 0.0
    required_arch_clearance = frame_radius + 0.5 * max(
        float(config.get("light_body_width", 0.0)),
        float(config.get("light_body_height", 0.0)),
    )

    light_angle = float(config["light_polar_angle_deg"])
    brace_angles = [float(value) for value in config.get("brace_polar_angles_deg", [])]
    brace_centerline_clearances = [
        math.sqrt(
            radius * radius
            + light_radius * light_radius
            - 2.0 * radius * light_radius * math.cos(math.radians(abs(light_angle - brace_angle)))
        )
        for brace_angle in brace_angles
    ]
    minimum_brace_clearance = min(brace_centerline_clearances) if brace_centerline_clearances else None
    required_brace_clearance = brace_radius + 0.5 * max(
        float(config.get("light_body_height", 0.0)),
        float(config.get("light_body_depth", 0.0)),
    )

    base_outer_size = float(config["base_frame_outer_size_mm"])
    base_profile_width = float(config.get("base_extrusion_width_mm", 40.0))
    base_half_center = 0.5 * (base_outer_size - base_profile_width)
    mast_inner_radius = (
        base_half_center
        + float(config.get("light_bracket_mast_radial_offset_mm", 5.0))
        - 0.5 * float(config.get("light_bracket_mast_radial_width_mm", 20.0))
    )
    equator_mast_clearance = mast_inner_radius - (radius + frame_radius)
    stage_contact_error = abs(stage_stack_bottom - base_top_z)
    brace_clearance_passed = minimum_brace_clearance is None or minimum_brace_clearance > required_brace_clearance
    frame_outer_diameter = 2.0 * (radius + frame_radius)
    frame_outer_diameter_target = float(config.get("frame_outer_diameter_target_mm", frame_outer_diameter))
    frame_outer_diameter_error = abs(frame_outer_diameter - frame_outer_diameter_target)

    sample_radius = 0.5 * float(config.get("sample_envelope_diameter_mm", 120.0))
    sample_height = float(config.get("sample_envelope_height_mm", 80.0))
    pin_circle_radius = float(config.get("stage_locator_pin_circle_radius", 0.0))
    pin_radius = 0.5 * float(config.get("stage_locator_pin_diameter", 0.0))
    sample_to_pin_clearance = pin_circle_radius - pin_radius - sample_radius
    pin_to_stage_edge_clearance = 0.5 * float(config["stage_diameter"]) - pin_circle_radius - pin_radius
    required_fixture_clearance = float(config.get("minimum_fixture_radial_clearance_mm", 5.0))

    controller_centers = [np.array(value, dtype=float) for value in config.get("vendor_spot_controller_centers_world_mm", [])]
    light_azimuths = [float(value) for value in config.get("light_azimuth_angles_deg", [])]
    mast_top_z = float(config.get("light_bracket_mast_top_z_mm", 70.0))
    mast_tangent_offset = float(config.get("light_bracket_mast_tangent_offset_mm", 85.0))
    nominal_cable_routes = []
    direct_controller_distances = []
    if len(controller_centers) == len(light_points) == len(light_azimuths):
        for light_point, controller_center, azimuth_deg in zip(light_points, controller_centers, light_azimuths):
            azimuth_rad = math.radians(azimuth_deg)
            radial_xy = np.array([math.cos(azimuth_rad), math.sin(azimuth_rad), 0.0])
            tangent_xy = np.array([-math.sin(azimuth_rad), math.cos(azimuth_rad), 0.0])
            mast_routes = []
            for tangent_sign in (-1.0, 1.0):
                mast_top = (
                    (base_half_center + float(config.get("light_bracket_mast_radial_offset_mm", 5.0))) * radial_xy
                    + tangent_sign * mast_tangent_offset * tangent_xy
                    + mast_top_z * np.array([0.0, 0.0, 1.0])
                )
                mast_routes.append(
                    float(np.linalg.norm(light_point - mast_top) + np.linalg.norm(mast_top - controller_center))
                )
            nominal_cable_routes.append(min(mast_routes))
            direct_controller_distances.append(float(np.linalg.norm(light_point - controller_center)))
    cable_length = float(config.get("spot_head_controller_cable_length_mm", 0.0))
    maximum_nominal_cable_route = max(nominal_cable_routes) if nominal_cable_routes else None
    maximum_direct_controller_distance = max(direct_controller_distances) if direct_controller_distances else None
    light_radius_min = float(config.get("light_effective_radius_min_mm", light_radius))
    light_radius_max = float(config.get("light_effective_radius_max_mm", light_radius))
    camera_radius_min = float(config.get("camera_effective_radius_min_mm", camera_radius))
    camera_radius_max = float(config.get("camera_effective_radius_max_mm", camera_radius))
    camera_radius_target = float(config.get("camera_effective_radius_target_mm", camera_radius))
    light_radius_target = float(config.get("light_effective_radius_target_mm", light_radius))
    camera_station_plate_size = float(config.get("camera_station_plate_size", 0.0))
    camera_station_plate_size_target = float(
        config.get("camera_station_plate_size_target_mm", camera_station_plate_size)
    )
    camera_station_anchor_radius = float(config.get("fixed_camera_station_anchor_radius_mm", 0.0))
    camera_station_anchor_radius_target = float(
        config.get("fixed_camera_station_anchor_radius_target_mm", camera_station_anchor_radius)
    )

    report["structural_concept"] = {
        "base_outer_size_mm": base_outer_size,
        "base_profile_mm": [base_profile_width, float(config.get("base_extrusion_height_mm", 40.0))],
        "base_top_z_mm": base_top_z,
        "frame_centerline_radius_mm": radius,
        "frame_outer_diameter_mm": round(frame_outer_diameter, 3),
        "frame_outer_diameter_target_mm": frame_outer_diameter_target,
        "camera_effective_radius_mm": camera_radius,
        "camera_effective_radius_target_mm": camera_radius_target,
        "light_effective_radius_mm": light_radius,
        "light_effective_radius_target_mm": light_radius_target,
        "camera_station_plate_size_mm": camera_station_plate_size,
        "camera_station_plate_size_target_mm": camera_station_plate_size_target,
        "fixed_camera_station_anchor_radius_mm": camera_station_anchor_radius,
        "fixed_camera_station_anchor_radius_target_mm": camera_station_anchor_radius_target,
        "stage_stack_bottom_z_mm": stage_stack_bottom,
        "stage_to_base_contact_error_mm": round(stage_contact_error, 6),
        "frame_support_count": 4 if bool(config.get("frame_base_supports_enabled", False)) else 0,
        "light_bracket_count": len(light_points) if config.get("light_bracket_mode") == "base_triangulated" else 0,
        "minimum_primary_rib_to_light_centerline_mm": round(minimum_arch_clearance, 3),
        "required_primary_rib_to_light_envelope_mm": round(required_arch_clearance, 3),
        "minimum_latitude_brace_to_light_centerline_mm": (
            None if minimum_brace_clearance is None else round(minimum_brace_clearance, 3)
        ),
        "required_latitude_brace_to_light_envelope_mm": round(required_brace_clearance, 3),
        "equator_ring_to_light_mast_clearance_mm": round(equator_mast_clearance, 3),
        "sample_envelope_mm": [2.0 * sample_radius, sample_height],
        "sample_to_locator_pin_clearance_mm": round(sample_to_pin_clearance, 3),
        "locator_pin_to_stage_edge_clearance_mm": round(pin_to_stage_edge_clearance, 3),
        "maximum_direct_head_to_controller_distance_mm": (
            None if maximum_direct_controller_distance is None else round(maximum_direct_controller_distance, 3)
        ),
        "maximum_nominal_routed_head_to_controller_length_mm": (
            None if maximum_nominal_cable_route is None else round(maximum_nominal_cable_route, 3)
        ),
        "available_head_to_controller_cable_length_mm": cable_length,
        "checks": {
            "stage_stack_contacts_common_base": stage_contact_error <= 1e-6,
            "frame_outer_diameter_matches_target": frame_outer_diameter_error <= 1e-6,
            "camera_effective_radius_within_frozen_range": camera_radius_min <= camera_radius <= camera_radius_max,
            "light_effective_radius_within_frozen_range": light_radius_min <= light_radius <= light_radius_max,
            "camera_effective_radius_matches_frozen_target": abs(camera_radius - camera_radius_target) <= 1e-6,
            "light_effective_radius_matches_frozen_target": abs(light_radius - light_radius_target) <= 1e-6,
            "camera_station_plate_matches_frozen_target": (
                abs(camera_station_plate_size - camera_station_plate_size_target) <= 1e-6
            ),
            "camera_station_anchor_matches_frozen_target": (
                abs(camera_station_anchor_radius - camera_station_anchor_radius_target) <= 1e-6
            ),
            "four_direct_frame_supports": bool(config.get("frame_base_supports_enabled", False)),
            "four_base_mounted_light_brackets": (
                bool(config.get("vendor_adapter_geometry_enabled", False))
                and config.get("light_bracket_mode") == "base_triangulated"
                and len(light_points) == 4
                and bool(model.groups.get("light_bracket"))
            ),
            "primary_ribs_clear_light_envelopes": minimum_arch_clearance > required_arch_clearance,
            "latitude_braces_clear_light_envelopes": brace_clearance_passed,
            "light_masts_clear_equator_ring": equator_mast_clearance > 0.0,
            "sample_envelope_clears_locator_pins": sample_to_pin_clearance >= required_fixture_clearance,
            "locator_pins_remain_on_stage": pin_to_stage_edge_clearance >= 0.0,
            "nominal_controller_cable_routes_fit": (
                maximum_nominal_cable_route is not None
                and cable_length > 0.0
                and maximum_nominal_cable_route <= cable_length
            ),
            "controller_panel_is_base_mounted": (
                bool(config.get("controller_panel_enabled", False))
                and config.get("controller_panel_support_mode") in ("base", "distributed_base")
                and bool(model.groups.get("controller_panel"))
            ),
            "turntable_excluded": config.get("stage_mode") != "motorized_turntable",
        },
        "limitations": [
            "Concept geometry only; extrusion series, fasteners, clamp details, and tolerances are not released.",
            "Clearance checks use conservative envelope distances, not full OEM-body collision analysis.",
            "Cable-route length follows a nominal head-to-mast-to-controller polyline and still needs a flexible routing study.",
            "Stiffness, strength, modal response, and loaded stability still require calculation and test.",
        ],
    }
    checks = report["structural_concept"]["checks"]
    report["status"] = "complete" if all(checks.values()) else "failed_checks"
    return report


def write_binary_stl(model: MeshModel, path: Path, design_id: str) -> None:
    triangles = model.triangles()
    header = f"{design_id}; units=mm".encode("ascii").ljust(80, b" ")[:80]
    with path.open("wb") as handle:
        handle.write(header)
        handle.write(struct.pack("<I", len(triangles)))
        for triangle in triangles:
            normal = triangle_normal(triangle)
            values = [*normal, *triangle[0], *triangle[1], *triangle[2]]
            handle.write(struct.pack("<12fH", *values, 0))


def hex_to_rgb(color: str) -> tuple[float, float, float]:
    color = color.lstrip("#")
    return tuple(int(color[index : index + 2], 16) / 255.0 for index in (0, 2, 4))


def write_obj(model: MeshModel, path: Path, design_id: str) -> None:
    mtl_path = path.with_suffix(".mtl")
    with mtl_path.open("w", encoding="ascii", newline="\n") as material_file:
        for group, color in COLORS.items():
            red, green, blue = hex_to_rgb(color)
            material_file.write(f"newmtl {group}\nKd {red:.6f} {green:.6f} {blue:.6f}\nKa 0.08 0.08 0.08\n\n")

    vertex_index = 1
    with path.open("w", encoding="ascii", newline="\n") as handle:
        handle.write(f"# {design_id}; units=mm\n")
        handle.write(f"mtllib {mtl_path.name}\n")
        for group, triangles in model.groups.items():
            handle.write(f"g {group}\nusemtl {group}\n")
            for triangle in triangles:
                for vertex in triangle:
                    handle.write(f"v {vertex[0]:.6f} {vertex[1]:.6f} {vertex[2]:.6f}\n")
                handle.write(f"f {vertex_index} {vertex_index + 1} {vertex_index + 2}\n")
                vertex_index += 3


def add_sample_envelope_3d(ax: plt.Axes, stage_top: float, diameter: float, height: float) -> None:
    radius = 0.5 * diameter
    z_values = np.linspace(stage_top, stage_top + height, 9)
    angles = np.linspace(0.0, 2.0 * math.pi, 80)
    for z_value in (z_values[0], z_values[-1]):
        ax.plot(radius * np.cos(angles), radius * np.sin(angles), z_value, color="#8E5C9B", linewidth=1.0, alpha=0.65)
    for angle in np.linspace(0.0, 2.0 * math.pi, 12, endpoint=False):
        ax.plot(
            [radius * math.cos(angle)] * 2,
            [radius * math.sin(angle)] * 2,
            [z_values[0], z_values[-1]],
            color="#8E5C9B",
            linewidth=0.7,
            alpha=0.45,
        )


def render_isometric(model: MeshModel, light_points: list[np.ndarray], config: dict[str, float], path: Path) -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    figure = plt.figure(figsize=(14.5, 10), facecolor="#F7F5F0")
    ax = figure.add_subplot(111, projection="3d")
    ax.set_facecolor("#F7F5F0")

    for group, triangles in model.groups.items():
        collection = Poly3DCollection(
            triangles,
            facecolors=COLORS[group],
            alpha=1.0,
            shade=True,
        )
        ax.add_collection3d(collection)

    origin = np.zeros(3)
    for point in light_points:
        ax.plot(
            [point[0], origin[0]],
            [point[1], origin[1]],
            [point[2], origin[2]],
            color="#D1812B",
            linestyle=(0, (4, 4)),
            linewidth=1.2,
            alpha=0.65,
        )

    optical_radius = float(config["optical_radius"])
    radius = float(config.get("frame_centerline_radius_mm", optical_radius))
    camera_radius = float(config.get("camera_effective_radius_mm", optical_radius))
    light_radius = float(config.get("light_effective_radius_mm", optical_radius))
    for polar_angle in config["candidate_polar_angles_deg"]:
        if abs(float(polar_angle) - float(config["light_polar_angle_deg"])) < 1e-9:
            continue
        points = np.array(
            [
                light_position(light_radius, float(polar_angle), float(azimuth))
                for azimuth in config.get("light_azimuth_angles_deg", [0.0, 90.0, 180.0, 270.0])
            ]
        )
        ax.scatter(
            points[:, 0],
            points[:, 1],
            points[:, 2],
            s=58,
            facecolors="none",
            edgecolors="#B76E79",
            linewidths=1.5,
            depthshade=False,
        )

    camera_polar = float(config.get("camera_polar_angle_deg", 0.0))
    camera_azimuth = float(config.get("camera_azimuth_deg", 0.0))
    camera_reference = light_position(camera_radius, camera_polar, camera_azimuth)
    camera_outward = normalized(camera_reference)
    camera_stations = [float(value) for value in config.get("camera_station_polar_angles_deg", [camera_polar])]
    if bool(config.get("camera_rail_enabled", False)):
        station_points = np.array([light_position(radius, value, camera_azimuth) for value in camera_stations])
        ax.scatter(
            station_points[:, 0],
            station_points[:, 1],
            station_points[:, 2],
            s=72,
            facecolors="none",
            edgecolors=COLORS["camera"],
            linewidths=1.8,
            depthshade=False,
        )

    stage_top = -float(config["target_height_above_stage"])
    sample_diameter = float(config.get("sample_envelope_diameter_mm", 120.0))
    sample_height = float(config.get("sample_envelope_height_mm", 80.0))
    add_sample_envelope_3d(ax, stage_top, sample_diameter, sample_height)
    if config.get("stage_mode") == "motorized_turntable":
        turn_angles = np.linspace(math.radians(20.0), math.radians(310.0), 80)
        turn_radius = 88.0
        ax.plot(
            turn_radius * np.cos(turn_angles),
            turn_radius * np.sin(turn_angles),
            np.full_like(turn_angles, stage_top + 5.0),
            color="#315F8D",
            linewidth=1.8,
        )
        ax.scatter(
            [turn_radius * math.cos(turn_angles[-1])],
            [turn_radius * math.sin(turn_angles[-1])],
            [stage_top + 5.0],
            color="#315F8D",
            s=32,
            marker=">",
            depthshade=False,
        )
    ax.scatter([0], [0], [0], s=30, color="#6A087A", depthshade=False)
    ax.text(8, 8, 8, "O  measurement center", color="#6A087A", fontsize=10, weight="bold")
    camera_label_position = camera_reference + (
        float(config["camera_lens_length"])
        + float(config["module_mount_plate_thickness"])
        + float(config["camera_body_depth"])
        + 18.0
    ) * camera_outward
    camera_label = "Fixed top camera" if bool(config.get("fixed_camera_mount_enabled", False)) else "Indexed camera"
    ax.text(*camera_label_position, camera_label, color=COLORS["camera"], fontsize=11, ha="center", weight="bold")
    stage_label = "motorized index table" if config.get("stage_mode") == "motorized_turntable" else "150 mm stage"
    ax.text(70, -35, stage_top + 8, stage_label, color="#44484C", fontsize=9)
    ax.text(
        0.5 * sample_diameter + 2.0,
        12,
        stage_top + 0.55 * sample_height,
        f"{sample_diameter:g} x {sample_height:g} mm envelope",
        color="#7A3E86",
        fontsize=9,
    )
    for index, point in enumerate(light_points, start=1):
        label_position = point + 32.0 * normalized(point)
        ax.text(*label_position, f"L{index}", color="#8A4F13", fontsize=9, weight="bold")

    angle_values = np.linspace(0.0, math.radians(float(config["light_polar_angle_deg"])), 30)
    guide_radius = 105.0
    ax.plot(
        guide_radius * np.sin(angle_values),
        np.zeros_like(angle_values),
        guide_radius * np.cos(angle_values),
        color="#6A087A",
        linewidth=1.6,
    )
    ax.text(62, 0, 93, "50 deg", color="#6A087A", fontsize=9)

    ax.set_xlim(-410, 410)
    ax.set_ylim(-410, 410)
    if bool(config.get("unified_base_enabled", False)):
        ax.set_zlim(-215, 480)
        ax.set_box_aspect((820, 820, 695), zoom=1.16)
    else:
        ax.set_zlim(-145, 430)
        ax.set_box_aspect((820, 820, 575), zoom=1.28)
    ax.view_init(elev=24, azim=-52)
    ax.set_proj_type("persp", focal_length=0.95)
    ax.set_axis_off()
    design_label = str(config.get("design_label", "concept v1"))
    camera_model = str(config.get("camera_model", "placeholder DoFP camera"))
    focal_length = config.get("camera_lens_nominal_focal_length")
    lens_label = f"{float(focal_length):g} mm lens candidate" if focal_length is not None else "lens candidate pending"
    brace_text = "/".join(f"{float(value):g}" for value in config.get("brace_polar_angles_deg", [config["light_polar_angle_deg"]]))
    station_text = "/".join(f"{value:g}" for value in camera_stations)
    stage_mode_text = "motor index + lock" if config.get("stage_mode") == "motorized_turntable" else "fixed stage"
    apex_angle = float(config.get("apex_clearance_polar_angle_deg", 0.0))
    if apex_angle > 0.0 and bool(config.get("fixed_camera_mount_enabled", False)):
        main_ribs_text = "2 diagonal arches + apex ring"
    else:
        main_ribs_text = "2 split arches" if apex_angle > 0.0 else "2 full arches"
    apex_text = ""
    if apex_angle > 0.0:
        apex_clear_diameter = 2.0 * (
            radius * math.sin(math.radians(apex_angle)) - 0.5 * float(config["frame_tube_diameter"])
        )
        apex_text = f"Apex opening       {apex_clear_diameter:.0f} mm clear\n"
    rail_text = ""
    if bool(config.get("camera_rail_enabled", False)):
        rail_text = (
            f"Camera rails       {int(config.get('camera_rail_count', 1))} @ "
            f"{float(config.get('camera_rail_spacing', 0.0)):g} mm\n"
        )
    camera_motion_text = (
        "Camera             fixed top\n"
        if bool(config.get("fixed_camera_mount_enabled", False))
        else f"Camera stations    {station_text} deg\n"
    )
    light_motion_text = (
        "Lights             fixed 50 deg\n"
        if config.get("light_bracket_mode") == "base_triangulated"
        else "Lights             indexed 25/50/70 deg\n"
    )
    base_text = ""
    if bool(config.get("unified_base_enabled", False)):
        base_text = (
            f"Unified base       {float(config['base_frame_outer_size_mm']):g} mm square\n"
            f"Extrusion          {float(config.get('base_extrusion_width_mm', 40.0)):g} x "
            f"{float(config.get('base_extrusion_height_mm', 40.0)):g} mm\n"
        )
    frame_outer_diameter = 2.0 * (radius + 0.5 * float(config["frame_tube_diameter"]))
    figure.suptitle(f"PolyCamera hemispherical rig - {design_label}", x=0.5, y=0.965, fontsize=21, weight="bold", color="#252229")
    figure.text(
        0.5,
        0.925,
        f"Frame OD {frame_outer_diameter:g} | camera R{camera_radius:g} | lights R{light_radius:g} @ 50 deg | {lens_label}",
        ha="center",
        fontsize=11,
        color="#625D66",
    )
    figure.text(
        0.065,
        0.72,
        "MECHANICAL LAYOUT\n\n"
        f"Frame outside      {frame_outer_diameter:g} mm dia\n"
        f"Main ribs          {main_ribs_text}\n"
        f"{apex_text}"
        f"Latitude braces    {brace_text} deg\n"
        f"Stage              {float(config['stage_diameter']):g} mm dia\n"
        f"{base_text}"
        f"Object envelope    {sample_diameter:g} x {sample_height:g} mm\n\n"
        "MOTION STRATEGY\n\n"
        f"{rail_text}"
        f"{camera_motion_text}"
        f"{light_motion_text}"
        f"Stage              {stage_mode_text}\n"
        "Exposure           all axes locked",
        ha="left",
        va="top",
        fontsize=10.5,
        linespacing=1.35,
        color="#39353D",
        bbox={"boxstyle": "round,pad=1.0", "facecolor": "#FFFFFF", "edgecolor": "#D9D4CB", "alpha": 0.94},
    )
    figure.text(
        0.03,
        0.03,
        str(
            config.get(
                "review_footer_note",
                "Envelope model only. Module bodies extend outside the 600 mm optical sphere.",
            )
        ),
        fontsize=9,
        color="#77717B",
    )
    figure.savefig(path, dpi=170, bbox_inches="tight", facecolor=figure.get_facecolor())
    plt.close(figure)


def projected_box(center: np.ndarray, width_axis: np.ndarray, depth_axis: np.ndarray, width: float, depth: float, indices: tuple[int, int]) -> np.ndarray:
    points = []
    for depth_sign, width_sign in ((-1, -1), (-1, 1), (1, 1), (1, -1)):
        point = center + 0.5 * width_sign * width * width_axis + 0.5 * depth_sign * depth * depth_axis
        points.append([point[indices[0]], point[indices[1]]])
    return np.array(points)


def convex_hull_2d(points: np.ndarray) -> np.ndarray:
    unique = sorted(set((float(point[0]), float(point[1])) for point in points))
    if len(unique) <= 2:
        return np.array(unique)

    def cross(origin: tuple[float, float], first: tuple[float, float], second: tuple[float, float]) -> float:
        return (first[0] - origin[0]) * (second[1] - origin[1]) - (first[1] - origin[1]) * (second[0] - origin[0])

    lower: list[tuple[float, float]] = []
    for point in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0.0:
            lower.pop()
        lower.append(point)
    upper: list[tuple[float, float]] = []
    for point in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0.0:
            upper.pop()
        upper.append(point)
    return np.array(lower[:-1] + upper[:-1])


def projected_oriented_box(
    front_center: np.ndarray,
    outward: np.ndarray,
    width_axis: np.ndarray,
    height_axis: np.ndarray,
    width: float,
    height: float,
    depth: float,
    indices: tuple[int, int],
) -> np.ndarray:
    corners = oriented_box_corners(front_center, outward, width_axis, height_axis, width, height, depth)
    return convex_hull_2d(corners[:, [indices[0], indices[1]]])


def projected_circle(
    center: np.ndarray,
    normal: np.ndarray,
    radius: float,
    indices: tuple[int, int],
    segments: int = 72,
) -> np.ndarray:
    first, second = basis_perpendicular_to(normal)
    angles = np.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)
    points = np.array([center + radius * (math.cos(angle) * first + math.sin(angle) * second) for angle in angles])
    return points[:, [indices[0], indices[1]]]


def add_dimension(ax: plt.Axes, start: tuple[float, float], end: tuple[float, float], text: str, offset: tuple[float, float] = (0.0, 0.0)) -> None:
    ax.annotate("", xy=end, xytext=start, arrowprops={"arrowstyle": "<->", "color": "#6A087A", "linewidth": 1.1})
    midpoint = ((start[0] + end[0]) * 0.5 + offset[0], (start[1] + end[1]) * 0.5 + offset[1])
    ax.text(*midpoint, text, color="#6A087A", fontsize=9, ha="center", va="center", backgroundcolor="#FFFFFFD8")


def render_orthographic(config: dict[str, float], svg_path: Path, png_path: Path) -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    optical_radius = float(config["optical_radius"])
    radius = float(config.get("frame_centerline_radius_mm", optical_radius))
    camera_radius = float(config.get("camera_effective_radius_mm", optical_radius))
    light_radius = float(config.get("light_effective_radius_mm", optical_radius))
    frame_width = float(config["frame_tube_diameter"])
    angle = float(config["light_polar_angle_deg"])
    rho = light_radius * math.sin(math.radians(angle))
    stage_top = -float(config["target_height_above_stage"])
    stage_radius = 0.5 * float(config["stage_diameter"])
    stage_thickness = float(config["stage_thickness"])
    brace_angles = config.get("brace_polar_angles_deg", [angle])
    apex_clearance_deg = float(config.get("apex_clearance_polar_angle_deg", 0.0))
    apex_clearance = math.radians(apex_clearance_deg)
    apex_radius = radius * math.sin(apex_clearance)
    apex_height = radius * math.cos(apex_clearance)
    design_label = str(config.get("design_label", "concept v1"))
    camera_polar = float(config.get("camera_polar_angle_deg", 0.0))
    camera_azimuth = float(config.get("camera_azimuth_deg", 0.0))
    camera_reference = light_position(camera_radius, camera_polar, camera_azimuth)
    camera_outward = normalized(camera_reference)
    camera_width_axis, camera_height_axis = module_axes(camera_outward, camera_azimuth)
    camera_stations = [float(value) for value in config.get("camera_station_polar_angles_deg", [camera_polar])]
    rail_paths: list[np.ndarray] = []
    camera_station_geometry: list[tuple[np.ndarray, np.ndarray]] = []
    if bool(config.get("camera_rail_enabled", False)):
        rail_azimuth = math.radians(float(config.get("camera_rail_azimuth_deg", camera_azimuth)))
        rail_horizontal = np.array([math.cos(rail_azimuth), math.sin(rail_azimuth), 0.0])
        rail_width_axis = np.array([-math.sin(rail_azimuth), math.cos(rail_azimuth), 0.0])
        rail_count = max(1, int(config.get("camera_rail_count", 1)))
        rail_spacing = float(config.get("camera_rail_spacing", 0.0))
        rail_offsets = np.linspace(-0.5 * rail_spacing, 0.5 * rail_spacing, rail_count) if rail_count > 1 else [0.0]
        rail_parameter = np.linspace(0.0, math.pi, 240)
        rail_centerline = np.array(
            [radius * (math.cos(value) * rail_horizontal + math.sin(value) * np.array([0.0, 0.0, 1.0])) for value in rail_parameter]
        )
        rail_paths = [rail_centerline + float(offset) * rail_width_axis for offset in rail_offsets]
        rail_radius = 0.5 * float(config.get("camera_rail_tube_diameter", frame_width))
        station_thickness = float(config["module_mount_plate_thickness"])
        for station_polar in camera_stations:
            station = light_position(radius, station_polar, camera_azimuth)
            station_outward = normalized(station)
            station_offset = float(
                config.get(
                    "camera_station_radial_offset_mm",
                    max(rail_radius, 0.5 * frame_width) + 0.5 * station_thickness,
                )
            )
            station_center = station + station_offset * station_outward
            camera_station_geometry.append((station_center, station_outward))
    figure, (front, top) = plt.subplots(1, 2, figsize=(16, 8.8), facecolor="white")
    figure.suptitle(f"PolyCamera {design_label} - layout review (mm)", fontsize=18, weight="bold", color="#252229")

    if apex_clearance > 0.0:
        for start_angle, end_angle in (
            (0.0, 0.5 * math.pi - apex_clearance),
            (0.5 * math.pi + apex_clearance, math.pi),
        ):
            theta = np.linspace(start_angle, end_angle, 150)
            front.plot(radius * np.cos(theta), radius * np.sin(theta), color=COLORS["frame"], linewidth=frame_width * 0.35)
        front.plot(
            [-apex_radius, apex_radius],
            [apex_height, apex_height],
            color=COLORS["frame"],
            linewidth=frame_width * 0.35,
        )
    else:
        theta = np.linspace(0.0, math.pi, 300)
        front.plot(radius * np.cos(theta), radius * np.sin(theta), color=COLORS["frame"], linewidth=frame_width * 0.35)
    front.plot([-radius, radius], [0.0, 0.0], color=COLORS["frame"], linewidth=frame_width * 0.35)
    for rail_points in rail_paths:
        front.plot(
            rail_points[:, 0],
            rail_points[:, 2],
            color=COLORS["camera_rail"],
            linewidth=float(config.get("camera_rail_tube_diameter", frame_width)) * 0.30,
        )
    for brace_angle in brace_angles:
        brace_rho = radius * math.sin(math.radians(float(brace_angle)))
        brace_z = radius * math.cos(math.radians(float(brace_angle)))
        front.plot(
            [-brace_rho, brace_rho],
            [brace_z, brace_z],
            color=COLORS["brace"],
            linewidth=float(config["brace_tube_diameter"]) * 0.32,
        )
    front.add_patch(Rectangle((-stage_radius, stage_top - stage_thickness), 2.0 * stage_radius, stage_thickness, color=COLORS["stage"]))
    pedestal_height = float(config["pedestal_height"])
    pedestal_top = stage_top - stage_thickness
    if config.get("stage_mode") == "motorized_turntable":
        bearing_height = float(config["turntable_bearing_housing_height"])
        bearing_width = float(config["turntable_bearing_housing_diameter"])
        front.add_patch(
            Rectangle(
                (-0.5 * bearing_width, pedestal_top - bearing_height),
                bearing_width,
                bearing_height,
                color=COLORS["turntable"],
            )
        )
        pedestal_top -= bearing_height
    if config.get("pedestal_shape", "round") == "square":
        pedestal_width = float(config["pedestal_width"])
    else:
        pedestal_width = float(config["pedestal_diameter"])
    front.add_patch(Rectangle((-0.5 * pedestal_width, pedestal_top - pedestal_height), pedestal_width, pedestal_height, color=COLORS["pedestal"]))
    if float(config.get("base_plate_size", 0.0)) > 0.0 and float(config.get("base_plate_thickness", 0.0)) > 0.0:
        base_size = float(config["base_plate_size"])
        base_thickness = float(config["base_plate_thickness"])
        front.add_patch(Rectangle((-0.5 * base_size, pedestal_top - pedestal_height - base_thickness), base_size, base_thickness, color=COLORS["pedestal"]))
    sample_diameter = float(config.get("sample_envelope_diameter_mm", 120.0))
    sample_height = float(config.get("sample_envelope_height_mm", 80.0))
    front.add_patch(
        Rectangle(
            (-0.5 * sample_diameter, stage_top),
            sample_diameter,
            sample_height,
            fill=False,
            linestyle="--",
            linewidth=1.4,
            edgecolor="#7A3E86",
        )
    )

    pin_count = int(config.get("stage_locator_pin_count", 0))
    pin_circle_radius = float(config.get("stage_locator_pin_circle_radius", 0.0))
    pin_diameter = float(config.get("stage_locator_pin_diameter", 0.0))
    pin_height = float(config.get("stage_locator_pin_height", 0.0))
    for index in range(pin_count):
        pin_angle = 2.0 * math.pi * index / pin_count
        pin_x = pin_circle_radius * math.cos(pin_angle)
        front.add_patch(Rectangle((pin_x - 0.5 * pin_diameter, stage_top), pin_diameter, pin_height, color=COLORS["mount"]))

    camera_body_front = camera_reference + (
        float(config["camera_lens_length"]) + float(config["module_mount_plate_thickness"])
    ) * camera_outward
    camera_polygon_front = projected_oriented_box(
        camera_body_front,
        camera_outward,
        camera_width_axis,
        camera_height_axis,
        float(config["camera_body_width"]),
        float(config["camera_body_height"]),
        float(config["camera_body_depth"]),
        (0, 2),
    )
    front.add_patch(Polygon(camera_polygon_front, closed=True, color=COLORS["camera"]))
    camera_lens_end = camera_reference + float(config["camera_lens_length"]) * camera_outward
    front.plot(
        [camera_reference[0], camera_lens_end[0]],
        [camera_reference[2], camera_lens_end[2]],
        color=COLORS["camera_lens"],
        linewidth=max(3.0, float(config["camera_lens_diameter"]) * 0.25),
    )
    ring_axial_offset = float(config.get("ring_light_axial_offset", -0.5 * float(config["ring_light_thickness"])))
    ring_center = camera_reference + ring_axial_offset * camera_outward
    front_ring_angle = math.degrees(math.atan2(camera_outward[0], -camera_outward[2]))
    for diameter, linewidth in (
        (float(config["ring_light_outer_diameter"]), 4.0),
        (float(config["ring_light_inner_diameter"]), 1.2),
    ):
        front.add_patch(
            Ellipse(
                (ring_center[0], ring_center[2]),
                diameter,
                max(2.0, diameter * abs(camera_outward[1])),
                angle=front_ring_angle,
                fill=False,
                linewidth=linewidth,
                edgecolor=COLORS["ring_light"],
            )
        )
    station_outer_radius = 0.5 * float(config.get("camera_station_plate_size", 50.0))
    station_inner_radius = 0.5 * float(config.get("camera_station_aperture_diameter", 0.0))
    for station_center, station_outward in camera_station_geometry:
        front.add_patch(
            Polygon(
                projected_circle(station_center, station_outward, station_outer_radius, (0, 2)),
                closed=True,
                fill=False,
                linewidth=1.2,
                edgecolor=COLORS["camera_station"],
            )
        )
        if station_inner_radius > 0.0:
            front.add_patch(
                Polygon(
                    projected_circle(station_center, station_outward, station_inner_radius, (0, 2)),
                    closed=True,
                    fill=False,
                    linewidth=0.9,
                    edgecolor=COLORS["camera_station"],
                )
            )

    for x_value, azimuth in ((rho, 0.0), (-rho, 180.0)):
        point = light_position(light_radius, angle, azimuth)
        outward = normalized(point)
        height_axis = np.array([-outward[2], 0.0, outward[0]])
        center = point + outward * (
            float(config["light_lens_length"])
            + float(config["module_mount_plate_thickness"])
            + 0.5 * float(config["light_body_depth"])
        )
        polygon = projected_box(
            center,
            height_axis,
            outward,
            float(config["light_body_height"]),
            float(config["light_body_depth"]),
            (0, 2),
        )
        front.add_patch(Polygon(polygon, closed=True, color=COLORS["light"]))
        front.plot([point[0], 0.0], [point[2], 0.0], color="#D1812B", linestyle="--", linewidth=1)

    for candidate in config["candidate_polar_angles_deg"]:
        if abs(float(candidate) - angle) < 1e-9:
            continue
        candidate_point = light_position(light_radius, float(candidate), 0.0)
        front.scatter([candidate_point[0], -candidate_point[0]], [candidate_point[2], candidate_point[2]], facecolors="none", edgecolors="#B76E79", s=55, linewidths=1.4)
        front.text(candidate_point[0] + 8, candidate_point[2] + 8, f"{candidate:g} deg", fontsize=8, color="#8A5961")

    front.scatter([0], [0], color="#6A087A", s=24, zorder=5)
    front.text(8, 7, "O", color="#6A087A", weight="bold")
    frame_outer_radius = radius + 0.5 * frame_width
    add_dimension(
        front,
        (-frame_outer_radius, -18),
        (frame_outer_radius, -18),
        f"{2.0 * frame_outer_radius:g} frame outside diameter",
        (0, -12),
    )
    add_dimension(front, (0, 0), (0, radius), "R300", (20, 0))
    add_dimension(front, (95, stage_top), (95, 0), "40", (18, 0))
    front.set_title("Front view", fontsize=13, weight="bold")
    front.set_aspect("equal")
    front.set_xlim(-420, 420)
    front.set_ylim(-150, 430)
    front.grid(True, color="#EAE7E0", linewidth=0.6)
    front.set_xlabel("X (mm)")
    front.set_ylabel("Z (mm)")

    top.add_patch(Circle((0, 0), radius, fill=False, linewidth=frame_width * 0.35, edgecolor=COLORS["frame"]))
    if apex_clearance > 0.0:
        top.plot([-radius, -apex_radius], [0, 0], color=COLORS["frame"], linewidth=frame_width * 0.35)
        top.plot([apex_radius, radius], [0, 0], color=COLORS["frame"], linewidth=frame_width * 0.35)
        top.plot([0, 0], [-radius, -apex_radius], color=COLORS["frame"], linewidth=frame_width * 0.35)
        top.plot([0, 0], [apex_radius, radius], color=COLORS["frame"], linewidth=frame_width * 0.35)
        top.add_patch(Circle((0, 0), apex_radius, fill=False, linewidth=frame_width * 0.35, edgecolor=COLORS["frame"]))
    else:
        top.plot([-radius, radius], [0, 0], color=COLORS["frame"], linewidth=frame_width * 0.35)
        top.plot([0, 0], [-radius, radius], color=COLORS["frame"], linewidth=frame_width * 0.35)
    for rail_points in rail_paths:
        top.plot(
            rail_points[:, 0],
            rail_points[:, 1],
            color=COLORS["camera_rail"],
            linewidth=float(config.get("camera_rail_tube_diameter", frame_width)) * 0.30,
        )
    for brace_angle in brace_angles:
        brace_rho = radius * math.sin(math.radians(float(brace_angle)))
        top.add_patch(Circle((0, 0), brace_rho, fill=False, linewidth=float(config["brace_tube_diameter"]) * 0.32, edgecolor=COLORS["brace"]))
    top.add_patch(Circle((0, 0), stage_radius, color=COLORS["stage"], alpha=0.85))
    if config.get("stage_mode") == "motorized_turntable":
        top.add_patch(
            Circle(
                (0, 0),
                0.5 * float(config["turntable_bearing_housing_diameter"]),
                fill=False,
                linestyle="--",
                linewidth=1.4,
                edgecolor=COLORS["turntable"],
            )
        )
        turn_angles = np.linspace(math.radians(25.0), math.radians(315.0), 80)
        turn_radius = stage_radius + 14.0
        top.plot(turn_radius * np.cos(turn_angles), turn_radius * np.sin(turn_angles), color=COLORS["camera"], linewidth=1.5)
        top.scatter(
            [turn_radius * math.cos(turn_angles[-1])],
            [turn_radius * math.sin(turn_angles[-1])],
            marker=">",
            s=30,
            color=COLORS["camera"],
        )
    top.add_patch(
        Circle(
            (0, 0),
            0.5 * sample_diameter,
            fill=False,
            linestyle="--",
            linewidth=1.4,
            edgecolor="#7A3E86",
        )
    )
    camera_polygon_top = projected_oriented_box(
        camera_body_front,
        camera_outward,
        camera_width_axis,
        camera_height_axis,
        float(config["camera_body_width"]),
        float(config["camera_body_height"]),
        float(config["camera_body_depth"]),
        (0, 1),
    )
    top.add_patch(Polygon(camera_polygon_top, closed=True, color=COLORS["camera"], alpha=0.9))
    top.plot(
        [camera_reference[0], camera_lens_end[0]],
        [camera_reference[1], camera_lens_end[1]],
        color=COLORS["camera_lens"],
        linewidth=max(3.0, float(config["camera_lens_diameter"]) * 0.25),
    )
    top_ring_angle = camera_azimuth + 90.0
    top_ring_minor_scale = abs(camera_outward[2])
    for diameter, linewidth in (
        (float(config["ring_light_outer_diameter"]), 4.0),
        (float(config["ring_light_inner_diameter"]), 1.2),
    ):
        top.add_patch(
            Ellipse(
                (ring_center[0], ring_center[1]),
                diameter,
                max(2.0, diameter * top_ring_minor_scale),
                angle=top_ring_angle,
                fill=False,
                linewidth=linewidth,
                edgecolor=COLORS["ring_light"],
            )
        )
    for station_center, station_outward in camera_station_geometry:
        top.add_patch(
            Polygon(
                projected_circle(station_center, station_outward, station_outer_radius, (0, 1)),
                closed=True,
                fill=False,
                linewidth=1.2,
                edgecolor=COLORS["camera_station"],
            )
        )
        if station_inner_radius > 0.0:
            top.add_patch(
                Polygon(
                    projected_circle(station_center, station_outward, station_inner_radius, (0, 1)),
                    closed=True,
                    fill=False,
                    linewidth=0.9,
                    edgecolor=COLORS["camera_station"],
                )
            )
    for index in range(pin_count):
        pin_angle = 2.0 * math.pi * index / pin_count
        top.add_patch(
            Circle(
                (pin_circle_radius * math.cos(pin_angle), pin_circle_radius * math.sin(pin_angle)),
                0.5 * pin_diameter,
                color=COLORS["mount"],
            )
        )

    for index, azimuth in enumerate((0.0, 90.0, 180.0, 270.0), start=1):
        point = light_position(light_radius, angle, azimuth)
        outward_xy = normalized(np.array([point[0], point[1], 0.0]))
        tangent_xy = np.array([-outward_xy[1], outward_xy[0], 0.0])
        center = point + normalized(point) * (
            float(config["light_lens_length"])
            + float(config["module_mount_plate_thickness"])
            + 0.5 * float(config["light_body_depth"])
        )
        polygon = projected_box(
            center,
            tangent_xy,
            outward_xy,
            float(config["light_body_width"]),
            float(config["light_body_depth"]),
            (0, 1),
        )
        top.add_patch(Polygon(polygon, closed=True, color=COLORS["light"]))
        top.plot([point[0], 0.0], [point[1], 0.0], color="#D1812B", linestyle="--", linewidth=1)
        label = point[:2] + 38.0 * outward_xy[:2]
        top.text(label[0], label[1], f"L{index}", color="#8A4F13", fontsize=9, weight="bold", ha="center", va="center")

    add_dimension(
        top,
        (-frame_outer_radius, -345),
        (frame_outer_radius, -345),
        f"{2.0 * frame_outer_radius:g} frame outside diameter",
        (0, -12),
    )
    camera_label_xy = camera_body_front[:2] + 36.0 * camera_outward[:2]
    top.text(*camera_label_xy, "camera + ring", ha="center", fontsize=8, color=COLORS["camera_lens"], weight="bold")
    top.set_title("Top view", fontsize=13, weight="bold")
    top.set_aspect("equal")
    top.set_xlim(-420, 420)
    top.set_ylim(-420, 420)
    top.grid(True, color="#EAE7E0", linewidth=0.6)
    top.set_xlabel("X (mm)")
    top.set_ylabel("Y (mm)")

    if bool(config.get("camera_rail_enabled", False)):
        rail_label = "Paired camera rails" if int(config.get("camera_rail_count", 1)) > 1 else "Dedicated camera arc"
        motion_note = f"{rail_label} use discrete locked stations; the turntable indexes only between exposures."
    else:
        motion_note = "Two orthogonal full arches form four half-arc rails. Candidate light stations are indexed."
    figure.text(0.5, 0.025, motion_note, ha="center", fontsize=9, color="#68636B")
    figure.tight_layout(rect=(0.02, 0.055, 0.98, 0.93))
    figure.savefig(svg_path, bbox_inches="tight")
    figure.savefig(png_path, dpi=160, bbox_inches="tight")
    plt.close(figure)


class DxfWriter:
    def __init__(self) -> None:
        self.entities: list[str] = []

    def line(self, layer: str, start: tuple[float, float], end: tuple[float, float]) -> None:
        self.entities.append(f"0\nLINE\n8\n{layer}\n10\n{start[0]:.6f}\n20\n{start[1]:.6f}\n30\n0\n11\n{end[0]:.6f}\n21\n{end[1]:.6f}\n31\n0\n")

    def circle(self, layer: str, center: tuple[float, float], radius: float) -> None:
        self.entities.append(f"0\nCIRCLE\n8\n{layer}\n10\n{center[0]:.6f}\n20\n{center[1]:.6f}\n30\n0\n40\n{radius:.6f}\n")

    def arc(self, layer: str, center: tuple[float, float], radius: float, start: float, end: float) -> None:
        self.entities.append(f"0\nARC\n8\n{layer}\n10\n{center[0]:.6f}\n20\n{center[1]:.6f}\n30\n0\n40\n{radius:.6f}\n50\n{start:.6f}\n51\n{end:.6f}\n")

    def text(self, layer: str, position: tuple[float, float], height: float, value: str) -> None:
        self.entities.append(f"0\nTEXT\n8\n{layer}\n10\n{position[0]:.6f}\n20\n{position[1]:.6f}\n30\n0\n40\n{height:.6f}\n1\n{value}\n")

    def polygon(self, layer: str, points: np.ndarray) -> None:
        for index in range(len(points)):
            following = (index + 1) % len(points)
            self.line(layer, tuple(points[index]), tuple(points[following]))

    def path(self, layer: str, points: np.ndarray) -> None:
        for index in range(len(points) - 1):
            self.line(layer, tuple(points[index]), tuple(points[index + 1]))

    def write(self, path: Path) -> None:
        header = "0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n"
        footer = "0\nENDSEC\n0\nEOF\n"
        path.write_text(header + "".join(self.entities) + footer, encoding="ascii", newline="\n")


def write_dxf(config: dict[str, float], path: Path) -> None:
    dxf = DxfWriter()
    optical_radius = float(config["optical_radius"])
    radius = float(config.get("frame_centerline_radius_mm", optical_radius))
    camera_radius = float(config.get("camera_effective_radius_mm", optical_radius))
    light_radius = float(config.get("light_effective_radius_mm", optical_radius))
    angle = float(config["light_polar_angle_deg"])
    stage_top = -float(config["target_height_above_stage"])
    stage_radius = 0.5 * float(config["stage_diameter"])
    stage_thickness = float(config["stage_thickness"])
    brace_angles = config.get("brace_polar_angles_deg", [angle])
    apex_clearance_deg = float(config.get("apex_clearance_polar_angle_deg", 0.0))
    apex_clearance = math.radians(apex_clearance_deg)
    apex_radius = radius * math.sin(apex_clearance)
    apex_height = radius * math.cos(apex_clearance)
    camera_polar = float(config.get("camera_polar_angle_deg", 0.0))
    camera_azimuth = float(config.get("camera_azimuth_deg", 0.0))
    camera_reference = light_position(camera_radius, camera_polar, camera_azimuth)
    camera_outward = normalized(camera_reference)
    camera_width_axis, camera_height_axis = module_axes(camera_outward, camera_azimuth)
    camera_stations = [float(value) for value in config.get("camera_station_polar_angles_deg", [camera_polar])]
    rail_radius = 0.5 * float(config.get("camera_rail_tube_diameter", config["frame_tube_diameter"]))
    rail_paths: list[np.ndarray] = []
    if bool(config.get("camera_rail_enabled", False)):
        rail_azimuth = math.radians(float(config.get("camera_rail_azimuth_deg", camera_azimuth)))
        rail_horizontal = np.array([math.cos(rail_azimuth), math.sin(rail_azimuth), 0.0])
        rail_width_axis = np.array([-math.sin(rail_azimuth), math.cos(rail_azimuth), 0.0])
        rail_count = max(1, int(config.get("camera_rail_count", 1)))
        rail_spacing = float(config.get("camera_rail_spacing", 0.0))
        rail_offsets = np.linspace(-0.5 * rail_spacing, 0.5 * rail_spacing, rail_count) if rail_count > 1 else [0.0]
        rail_parameter = np.linspace(0.0, math.pi, 120)
        rail_centerline = np.array(
            [radius * (math.cos(value) * rail_horizontal + math.sin(value) * np.array([0.0, 0.0, 1.0])) for value in rail_parameter]
        )
        rail_paths = [rail_centerline + float(offset) * rail_width_axis for offset in rail_offsets]
    ring_axial_offset = float(config.get("ring_light_axial_offset", -0.5 * float(config["ring_light_thickness"])))
    ring_center = camera_reference + ring_axial_offset * camera_outward

    dxf.text("TEXT", (-180, 440), 18, "FRONT VIEW - mm")
    if apex_clearance_deg > 0.0:
        dxf.arc("FRAME", (0, 0), radius, 0, 90.0 - apex_clearance_deg)
        dxf.arc("FRAME", (0, 0), radius, 90.0 + apex_clearance_deg, 180)
        dxf.line("FRAME", (-apex_radius, apex_height), (apex_radius, apex_height))
    else:
        dxf.arc("FRAME", (0, 0), radius, 0, 180)
    dxf.line("FRAME", (-radius, 0), (radius, 0))
    for rail_points in rail_paths:
        dxf.path("CAMERA_RAIL", rail_points[:, [0, 2]])
    for brace_angle in brace_angles:
        brace_rho = radius * math.sin(math.radians(float(brace_angle)))
        brace_z = radius * math.cos(math.radians(float(brace_angle)))
        dxf.line("BRACE", (-brace_rho, brace_z), (brace_rho, brace_z))
    dxf.line("STAGE", (-stage_radius, stage_top), (stage_radius, stage_top))
    dxf.line("STAGE", (-stage_radius, stage_top - stage_thickness), (stage_radius, stage_top - stage_thickness))
    dxf.line("STAGE", (-stage_radius, stage_top), (-stage_radius, stage_top - stage_thickness))
    dxf.line("STAGE", (stage_radius, stage_top), (stage_radius, stage_top - stage_thickness))
    pedestal_top = stage_top - stage_thickness
    if config.get("stage_mode") == "motorized_turntable":
        bearing_width = float(config["turntable_bearing_housing_diameter"])
        bearing_height = float(config["turntable_bearing_housing_height"])
        dxf.polygon(
            "TURNTABLE",
            np.array(
                [
                    [-0.5 * bearing_width, pedestal_top],
                    [0.5 * bearing_width, pedestal_top],
                    [0.5 * bearing_width, pedestal_top - bearing_height],
                    [-0.5 * bearing_width, pedestal_top - bearing_height],
                ]
            ),
        )
        pedestal_top -= bearing_height
    pedestal_height = float(config["pedestal_height"])
    pedestal_width = (
        float(config["pedestal_width"])
        if config.get("pedestal_shape", "round") == "square"
        else float(config["pedestal_diameter"])
    )
    pedestal_points = np.array(
        [
            [-0.5 * pedestal_width, pedestal_top],
            [0.5 * pedestal_width, pedestal_top],
            [0.5 * pedestal_width, pedestal_top - pedestal_height],
            [-0.5 * pedestal_width, pedestal_top - pedestal_height],
        ]
    )
    dxf.polygon("PEDESTAL", pedestal_points)
    base_size = float(config.get("base_plate_size", 0.0))
    base_thickness = float(config.get("base_plate_thickness", 0.0))
    if base_size > 0.0 and base_thickness > 0.0:
        base_top = pedestal_top - pedestal_height
        dxf.polygon(
            "PEDESTAL",
            np.array(
                [
                    [-0.5 * base_size, base_top],
                    [0.5 * base_size, base_top],
                    [0.5 * base_size, base_top - base_thickness],
                    [-0.5 * base_size, base_top - base_thickness],
                ]
            ),
        )
    dxf.line("CENTER", (0, -130), (0, 420))
    dxf.circle("CENTER", (0, 0), 3)
    dxf.text("TEXT", (8, 8), 12, "O")

    camera_body_front = camera_reference + (
        float(config["camera_lens_length"]) + float(config["module_mount_plate_thickness"])
    ) * camera_outward
    dxf.polygon(
        "CAMERA",
        projected_oriented_box(
            camera_body_front,
            camera_outward,
            camera_width_axis,
            camera_height_axis,
            float(config["camera_body_width"]),
            float(config["camera_body_height"]),
            float(config["camera_body_depth"]),
            (0, 2),
        ),
    )
    dxf.polygon(
        "CAMERA_LENS",
        projected_oriented_box(
            camera_reference,
            camera_outward,
            camera_width_axis,
            camera_height_axis,
            float(config["camera_lens_diameter"]),
            float(config["camera_lens_diameter"]),
            float(config["camera_lens_length"]),
            (0, 2),
        ),
    )
    dxf.polygon(
        "RING_LIGHT",
        projected_circle(ring_center, camera_outward, 0.5 * float(config["ring_light_outer_diameter"]), (0, 2)),
    )
    dxf.polygon(
        "RING_LIGHT",
        projected_circle(ring_center, camera_outward, 0.5 * float(config["ring_light_inner_diameter"]), (0, 2)),
    )
    if bool(config.get("camera_rail_enabled", False)):
        station_outer_radius = 0.5 * float(config.get("camera_station_plate_size", 50.0))
        station_inner_radius = 0.5 * float(config.get("camera_station_aperture_diameter", 0.0))
        station_thickness = float(config["module_mount_plate_thickness"])
        for station_polar in camera_stations:
            station = light_position(radius, station_polar, camera_azimuth)
            station_outward = normalized(station)
            station_offset = float(
                config.get(
                    "camera_station_radial_offset_mm",
                    max(rail_radius, 0.5 * float(config["frame_tube_diameter"])) + 0.5 * station_thickness,
                )
            )
            station_center = station + station_offset * station_outward
            dxf.polygon(
                "CAMERA_STATION",
                projected_circle(station_center, station_outward, station_outer_radius, (0, 2)),
            )
            if station_inner_radius > 0.0:
                dxf.polygon(
                    "CAMERA_STATION",
                    projected_circle(station_center, station_outward, station_inner_radius, (0, 2)),
                )

    for azimuth in (0.0, 180.0):
        point = light_position(light_radius, angle, azimuth)
        outward = normalized(point)
        height_axis = np.array([-outward[2], 0.0, outward[0]])
        center = point + outward * (
            float(config["light_lens_length"])
            + float(config["module_mount_plate_thickness"])
            + 0.5 * float(config["light_body_depth"])
        )
        polygon = projected_box(
            center,
            height_axis,
            outward,
            float(config["light_body_height"]),
            float(config["light_body_depth"]),
            (0, 2),
        )
        dxf.polygon("LIGHT", polygon)
        dxf.line("RAY", (point[0], point[2]), (0, 0))

    top_offset = np.array([850.0, 0.0])
    dxf.text("TEXT", (690, 440), 18, "TOP VIEW - mm")
    dxf.circle("FRAME", tuple(top_offset), radius)
    for rail_points in rail_paths:
        dxf.path("CAMERA_RAIL", rail_points[:, [0, 1]] + top_offset)
    for brace_angle in brace_angles:
        dxf.circle("BRACE", tuple(top_offset), radius * math.sin(math.radians(float(brace_angle))))
    dxf.circle("STAGE", tuple(top_offset), stage_radius)
    if config.get("stage_mode") == "motorized_turntable":
        dxf.circle("TURNTABLE", tuple(top_offset), 0.5 * float(config["turntable_bearing_housing_diameter"]))
        dxf.text("TEXT", tuple(top_offset + np.array([stage_radius + 18.0, -8.0])), 11, "45 DEG INDEX + LOCK")
    if apex_clearance_deg > 0.0:
        dxf.line("FRAME", tuple(top_offset + np.array([-radius, 0])), tuple(top_offset + np.array([-apex_radius, 0])))
        dxf.line("FRAME", tuple(top_offset + np.array([apex_radius, 0])), tuple(top_offset + np.array([radius, 0])))
        dxf.line("FRAME", tuple(top_offset + np.array([0, -radius])), tuple(top_offset + np.array([0, -apex_radius])))
        dxf.line("FRAME", tuple(top_offset + np.array([0, apex_radius])), tuple(top_offset + np.array([0, radius])))
        dxf.circle("FRAME", tuple(top_offset), apex_radius)
    else:
        dxf.line("FRAME", tuple(top_offset + np.array([-radius, 0])), tuple(top_offset + np.array([radius, 0])))
        dxf.line("FRAME", tuple(top_offset + np.array([0, -radius])), tuple(top_offset + np.array([0, radius])))
    dxf.polygon(
        "CAMERA",
        projected_oriented_box(
            camera_body_front,
            camera_outward,
            camera_width_axis,
            camera_height_axis,
            float(config["camera_body_width"]),
            float(config["camera_body_height"]),
            float(config["camera_body_depth"]),
            (0, 1),
        )
        + top_offset,
    )
    dxf.polygon(
        "CAMERA_LENS",
        projected_oriented_box(
            camera_reference,
            camera_outward,
            camera_width_axis,
            camera_height_axis,
            float(config["camera_lens_diameter"]),
            float(config["camera_lens_diameter"]),
            float(config["camera_lens_length"]),
            (0, 1),
        )
        + top_offset,
    )
    dxf.polygon(
        "RING_LIGHT",
        projected_circle(ring_center, camera_outward, 0.5 * float(config["ring_light_outer_diameter"]), (0, 1))
        + top_offset,
    )
    dxf.polygon(
        "RING_LIGHT",
        projected_circle(ring_center, camera_outward, 0.5 * float(config["ring_light_inner_diameter"]), (0, 1))
        + top_offset,
    )
    if bool(config.get("camera_rail_enabled", False)):
        for station_polar in camera_stations:
            station = light_position(radius, station_polar, camera_azimuth)
            station_outward = normalized(station)
            station_offset = float(
                config.get(
                    "camera_station_radial_offset_mm",
                    max(rail_radius, 0.5 * float(config["frame_tube_diameter"])) + 0.5 * station_thickness,
                )
            )
            station_center = station + station_offset * station_outward
            dxf.polygon(
                "CAMERA_STATION",
                projected_circle(station_center, station_outward, station_outer_radius, (0, 1)) + top_offset,
            )
            if station_inner_radius > 0.0:
                dxf.polygon(
                    "CAMERA_STATION",
                    projected_circle(station_center, station_outward, station_inner_radius, (0, 1)) + top_offset,
                )

    for index, azimuth in enumerate((0.0, 90.0, 180.0, 270.0), start=1):
        point = light_position(light_radius, angle, azimuth)
        outward_xy = normalized(np.array([point[0], point[1], 0.0]))
        tangent_xy = np.array([-outward_xy[1], outward_xy[0], 0.0])
        center = point + normalized(point) * (
            float(config["light_lens_length"])
            + float(config["module_mount_plate_thickness"])
            + 0.5 * float(config["light_body_depth"])
        )
        polygon = projected_box(
            center,
            tangent_xy,
            outward_xy,
            float(config["light_body_width"]),
            float(config["light_body_depth"]),
            (0, 1),
        ) + top_offset
        dxf.polygon("LIGHT", polygon)
        dxf.line("RAY", tuple(point[:2] + top_offset), tuple(top_offset))
        label = point[:2] + 45 * outward_xy[:2] + top_offset
        dxf.text("TEXT", tuple(label), 12, f"L{index}")

    station_text = "/".join(f"{value:g}" for value in camera_stations)
    frame_outer_diameter = 2.0 * (radius + 0.5 * float(config["frame_tube_diameter"]))
    dxf.text(
        "TEXT",
        (-300, -175),
        12,
        f"FRAME OUTSIDE DIAMETER {frame_outer_diameter:g} / CENTERLINE RADIUS {radius:g}",
    )
    dxf.text("TEXT", (650, -355), 12, f"4 LIGHTS @ POLAR {angle:g} DEG / AZIMUTH 0,90,180,270")
    if bool(config.get("camera_rail_enabled", False)):
        dxf.text("TEXT", (650, -375), 12, f"CAMERA LOCK STATIONS @ POLAR {station_text} DEG")
    dxf.write(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    args = parser.parse_args()
    config_path = args.config.resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if config.get("units") != "mm":
        raise ValueError("This generator currently requires millimetres")
    design_id = str(config.get("design_id", config_path.stem))
    if re.fullmatch(r"[A-Za-z0-9_-]+", design_id) is None:
        raise ValueError(f"Invalid design_id: {design_id!r}")

    DRAWINGS_DIR.mkdir(parents=True, exist_ok=True)
    model, light_points = build_model(config)

    stl_path = HERE / f"{design_id}.stl"
    obj_path = HERE / f"{design_id}.obj"
    iso_path = DRAWINGS_DIR / f"{design_id}_isometric.png"
    views_svg = DRAWINGS_DIR / f"{design_id}_views.svg"
    views_png = DRAWINGS_DIR / f"{design_id}_views.png"
    dxf_path = DRAWINGS_DIR / f"{design_id}_layout.dxf"
    report_path = HERE / f"{design_id}_generation_report.json"

    generation_report_enabled = bool(config.get("generation_report_enabled", False))
    generation_report = build_generation_report(model, light_points, config) if generation_report_enabled else None
    if generation_report is not None and generation_report.get("status") != "complete":
        report_path.write_text(
            json.dumps(generation_report, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        failed_checks = [
            name
            for name, passed in generation_report["structural_concept"]["checks"].items()
            if not passed
        ]
        raise ValueError("Generation checks failed: " + ", ".join(failed_checks))

    write_binary_stl(model, stl_path, design_id)
    write_obj(model, obj_path, design_id)
    render_isometric(model, light_points, config, iso_path)
    legacy_review_outputs_enabled = bool(config.get("legacy_review_outputs_enabled", True))
    if legacy_review_outputs_enabled:
        render_orthographic(config, views_svg, views_png)
        write_dxf(config, dxf_path)
    if generation_report_enabled:
        report_path.write_text(
            json.dumps(generation_report, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    outputs = [stl_path, obj_path, iso_path]
    if legacy_review_outputs_enabled:
        outputs.extend((views_svg, views_png, dxf_path))
    if generation_report_enabled:
        outputs.append(report_path)

    summary = {
        "design_id": design_id,
        "triangle_count": len(model.triangles()),
        "light_positions_mm": [point.round(3).tolist() for point in light_points],
        "outputs": [str(path.relative_to(HERE.parent.parent)) for path in outputs],
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
