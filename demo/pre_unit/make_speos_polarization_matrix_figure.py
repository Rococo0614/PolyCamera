#!/usr/bin/env python3
"""Render the validated TT03 camera-polarization matrix for the report and deck."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib.font_manager as font_manager
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parents[2]
IMAGE_ROOT = Path(__file__).resolve().parent / "images"
RESULT_ROOT = (
    ROOT
    / "hardware"
    / "simulation"
    / "speos"
    / "results"
    / "v7_tt03_camera_polarization_matrix_v1"
)
RAW_NPZ = RESULT_ROOT / "camera_source_layer_matrix_float32.npz"
FINAL_NPZ = RESULT_ROOT / "camera_polarization_matrix_float32.npz"
VALIDATION = (
    ROOT
    / "hardware"
    / "simulation"
    / "speos"
    / "v7_tt03_camera_polarization_matrix_validation_v1.json"
)

COLORS = ["#660874", "#315f8d", "#2e8b78", "#d17b27"]


def configure_font(font_path: Path | None) -> None:
    candidates = [
        font_path,
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
    ]
    selected = next((path.resolve() for path in candidates if path and path.is_file()), None)
    if selected is None:
        raise FileNotFoundError("Pass --font or install Microsoft YaHei/SimHei")
    font_manager.fontManager.addfont(str(selected))
    family = font_manager.FontProperties(fname=str(selected)).get_name()
    plt.rcParams.update(
        {
            "font.family": family,
            "axes.unicode_minus": False,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
        }
    )


def decode_strings(values: np.ndarray) -> list[str]:
    return [str(value) for value in values.tolist()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=IMAGE_ROOT / "speos_polarization_matrix_evidence.png",
    )
    parser.add_argument("--font", type=Path)
    args = parser.parse_args()

    output = args.output.resolve()
    image_root = IMAGE_ROOT.resolve(strict=True)
    if output.parent != image_root or output.suffix.lower() != ".png":
        raise ValueError("--output must be a PNG directly inside demo/pre_unit/images")
    configure_font(args.font)

    validation = json.loads(VALIDATION.read_text(encoding="utf-8"))
    if validation.get("failures") != [] or validation.get("status") != "passed":
        raise RuntimeError("The independent matrix validation has not passed")

    with np.load(RAW_NPZ, allow_pickle=False) as raw, np.load(
        FINAL_NPZ, allow_pickle=False
    ) as final:
        maps = np.asarray(raw["maps_w_m2"], dtype=np.float32)
        integrated_flux = np.asarray(raw["integrated_flux_w"], dtype=np.float64).sum(axis=2)
        state_ids = decode_strings(raw["detector_state_ids"])
        case_ids = decode_strings(raw["polarization_case_ids"])
        source_angles = np.asarray(raw["source_polarizer_angles_deg"], dtype=np.int16)
        canonical_angles = np.asarray(final["canonical_analyzer_angles_deg"], dtype=np.int16)
        canonical_states = decode_strings(final["detector_state_for_canonical_angle"])
        dolp = np.asarray(final["source_summed_integrated_linear_dolp"], dtype=np.float64)

    if maps.shape != (4, 5, 2, 512, 612):
        raise RuntimeError(f"Unexpected source-layer matrix shape: {maps.shape}")
    if canonical_angles.tolist() != [0, 45, 90, 135]:
        raise RuntimeError(f"Unexpected canonical analyzer angles: {canonical_angles.tolist()}")
    canonical_indices = [state_ids.index(state) for state in canonical_states]
    if canonical_states != ["DA090", "DA045", "DA000", "DA135"]:
        raise RuntimeError(f"Unexpected detector mapping: {canonical_states}")

    source_summed_maps = maps.sum(axis=2)[:, canonical_indices]
    positive = source_summed_maps > 0
    y_positions, x_positions = np.where(positive.any(axis=(0, 1)))
    if not len(y_positions) or not len(x_positions):
        raise RuntimeError("No positive pixels in the validated analyzer maps")
    y0, y1 = max(0, int(y_positions.min()) - 18), min(maps.shape[-2], int(y_positions.max()) + 19)
    x0, x1 = max(0, int(x_positions.min()) - 24), min(maps.shape[-1], int(x_positions.max()) + 25)
    cropped = source_summed_maps[:, :, y0:y1, x0:x1]
    positive_values = cropped[cropped > 0]
    display_p99 = float(np.percentile(positive_values, 99.0))
    display_maps = np.sqrt(np.clip(cropped / display_p99, 0.0, 1.0))

    fig = plt.figure(figsize=(18, 9.3), dpi=150, constrained_layout=False)
    outer = fig.add_gridspec(
        2,
        2,
        left=0.105,
        right=0.98,
        top=0.88,
        bottom=0.12,
        width_ratios=[1.7, 1.0],
        height_ratios=[1.0, 0.82],
        wspace=0.18,
        hspace=0.34,
    )
    map_grid = outer[:, 0].subgridspec(4, 4, wspace=0.035, hspace=0.12)

    row_labels = []
    for row in range(4):
        pair = source_angles[row]
        row_labels.append(f"源 {pair[0]}° + {pair[1]}°\nDoLP {dolp[row] * 100:.1f}%")
        for column in range(4):
            axis = fig.add_subplot(map_grid[row, column])
            axis.imshow(display_maps[row, column], cmap="magma", vmin=0.0, vmax=1.0)
            axis.set_xticks([])
            axis.set_yticks([])
            for spine in axis.spines.values():
                spine.set_color("#d8d4dc")
                spine.set_linewidth(0.8)
            if row == 0:
                axis.set_title(f"检偏 {canonical_angles[column]}°", fontsize=12, pad=7, weight="bold")
            if column == 0:
                axis.set_ylabel(
                    row_labels[row],
                    rotation=0,
                    ha="right",
                    va="center",
                    labelpad=38,
                    fontsize=11.2,
                    linespacing=1.35,
                )

    flux_axis = fig.add_subplot(outer[0, 1])
    canonical_flux = integrated_flux[:, canonical_indices] * 1e6
    short_labels = [f"{angles[0]}°+{angles[1]}°" for angles in source_angles]
    for index, (label, color) in enumerate(zip(short_labels, COLORS)):
        flux_axis.plot(
            canonical_angles,
            canonical_flux[index],
            marker="o",
            markersize=6.5,
            linewidth=2.4,
            color=color,
            label=label,
        )
    flux_axis.set_title("四检偏角的源合计积分通量", fontsize=14, weight="bold", loc="left")
    flux_axis.set_xlabel("规范检偏角（度）", fontsize=11.5)
    flux_axis.set_ylabel("积分通量（µW）", fontsize=11.5)
    flux_axis.set_xticks(canonical_angles)
    flux_axis.grid(axis="y", color="#e6e2e9", linewidth=0.8)
    flux_axis.spines[["top", "right"]].set_visible(False)
    flux_axis.legend(frameon=False, fontsize=10.5, ncol=2, loc="upper right")
    flux_axis.tick_params(labelsize=10.5)

    dolp_axis = fig.add_subplot(outer[1, 1])
    positions = np.arange(4)
    bars = dolp_axis.barh(positions, dolp * 100.0, color=COLORS, height=0.58)
    dolp_axis.set_title("四组双光源合计线偏振度", fontsize=14, weight="bold", loc="left")
    dolp_axis.set_yticks(positions, short_labels)
    dolp_axis.set_xlim(0, 105)
    dolp_axis.set_xlabel("积分DoLP（%）", fontsize=11.5)
    dolp_axis.grid(axis="x", color="#e6e2e9", linewidth=0.8)
    dolp_axis.spines[["top", "right", "left"]].set_visible(False)
    dolp_axis.tick_params(axis="both", labelsize=10.5)
    dolp_axis.invert_yaxis()
    for bar, value in zip(bars, dolp * 100.0):
        dolp_axis.text(
            min(value + 1.5, 99.0),
            bar.get_y() + bar.get_height() / 2,
            f"{value:.1f}%",
            va="center",
            fontsize=10.5,
            weight="bold",
            color="#252229",
        )

    fig.suptitle(
        "v7 TT03：四组源偏振对 × 四个等效检偏通道",
        x=0.055,
        y=0.958,
        ha="left",
        fontsize=21,
        weight="bold",
        color="#252229",
    )
    fig.text(
        0.055,
        0.916,
        "20次独立Speos逆向CPU求解；每个状态为612×512完整传感器平面，NONE无检偏参考未列入缩略图",
        ha="left",
        fontsize=12.2,
        color="#5b5660",
    )
    fig.text(
        0.055,
        0.045,
        "显示：16幅缩略图共用 sqrt(irradiance / global P99) 色标以保留弱通道；曲线使用绝对积分通量。"
        "  边界：等效四通道仿真，不是2×2微偏振阵列RAW或实机单曝光。",
        ha="left",
        fontsize=11.2,
        color="#5b5660",
    )
    fig.text(
        0.98,
        0.045,
        f"Cases: {len(case_ids)}  |  Independent validation: PASS",
        ha="right",
        fontsize=10.5,
        color="#660874",
        weight="bold",
    )

    fig.savefig(output, dpi=150, facecolor="white", metadata={"Software": "PolyCamera"})
    plt.close(fig)
    print(f"wrote {output}")


if __name__ == "__main__":
    main()
