#!/usr/bin/env python3
"""Generate modular custom geometry for the PolyCamera v7 Mode A concept."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np

import generate_polycamera_concept_v1 as legacy
import generate_polycamera_concept_v6 as v6


HERE = Path(__file__).resolve().parent
EXPECTED_DESIGN_ID = "polycamera_concept_v7_mode_a"
Z_AXIS = np.array([0.0, 0.0, 1.0])

legacy.COLORS.update(
    {
        "turntable_support": "#385866",
        "turntable_adapter": "#61717A",
        "turntable_load_plate": "#8C969C",
        "turntable_locator": "#B58A45",
        "fastener_m6": "#AAB2B8",
        "fastener_m8": "#828C94",
    }
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def subset(model: legacy.MeshModel, groups: tuple[str, ...]) -> legacy.MeshModel:
    result = legacy.MeshModel()
    for group in groups:
        if group in model.groups:
            result.groups[group] = [triangle.copy() for triangle in model.groups[group]]
    return result


def merge(models: list[legacy.MeshModel]) -> legacy.MeshModel:
    result = legacy.MeshModel()
    for model in models:
        for group, triangles in model.groups.items():
            result.groups.setdefault(group, []).extend(triangle.copy() for triangle in triangles)
    return result


def add_rectangular_ring(
    model: legacy.MeshModel,
    group: str,
    outer_x: float,
    outer_y: float,
    inner_x: float,
    inner_y: float,
    bottom_z: float,
    top_z: float,
) -> None:
    segments = 64

    def perimeter(width: float, depth: float, angle: float, z_value: float) -> np.ndarray:
        direction = np.array([math.cos(angle), math.sin(angle)])
        scales = []
        if abs(direction[0]) > 1e-12:
            scales.append(0.5 * width / abs(direction[0]))
        if abs(direction[1]) > 1e-12:
            scales.append(0.5 * depth / abs(direction[1]))
        scale = min(scales)
        return np.array([scale * direction[0], scale * direction[1], z_value])

    for index in range(segments):
        angle = 2.0 * math.pi * index / segments
        next_angle = 2.0 * math.pi * (index + 1) / segments
        lo_outer = perimeter(outer_x, outer_y, angle, bottom_z)
        lo_outer_next = perimeter(outer_x, outer_y, next_angle, bottom_z)
        hi_outer = perimeter(outer_x, outer_y, angle, top_z)
        hi_outer_next = perimeter(outer_x, outer_y, next_angle, top_z)
        lo_inner = perimeter(inner_x, inner_y, angle, bottom_z)
        lo_inner_next = perimeter(inner_x, inner_y, next_angle, bottom_z)
        hi_inner = perimeter(inner_x, inner_y, angle, top_z)
        hi_inner_next = perimeter(inner_x, inner_y, next_angle, top_z)

        model.add_triangle(group, lo_outer, hi_outer, hi_outer_next)
        model.add_triangle(group, lo_outer, hi_outer_next, lo_outer_next)
        model.add_triangle(group, lo_inner, hi_inner_next, hi_inner)
        model.add_triangle(group, lo_inner, lo_inner_next, hi_inner_next)
        model.add_triangle(group, hi_inner, hi_inner_next, hi_outer_next)
        model.add_triangle(group, hi_inner, hi_outer_next, hi_outer)
        model.add_triangle(group, lo_inner, lo_outer_next, lo_inner_next)
        model.add_triangle(group, lo_inner, lo_outer, lo_outer_next)


def add_socket_screw(
    model: legacy.MeshModel,
    group: str,
    x: float,
    y: float,
    shaft_bottom: float,
    shaft_top: float,
    shaft_diameter: float,
    head_height: float,
    head_diameter: float,
) -> None:
    legacy.add_cylinder(
        model,
        group,
        np.array([x, y, shaft_bottom]),
        np.array([x, y, shaft_top]),
        0.5 * shaft_diameter,
        24,
    )
    legacy.add_cylinder(
        model,
        group,
        np.array([x, y, shaft_top]),
        np.array([x, y, shaft_top + head_height]),
        0.5 * head_diameter,
        24,
    )


def build_custom_models(
    config: dict[str, object],
) -> tuple[dict[str, legacy.MeshModel], list[np.ndarray], dict[str, object]]:
    base_path = HERE / str(config["base_config"])
    base_config = json.loads(base_path.read_text(encoding="utf-8"))
    geometry_config = dict(base_config)
    geometry_config.update(config)
    geometry_config["base_center_cross_enabled"] = False
    geometry_config["stage_mode"] = "fixed_repeatable"
    geometry_config["active_mode"] = "mode_a_nearfield"
    geometry_config["stage_diameter"] = float(base_config["stage_diameter"])
    geometry_config["stage_thickness"] = float(base_config["stage_thickness"])
    geometry_config["stage_locator_pin_count"] = 0

    structure, accessory, light_points, optical_data = v6.build_state(geometry_config)
    models: dict[str, legacy.MeshModel] = {
        "polycamera_v7_frame_base": subset(structure, ("base", "frame_support")),
        "polycamera_v7_frame_optical_dome": subset(structure, ("frame", "brace")),
        "polycamera_v7_camera_receivers": subset(
            structure,
            ("camera_station", "kinematic_interface", "camera_station_support"),
        ),
        "polycamera_v7_light_gimbals": subset(structure, ("light_bracket", "light_gimbal")),
        "polycamera_v7_controller_panels": subset(structure, ("controller_panel",)),
        "polycamera_v7_mode_a_accessories": accessory,
    }

    base_model = models["polycamera_v7_frame_base"]
    rail_offset = float(config["turntable_support_rail_offset_x_mm"])
    rail_length = float(config["turntable_support_rail_length_mm"])
    rail_width = float(geometry_config["base_extrusion_width_mm"])
    rail_height = float(geometry_config["base_extrusion_height_mm"])
    rail_center_z = float(geometry_config["base_frame_top_z_mm"]) - 0.5 * rail_height
    for x_value in (-rail_offset, rail_offset):
        legacy.add_axis_aligned_box(
            base_model,
            "turntable_support",
            np.array([x_value, 0.0, rail_center_z]),
            rail_width,
            rail_length,
            rail_height,
        )

    adapter = legacy.MeshModel()
    adapter_x, adapter_y, adapter_height = (
        float(value) for value in config["turntable_base_adapter_size_mm"]
    )
    adapter_top = float(config["turntable_base_adapter_top_z_mm"])
    adapter_aperture = float(config["turntable_base_adapter_aperture_mm"])
    add_rectangular_ring(
        adapter,
        "turntable_adapter",
        adapter_x,
        adapter_y,
        adapter_aperture,
        adapter_aperture,
        adapter_top - adapter_height,
        adapter_top,
    )
    models["polycamera_v7_turntable_base_adapter"] = adapter

    load_plate = legacy.MeshModel()
    load_plate_top = float(config["turntable_load_plate_top_z_mm"])
    load_plate_thickness = float(config["stage_thickness"])
    legacy.add_annular_prism(
        load_plate,
        "turntable_load_plate",
        np.array([0.0, 0.0, load_plate_top - 0.5 * load_plate_thickness]),
        Z_AXIS,
        0.5 * float(config["stage_diameter"]),
        0.5 * float(config["turntable_aperture_diameter_mm"]),
        load_plate_thickness,
        96,
    )
    models["polycamera_v7_turntable_load_plate"] = load_plate

    locators = legacy.MeshModel()
    pin_count = int(config["stage_locator_pin_count"])
    pin_radius = 0.5 * float(config["stage_locator_pin_diameter"])
    pin_circle = float(config["stage_locator_pin_circle_radius"])
    pin_height = float(config["stage_locator_pin_height"])
    for index in range(pin_count):
        angle = 2.0 * math.pi * index / pin_count
        center = np.array([pin_circle * math.cos(angle), pin_circle * math.sin(angle), load_plate_top])
        legacy.add_cylinder(locators, "turntable_locator", center, center + pin_height * Z_AXIS, pin_radius, 24)
    models["polycamera_v7_turntable_locators"] = locators

    stage_fasteners = legacy.MeshModel()
    stage_holes_world = ((62.5, 25.0), (62.5, -25.0), (62.5, -75.0), (-62.5, 25.0))
    for x_value, y_value in stage_holes_world:
        add_socket_screw(stage_fasteners, "fastener_m6", x_value, y_value, -120.0, -102.0, 6.0, 6.0, 10.0)
    models["polycamera_v7_fasteners_turntable_base_m6"] = stage_fasteners

    load_fasteners = legacy.MeshModel()
    for x_value in (-25.0, 25.0):
        for y_value in (-25.0, 25.0):
            add_socket_screw(load_fasteners, "fastener_m6", x_value, y_value, -52.0, -44.0, 6.0, 4.0, 10.0)
    models["polycamera_v7_fasteners_load_plate_m6"] = load_fasteners

    frame_fasteners = legacy.MeshModel()
    for x_value in (-rail_offset, rail_offset):
        for y_value in (-125.0, 125.0):
            add_socket_screw(frame_fasteners, "fastener_m8", x_value, y_value, -120.0, -102.0, 8.0, 8.0, 13.0)
    models["polycamera_v7_fasteners_adapter_frame_m8"] = frame_fasteners

    return models, light_points, optical_data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=HERE / f"{EXPECTED_DESIGN_ID}.json")
    args = parser.parse_args()
    config_path = args.config.resolve()
    overlay = json.loads(config_path.read_text(encoding="utf-8"))
    if config_path.stem != EXPECTED_DESIGN_ID or overlay.get("design_id") != EXPECTED_DESIGN_ID:
        raise ValueError("The v7 generator only accepts the authoritative Mode A configuration.")
    base_config = json.loads((HERE / str(overlay["base_config"])).read_text(encoding="utf-8"))
    config = dict(base_config)
    config.update(overlay)

    manifest_path = HERE / str(config["manifest"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source_dependencies = {
        config_path.name: config_path,
        str(overlay["base_config"]): HERE / str(overlay["base_config"]),
        manifest_path.name: manifest_path,
        Path(__file__).name: Path(__file__).resolve(),
        "generate_polycamera_concept_v1.py": Path(legacy.__file__).resolve(),
        "generate_polycamera_concept_v6.py": Path(v6.__file__).resolve(),
    }
    frozen_checks = {
        name: sha256(HERE / name) == expected
        for name, expected in manifest["v6_frozen_baseline"]["files_sha256"].items()
    }
    retained_oem_checks: dict[str, bool] = {}
    for name, expected in manifest["retained_oem_files_sha256"].items():
        path = HERE / name
        check_id = Path(name).stem
        retained_oem_checks[f"retained_oem_{check_id}_present"] = path.exists()
        retained_oem_checks[f"retained_oem_{check_id}_hash_matches"] = (
            path.exists() and sha256(path) == expected
        )
    vendor_step = HERE / str(config["turntable_vendor_step"])
    vendor_checks = {
        "official_vendor_step_present": vendor_step.exists(),
        "official_vendor_step_hash_matches": vendor_step.exists()
        and sha256(vendor_step) == manifest["vendor_stage"]["source_step_sha256"],
        "converted_vendor_part_present": (HERE / str(config["turntable_vendor_part"])).exists(),
    }

    models, light_points, optical_data = build_custom_models(config)
    health = {name: v6.mesh_health(model) for name, model in models.items()}
    load_plate_radius = 0.5 * float(config["stage_diameter"])
    sample_radius = 0.5 * float(config["sample_envelope_diameter_mm"])
    fixture_margin = load_plate_radius - sample_radius
    pin_clearance = (
        float(config["stage_locator_pin_circle_radius"])
        - 0.5 * float(config["stage_locator_pin_diameter"])
        - 0.5 * float(config["sample_envelope_diameter_mm"])
    )
    plate_bottom = float(config["turntable_load_plate_top_z_mm"]) - float(config["stage_thickness"])
    geometry_checks = {
        "all_custom_meshes_have_finite_vertices": all(bool(item["finite_vertices"]) for item in health.values()),
        "all_custom_meshes_have_no_degenerate_triangles": all(
            int(item["degenerate_triangle_count"]) == 0 for item in health.values()
        ),
        "all_custom_meshes_have_no_duplicate_triangles": all(
            int(item["duplicate_triangle_count"]) == 0 for item in health.values()
        ),
        "load_plate_bottom_matches_vendor_table_top": abs(
            plate_bottom - float(config["turntable_vendor_table_top_z_mm"])
        )
        <= 1e-9,
        "vendor_stage_bottom_matches_adapter_top": abs(
            float(config["turntable_vendor_table_top_z_mm"])
            - float(config["turntable_height_mm"])
            - float(config["turntable_base_adapter_top_z_mm"])
        )
        <= 1e-9,
        "load_plate_top_preserves_measurement_datum": abs(
            float(config["turntable_load_plate_top_z_mm"]) + float(config["target_height_above_stage"])
        )
        <= 1e-9,
        "sample_envelope_has_radial_margin": fixture_margin >= 5.0,
        "locator_pins_clear_sample_envelope": pin_clearance >= 5.0,
        "absolute_accuracy_has_published_margin": float(config["turntable_published_accuracy_deg"])
        < float(config["required_absolute_station_error_deg"]),
        "eight_equal_index_stations": int(config["index_station_count"]) == 8
        and abs(float(config["index_increment_deg"]) * 8.0 - 360.0) <= 1e-9,
    }
    all_checks = {**frozen_checks, **retained_oem_checks, **vendor_checks, **geometry_checks}

    report = {
        "design_id": EXPECTED_DESIGN_ID,
        "design_family": config["design_family"],
        "status": "complete" if all(all_checks.values()) else "failed_checks",
        "units": "mm",
        "selected_turntable": config["turntable_model"],
        "acceptance_branch": "maximum_absolute_station_error_lte_0_05_deg",
        "source_dependencies_sha256": {
            name: sha256(path) for name, path in source_dependencies.items()
        },
        "component_meshes": {
            name: {
                "triangle_count": len(model.triangles()),
                "group_triangle_counts": {group: len(triangles) for group, triangles in model.groups.items()},
                "bounds_mm": [round(value, 3) for value in legacy.model_bounds(model)],
                "mesh_health": health[name],
            }
            for name, model in models.items()
        },
        "turntable_stack": {
            "adapter_bottom_z_mm": float(config["turntable_base_adapter_top_z_mm"])
            - float(config["turntable_base_adapter_size_mm"][2]),
            "adapter_top_z_mm": float(config["turntable_base_adapter_top_z_mm"]),
            "vendor_stage_bottom_z_mm": float(config["turntable_vendor_table_top_z_mm"])
            - float(config["turntable_height_mm"]),
            "vendor_table_top_z_mm": float(config["turntable_vendor_table_top_z_mm"]),
            "load_plate_top_z_mm": float(config["turntable_load_plate_top_z_mm"]),
            "sample_radial_margin_mm": round(fixture_margin, 3),
            "sample_to_locator_clearance_mm": round(pin_clearance, 3),
            "published_accuracy_margin_deg": round(
                float(config["required_absolute_station_error_deg"])
                - float(config["turntable_published_accuracy_deg"]),
                6,
            ),
        },
        "optical_datums": optical_data,
        "light_positions_mm": [point.round(3).tolist() for point in light_points],
        "checks": all_checks,
        "limitations": [
            "Official Zaber stage geometry is used in SolidWorks, but generated custom meshes remain concept geometry.",
            "Fastener solids are nominal visual proxies and intentionally overlap uncut conceptual hole volumes.",
            "Custom-part hole tolerances, thread engagement, material certificates and torque values require released drawings.",
            "Connected cable plugs, bend radii, strain relief, stiffness and loaded settling require physical validation.",
            "Mode B remains the frozen v6 reference and is not released as a v7 automated state.",
        ],
    }
    report_path = HERE / f"{EXPECTED_DESIGN_ID}_generation_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    if report["status"] != "complete":
        failed = [name for name, passed in all_checks.items() if not passed]
        raise ValueError("v7 generation checks failed: " + ", ".join(failed))

    outputs: list[str] = []
    for stem, model in models.items():
        stl_path = HERE / f"{stem}.stl"
        obj_path = HERE / f"{stem}.obj"
        legacy.write_binary_stl(model, stl_path, stem)
        legacy.write_obj(model, obj_path, stem)
        outputs.extend((stl_path.name, obj_path.name, obj_path.with_suffix(".mtl").name))

    aggregate = merge(list(models.values()))
    report["aggregate_custom_bounds_mm"] = [round(value, 3) for value in legacy.model_bounds(aggregate)]
    report["aggregate_custom_triangle_count"] = len(aggregate.triangles())
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"design_id": EXPECTED_DESIGN_ID, "status": report["status"], "outputs": outputs}, indent=2))


if __name__ == "__main__":
    main()
