#!/usr/bin/env python3
"""Generate one validated static state of the PolyCamera v6 concept.

The v6 family has one common structure and one physical camera cartridge. Two
state configs place the movable cartridge and source-polarizer carriers in
their mutually exclusive acquisition poses. Dimensions are millimetres.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

import numpy as np

import generate_polycamera_concept_v1 as legacy


HERE = Path(__file__).resolve().parent
DRAWINGS_DIR = HERE.parent / "drawings"

legacy.COLORS.update(
    {
        "camera_station_support": "#405E6B",
        "kinematic_interface": "#9A7B4F",
        "light_gimbal": "#8B6844",
        "camera_cartridge": "#5E7291",
        "camera_lens_envelope": "#18354F",
        "polarizer_carrier": "#8B4B8F",
    }
)


def model_signature(model: legacy.MeshModel) -> str:
    digest = hashlib.sha256()
    for group, triangles in model.groups.items():
        digest.update(group.encode("ascii"))
        digest.update(np.asarray(triangles, dtype="<f8").tobytes())
    return digest.hexdigest()


def station_pose(config: dict[str, object], station: dict[str, object]) -> dict[str, np.ndarray | float | str]:
    polar = float(station["polar_angle_deg"])
    azimuth = float(station["azimuth_deg"])
    interface_radius = float(config["camera_interface_radius_mm"])
    center = legacy.light_position(interface_radius, polar, azimuth)
    outward = legacy.normalized(center)
    width, radial_height = legacy.module_axes(outward, azimuth)
    look_direction = str(station["look_direction"])
    if look_direction == "inward":
        view = -outward
    elif look_direction == "outward":
        view = outward
    else:
        raise ValueError(f"Unsupported look direction: {look_direction}")
    camera_x = -width
    camera_y = legacy.normalized(np.cross(view, camera_x))
    return {
        "station_id": str(station["station_id"]),
        "polar_deg": polar,
        "azimuth_deg": azimuth,
        "center": center,
        "outward": outward,
        "width": width,
        "height": radial_height,
        "view": view,
        "camera_x": camera_x,
        "camera_y": camera_y,
    }


def add_receiver(model: legacy.MeshModel, config: dict[str, object], pose: dict[str, object]) -> None:
    center = np.asarray(pose["center"], dtype=float)
    outward = np.asarray(pose["outward"], dtype=float)
    width = np.asarray(pose["width"], dtype=float)
    height = np.asarray(pose["height"], dtype=float)
    view = np.asarray(pose["view"], dtype=float)
    body_side = -view
    plate_thickness = float(config["camera_receiver_plate_thickness_mm"])
    legacy.add_annular_prism(
        model,
        "camera_station",
        center,
        outward,
        0.5 * float(config["camera_station_plate_size"]),
        0.5 * float(config["camera_station_aperture_diameter"]),
        plate_thickness,
        72,
    )

    interface_face = center + 0.5 * plate_thickness * body_side
    pad_circle = float(config["camera_interface_pad_circle_radius_mm"])
    pad_radius = 0.5 * float(config["camera_interface_pad_diameter_mm"])
    pad_height = float(config["camera_interface_pad_height_mm"])
    for phase_deg in (0.0, 120.0, 240.0):
        phase = math.radians(phase_deg)
        offset = pad_circle * (math.cos(phase) * width + math.sin(phase) * height)
        legacy.add_cylinder(
            model,
            "kinematic_interface",
            interface_face + offset,
            interface_face + offset + pad_height * body_side,
            pad_radius,
            24,
        )

    key_offset = float(config["camera_interface_key_offset_radius_mm"]) * legacy.normalized(width + height)
    key_radius = 0.5 * float(config["camera_interface_key_pin_diameter_mm"])
    key_height = float(config["camera_interface_key_pin_height_mm"])
    legacy.add_cylinder(
        model,
        "kinematic_interface",
        interface_face + key_offset,
        interface_face + key_offset + key_height * body_side,
        key_radius,
        20,
    )


def add_apex_receiver_support(
    model: legacy.MeshModel,
    config: dict[str, object],
    pose: dict[str, object],
) -> None:
    radius = float(config["frame_centerline_radius_mm"])
    apex_angle = math.radians(float(config["apex_clearance_polar_angle_deg"]))
    ring_radius = radius * math.sin(apex_angle)
    ring_z = radius * math.cos(apex_angle)
    center = np.asarray(pose["center"], dtype=float)
    plate_thickness = float(config["camera_receiver_plate_thickness_mm"])
    anchor_radius = float(config["fixed_camera_station_anchor_radius_mm"])
    section = float(config["fixed_camera_support_section_mm"])
    tab_section = float(config["camera_support_interface_tab_section_mm"])
    tab_start_radius = 0.5 * float(config["camera_station_plate_size"]) - 0.5 * tab_section
    phase_offset = math.radians(float(config["frame_arch_azimuth_offset_deg"]))
    for index in range(4):
        phase = phase_offset + 0.5 * math.pi * index
        radial_xy = np.array([math.cos(phase), math.sin(phase), 0.0])
        ring_anchor = ring_radius * radial_xy + ring_z * np.array([0.0, 0.0, 1.0])
        station_anchor = center + anchor_radius * radial_xy - 0.5 * plate_thickness * np.array([0.0, 0.0, 1.0])
        tab_start = center + tab_start_radius * radial_xy - 0.5 * plate_thickness * np.array([0.0, 0.0, 1.0])
        legacy.add_box_between(model, "camera_station_support", tab_start, station_anchor, tab_section)
        legacy.add_box_between(model, "camera_station_support", ring_anchor, station_anchor, section)


def add_oblique_receiver_support(
    model: legacy.MeshModel,
    config: dict[str, object],
    pose: dict[str, object],
) -> None:
    center = np.asarray(pose["center"], dtype=float)
    outward = np.asarray(pose["outward"], dtype=float)
    width = np.asarray(pose["width"], dtype=float)
    height = np.asarray(pose["height"], dtype=float)
    radial_xy = legacy.normalized(np.array([outward[0], outward[1], 0.0]))
    base_top = float(config["base_frame_top_z_mm"])
    anchor_radius = float(config["oblique_station_base_anchor_radius_mm"])
    tangent_offset = float(config["oblique_station_base_tangent_offset_mm"])
    mast_top_z = float(config["oblique_station_mast_top_z_mm"])
    mast_tangent_width = float(config["oblique_station_mast_tangent_width_mm"])
    mast_radial_width = float(config["oblique_station_mast_radial_width_mm"])
    boom_section = float(config["oblique_station_boom_section_mm"])
    knee_section = float(config["oblique_station_knee_section_mm"])
    plate_thickness = float(config["camera_receiver_plate_thickness_mm"])
    plate_face = center + 0.5 * plate_thickness * outward
    plate_width_anchor = float(config["oblique_station_plate_width_anchor_mm"])
    plate_height_anchor = float(config["oblique_station_plate_height_anchor_mm"])
    tab_section = float(config["camera_support_interface_tab_section_mm"])
    tab_start_radius = 0.5 * float(config["camera_station_plate_size"]) - 0.5 * tab_section
    mast_points: list[np.ndarray] = []
    for sign in (-1.0, 1.0):
        mast_xy = anchor_radius * radial_xy + sign * tangent_offset * width
        mast_points.append(mast_xy)
        legacy.add_oriented_box(
            model,
            "camera_station_support",
            mast_xy + base_top * np.array([0.0, 0.0, 1.0]),
            np.array([0.0, 0.0, 1.0]),
            width,
            radial_xy,
            mast_tangent_width,
            mast_radial_width,
            mast_top_z - base_top,
        )
        upper_anchor = mast_xy + mast_top_z * np.array([0.0, 0.0, 1.0])
        lower_anchor = mast_xy + float(config["oblique_station_knee_start_z_mm"]) * np.array([0.0, 0.0, 1.0])
        upper_plate = plate_face + sign * plate_width_anchor * width + plate_height_anchor * height
        lower_plate = plate_face + sign * plate_width_anchor * width - plate_height_anchor * height
        upper_direction = legacy.normalized(sign * plate_width_anchor * width + plate_height_anchor * height)
        lower_direction = legacy.normalized(sign * plate_width_anchor * width - plate_height_anchor * height)
        legacy.add_box_between(
            model,
            "camera_station_support",
            plate_face + tab_start_radius * upper_direction,
            upper_plate,
            tab_section,
        )
        legacy.add_box_between(
            model,
            "camera_station_support",
            plate_face + tab_start_radius * lower_direction,
            lower_plate,
            tab_section,
        )
        legacy.add_box_between(model, "camera_station_support", upper_anchor, upper_plate, boom_section)
        legacy.add_box_between(model, "camera_station_support", lower_anchor, lower_plate, knee_section)
    legacy.add_box_between(
        model,
        "camera_station_support",
        mast_points[0] + (mast_top_z - 12.0) * np.array([0.0, 0.0, 1.0]),
        mast_points[1] + (mast_top_z - 12.0) * np.array([0.0, 0.0, 1.0]),
        knee_section,
    )


def add_light_supports(
    model: legacy.MeshModel,
    config: dict[str, object],
    light_points: list[np.ndarray],
) -> None:
    light_azimuths = [float(value) for value in config["light_azimuth_angles_deg"]]
    base_outer = float(config["base_frame_outer_size_mm"])
    base_profile = float(config["base_extrusion_width_mm"])
    base_half_center = 0.5 * (base_outer - base_profile)
    base_top = float(config["base_frame_top_z_mm"])
    plate_offset = float(config["light_gimbal_plate_radial_offset_mm"])
    plate_size = float(config["light_gimbal_plate_size_mm"])
    plate_thickness = float(config["light_gimbal_plate_thickness_mm"])
    mast_radius = base_half_center + float(config["light_bracket_mast_radial_offset_mm"])
    mast_tangent_offset = float(config["light_bracket_mast_tangent_offset_mm"])
    mast_top_z = float(config["light_bracket_mast_top_z_mm"])
    z_axis = np.array([0.0, 0.0, 1.0])

    for point, azimuth in zip(light_points, light_azimuths):
        outward = legacy.normalized(point)
        width, height = legacy.module_axes(outward, azimuth)
        radial_xy = legacy.normalized(np.array([point[0], point[1], 0.0]))
        plate_center = point + plate_offset * outward
        legacy.add_oriented_box(
            model,
            "light_bracket",
            plate_center - 0.5 * plate_thickness * outward,
            outward,
            width,
            height,
            plate_size,
            plate_size,
            plate_thickness,
        )
        yaw_center = point + (plate_offset - 10.0) * outward
        legacy.add_annular_prism(model, "light_gimbal", yaw_center, outward, 35.0, 20.0, 6.0, 48)

        pivot_inner = float(config["light_gimbal_pivot_inner_offset_mm"])
        pivot_outer = float(config["light_gimbal_pivot_outer_offset_mm"])
        pivot_radius = 0.5 * float(config["light_gimbal_pivot_diameter_mm"])
        arm_section = float(config["light_gimbal_arm_section_mm"])
        for sign in (-1.0, 1.0):
            inner = point + sign * pivot_inner * width
            outer = point + sign * pivot_outer * width
            legacy.add_cylinder(model, "light_gimbal", inner, outer, pivot_radius, 24)
            plate_anchor = yaw_center + sign * 30.0 * width
            legacy.add_box_between(model, "light_gimbal", plate_anchor, outer, arm_section)

            mast_xy = mast_radius * radial_xy + sign * mast_tangent_offset * width
            legacy.add_oriented_box(
                model,
                "light_bracket",
                mast_xy + base_top * z_axis,
                z_axis,
                width,
                radial_xy,
                float(config["light_bracket_mast_tangent_width_mm"]),
                float(config["light_bracket_mast_radial_width_mm"]),
                mast_top_z - base_top,
            )
            plate_outer = plate_center + 0.5 * plate_thickness * outward
            upper_plate = (
                plate_outer
                + sign * float(config["light_bracket_plate_width_anchor_mm"]) * width
                + float(config["light_bracket_plate_height_anchor_mm"]) * height
            )
            lower_plate = (
                plate_outer
                + sign * float(config["light_bracket_plate_width_anchor_mm"]) * width
                - float(config["light_bracket_plate_height_anchor_mm"]) * height
            )
            legacy.add_box_between(
                model,
                "light_bracket",
                mast_xy + mast_top_z * z_axis,
                upper_plate,
                float(config["light_bracket_boom_section_mm"]),
            )
            legacy.add_box_between(
                model,
                "light_bracket",
                mast_xy + float(config["light_bracket_knee_start_z_mm"]) * z_axis,
                lower_plate,
                float(config["light_bracket_knee_section_mm"]),
            )


def active_station(config: dict[str, object], poses: list[dict[str, object]]) -> dict[str, object]:
    station_id = str(config["active_station_id"])
    matches = [pose for pose in poses if pose["station_id"] == station_id]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one active station {station_id!r}")
    return matches[0]


def light_aims(config: dict[str, object], light_points: list[np.ndarray]) -> list[np.ndarray]:
    if str(config["active_mode"]) == "mode_a_nearfield":
        return [-legacy.normalized(point) for point in light_points]
    target = np.array([0.0, 0.0, float(config["remote_nominal_target_distance_mm"])])
    return [legacy.normalized(target - point) for point in light_points]


def add_state_accessories(
    accessory: legacy.MeshModel,
    config: dict[str, object],
    pose: dict[str, object],
    light_points: list[np.ndarray],
) -> dict[str, object]:
    center = np.asarray(pose["center"], dtype=float)
    view = np.asarray(pose["view"], dtype=float)
    body_side = -view
    width = np.asarray(pose["width"], dtype=float)
    camera_y = np.asarray(pose["camera_y"], dtype=float)
    receiver_thickness = float(config["camera_receiver_plate_thickness_mm"])
    c_mount_offset = float(config["active_camera_c_mount_body_offset_mm"])
    c_mount = center + c_mount_offset * body_side
    quick_plate_thickness = float(config["camera_quick_change_plate_thickness_mm"])
    quick_plate_center = center + (
        0.5 * receiver_thickness
        + float(config["camera_interface_pad_height_mm"])
        + 0.5 * quick_plate_thickness
    ) * body_side
    legacy.add_annular_prism(
        accessory,
        "camera_cartridge",
        quick_plate_center,
        np.asarray(pose["outward"], dtype=float),
        0.5 * float(config["camera_quick_change_plate_diameter_mm"]),
        0.5 * float(config["camera_quick_change_plate_aperture_mm"]),
        quick_plate_thickness,
        64,
    )
    cartridge_plate_thickness = float(config["camera_cartridge_plate_thickness_mm"])
    cartridge_plate_center = c_mount + 0.5 * cartridge_plate_thickness * body_side
    legacy.add_annular_prism(
        accessory,
        "camera_cartridge",
        cartridge_plate_center,
        np.asarray(pose["outward"], dtype=float),
        0.5 * float(config["camera_cartridge_plate_diameter_mm"]),
        0.5 * float(config["camera_cartridge_plate_aperture_mm"]),
        cartridge_plate_thickness,
        48,
    )
    quick_plate_body_face = quick_plate_center + 0.5 * quick_plate_thickness * body_side
    cartridge_face = c_mount
    standoff_radius = 0.5 * float(config["adapter_standoff_diameter_mm"])
    standoff_circle = float(config["camera_adapter_standoff_radius_mm"])
    for phase_deg in (45.0, 135.0, 225.0, 315.0):
        phase = math.radians(phase_deg)
        offset = standoff_circle * (math.cos(phase) * width + math.sin(phase) * camera_y)
        if float(np.linalg.norm(cartridge_face - quick_plate_body_face)) > 1e-9:
            legacy.add_cylinder(
                accessory,
                "camera_cartridge",
                quick_plate_body_face + offset,
                cartridge_face + offset,
                standoff_radius,
                20,
            )

    lens_length = float(config["active_lens_envelope_length_mm"])
    lens_radius = 0.5 * float(config["active_lens_envelope_diameter_mm"])
    lens_front = c_mount + lens_length * view
    legacy.add_cylinder(accessory, "camera_lens_envelope", c_mount, lens_front, lens_radius, 48)

    ring_front = lens_front + float(config["ring_front_offset_from_lens_mm"]) * view
    ring_rear = ring_front - float(config["ring_light_thickness"]) * view
    receiver_object_face = center + 0.5 * receiver_thickness * view
    ring_standoff_offset = float(config["ring_adapter_standoff_offset_mm"])
    for sign in (-1.0, 1.0):
        offset = sign * ring_standoff_offset * camera_y
        legacy.add_cylinder(
            accessory,
            "camera_cartridge",
            receiver_object_face + offset,
            ring_rear + offset,
            standoff_radius,
            20,
        )

    aims = light_aims(config, light_points)
    carrier_distance = float(config["source_polarizer_carrier_distance_mm"])
    for point, aim in zip(light_points, aims):
        legacy.add_annular_prism(
            accessory,
            "polarizer_carrier",
            point + carrier_distance * aim,
            aim,
            0.5 * float(config["source_polarizer_carrier_outer_diameter_mm"]),
            0.5 * float(config["source_polarizer_clear_aperture_mm"]),
            float(config["source_polarizer_carrier_thickness_mm"]),
            48,
        )

    return {
        "camera_interface_center_mm": center.round(6).tolist(),
        "camera_c_mount_target_mm": c_mount.round(6).tolist(),
        "camera_view_axis_world": view.round(9).tolist(),
        "lens_front_mm": lens_front.round(6).tolist(),
        "ring_front_target_mm": ring_front.round(6).tolist(),
        "light_aim_axes_world": [aim.round(9).tolist() for aim in aims],
    }


def append_model(target: legacy.MeshModel, source: legacy.MeshModel) -> None:
    for group, triangles in source.groups.items():
        target.groups.setdefault(group, []).extend(triangles)


def mesh_health(model: legacy.MeshModel) -> dict[str, object]:
    triangles = np.asarray(model.triangles(), dtype=float)
    finite = bool(np.isfinite(triangles).all())
    doubled_areas = np.linalg.norm(
        np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]), axis=1
    )
    degenerate_count = int(np.count_nonzero(doubled_areas <= 1e-9))
    keys: set[tuple[float, ...]] = set()
    duplicate_count = 0
    for triangle in triangles:
        vertices = sorted(tuple(np.round(vertex, 8)) for vertex in triangle)
        key = tuple(value for vertex in vertices for value in vertex)
        if key in keys:
            duplicate_count += 1
        else:
            keys.add(key)
    return {
        "finite_vertices": finite,
        "degenerate_triangle_count": degenerate_count,
        "duplicate_triangle_count": duplicate_count,
    }


def distance_to_arch(point: np.ndarray, axis: np.ndarray, radius: float) -> float:
    z_axis = np.array([0.0, 0.0, 1.0])
    normal = legacy.normalized(np.cross(axis, z_axis))
    in_plane_radius = math.hypot(float(np.dot(point, axis)), float(np.dot(point, z_axis)))
    return math.hypot(in_plane_radius - radius, float(np.dot(point, normal)))


def mode_a_edge_ray_clearance(config: dict[str, object], optical_data: dict[str, object]) -> dict[str, float | bool]:
    if str(config["active_mode"]) != "mode_a_nearfield":
        physical_radius = float(config["frame_centerline_radius_mm"]) + 0.5 * float(config["frame_tube_diameter"])
        lens_front_z = float(optical_data["lens_front_mm"][2])
        return {
            "minimum_primary_arch_centerline_mm": lens_front_z - physical_radius,
            "required_clearance_mm": 5.0,
            "passed": lens_front_z - physical_radius >= 5.0,
        }

    lens_front = np.asarray(optical_data["lens_front_mm"], dtype=float)
    sample_radius = 0.5 * float(config["sample_envelope_diameter_mm"])
    stage_top = -float(config["target_height_above_stage"])
    sample_height = float(config["sample_envelope_height_mm"])
    targets = [np.array([0.0, 0.0, 0.0])]
    for z_value in (stage_top, stage_top + sample_height):
        for angle in np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False):
            targets.append(np.array([sample_radius * math.cos(angle), sample_radius * math.sin(angle), z_value]))

    radius = float(config["frame_centerline_radius_mm"])
    arch_offset = math.radians(float(config["frame_arch_azimuth_offset_deg"]))
    axes = (
        np.array([math.cos(arch_offset), math.sin(arch_offset), 0.0]),
        np.array([-math.sin(arch_offset), math.cos(arch_offset), 0.0]),
    )
    minimum = math.inf
    for target in targets:
        for fraction in np.linspace(0.0, 1.0, 180):
            point = lens_front + fraction * (target - lens_front)
            minimum = min(minimum, *(distance_to_arch(point, axis, radius) for axis in axes))
    required = 0.5 * float(config["frame_tube_diameter"]) + float(config["minimum_rigid_clearance_mm"])
    return {
        "minimum_primary_arch_centerline_mm": round(minimum, 3),
        "required_clearance_mm": round(required, 3),
        "passed": minimum >= required,
    }


def gimbal_sweep(config: dict[str, object], light_points: list[np.ndarray]) -> dict[str, object]:
    distances = [
        float(config["remote_water_optical_path_mm"]),
        float(config["remote_fog_optical_path_mm"]),
    ]
    sweeps: dict[str, list[float]] = {}
    maximum = 0.0
    for distance in distances:
        values = []
        target = np.array([0.0, 0.0, distance])
        for point in light_points:
            near_axis = -legacy.normalized(point)
            far_axis = legacy.normalized(target - point)
            angle = math.degrees(math.acos(float(np.clip(np.dot(near_axis, far_axis), -1.0, 1.0))))
            values.append(round(angle, 3))
            maximum = max(maximum, angle)
        sweeps[f"target_{distance:g}_mm"] = values
    limit = float(config["light_gimbal_required_travel_limit_deg"])
    return {
        "mode_a_to_remote_pitch_deg": sweeps,
        "maximum_required_deg": round(maximum, 3),
        "concept_travel_limit_deg": limit,
        "passed": maximum <= limit,
    }


def render_state(
    structure: legacy.MeshModel,
    accessory: legacy.MeshModel,
    light_points: list[np.ndarray],
    config: dict[str, object],
    optical_data: dict[str, object],
    output_path: Path,
) -> None:
    legacy.plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    legacy.plt.rcParams["axes.unicode_minus"] = False
    figure = legacy.plt.figure(figsize=(14.5, 10), facecolor="#F7F5F0")
    axis = figure.add_subplot(111, projection="3d")
    axis.set_facecolor("#F7F5F0")
    for model in (structure, accessory):
        for group, triangles in model.groups.items():
            collection = legacy.Poly3DCollection(
                triangles,
                facecolors=legacy.COLORS[group],
                alpha=1.0,
                shade=True,
            )
            axis.add_collection3d(collection)
    aims = [np.asarray(value, dtype=float) for value in optical_data["light_aim_axes_world"]]
    for index, (point, aim) in enumerate(zip(light_points, aims), start=1):
        end = point + 220.0 * aim
        axis.plot([point[0], end[0]], [point[1], end[1]], [point[2], end[2]], "--", color="#D1812B")
        axis.text(*(point + 35.0 * legacy.normalized(point)), f"L{index}", color="#8A4F13", weight="bold")
    lens_front = np.asarray(optical_data["lens_front_mm"], dtype=float)
    view = np.asarray(optical_data["camera_view_axis_world"], dtype=float)
    camera_ray_end = lens_front + 230.0 * view
    axis.plot(
        [lens_front[0], camera_ray_end[0]],
        [lens_front[1], camera_ray_end[1]],
        [lens_front[2], camera_ray_end[2]],
        color="#315F8D",
        linewidth=2.0,
    )
    legacy.add_sample_envelope_3d(
        axis,
        -float(config["target_height_above_stage"]),
        float(config["sample_envelope_diameter_mm"]),
        float(config["sample_envelope_height_mm"]),
    )
    axis.set_xlim(-410, 410)
    axis.set_ylim(-410, 410)
    axis.set_zlim(-215, 500)
    axis.set_box_aspect((820, 820, 715), zoom=1.12)
    axis.view_init(elev=24, azim=-52)
    axis.set_proj_type("persp", focal_length=0.95)
    axis.set_axis_off()
    axis.set_title(
        f"{config['design_label']}\n{config['active_mode']} | one physical quick-change cartridge",
        fontsize=14,
        weight="bold",
    )
    figure.text(
        0.02,
        0.02,
        "CONCEPT ONLY - static state for package/interference review; not a fabrication release",
        fontsize=9,
        color="#7A2E2E",
    )
    figure.savefig(output_path, dpi=220, bbox_inches="tight", facecolor=figure.get_facecolor())
    legacy.plt.close(figure)


def build_state(config: dict[str, object]) -> tuple[legacy.MeshModel, legacy.MeshModel, list[np.ndarray], dict[str, object]]:
    base_config = dict(config)
    base_config.update(
        {
            "camera_rail_enabled": False,
            "fixed_camera_mount_enabled": False,
            "camera_body_placeholder_enabled": False,
            "camera_lens_placeholder_enabled": False,
            "ring_light_placeholder_enabled": False,
            "oblique_light_placeholders_enabled": False,
            "legacy_module_mount_plates_enabled": False,
            "vendor_adapter_geometry_enabled": False,
        }
    )
    structure, light_points = legacy.build_model(base_config)
    poses = [station_pose(config, station) for station in config["camera_stations"]]
    for pose in poses:
        add_receiver(structure, config, pose)
        support_mode = next(
            str(station["support_mode"])
            for station in config["camera_stations"]
            if str(station["station_id"]) == pose["station_id"]
        )
        if support_mode == "apex_ring":
            add_apex_receiver_support(structure, config, pose)
        elif support_mode == "base_triangulated":
            add_oblique_receiver_support(structure, config, pose)
        else:
            raise ValueError(f"Unsupported camera station support mode: {support_mode}")
    add_light_supports(structure, config, light_points)

    accessory = legacy.MeshModel()
    active_pose = active_station(config, poses)
    optical_data = add_state_accessories(accessory, config, active_pose, light_points)
    return structure, accessory, light_points, optical_data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    config_path = args.config.resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    design_id = str(config.get("design_id", config_path.stem))
    if config.get("units") != "mm":
        raise ValueError("The v6 generator requires millimetres")
    if re.fullmatch(r"polycamera_concept_v6_mode_[ab]", design_id) is None:
        raise ValueError(f"The v6 state design_id is invalid: {design_id!r}")
    if config_path.stem != design_id:
        raise ValueError("The v6 config filename must equal design_id")
    if int(config.get("physical_camera_quantity", 0)) != 1:
        raise ValueError("v6 must declare exactly one physical quick-change camera")
    if bool(config.get("camera_rail_enabled", False)):
        raise ValueError("v6 uses two discrete receivers, not the legacy camera rail")

    manifest_path = HERE / str(config["v6_manifest"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if design_id not in manifest["state_design_ids"]:
        raise ValueError(f"{design_id} is not listed in the v6 manifest")

    structure, accessory, light_points, optical_data = build_state(config)
    common_health = mesh_health(structure)
    accessory_health = mesh_health(accessory)
    edge_clearance = mode_a_edge_ray_clearance(config, optical_data)
    sweep = gimbal_sweep(config, light_points)
    quick_plate_radius = 0.5 * float(config["camera_quick_change_plate_diameter_mm"])
    apex_support_margin = (
        float(config["fixed_camera_station_anchor_radius_mm"])
        - float(config["fixed_camera_support_section_mm"]) / math.sqrt(2.0)
        - quick_plate_radius
    )
    oblique_anchor_radius = math.hypot(
        float(config["oblique_station_plate_width_anchor_mm"]),
        float(config["oblique_station_plate_height_anchor_mm"]),
    )
    oblique_support_margin = (
        oblique_anchor_radius
        - max(
            float(config["oblique_station_boom_section_mm"]),
            float(config["oblique_station_knee_section_mm"]),
        )
        / math.sqrt(2.0)
        - quick_plate_radius
    )
    support_interface_clearance = {
        "apex_support_to_quick_plate_radial_margin_mm": round(apex_support_margin, 3),
        "oblique_support_to_quick_plate_radial_margin_mm": round(oblique_support_margin, 3),
        "required_margin_mm": 2.0,
        "passed": min(apex_support_margin, oblique_support_margin) >= 2.0,
    }

    report = legacy.build_generation_report(structure, light_points, config)
    legacy_checks = dict(report["structural_concept"]["checks"])
    v6_checks = {
        "manifest_matches_state": design_id in manifest["state_design_ids"],
        "two_discrete_camera_receivers": len(config["camera_stations"]) == 2,
        "legacy_camera_rail_disabled": not bool(config.get("camera_rail_enabled", False)),
        "one_physical_camera_declared": int(config["physical_camera_quantity"]) == 1,
        "active_station_is_unique": sum(
            str(station["station_id"]) == str(config["active_station_id"])
            for station in config["camera_stations"]
        )
        == 1,
        "primary_arches_rotated_to_22_5_deg": abs(float(config["frame_arch_azimuth_offset_deg"]) - 22.5) <= 1e-9,
        "mode_a_station_is_theta45_phi45": any(
            str(station["station_id"]) == "mode_a_theta45_phi45"
            and abs(float(station["polar_angle_deg"]) - 45.0) <= 1e-9
            and abs(float(station["azimuth_deg"]) - 45.0) <= 1e-9
            and str(station["look_direction"]) == "inward"
            for station in config["camera_stations"]
        ),
        "mode_b_station_is_apex_outward": any(
            str(station["station_id"]) == "mode_b_apex_outward"
            and abs(float(station["polar_angle_deg"])) <= 1e-9
            and str(station["look_direction"]) == "outward"
            for station in config["camera_stations"]
        ),
        "four_two_axis_light_supports_present": bool(structure.groups.get("light_gimbal"))
        and len(light_points) == 4,
        "four_source_polarizer_carriers_present": len(accessory.groups.get("polarizer_carrier", [])) > 0,
        "camera_supports_clear_quick_change_plate_envelope": bool(support_interface_clearance["passed"]),
        "camera_edge_rays_clear_primary_arches": bool(edge_clearance["passed"]),
        "light_gimbal_travel_covers_both_remote_paths": bool(sweep["passed"]),
        "structure_mesh_has_finite_vertices": bool(common_health["finite_vertices"]),
        "structure_mesh_has_no_degenerate_triangles": common_health["degenerate_triangle_count"] == 0,
        "structure_mesh_has_no_duplicate_triangles": common_health["duplicate_triangle_count"] == 0,
        "accessory_mesh_has_finite_vertices": bool(accessory_health["finite_vertices"]),
        "accessory_mesh_has_no_degenerate_triangles": accessory_health["degenerate_triangle_count"] == 0,
        "accessory_mesh_has_no_duplicate_triangles": accessory_health["duplicate_triangle_count"] == 0,
    }
    report.update(
        {
            "design_family": "polycamera_concept_v6",
            "mode_id": str(config["active_mode"]),
            "station_id": str(config["active_station_id"]),
            "physical_camera_id": str(config["physical_camera_id"]),
            "physical_camera_quantity": int(config["physical_camera_quantity"]),
            "common_structure_signature_sha256": model_signature(structure),
            "state_accessory_signature_sha256": model_signature(accessory),
            "state_accessory_triangle_count": len(accessory.triangles()),
            "state_accessory_group_triangle_counts": {
                group: len(triangles) for group, triangles in accessory.groups.items()
            },
            "state_accessory_bounds_mm": [round(value, 3) for value in legacy.model_bounds(accessory)],
            "optical_datums": optical_data,
            "edge_ray_clearance": edge_clearance,
            "camera_support_interface_clearance": support_interface_clearance,
            "light_gimbal_sweep": sweep,
            "mesh_health": {"structure": common_health, "state_accessories": accessory_health},
            "v6_checks": v6_checks,
        }
    )
    report["structural_concept"]["checks"] = legacy_checks
    report["structural_concept"]["limitations"].extend(
        [
            "The two state files are mutually exclusive representations of one physical camera cartridge.",
            "The light yokes and polarizer carriers are envelope-level concepts; bearings, clamps, heat limits, and cable loops are not released.",
            "Mesh checks reject malformed triangles but do not prove absence of intersections between bodies inside one multibody part.",
        ]
    )
    report["status"] = "complete" if all(legacy_checks.values()) and all(v6_checks.values()) else "failed_checks"

    DRAWINGS_DIR.mkdir(parents=True, exist_ok=True)
    structure_stl = HERE / f"{design_id}.stl"
    structure_obj = HERE / f"{design_id}.obj"
    accessory_id = f"{design_id}_accessories"
    accessory_stl = HERE / f"{accessory_id}.stl"
    accessory_obj = HERE / f"{accessory_id}.obj"
    image_path = DRAWINGS_DIR / f"{design_id}_isometric.png"
    report_path = HERE / f"{design_id}_generation_report.json"

    if report["status"] != "complete":
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
        failed = [name for name, passed in {**legacy_checks, **v6_checks}.items() if not passed]
        raise ValueError("v6 generation checks failed: " + ", ".join(failed))

    legacy.write_binary_stl(structure, structure_stl, design_id)
    legacy.write_obj(structure, structure_obj, design_id)
    legacy.write_binary_stl(accessory, accessory_stl, accessory_id)
    legacy.write_obj(accessory, accessory_obj, accessory_id)
    render_state(structure, accessory, light_points, config, optical_data, image_path)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(
        json.dumps(
            {
                "design_id": design_id,
                "mode_id": config["active_mode"],
                "structure_triangle_count": len(structure.triangles()),
                "accessory_triangle_count": len(accessory.triangles()),
                "outputs": [
                    str(path.relative_to(HERE.parent.parent))
                    for path in (structure_stl, structure_obj, accessory_stl, accessory_obj, image_path, report_path)
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
