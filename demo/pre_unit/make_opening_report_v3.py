#!/usr/bin/env python3
"""Reproduce the v3 report figures, frozen-checkpoint illustrations and Markdown.

Run with the offline polrep Python environment. All qualitative samples are
chosen from frozen development metadata before any model output is inspected.
The original v3 DOCX is an input; the complete report is a separate artifact.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch
import numpy as np
from PIL import Image, ImageChops
from fontTools.ttLib import TTFont
import torch
from torch.utils.data import DataLoader

from opening_normal_evidence import (
    NORMAL_LABELS, NORMAL_MODES, NORMAL_SNAPSHOT_SHA256,
    format_stat as normal_stat, load_normal_evidence,
)


ROOT = Path(__file__).resolve().parents[2]
REPORT = Path(__file__).resolve().parent
ASSETS = REPORT / "images/opening_v3"
EVIDENCE = ROOT / "polar_representation/evidence"
SSD = Path(os.environ.get("POLYCAMERA_OFFLINE_ROOT", "/mnt/ssd/polycamera_offline")).expanduser().resolve()
ARCHIVED_SSD = PurePosixPath("/mnt/ssd/polycamera_offline")
TEMP = Path(os.environ.get("POLYCAMERA_REPORT_TEMP", tempfile.gettempdir())).expanduser().resolve(strict=True)
HISTORICAL_REVISION = "ee664daf088ec3efd173bc2a40661e63f96d3aa5"
sys.path[:0] = [str(ROOT / "polar_representation/src"), str(ROOT / "polar_representation/scripts")]

from run_shared_encoder_k1 import (  # noqa: E402
    K1Dataset, build_model, frozen_records, image_metrics, move_batch, safe_child, sha256,
)
from run_simulation_physics_ablation import (  # noqa: E402
    SimulationDataset, build_simulation_model, load_protocol, records_for_task,
)
from run_sfpuel_attribution import MultiScaleNormalHead, representation, sample_metrics  # noqa: E402
from polrep.pilot import MitB0PolarRestoration  # noqa: E402
from polrep.physics_regularization import (  # noqa: E402
    analyzer_residual, formation_stokes,
)


TEXT_HASH_SUFFIXES = {".csv", ".json", ".md", ".py", ".svg", ".txt", ".yaml", ".yml"}


def sha256(path: Path) -> str:
    data = Path(path).read_bytes()
    if Path(path).suffix.lower() in TEXT_HASH_SUFFIXES:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


K1_MODES = ("legacy_polar", "shared_k1")
PHYSICS_MODES = ("task_only", "measurement", "measurement_noise", "measurement_noise_task")
REP_MODES = ("B0_s0", "B1_repeat", "B2_raw4", "B3_qu", "B4_qu_valid")
K1_LABELS = ("旧结构", "共享结构")
PHYSICS_LABELS = ("任务监督", "+测量", "+局部噪声", "+任务物理")
REP_LABELS = ("S₀", "repeat S₀", "raw4", "q/u", "q/u+valid")
COLORS = ("#64748b", "#2878b5", "#32a6a0", "#e89d39", "#bc526b")
FIGURES: dict[str, dict] = {}
TABLES: dict[str, str] = {}
PROVENANCE: dict = {"selection_rule": "SHA-256(v3-qualitative-v1:task:group:id), one degraded sample per group; fixed first configured seed", "checkpoints": [], "samples": {}, "figures": FIGURES}


def contained(path: Path, parent: Path, *, exists: bool = True) -> Path:
    result = path.resolve(strict=exists)
    if not result.is_relative_to(parent.resolve(strict=True)):
        raise ValueError(f"Path is outside the expected root: {path}")
    return result


def read_json(path: Path, parent: Path = ROOT) -> dict:
    return json.loads(contained(path, parent).read_text(encoding="utf-8"))


def read_csv(name: str) -> list[dict[str, str]]:
    with safe_child(EVIDENCE, name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def audit_evidence(k1: dict, physics: dict) -> None:
    """Verify that qualitative inference still uses the frozen implementation."""
    paths = {
        "encoder": "polar_representation/src/polrep/polar_encoder.py",
        "input": "polar_representation/src/polrep/polar_input.py",
        "synthetic_generator": "polar_representation/src/polrep/dehaze_synthetic.py",
        "simulator": "polar_representation/src/polrep/calibrated_simulation.py",
        "losses": "polar_representation/src/polrep/physics_regularization.py",
        "set_frontend": "polar_representation/src/polrep/polar_set.py",
        "constraints": "polar_representation/src/polrep/polar_constraints.py",
        "audit_helpers": "polar_representation/src/polrep/frozen_transfer.py",
        "restoration_head": "polar_representation/src/polrep/pilot.py",
        "normal_head": "polar_representation/scripts/run_sfpuel_attribution.py",
        "base_runner": "polar_representation/scripts/run_shared_encoder_k1.py",
    }
    verified = {}
    for family, summary, runner, summarizer in (
        ("k1", k1, "run_shared_encoder_k1.py", "summarize_shared_encoder_k1.py"),
        ("physics", physics, "run_simulation_physics_ablation.py", "summarize_simulation_physics_ablation.py"),
    ):
        mapping = dict(paths, runner="polar_representation/scripts/" + runner,
                       summarizer="polar_representation/scripts/" + summarizer)
        verified[family] = {}
        for key, expected in summary["code_sha256"].items():
            path = safe_child(ROOT, mapping[key])
            actual = sha256(path)
            if actual != expected:
                raise ValueError(f"Frozen {family} implementation changed: {path}")
            verified[family][mapping[key]] = actual
    PROVENANCE["verified_inference_implementation"] = verified
    names = (
        "shared_encoder_k1_summary_v1.json", "simulation_physics_ablation_summary_v1.json",
        "sfpuel_geometry_representation_summary_v1.json", "sfpuel_corruption_robustness_summary_v1.json",
        "measurement_uncertainty_sweep_v1.csv", "normal_integration_supplement_v1.csv",
        "color_dofp_sampling_sweep_v1.csv",
    )
    PROVENANCE["evidence_sha256"] = {
        (EVIDENCE / name).relative_to(ROOT).as_posix(): sha256(safe_child(EVIDENCE, name))
        for name in names
    }


def historical_blob(name: str, revision: str = HISTORICAL_REVISION) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Historical evidence requires a full lowercase Git commit SHA")
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Invalid historical evidence path: {name}")
    contained(ROOT.joinpath(*relative.parts), ROOT)
    return subprocess.run(
        ["git", "show", f"{revision}:{relative.as_posix()}"], cwd=ROOT,
        check=True, capture_output=True, timeout=120,
    ).stdout


def audit_reused_evidence(previous: dict) -> None:
    """Authenticate saved figures against historical code, without new inference."""
    historical_hashes = previous.get("historical_evidence_sha256", previous["evidence_sha256"])
    current_hashes = {}
    integration = {}
    summaries = {
        "polar_representation/evidence/shared_encoder_k1_summary_v1.json": "shared_encoder_k1_development_v1.json",
        "polar_representation/evidence/simulation_physics_ablation_summary_v1.json": "simulation_physics_ablation_v1.json",
    }
    for name, expected in historical_hashes.items():
        archived = historical_blob(name)
        if hashlib.sha256(archived).hexdigest() != expected:
            raise ValueError(f"Historical evidence hash mismatch: {name}")
        path = safe_child(ROOT, name)
        current_hashes[name] = sha256(path)
        if name in summaries:
            original = json.loads(archived)
            current = read_json(path)
            provenance = current.pop("integration_provenance", None)
            if (not isinstance(provenance, dict)
                    or provenance.get("source_commit") != HISTORICAL_REVISION
                    or provenance.get("current_code_revalidated") is not False):
                raise ValueError(f"Missing historical/current implementation boundary: {name}")
            config = "polar_representation/configs/" + summaries[name]
            if original["config"] not in (config, "/home/jiangrui/PolyCamera/" + config):
                raise ValueError(f"Unexpected archived configuration path: {name}")
            original["config"] = config
            if current != original:
                raise ValueError(f"Historical result changed beyond provenance/path metadata: {name}")
            integration[name] = provenance
        elif current_hashes[name] != expected:
            raise ValueError(f"Reused evidence changed: {name}")
    current_implementation = {}
    for family in previous["verified_inference_implementation"].values():
        for name, expected in family.items():
            if hashlib.sha256(historical_blob(name)).hexdigest() != expected:
                raise ValueError(f"Historical inference implementation hash mismatch: {name}")
            current_implementation[name] = sha256(safe_child(ROOT, name))
    for field in ("supporting_artifact_sha256",):
        for name, expected in previous[field].items():
            if sha256(contained(ASSETS / name, ASSETS)) != expected:
                raise ValueError(f"Reused supporting artifact hash mismatch: {name}")
    PROVENANCE["historical_implementation_revision"] = HISTORICAL_REVISION
    PROVENANCE["historical_evidence_sha256"] = dict(historical_hashes)
    PROVENANCE["evidence_sha256"] = current_hashes
    PROVENANCE["current_recorded_implementation_sha256"] = current_implementation
    PROVENANCE["integration_provenance"] = integration
    PROVENANCE["evidence_reuse"] = {
        "historical_metrics_unchanged": True,
        "training_performed": False,
        "qualitative_inference_replayed": False,
        "current_code_revalidated": False,
        "implementation_scope": "Only the hashes recorded by the original runs; not a complete runtime source closure",
        "allowed_summary_metadata_changes": ["integration_provenance", "config_path_relocation"],
    }


def write_json(path: Path, value: dict) -> None:
    contained(path, REPORT, exists=False).write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )


def configure_font() -> None:
    path = None
    font_index = 0
    executable = shutil.which("fc-match")
    if executable:
        matched = subprocess.check_output(
            [executable, "-f", "%{file}\n%{index}", "Noto Sans CJK SC"], text=True,
        ).strip().splitlines()
        if matched and Path(matched[0]).is_file():
            path = Path(matched[0]).resolve(strict=True)
            font_index = int(matched[1]) if len(matched) > 1 else 0
    if path is None and os.name == "nt":
        for candidate in (
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts/msyh.ttc",
            Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts/simhei.ttf",
        ):
            if candidate.is_file():
                path = candidate.resolve(strict=True)
                break
    if path is None:
        raise RuntimeError("A CJK font is required to generate report figures")
    if path.suffix.lower() == ".ttc":
        # Extract the selected face so Matplotlib uses the intended CJK glyphs.
        extracted = contained(TEMP / "polycamera-report-cjk.otf", TEMP, exists=False)
        with TTFont(str(path), fontNumber=font_index) as face:
            face.save(str(extracted))
        path = extracted
    font_manager.fontManager.addfont(str(path))
    name = font_manager.FontProperties(fname=path).get_name()
    plt.rcParams.update({
        "font.family": [name, "DejaVu Sans"], "font.size": 9, "axes.titlesize": 10,
        "axes.labelsize": 9, "xtick.labelsize": 8, "ytick.labelsize": 8,
        "legend.fontsize": 8, "axes.spines.top": False, "axes.spines.right": False,
        "axes.unicode_minus": False, "savefig.facecolor": "white",
    })


def save(fig: plt.Figure, name: str, sources: list[str], kind: str = "本项目软件结果") -> None:
    path = contained(ASSETS / f"{name}.png", ASSETS, exists=False)
    fig.savefig(path, dpi=240, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)
    FIGURES[name] = {"path": path.relative_to(REPORT).as_posix(), "kind": kind, "sources": sources, "sha256": sha256(path)}


def box(ax, bounds, text, color="#edf3f8", fontsize=9):
    x, y, w, h = bounds
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.012,rounding_size=0.02", facecolor=color, edgecolor="#8093a4", linewidth=0.8))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fontsize, color="#183248", linespacing=1.4)


def arrow(ax, start, end, *, color="#5c7488", dashed=False):
    ax.annotate("", xy=end, xytext=start, arrowprops={"arrowstyle": "->", "color": color, "lw": 1.2, "linestyle": "--" if dashed else "-"})


def chain(name: str, rows: list[list[str]], note: str, sources: list[str], *, height=2.15, kind="原创研究方案示意") -> None:
    fig, ax = plt.subplots(figsize=(6.4, height))
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.axis("off")
    dy = 0.77 / len(rows)
    for r, texts in enumerate(rows):
        y = 0.97 - (r + 1) * dy
        w = 0.94 / len(texts)
        for c, text in enumerate(texts):
            x = 0.035 + c * w
            box(ax, (x, y, w - 0.035, dy * 0.72), text, ("#e8f1fa", "#e8f5ef", "#fcf1df")[r % 3], fontsize=8.8)
            if c:
                arrow(ax, (x - 0.029, y + dy * 0.36), (x - 0.003, y + dy * 0.36))
        if r:
            arrow(ax, (0.5, y + dy * 1.01), (0.5, y + dy * 0.76))
    lines, current, width = [], "", 0.0
    for character in note:
        advance = 1.0 if unicodedata.east_asian_width(character) in ("W", "F") else 0.55
        if width + advance > 52:
            lines.append(current); current, width = "", 0.0
        current += character; width += advance
    lines.append(current)
    ax.text(0.5, 0.02, "\n".join(lines), ha="center", va="bottom", fontsize=8, color="#526578", linespacing=1.2)
    save(fig, name, sources, kind)


def paper_image(name: str) -> np.ndarray:
    path = contained(REPORT / "images" / name, REPORT / "images")
    with Image.open(path) as source:
        image = source.convert("RGB")
        bottom = {
            "05-dinov3-sfp-results.webp": 0.94,
            "02-paper-schechner2001.webp": 0.90,
            "03-dehaze-network-focus.webp": 0.96,
            "03-deepsfp-network.webp": 0.97,
        }.get(name, 1.0)
        if bottom < 1:
            image = image.crop((0, 0, image.width, round(image.height * bottom)))
        difference = ImageChops.difference(image, Image.new("RGB", image.size, "white"))
        bounds = difference.getbbox()
        if bounds:
            image = image.crop(bounds)
        result = np.asarray(image)
    PROVENANCE.setdefault("literature_source_sha256", {})[
        str(path.relative_to(ROOT)).replace("\\", "/")
    ] = sha256(path)
    return result


def paper_composite(
    name: str,
    layout: list[list[str]],
    panels: dict[str, tuple[str, str]],
    sources: list[str],
    *,
    height: float,
) -> None:
    fig, axes = plt.subplot_mosaic(layout, figsize=(6.4, height), layout="constrained")
    for key, (filename, title) in panels.items():
        show(axes[key], paper_image(filename))
        axes[key].set_title(title, fontsize=8.5, pad=3)
    save(fig, name, sources, "论文原图复合（非本项目结果）")


def literature_figures() -> None:
    paper_composite(
        "literature_2026",
        [["a"], ["b"]],
        {
            "a": ("03-dino-sfp-architecture.webp", "DINOv3-SfP：冻结视觉基础模型 + 可训练偏振分支"),
            "b": ("03-general-restoration-priors.webp", "通用偏振恢复：强度恢复先验 + Stokes分支 + 任务条件"),
        },
        ["文献[33] Fig. 2", "文献[48] Fig. 3"],
        height=4.15,
    )
    paper_composite(
        "review_problem",
        [["a"], ["b"]],
        {
            "a": ("05-dinov3-sfp-results.webp", "几何任务：真实物体法向对比"),
            "b": ("04-general-restoration-results.webp", "恢复任务：复合退化下的强度与偏振结果"),
        },
        ["文献[33] Fig. 4", "文献[48] Fig. 5"],
        height=4.45,
    )
    paper_composite(
        "review_sharing",
        [["a", "a"], ["b", "c"]],
        {
            "a": ("04-ppft-architecture.webp", "PPFT：偏振提示与预训练深度模型融合"),
            "b": ("04-sharecmp-architecture.webp", "ShareCMP：RGB-P共享特征与任务头"),
            "c": ("04-sharecmp-rgbp.webp", "同场景四方向偏振观测"),
        },
        ["文献[29] Fig. 3", "文献[49] Figs. 2-3"],
        height=4.65,
    )
    paper_composite(
        "review_physics",
        [["a"], ["b"]],
        {
            "a": ("02-paper-atkinson2006.webp", "解析偏振形状：表面高度与局部法向场"),
            "b": ("03-deepsfp-network.webp", "DeepSfP：物理候选与学习式法向恢复"),
        },
        ["文献[8] Figs. 9-10", "文献[9] Fig. 2"],
        height=4.35,
    )
    paper_composite(
        "review_lighting",
        [["a", "b"], ["c", "c"]],
        {
            "a": ("02-paper-schechner2001.webp", "经典偏振去雾结果"),
            "b": ("02-paper-underwater2005.webp", "水下偏振恢复结果"),
            "c": ("03-dehaze-network-focus.webp", "学习式偏振去雾成像链"),
        },
        ["文献[19] Fig. 4", "文献[20] Fig. 11", "文献[22] Fig. 2"],
        height=4.55,
    )


def planned_figures() -> None:
    literature_figures()
    chain("route", [["相机 / 双工位 / 标定 / 独立参考"], ["线性观测与采集状态 → 共享偏振编码器"], ["几何头：法向 → 带真实锚的可见表面", "去雾 / 水下头：最终清晰图"], ["同协议质量 + 物理证据 + 完整链路成本"]], "完整实机链为拟研究方案；软件与机械概念的实际状态见第四章", ["开题报告_v3.docx", "polar_representation/NETWORK_DESIGN.md", "hardware/dual_mode_v6_design_plan.md"], height=2.55)

    fig, ax = plt.subplots(figsize=(6.6, 4.4))
    ax.set(xlim=(0, 1), ylim=(0, 1)); ax.axis("off")
    box(ax, (0.03, 0.89, 0.94, 0.08), "K 帧分析器观测 + 逐帧响应 / 方差 / mask / 射线 / 灯态", fontsize=9)
    box(ax, (0.03, 0.76, 0.43, 0.08), "显示图 3 通道 → 冻结视觉 patch stem", "#e8f1fa", fontsize=8.4)
    box(ax, (0.54, 0.76, 0.43, 0.08), "21 通道偏振量 / 支持 → 偏振 patch stem", "#e8f5ef", fontsize=8.4)
    for x in (0.25, 0.75): arrow(ax, (x, 0.88), (x, 0.85))
    box(ax, (0.03, 0.64, 0.94, 0.08), "空间集合前端：4 query，32 维，4 heads；沿 K 查询\n输出聚合视觉 / 偏振 patch；保留逐帧 latent 和权重", "#fcf1df", fontsize=8.6)
    for x in (0.25, 0.75): arrow(ax, (x, 0.75), (x, 0.732))
    ax.text(0.145, 0.594, "冻结 MiT-B0", ha="center", fontsize=8.2, color="#2878b5")
    ax.text(0.855, 0.594, "可训练偏振金字塔", ha="center", fontsize=8.2, color="#24877d")
    ax.text(0.5, 0.594, "逐帧物理证据 / latent ↓", ha="center", fontsize=8.1, color="#95601c")
    for i, (channels, divisor) in enumerate(zip((32, 64, 160, 256), (4, 8, 16, 32))):
        y = 0.49 - i * 0.108
        box(ax, (0.03, y, 0.23, 0.064), f"V{i + 1}：{channels} 通道\nH/{divisor} × W/{divisor}", "#e8f1fa", fontsize=8)
        box(ax, (0.74, y, 0.23, 0.064), f"P{i + 1}：{channels} 通道\nH/{divisor} × W/{divisor}", "#e8f5ef", fontsize=8)
        box(ax, (0.355, y, 0.29, 0.064), f"双向交互 → Stokes / gate\nF{i + 1} = V{i + 1} + 可信偏振修正", "#fcf1df", fontsize=8)
        arrow(ax, (0.274, y + 0.032), (0.342, y + 0.032))
        arrow(ax, (0.726, y + 0.032), (0.658, y + 0.032))
        if i:
            for x in (0.145, 0.855): arrow(ax, (x, y + 0.096), (x, y + 0.078))
    box(ax, (0.03, 0.039, 0.94, 0.074), "收集 F₁…F₄ → 原 64 宽多尺度法向 / 恢复头\n法向：归一化；恢复：原显示尺度残差 + clamp", fontsize=8.6)
    arrow(ax, (0.5, 0.155), (0.5, 0.126))
    ax.text(0.5, 0.004, "正式精度证据：K=1、各任务独立训练。实机深度 / 边界 / 可信度头为后续扩展。", ha="center", fontsize=7.6)
    save(fig, "network", ["polar_representation/src/polrep/polar_input.py", "polar_representation/src/polrep/polar_set.py", "polar_representation/src/polrep/polar_encoder.py", "polar_representation/scripts/run_shared_encoder_k1.py"], "已实现软件架构原创图")
    chain("set_frontend", [["K：拍摄帧数", "A：同帧检偏方向", "L：同帧参与灯数"], ["逐帧共享 patch + 灯条件 → 每空间位置沿 K 注意力"], ["固定二维 latent → 一次视觉 / 偏振金字塔"]], "四个检偏方向不是四帧；多灯同时发光仍可 K=1。stem / probe 成本随 K 增长。", ["polar_representation/src/polrep/polar_set.py"], height=2.05, kind="已实现软件结构原创图")
    chain("fusion", [["Vᵢ ↔ Pᵢ：双向交互 → 联合瓶颈"], ["逐帧合法 Stokes probe", "残差 / 方差 / 射线 / 支持"], ["Fᵢ = Vᵢ + σ(aᵢ) · mᵢ · gᵢ · Δᵢ"]], "mᵢ 表示观测存在，gᵢ 为学习可信门；probe 残差单独评价", ["polar_representation/src/polrep/polar_encoder.py"], height=2.0, kind="已实现软件结构原创图")
    chain("transfer", [["视觉预训练", "S₀ 几何源", "普通偏振源", "可信偏振源"], ["完整冻结 E：stem / 集合 / probe / 融合 / 归一化状态"], ["新目标头：1%、5%、10%、25%、100% 数据"], ["权重哈希不变 / 无编码器梯度 + 质量与资源取舍"]], "正式几何源冻结迁移质量尚待验证", ["polar_representation/src/polrep/frozen_transfer.py", "polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md"], height=2.3)
    chain("measurement", [["暗场 / 平场 / 旋转偏振片 / 重复采集"], ["黑电平 b、响应 A、噪声 Σᵢ、阵列相位与坏点"], ["WLS Stokes", "Jacobian 协方差", "有符号 q/u + 支持"], ["原线性观测留存 → 分析器重投影与失效诊断"]], "实机标定为拟执行；WLS 与不确定度传播软件已实现", ["polar_representation/src/polrep/polar_input.py", "hardware/dual_mode_v6_design_plan.md"], height=2.35)
    chain("geometry_chain", [["预测法向 + 真实射线 + 可信度 / 边界"], ["透视 log-depth 积分", "每连通区域真实尺度锚"], ["轴向深度 z → 相机可见点云 → 独立扫描参考"], ["法向 / 深度 / 点到面 / 断层 / 风险—覆盖"]], "单视角可见表面；无真实锚时报告相对结果或无效", ["polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md", "文献[38–42]"], height=2.35)
    platform_figure()
    chain("lighting_attribution", [["灯关 × S₀", "灯关 × 偏振"], ["灯开 × S₀", "灯开 × 偏振"], ["G(L)=ErrS₀(L)−ErrPol(L)；ΔG=G(on)−G(off)"], ["固定曝光 / 功率 + 匹配线性计数 + 对象级配对统计"]], "同底座、同头、同预算；区分一般 SNR 收益与偏振相对收益", ["开题报告 v3 研究方案", "hardware/dual_mode_v6_design_plan.md"], height=2.3)


def platform_figure() -> None:
    sources = [
        "hardware/cad/polycamera_concept_v7_manifest.json",
        "hardware/coordinate_convention.md",
        "hardware/turntable/integration_and_acceptance.md",
        "hardware/dual_mode_v6_design_plan.md",
    ]
    chain("platform", [
        ["一台 PHX050S-QC DoFP 相机 + 带键卡匣 + 公共底架 / 灯架"],
        ["v7 A：相机 θ=45°、φ=45°固定\n样件8×45°分度，每姿态 K=1", "冻结 v6 B：球顶朝外 +Z\n50 mm远距，互斥快换"],
        ["X-USBDC分度 / 稳定 → LUCID SDK曝光；标定独立验收"],
        ["每帧绑定相机工位 / 样件姿态 / 灯态 / 介质 / 标定哈希"],
    ], "概念拓扑；整机 max|e|+U≤0.05° 待验收，八姿态不证明360°融合。", sources, height=2.45)
    PROVENANCE.setdefault("hardware_source_sha256", {}).update({
        name: sha256(safe_child(ROOT, name)) for name in sources
    })
    evidence = [
        "hardware/cad/polycamera_concept_v7_manifest.json",
        "hardware/cad/polycamera_concept_v7_mode_a.json",
        "hardware/cad/polycamera_concept_v7_mode_a_generation_report.json",
        "hardware/cad/polycamera_concept_v7_mode_a_assembly_report.json",
        "hardware/cad/polycamera_concept_v7_mode_a_step_verification.json",
        "hardware/cad/polycamera_concept_v7_mode_a_assembly.SLDASM",
        "hardware/cad/polycamera_concept_v7_mode_a_assembly.step",
        "hardware/videos/polycamera_concept_v7_mode_a_component_walkthrough.json",
        "hardware/videos/polycamera_concept_v7_mode_a_component_walkthrough.mp4",
        "hardware/simulation/speos/optical_baseline_v1.json",
        "hardware/simulation/speos/mode_b_descattering_construction_v1.json",
    ]
    PROVENANCE["hardware_source_sha256"].update({
        name: sha256(safe_child(ROOT, name)) for name in evidence
    })


def markdown_table(headers: list[str], rows: list[list[object]]) -> str:
    def cell(value):
        return str(value).replace("|", "／").replace("\n", "<br>")
    return "\n".join(["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"] + ["| " + " | ".join(cell(value) for value in row) + " |" for row in rows])


def k1_stat(summary, task, mode, metric, section="primary_metrics") -> dict:
    return summary["tasks"][task]["modes"][mode][section]["group_macro_" + metric]


def fmt(stat: dict, digits=3, *, sd=True) -> str:
    return f"{stat['mean']:.{digits}f}" + (f"±{stat['sample_sd']:.{digits}f}" if sd else "")


def bar_stats(ax, labels, stats, *, ylabel="", colors=None, zero=True):
    x = np.arange(len(labels))
    means = [s["mean"] for s in stats]
    sd = [s.get("sample_sd", 0) for s in stats]
    ax.bar(x, means, yerr=sd, capsize=3, color=colors or COLORS[:len(labels)], width=0.64)
    ax.set(xticks=x, xticklabels=labels, ylabel=ylabel)
    ax.grid(axis="y", alpha=0.2)
    ax.set_axisbelow(True)
    if zero: ax.set_ylim(bottom=0)


def statistical_figures(k1, physics, reps, robust) -> None:
    k1_source = ["polar_representation/evidence/shared_encoder_k1_summary_v1.json"]
    physics_source = ["polar_representation/evidence/simulation_physics_ablation_summary_v1.json"]
    fig, axes = plt.subplots(1, 3, figsize=(6.4, 2.25), layout="constrained")
    for ax, task, metric, title in zip(axes, ("sfpuel", "umpd", "cityscapes"), ("mean", "psnr", "psnr"), ("SfPUEL MAE ↓ / °", "UMPD PSNR ↑ / dB", "合成去雾 PSNR ↑ / dB")):
        stats = [k1_stat(k1, task, mode, metric) for mode in K1_MODES]
        for i, mode in enumerate(K1_MODES):
            rows = k1["tasks"][task]["modes"][mode]["rows"]
            values = [r["development"]["primary"]["group_macro_" + metric] for r in rows]
            ax.scatter(np.full(3, i) + [-0.05, 0, 0.05], values, s=16, color=COLORS[i], zorder=3)
        ax.errorbar([0, 1], [s["mean"] for s in stats], yerr=[s["sample_sd"] for s in stats], fmt="_", capsize=5, color="#24384a", markersize=15)
        ax.set(xticks=[0, 1], xticklabels=K1_LABELS, title=title, xlim=(-0.45, 1.45)); ax.grid(axis="y", alpha=0.2)
    save(fig, "k1_primary", k1_source)

    fig, axes = plt.subplots(1, 3, figsize=(6.4, 2.1), layout="constrained")
    for ax, task, metric, section, title in zip(axes, ("umpd", "cityscapes", "umpd"), ("ssim", "ssim", "psnr"), ("primary_metrics", "primary_metrics", "clean_metrics"), ("UMPD 退化 SSIM ↑", "合成去雾 SSIM ↑", "UMPD 清晰 PSNR ↑ / dB")):
        stats = [k1_stat(k1, task, mode, metric, section) for mode in K1_MODES]
        bar_stats(ax, K1_LABELS, stats); ax.set_title(title)
    save(fig, "k1_secondary", k1_source)

    tasks = ("sfpuel", "umpd", "cityscapes")
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.2), layout="constrained")
    for ax, field, title in zip(axes, ("latency_ms_mean_of_run_medians", "peak_gpu_memory_mib_max"), ("同步 batch-1 延迟 ↓ / ms", "训练 / 验证峰值 ↓ / MiB")):
        for i, mode in enumerate(K1_MODES):
            values = [k1["tasks"][t]["modes"][mode][field] for t in tasks]
            values = [v["mean"] if isinstance(v, dict) else v for v in values]
            ax.bar(np.arange(3) + (i - 0.5) * 0.32, values, width=0.30, color=COLORS[i], label=K1_LABELS[i])
        ax.set(xticks=np.arange(3), xticklabels=("法向", "水下", "去雾"), title=title); ax.legend(); ax.grid(axis="y", alpha=0.2)
    save(fig, "k1_cost", k1_source)

    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.15), layout="constrained")
    for ax, field, title in zip(axes, ("mean_mae", "mean_rmse"), ("法向 MAE ↓ / °", "角度 RMSE ↓ / °")):
        stats = [{"mean": reps["modes"][m][field], "sample_sd": reps["modes"][m]["std_mae"] if field == "mean_mae" else 0} for m in REP_MODES]
        bar_stats(ax, REP_LABELS, stats); ax.set_title(title)
    save(fig, "repr_metrics", ["polar_representation/evidence/sfpuel_geometry_representation_summary_v1.json"])

    uncertainty = read_csv("measurement_uncertainty_sweep_v1.csv")
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.2), layout="constrained")
    for i, rho in enumerate((0.03, 0.1, 0.3, 0.6)):
        selected = sorted((r for r in uncertainty if float(r["dolp"]) == rho and float(r["aolp_deg"]) == 30 and float(r["analyzer_angle_error_deg"]) == 0), key=lambda r: float(r["s0"]))
        axes[0].plot([float(r["s0"]) for r in selected], [float(r["aolp_mae_deg"]) for r in selected], "o-", color=COLORS[i], label=f"DoLP={rho}")
    axes[0].set(xlabel="S₀ / 归一化线性计数", ylabel="Monte Carlo AoLP MAE / °"); axes[0].legend(); axes[0].grid(alpha=0.2)
    selected = sorted((r for r in uncertainty if float(r["dolp"]) == 0.1 and float(r["aolp_deg"]) == 30 and float(r["analyzer_angle_error_deg"]) == 0), key=lambda r: float(r["s0"]))
    axes[1].plot([float(r["s0"]) for r in selected], [float(r["predicted_aolp_std_deg"]) for r in selected], "o-", color=COLORS[1], label="Jacobian 预测标准差")
    axes[1].plot([float(r["s0"]) for r in selected], [float(r["aolp_mae_deg"]) for r in selected], "s--", color=COLORS[3], label="Monte Carlo MAE")
    axes[1].set(xlabel="S₀", ylabel="AoLP / °", title="DoLP=0.1，AoLP=30°"); axes[1].legend(); axes[1].grid(alpha=0.2)
    save(fig, "uncertainty", ["polar_representation/evidence/measurement_uncertainty_sweep_v1.csv"], "既有合成测量诊断")

    sampling = read_csv("color_dofp_sampling_sweep_v1.csv")
    conditions = ("clean", "nominal_12bit", "low_light", "quantized_8bit", "saturation")
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.2), layout="constrained")
    for i, method in enumerate(("channel_tent", "native_superpixel_stokes")):
        selected = [next(r for r in sampling if r["scene"] == "polarization_edge" and r["condition"] == c and r["method"] == method) for c in conditions]
        for ax, field in zip(axes, ("q_rmse", "edge_aolp_mae_deg")):
            ax.plot(np.arange(5), [float(r[field]) for r in selected], "o-", color=COLORS[i], label=("12 通道 tent 插值", "原生超像素 Stokes")[i])
    for ax, title in zip(axes, ("全域 q RMSE ↓", "边缘 AoLP MAE ↓ / °")):
        ax.set(xticks=np.arange(5), xticklabels=("无噪", "12-bit", "低光", "8-bit", "饱和"), title=title); ax.grid(alpha=0.2); ax.legend(fontsize=7)
    save(fig, "sampling", ["polar_representation/evidence/color_dofp_sampling_sweep_v1.csv"], "既有合成 DoFP 采样诊断")

    conditions = ("clean", "low_signal", "shot_read", "quantized_8bit", "angle_offset_1deg", "saturation", "blur_shift")
    matrix = np.array([[np.mean([r["sample_macro_mean"] for r in robust["aggregate_rows"] if r["mode"] == m and r["condition"] == c]) for c in conditions] for m in REP_MODES])
    fig, ax = plt.subplots(figsize=(6.4, 2.6), layout="constrained")
    im = ax.imshow(matrix, cmap="YlOrRd", vmin=17, vmax=26, aspect="auto")
    ax.set(xticks=np.arange(7), xticklabels=("clean", "低信号", "shot/read", "8-bit", "1°偏差", "饱和", "模糊/错位"), yticks=np.arange(5), yticklabels=REP_LABELS)
    for y in range(5):
        for x in range(7): ax.text(x, y, f"{matrix[y, x]:.2f}", ha="center", va="center", fontsize=8, color="#183248")
    fig.colorbar(im, ax=ax, label="64 组开发子集的三 seed MAE / °", fraction=0.035)
    save(fig, "robustness", ["polar_representation/evidence/sfpuel_corruption_robustness_summary_v1.json"], "既有冻结权重抗扰动诊断")

    fig, axes = plt.subplots(1, 3, figsize=(6.4, 2.15), layout="constrained")
    for ax, condition, title in zip(axes, ("clean", "low_signal", "blur_shift"), ("clean", "低信号", "模糊 / 错位")):
        for i, field in enumerate(("hard_valid_confidence", "soft_measurement_confidence")):
            rows = [r for r in robust["aggregate_rows"] if r["mode"] == "B3_qu" and r["condition"] == condition]
            values = [np.mean([r[field]["risk_at_coverage"][c] for r in rows]) for c in ("0.50", "0.80", "0.90", "1.00")]
            ax.plot([0.5, 0.8, 0.9, 1], values, "o-", color=COLORS[i], label=("固定 valid", "软测量代理")[i])
        ax.set(title=title, xlabel="覆盖率", ylabel="保留像素角风险 / °"); ax.grid(alpha=0.2)
    axes[0].legend(fontsize=7)
    save(fig, "risk_coverage", ["polar_representation/evidence/sfpuel_corruption_robustness_summary_v1.json"], "既有冻结权重可信度诊断")

    fig, axes = plt.subplots(1, 3, figsize=(6.4, 2.2), layout="constrained")
    for ax, task, metric, title in zip(axes, ("geometry", "dehaze", "dehaze"), ("mae", "psnr", "clean_psnr"), ("几何 MAE ↓ / °", "退化 PSNR ↑ / dB", "清晰 PSNR ↑ / dB")):
        stats = [physics["tasks"][task]["modes"][m]["selected_metrics"][metric] for m in PHYSICS_MODES]
        bar_stats(ax, PHYSICS_LABELS, stats); ax.set_title(title); ax.tick_params(axis="x", rotation=20)
    save(fig, "physics_quality", physics_source)
    fig, axes = plt.subplots(1, 4, figsize=(6.4, 2.2), layout="constrained")
    specs = (("geometry", "probe_noise_normalized_rms", "几何 probe RMS ↓"), ("geometry", "curl_abs", "几何 curl_abs ↓"), ("dehaze", "probe_noise_normalized_rms", "散射 probe RMS ↓"), ("dehaze", "formation_noise_normalized_rms", "最终形成 RMS ↓"))
    for ax, (task, metric, title) in zip(axes, specs):
        stats = [physics["tasks"][task]["modes"][m]["selected_metrics"][metric] for m in PHYSICS_MODES]
        bar_stats(ax, ("T", "M", "MN", "MNT"), stats); ax.set_title(title, fontsize=8)
    save(fig, "physics_residual", physics_source)

    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.3), layout="constrained")
    for ax, task, key, title in zip(axes, ("geometry", "dehaze"), ("instance_macro_mae", "group_macro_psnr"), ("几何 development MAE ↓ / °", "散射 development PSNR ↑ / dB")):
        for i, mode in enumerate(PHYSICS_MODES):
            runs = physics["tasks"][task]["modes"][mode]["rows"]
            histories = []
            for row in runs:
                path = contained(Path(row["full_result"]), SSD / "runs")
                if sha256(path) != row["full_result_sha256"]: raise ValueError("Full result hash mismatch")
                histories.append(read_json(path, SSD / "runs")["history"])
            steps = [r["step"] for r in histories[0]]
            values = np.array([[r["development"]["primary"][key] for r in history] for history in histories])
            ax.plot(steps, values.mean(0), "o-", color=COLORS[i], label=PHYSICS_LABELS[i], markersize=3)
            ax.fill_between(steps, values.mean(0) - values.std(0, ddof=1), values.mean(0) + values.std(0, ddof=1), color=COLORS[i], alpha=0.12)
        ax.set(title=title, xlabel="训练步", xticks=steps); ax.grid(alpha=0.2)
    axes[0].legend(fontsize=7, ncol=2)
    save(fig, "physics_training", physics_source + ["各 run 的 SHA-256 验证后 result.json/history"])

    integration = read_csv("normal_integration_supplement_v1.csv")
    methods = ("perspective_log_depth_ls", "known_boundary_weighted_log_depth_proxy", "central_ray_local_plane_control", "official_bini")
    selected = [next(r for r in integration if r["surface"] == "step_relief" and r["method"] == m and float(r["normal_noise_deg"]) == 5 and int(r["anchor_count"]) == 3 and float(r["anchor_noise_mm"]) == 0) for m in methods]
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 2.2), layout="constrained")
    for i, field in enumerate(("rmse", "edge_rmse")):
        axes[0].bar(np.arange(4) + (i - 0.5) * 0.34, [1000 * float(r[field]) for r in selected], width=0.32, color=COLORS[i], label=("全域 RMSE", "边缘 RMSE")[i])
    axes[0].set(xticks=np.arange(4), xticklabels=("透视 LS", "边界代理", "射线控制", "官方 BiNI"), ylabel="RMSE / mm", title="50 mm 台阶、5°噪声、3 锚"); axes[0].legend(fontsize=7)
    for i, method in enumerate(("perspective_log_depth_ls", "official_bini")):
        selected_curve = [next(r for r in integration if r["surface"] == "smooth_relief" and r["method"] == method and float(r["normal_noise_deg"]) == 5 and int(r["anchor_count"]) == n and float(r["anchor_noise_mm"]) == 0) for n in (1, 3, 5)]
        axes[1].plot([1, 3, 5], [1000 * float(r["rmse"]) for r in selected_curve], "o-", color=COLORS[i], label=("透视 LS", "官方 BiNI")[i])
    axes[1].set(xlabel="真实锚数量 / 合成条件", ylabel="深度 RMSE / mm", title="连续曲面、5°法向噪声", xticks=[1, 3, 5]); axes[1].legend(fontsize=7)
    for ax in axes: ax.grid(axis="y", alpha=0.2)
    save(fig, "integration", ["polar_representation/evidence/normal_integration_supplement_v1.csv"], "既有合成积分诊断")
    numerical_tables(k1, physics, reps, uncertainty, sampling, selected)


def numerical_tables(k1, physics, reps, uncertainty, sampling, integration) -> None:
    tasks = ("sfpuel", "umpd", "cityscapes")
    names = ("SfPUEL 合成法向", "UMPD 实测水下", "Cityscapes 合成去雾")
    TABLES["k1_data"] = markdown_table(["任务", "fit / 开发实例", "fit / 开发组", "预算 / 开发输入"], [[names[i], f"{k1['tasks'][t]['data']['fit_samples']} / {k1['tasks'][t]['data']['development_samples']}", f"{k1['tasks'][t]['data']['fit_groups']} / {k1['tasks'][t]['data']['development_groups']}", ("3000 步 / 512×512", "1000 步 / 短边 384", "1500 步 / 240×496")[i]] for i, t in enumerate(tasks)])
    primary_rows = []
    for i, task in enumerate(tasks):
        metric = ("mean", "psnr", "psnr")[i]
        paired = [{row["seed"]: row["development"]["primary"]["group_macro_" + metric]
                   for row in k1["tasks"][task]["modes"][mode]["rows"]} for mode in K1_MODES]
        if set(paired[0]) != set(paired[1]):
            raise ValueError("Unpaired K1 quality rows")
        differences = [paired[1][seed] - paired[0][seed] for seed in sorted(paired[0])]
        improved = sum(delta < 0 if task == "sfpuel" else delta > 0 for delta in differences)
        primary_rows.append([
            names[i] + (" MAE↓ / °" if i == 0 else " PSNR↑ / dB"),
            fmt(k1_stat(k1, task, "legacy_polar", metric)),
            fmt(k1_stat(k1, task, "shared_k1", metric)),
            f"{np.mean(differences):+.3f} / {improved}/{len(differences)}",
        ])
    TABLES["k1_primary"] = markdown_table(["任务主指标", "旧结构", "共享结构", "新−旧 / 改善 seed"], primary_rows)
    specs = (("sfpuel", "rmse", "primary_metrics", "SfPUEL 角度 RMSE↓ / °", 3), ("umpd", "ssim", "primary_metrics", "UMPD 退化 SSIM↑", 5), ("umpd", "psnr", "clean_metrics", "UMPD 清晰 PSNR↑ / dB", 3), ("umpd", "ssim", "clean_metrics", "UMPD 清晰 SSIM↑", 5), ("cityscapes", "ssim", "primary_metrics", "合成去雾 SSIM↑", 5))
    TABLES["k1_secondary"] = markdown_table(["指标", "旧结构", "共享结构", "新−旧"], [[label, fmt(k1_stat(k1, t, "legacy_polar", metric, section), digits, sd=False), fmt(k1_stat(k1, t, "shared_k1", metric, section), digits, sd=False), f"{k1_stat(k1, t, 'shared_k1', metric, section)['mean'] - k1_stat(k1, t, 'legacy_polar', metric, section)['mean']:+.{digits}f}"] for t, metric, section, label, digits in specs])
    old = k1["tasks"]["sfpuel"]["modes"]["legacy_polar"]["parameters"]
    shared = k1["tasks"]["sfpuel"]["modes"]["shared_k1"]["parameters"]
    restoration = [k1["tasks"]["cityscapes"]["modes"][mode]["parameters"]["head"] for mode in K1_MODES]
    frozen_visual = shared["encoder"]["total"] - shared["encoder"]["trainable"]
    parameter_rows = [
        ["编码器", old["encoder"]["total"], shared["encoder"]["total"], shared["encoder"]["trainable"]],
        ["冻结视觉主干", old["encoder"]["total"] - old["encoder"]["trainable"], frozen_visual, 0],
        ["原法向头", old["head"]["total"], shared["head"]["total"], shared["head"]["trainable"]],
        ["原恢复头", restoration[0]["total"], restoration[1]["total"], restoration[1]["trainable"]],
    ]
    TABLES["parameters"] = markdown_table(["模块", "旧结构总参数", "共享结构总参数", "共享结构可训练参数"], [[label] + [f"{value:,}" for value in counts] for label, *counts in parameter_rows])
    TABLES["k1_cost"] = markdown_table(["任务", "延迟旧 / 新：ms", "训练/验证峰值旧 / 新：MiB", "每 run 时长旧 / 新：s"], [[names[i], " / ".join(f"{k1['tasks'][t]['modes'][m]['latency_ms_mean_of_run_medians']['mean']:.3f}" for m in K1_MODES), " / ".join(f"{k1['tasks'][t]['modes'][m]['peak_gpu_memory_mib_max']:.1f}" for m in K1_MODES), " / ".join(f"{k1['tasks'][t]['modes'][m]['training_wall_seconds']['mean']:.1f}" for m in K1_MODES)] for i, t in enumerate(tasks)])
    TABLES["representations"] = markdown_table(["表示", "MAE↓ / °", "角度 RMSE↓ / °", "相对 raw4 的 MAE"], [[REP_LABELS[i], f"{reps['modes'][m]['mean_mae']:.3f}±{reps['modes'][m]['std_mae']:.3f}", f"{reps['modes'][m]['mean_rmse']:.3f}", f"{reps['modes'][m]['mean_mae'] - reps['modes']['B2_raw4']['mean_mae']:+.3f}"] for i, m in enumerate(REP_MODES)])
    selected = [next(r for r in uncertainty if float(r["s0"]) == v and float(r["dolp"]) == 0.1 and float(r["aolp_deg"]) == 30 and float(r["analyzer_angle_error_deg"]) == 0) for v in (0.03, 0.06, 0.25, 0.5)]
    TABLES["uncertainty"] = markdown_table(["S₀", "q RMSE", "DoLP RMSE", "AoLP MAE / °", "预测 AoLP 标准差 / °"], [[r["s0"], f"{float(r['q_rmse']):.4f}", f"{float(r['dolp_rmse']):.4f}", f"{float(r['aolp_mae_deg']):.2f}", f"{float(r['predicted_aolp_std_deg']):.2f}"] for r in selected])
    selected = [[next(r for r in sampling if r["scene"] == "polarization_edge" and r["condition"] == c and r["method"] == m) for m in ("channel_tent", "native_superpixel_stokes")] for c in ("clean", "nominal_12bit", "low_light")]
    TABLES["sampling"] = markdown_table(["条件", "q RMSE：tent / 原生", "全域 AoLP MAE：tent / 原生", "边缘 AoLP MAE：tent / 原生"], [[("无噪", "12-bit", "低光")[i], " / ".join(f"{float(r['q_rmse']):.5f}" for r in rows), " / ".join(f"{float(r['aolp_mae_deg']):.2f}°" for r in rows), " / ".join(f"{float(r['edge_aolp_mae_deg']):.2f}°" for r in rows)] for i, rows in enumerate(selected)])
    TABLES["physics_quality"] = markdown_table(["模式", "几何 MAE↓ / °", "退化 PSNR↑ / dB", "退化 SSIM↑", "清晰 PSNR↑ / dB"], [[PHYSICS_LABELS[i], fmt(physics["tasks"]["geometry"]["modes"][m]["selected_metrics"]["mae"]), fmt(physics["tasks"]["dehaze"]["modes"][m]["selected_metrics"]["psnr"]), fmt(physics["tasks"]["dehaze"]["modes"][m]["selected_metrics"]["ssim"], 5, sd=False), fmt(physics["tasks"]["dehaze"]["modes"][m]["selected_metrics"]["clean_psnr"], sd=False)] for i, m in enumerate(PHYSICS_MODES)])
    TABLES["physics_residual"] = markdown_table(["模式", "几何 probe RMS↓", "几何 curl_abs↓", "散射 probe RMS↓", "最终形成 RMS↓"], [[PHYSICS_LABELS[i]] + [fmt(physics["tasks"][t]["modes"][m]["selected_metrics"][metric], digits, sd=False) for t, metric, digits in (("geometry", "probe_noise_normalized_rms", 3), ("geometry", "curl_abs", 6), ("dehaze", "probe_noise_normalized_rms", 3), ("dehaze", "formation_noise_normalized_rms", 6))] for i, m in enumerate(PHYSICS_MODES)])
    TABLES["physics_final"] = markdown_table(["固定 800 步模式", "几何 MAE↓ / °", "退化 PSNR↑ / dB", "退化 SSIM↑", "清晰 PSNR↑ / dB"], [[PHYSICS_LABELS[i], fmt(physics["tasks"]["geometry"]["modes"][m]["final_metrics"]["mae"], sd=False), fmt(physics["tasks"]["dehaze"]["modes"][m]["final_metrics"]["psnr"], sd=False), fmt(physics["tasks"]["dehaze"]["modes"][m]["final_metrics"]["ssim"], 5, sd=False), fmt(physics["tasks"]["dehaze"]["modes"][m]["final_metrics"]["clean_psnr"], sd=False)] for i, m in enumerate(PHYSICS_MODES)])
    TABLES["integration"] = markdown_table(["方法", "全域 RMSE / mm", "边缘 RMSE / mm", "估计台阶 / mm", "时间 / ms"], [[("透视 log-depth LS", "已知边界加权代理", "中心射线局部平面控制", "官方 BiNI")[i], f"{1000 * float(r['rmse']):.3f}", f"{1000 * float(r['edge_rmse']):.3f}", f"{1000 * float(r['estimated_step_height']):.2f}", f"{float(r['elapsed_ms']):.1f}"] for i, r in enumerate(integration)])


def selection_hash(task: str, group: str, identifier: str) -> str:
    return hashlib.sha256(f"v3-qualitative-v1:{task}:{group}:{identifier}".encode()).hexdigest()


def select_records(task, records, count):
    groups = defaultdict(list)
    for r in records:
        if not r.is_clean: groups[r.group].append(r)
    if len(groups) < count:
        raise ValueError(f"Too few frozen development groups for {task}")
    ordered = sorted(groups, key=lambda group: selection_hash(task, group, "group"))[:count]
    return [min(groups[g], key=lambda r: selection_hash(task, g, r.identifier)) for g in ordered]


def trusted_checkpoint(row, task, mode, seed):
    archived = PurePosixPath(row["checkpoint"])
    if not archived.is_absolute() or not archived.is_relative_to(ARCHIVED_SSD):
        raise ValueError(f"Checkpoint path is outside the archived offline root: {archived}")
    relative = archived.relative_to(ARCHIVED_SSD)
    if ".." in relative.parts:
        raise ValueError(f"Invalid checkpoint path: {archived}")
    path = contained(SSD.joinpath(*relative.parts), SSD / "runs")
    if path.suffix != ".pt" or sha256(path) != row["checkpoint_sha256"]:
        raise ValueError(f"Checkpoint hash mismatch: {path}")
    canonical = ARCHIVED_SSD.joinpath(*relative.parts).as_posix()
    PROVENANCE["checkpoints"].append({"task": task, "mode": mode, "seed": seed, "path": canonical, "sha256": row["checkpoint_sha256"], "step": row.get("selected_step", row.get("checkpoint_step"))})
    checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    if checkpoint.get("mode") != mode or checkpoint.get("seed") != seed or checkpoint.get("task", task) != task:
        raise ValueError(f"Checkpoint identity mismatch: {path}")
    return checkpoint


def image_array(tensor):
    return tensor.detach().float().cpu().permute(1, 2, 0).numpy()


def normal_error(prediction, target):
    return torch.rad2deg(torch.acos((prediction * target).sum(0).clamp(-1, 1))).cpu().numpy()


def show(ax, image, *, mask=None, cmap=None, vmin=None, vmax=None):
    values = np.asarray(image)
    if mask is not None:
        if values.ndim == 3:
            values = values.copy(); values[np.asarray(mask) <= 0.5] = 1
        else:
            values = np.ma.masked_where(np.asarray(mask) <= 0.5, values)
    im = ax.imshow(values, cmap=cmap, vmin=vmin, vmax=vmax, interpolation="nearest")
    ax.set_xticks([]); ax.set_yticks([])
    for spine in ax.spines.values(): spine.set_visible(False)
    return im


def normal_panel(name, samples, predictions, labels, sources, *, input_column=True, kind="固定开发样本的保存权重推理"):
    n, columns = len(samples), len(labels) + 1 + int(input_column)
    fig, axes = plt.subplots(n, columns, figsize=(6.4, 1.25 * n + 0.35), squeeze=False, layout="constrained")
    for r, sample in enumerate(samples):
        target, mask = sample["target"], sample["mask"].squeeze().cpu().numpy()
        c = 0
        if input_column:
            show(axes[r, c], np.clip(image_array(sample["appearance"]), 0, 1)); axes[r, c].set_title("输入", fontsize=8); c += 1
        show(axes[r, c], (image_array(target) + 1) / 2, mask=mask); axes[r, c].set_title("GT 法向", fontsize=8)
        for i, (prediction, label) in enumerate(zip(predictions[r], labels)):
            error = normal_error(prediction, target)
            mae = float(error[mask > 0.5].mean())
            show(axes[r, c + i + 1], (image_array(prediction) + 1) / 2, mask=mask)
            axes[r, c + i + 1].set_title(f"{label}\nMAE {mae:.2f}°", fontsize=7.4)
        axes[r, 0].set_ylabel(sample["group"], fontsize=8)
    save(fig, name, sources, kind)


def normal_error_panel(name, samples, predictions, labels, sources):
    fig, axes = plt.subplots(len(samples), len(labels) + 2, figsize=(6.4, 1.1 * len(samples) + 0.35), squeeze=False, layout="constrained")
    for r, sample in enumerate(samples):
        mask = sample["mask"].squeeze().cpu().numpy()
        show(axes[r, 0], (image_array(sample["target"]) + 1) / 2, mask=mask); axes[r, 0].set_title("GT 法向", fontsize=8)
        for i, (prediction, label) in enumerate(zip(predictions[r], labels)):
            show(axes[r, i + 1], (image_array(prediction) + 1) / 2, mask=mask); axes[r, i + 1].set_title(label, fontsize=8)
        error = normal_error(predictions[r][-1], sample["target"])
        im = show(axes[r, -1], error, mask=mask, cmap="magma", vmin=0, vmax=60); axes[r, -1].set_title("共享角误差", fontsize=8)
        axes[r, 0].set_ylabel(sample["group"], fontsize=8)
    fig.colorbar(im, ax=axes[:, -1], label="角误差 / °", fraction=0.04, ticks=[0, 30, 60])
    save(fig, name, sources, "固定开发样本的保存权重推理")


def restoration_panel(name, samples, predictions, labels, sources, *, display="identity"):
    fig, axes = plt.subplots(len(samples), len(labels) + 3, figsize=(6.4, 1.05 * len(samples) + 0.45), squeeze=False, layout="constrained")
    for r, sample in enumerate(samples):
        target = image_array(sample["target"])
        appearance = image_array(sample["appearance"])
        def displayed(values):
            if display == "srgb": return np.where(values <= 0.0031308, 12.92 * values, 1.055 * np.maximum(values, 0) ** (1 / 2.4) - 0.055).clip(0, 1)
            return np.clip(values, 0, 1)
        show(axes[r, 0], displayed(appearance)); axes[r, 0].set_title("输入", fontsize=8)
        show(axes[r, 1], displayed(target)); axes[r, 1].set_title("清晰参考", fontsize=8)
        for i, (prediction, label) in enumerate(zip(predictions[r], labels)):
            values = image_array(prediction)
            psnr, ssim = image_metrics(values, target)
            show(axes[r, i + 2], displayed(values)); axes[r, i + 2].set_title(f"{label}\n{psnr:.2f} / {ssim:.3f}", fontsize=7.3)
        error = np.mean(np.abs(image_array(predictions[r][-1]) - target), axis=2)
        im = show(axes[r, -1], error, cmap="magma", vmin=0, vmax=0.25); axes[r, -1].set_title("末列模型误差", fontsize=7.5)
        axes[r, 0].set_ylabel(sample["group"], fontsize=8)
    fig.colorbar(im, ax=axes[:, -1], label="平均绝对误差", fraction=0.04, ticks=[0, 0.125, 0.25])
    save(fig, name, sources, "固定开发样本的保存权重推理")


def inference_figures(k1, physics, reps, robust, *, device_preference="auto") -> None:
    config = read_json(ROOT / "polar_representation/configs/shared_encoder_k1_development_v1.json")
    if sha256(ROOT / "polar_representation/configs/shared_encoder_k1_development_v1.json") != k1["config_sha256"]: raise ValueError("K1 protocol hash mismatch")
    contained(Path(config["pretrained_path"]), SSD / "cache")
    free_memory = 0
    if device_preference == "auto" and torch.cuda.is_available():
        try:
            free_memory = torch.cuda.mem_get_info()[0]
        except torch.AcceleratorError:
            # A heavily occupied device may not even have room for a CUDA context.
            free_memory = 0
    use_cuda = device_preference == "cuda" or (device_preference == "auto" and free_memory >= 2 * 1024**3)
    if use_cuda and not torch.cuda.is_available(): raise RuntimeError("Requested CUDA is unavailable")
    device = torch.device("cuda" if use_cuda else "cpu")
    PROVENANCE["inference_environment"] = {
        "torch": torch.__version__, "device": str(device),
        "device_name": torch.cuda.get_device_name(device) if device.type == "cuda" else "CPU",
        "precision": "BF16 autocast; FP32 metrics" if use_cuda else "FP32 inference and metrics",
        "cuda_free_bytes_before_inference": free_memory if device_preference == "auto" else None,
        "training_performed": False,
    }
    print(f"Qualitative inference: {device}, {PROVENANCE['inference_environment']['precision']}", flush=True)
    torch.set_num_threads(4)
    torch.backends.cudnn.allow_tf32 = False
    samples_by_task, selected_by_task = {}, {}
    for task in ("sfpuel", "umpd", "cityscapes"):
        contained(Path(config["tasks"][task]["root"]), SSD)
        _, development = frozen_records(task, config["tasks"][task])
        selected = select_records(task, development, {"sfpuel": 3, "umpd": 4, "cityscapes": 3}[task])
        if task == "umpd":
            selected += [next(r for r in development if r.is_clean and r.group == record.group) for record in selected]
        selected_by_task[task] = selected
        samples_by_task[task] = [K1Dataset(task, [record], config["tasks"][task])[0] for record in selected]
        PROVENANCE["samples"]["k1_" + task] = [{"id": r.identifier, "group": r.group, "is_clean": r.is_clean} for r in selected]
    path = ROOT / "polar_representation/configs/simulation_physics_ablation_v1.json"
    simulation, base = load_protocol(path)
    if sha256(path) != physics["config_sha256"]: raise ValueError("Physics protocol hash mismatch")
    sim_samples, sim_records = {}, {}
    for task, count in (("geometry", 4), ("dehaze", 3)):
        _, records = records_for_task(task, simulation, base)
        selected = select_records("simulation_" + task, records, count)
        sim_records[task] = selected
        sim_samples[task] = [SimulationDataset(task, [r], simulation, simulation["paired_seeds"][0])[0] for r in selected]
        PROVENANCE["samples"]["physics_" + task] = [{"id": r.identifier, "group": r.group, "is_clean": r.is_clean} for r in selected]
    write_json(ASSETS / "selection_before_inference.json", {"rule": PROVENANCE["selection_rule"], "samples": PROVENANCE["samples"]})
    write_json(ASSETS / "selection_before_simulation_inference.json", {"rule": PROVENANCE["selection_rule"], "samples": {k: v for k, v in PROVENANCE["samples"].items() if k.startswith("physics_")}})

    k1_predictions = {}
    metrics = []
    for task, samples in samples_by_task.items():
        predictions = [[] for _ in samples]
        seed = config["tasks"][task]["paired_seeds"][0]
        for mode in K1_MODES:
            row = next(r for r in k1["tasks"][task]["modes"][mode]["rows"] if r["seed"] == seed)
            checkpoint = trusted_checkpoint(row, task, mode, seed)
            model = build_model(task, mode, config, seed, device)
            model.load_state_dict(checkpoint["model"]); model.eval()
            for i, record in enumerate(selected_by_task[task]):
                raw = next(iter(DataLoader(K1Dataset(task, [record], config["tasks"][task]), batch_size=1)))
                batch = move_batch(raw, device)
                with torch.inference_mode(), torch.autocast(device.type, dtype=torch.bfloat16, enabled=device.type == "cuda"):
                    prediction = model(batch)[0].float().cpu()
                predictions[i].append(prediction)
                if task == "sfpuel":
                    values = sample_metrics(prediction, samples[i]["target"], samples[i]["mask"])
                else:
                    psnr, ssim = image_metrics(image_array(prediction), image_array(samples[i]["target"]))
                    values = {"psnr": psnr, "ssim": ssim}
                metrics.append({"family": "k1", "task": task, "mode": mode, "seed": seed, "sample_id": record.identifier, "metrics": values})
            del model, checkpoint
        k1_predictions[task] = predictions
        print(f"Rendered checkpoints: {task}, seed {seed}", flush=True)
    sources = ["selection_before_inference.json", "shared_encoder_k1_summary_v1.json 中已核验 SHA-256 的 best.pt"]
    normal_error_panel("k1_normals", samples_by_task["sfpuel"], k1_predictions["sfpuel"], K1_LABELS, sources)
    restoration_panel("k1_underwater", samples_by_task["umpd"][:2], k1_predictions["umpd"][:2], K1_LABELS, sources)
    restoration_panel("k1_underwater_clean", samples_by_task["umpd"][4:6], k1_predictions["umpd"][4:6], K1_LABELS, sources)
    restoration_panel("k1_dehaze", samples_by_task["cityscapes"][:2], k1_predictions["cityscapes"][:2], K1_LABELS, sources)

    rep_predictions = [[] for _ in samples_by_task["sfpuel"][:2]]
    for mode in REP_MODES:
        row = next(r for r in robust["aggregate_rows"] if r["mode"] == mode and r["condition"] == "clean" and r["seed"] == 20261206)
        checkpoint = trusted_checkpoint(row, "representations", mode, 20261206)
        backbone = Path(checkpoint["config"]["backbone"])
        if backbone.is_absolute(): contained(backbone, SSD / "cache")
        encoder = MitB0PolarRestoration(str(backbone), pretrained=True, residual_scale=0.1).to(device)
        encoder.adapter.load_state_dict(checkpoint["adapter"])
        encoder.fusion_scale.data.copy_(checkpoint["fusion_scale"].to(encoder.fusion_scale))
        channels = tuple(layer.in_channels for layer in encoder.head.projections)
        head = MultiScaleNormalHead(channels, width=int(checkpoint["config"]["normal_head_width"])).to(device)
        head.load_state_dict(checkpoint["head"]); encoder.eval(); head.eval()
        for i, sample in enumerate(samples_by_task["sfpuel"][:2]):
            intensity, polar = representation(mode, sample["angles"])
            with torch.inference_mode(), torch.autocast(device.type, dtype=torch.bfloat16, enabled=device.type == "cuda"):
                prediction = head(encoder.encode(intensity[None].to(device), polar[None].to(device)), tuple(sample["target"].shape[-2:]))[0].float().cpu()
            rep_predictions[i].append(prediction)
            metrics.append({"family": "representations", "mode": mode, "seed": 20261206, "sample_id": sample["sample_id"], "metrics": sample_metrics(prediction, sample["target"], sample["mask"])})
        del encoder, head, checkpoint
    normal_panel("repr_qualitative", samples_by_task["sfpuel"][:2], rep_predictions, REP_LABELS, ["固定 K1 法向开发样本", "sfpuel_corruption_robustness_summary_v1.json 的 checkpoint 哈希"], input_column=False)

    sim_predictions = {}
    formation_maps = [[] for _ in sim_samples["dehaze"]]
    seed = simulation["paired_seeds"][0]
    for task, samples in sim_samples.items():
        predictions = [[] for _ in samples]
        for mode in PHYSICS_MODES:
            row = next(r for r in physics["tasks"][task]["modes"][mode]["rows"] if r["seed"] == seed)
            checkpoint = trusted_checkpoint(row, task, mode, seed)
            model = build_simulation_model(task, simulation, base, seed, device)
            model.load_state_dict(checkpoint["model"]); model.eval()
            for i, record in enumerate(sim_records[task]):
                raw = next(iter(DataLoader(SimulationDataset(task, [record], simulation, seed), batch_size=1)))
                batch = move_batch(raw, device)
                with torch.inference_mode(), torch.autocast(device.type, dtype=torch.bfloat16, enabled=device.type == "cuda"):
                    prediction, observation, encoded = model.forward_with_evidence(batch)
                prediction = prediction.float()
                predictions[i].append(prediction[0].cpu())
                if task == "geometry":
                    mask = samples[i]["mask"].squeeze().cpu().numpy()
                    error = normal_error(prediction[0].cpu(), samples[i]["target"])
                    values = {"mae": float(error[mask > 0.5].mean())}
                else:
                    psnr, ssim = image_metrics(image_array(prediction[0]), image_array(samples[i]["target"]))
                    values = {"psnr": psnr, "ssim": ssim}
                    formed = formation_stokes(prediction, batch["clean_qu"], batch["transmission"], batch["backscatter"])
                    residual, support = analyzer_residual(formed, observation, noise_weighted=True)
                    # Average analyzer/band squares only over supported observations.
                    numerator = (residual.square() * support).sum(dim=(1, 2))
                    denominator = support.sum(dim=(1, 2)).clamp_min(1)
                    formation_maps[i].append((numerator / denominator).sqrt()[0].cpu().numpy())
                metrics.append({"family": "physics", "task": task, "mode": mode, "seed": seed, "sample_id": record.identifier, "metrics": values})
            del model, checkpoint
        sim_predictions[task] = predictions
        print(f"Rendered simulation checkpoints: {task}, seed {seed}", flush=True)
    sources = ["selection_before_simulation_inference.json", "simulation_physics_ablation_summary_v1.json 的 checkpoint 哈希"]
    order = np.argsort([s["group"] for s in sim_samples["geometry"]])
    ordered_samples = [sim_samples["geometry"][i] for i in order]
    ordered_predictions = [sim_predictions["geometry"][i] for i in order]
    normal_panel("physics_normals_a", ordered_samples[:2], ordered_predictions[:2], PHYSICS_LABELS, sources, input_column=False)
    normal_panel("physics_normals_b", ordered_samples[2:], ordered_predictions[2:], PHYSICS_LABELS, sources, input_column=False)
    restoration_panel("physics_dehaze", sim_samples["dehaze"][:2], sim_predictions["dehaze"][:2], PHYSICS_LABELS, sources, display="srgb")
    fig, axes = plt.subplots(2, 3, figsize=(6.4, 2.75), squeeze=False, layout="constrained")
    for i, sample in enumerate(sim_samples["dehaze"][:2]):
        show(axes[i, 0], np.clip(image_array(sample["target"]), 0, 1)); axes[i, 0].set_title("清晰参考 / 线性 RGB", fontsize=8)
        for column, mode_index in ((1, 0), (2, 3)):
            im = show(axes[i, column], formation_maps[i][mode_index], cmap="magma", vmin=0, vmax=20)
            axes[i, column].set_title(("任务监督形成残差", "全部损失形成残差")[column - 1], fontsize=8)
        axes[i, 0].set_ylabel(sample["group"], fontsize=8)
    fig.colorbar(im, ax=axes[:, 1:], fraction=0.035, label="标准化形成 RMS", ticks=[0, 10, 20])
    save(fig, "physics_formation", sources + ["loss-only clean_qu/transmission/backscatter；仅诊断使用"], "固定仿真样本的最终恢复形成残差")
    write_json(ASSETS / "qualitative_metrics.json", {"selection_rule": PROVENANCE["selection_rule"], "rows": metrics})
    TABLES["qualitative_protocol"] = markdown_table(["图像组", "取样范围 / 数量", "固定 seed", "展示口径"], [["SfPUEL / 表示", "冻结开发组，3 / 2 个", "20261206", "法向编码及角误差，512 输入"], ["UMPD", "4 个验证场景各 1 退化 + 1 清晰", "20261202", "主文显示固定前 2 场景；单色"], ["Cityscapes K1", "3 个开发城市各 1 个", "20261209", "固定前 2 城市；历史 raw3"], ["几何 / 散射仿真", "4 型面 / 3 城市各 1 个", "20261221", "128 输入；线性指标，显示映射另注"]])
    TABLES["qualitative_protocol"] += "\n| 本次定性推理 | " + PROVENANCE["inference_environment"]["device_name"] + " | — | " + ("CUDA BF16，FP32指标" if device.type == "cuda" else "CPU FP32；定量统计沿用原CUDA BF16") + "；未重新训练 |"


def hardware_and_timeline(*, include_timeline: bool = True) -> None:
    hardware_hashes = PROVENANCE.setdefault("hardware_source_sha256", {})
    for obsolete in (
        "hardware/drawings/polycamera_concept_v7_mode_a_assembly_front.png",
        "hardware/videos/polycamera_concept_v7_mode_a_component_walkthrough.poster.png",
    ):
        hardware_hashes.pop(obsolete, None)
    selection_sources = [
        "hardware/videos/polycamera_concept_v7_mode_a_component_walkthrough.mp4",
        "hardware/videos/polycamera_concept_v7_mode_a_component_walkthrough.json",
        "hardware/bom/polycamera_v7_draft_bom.csv",
        "hardware/turntable/README.md",
    ]
    video = safe_child(ROOT, selection_sources[0])
    try:
        import cv2
    except ImportError as error:
        raise RuntimeError("opencv-python is required to extract the recorded hardware frames") from error
    frames = []
    capture = cv2.VideoCapture(str(video))
    try:
        for second in (16, 24, 40):
            capture.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
            ok, frame = capture.read()
            if not ok:
                raise RuntimeError(f"Could not read hardware video at {second} seconds")
            frames.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    finally:
        capture.release()
    fig, axes = plt.subplot_mosaic(
        [["a", "b"], ["c", "c"]], figsize=(6.4, 4.6), layout="constrained",
    )
    for key, image, title in (
        ("a", frames[0], "PHX050S-QC相机：单曝光彩色DoFP观测"),
        ("b", frames[1], "LDR2-90SW2近轴环灯：强度／信噪比基线"),
        ("c", frames[2], "X-RST120AK-DE50：八姿态自动分度模块"),
    ):
        show(axes[key], image)
        axes[key].set_title(title, fontsize=8.5, pad=3)
    save(fig, "hardware_selection", selection_sources, "选型对应的CAD与组件渲染（非实物照片）")
    hardware_hashes.update({
        name: sha256(safe_child(ROOT, name)) for name in selection_sources
    })

    images = []
    sources = []
    for version, mode in (("v7", "a"), ("v6", "b")):
        source = safe_child(ROOT, f"hardware/drawings/polycamera_concept_{version}_mode_{mode}_assembly_isometric.png")
        with Image.open(source) as image:
            image = image.convert("RGB")
            difference = ImageChops.difference(image, Image.new("RGB", image.size, "white"))
            bounds = difference.getbbox()
            if bounds: image = image.crop(bounds)
            images.append(np.asarray(image))
        sources.append(source.relative_to(ROOT).as_posix())
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 3.0), layout="constrained")
    for ax, image, title in zip(axes, images, ("v7 A：固定相机 + 八姿态转台", "冻结 v6 B：球顶朝外远距")):
        show(ax, image); ax.set_title(title)
    save(fig, "hardware_cad", sources, "v7 模式 A 与冻结 v6 模式 B 的机械概念装配图")
    hardware_hashes.update({
        name: sha256(safe_child(ROOT, name)) for name in sources
    })
    if not include_timeline:
        return
    fig, ax = plt.subplots(figsize=(6.4, 2.6), layout="constrained")
    labels = ("统一外部验证、标定与受控采集", "独立test、照明归因与真实表面", "有限恢复任务与冻结读取", "投稿、学位论文与答辩")
    spans = ((0, 4), (4, 6), (10, 4), (14, 4))
    for i, (start, duration) in enumerate(spans): ax.barh(i, duration, left=start, color=COLORS[i % len(COLORS)], height=0.55)
    ax.set(yticks=np.arange(4), yticklabels=labels, xticks=np.arange(0, 19, 3), xlim=(0, 18), xlabel="月序：M0=2026.12，M18=2028.6")
    ax.invert_yaxis(); ax.grid(axis="x", alpha=0.2)
    save(fig, "gantt", ["开题报告 v3 后续研究计划"], "拟执行进度图")


def normal_report_updates() -> None:
    """Add completed normal results and the next controlled-lighting protocol."""
    quality, timing, external = load_normal_evidence()
    selected = quality["selected"]
    current = selected["qu_refine"]
    parameters = current["parameters"]["normal_path_parameters"]
    baseline_ms = timing["modes"]["baseline"]["normal"]["mean"]
    current_ms = timing["modes"]["qu_refine"]["normal"]["mean"]
    PROVENANCE["normal_evidence_sha256"] = dict(NORMAL_SNAPSHOT_SHA256)
    PROVENANCE["normal_report"] = {
        "result_date": "2026-12-17",
        "deployment_model": "legacy C5_qu MiT-B0 + original 64-wide normal head + ungated local Q/U refiner",
        "quality_scope": "Complete synthetic development; per-image, within numeric-source group, group-equal aggregation; checkpoint-selected",
        "quality_mae_degrees": current["metrics"]["mean"]["mean"],
        "normal_path_parameters": parameters,
        "normal_and_confidence_parameters": current["parameters"]["normal_and_confidence_parameters"],
        "normal_latency_ms": current_ms,
        "latency_delta_ms": current_ms - baseline_ms,
        "latency_delta_percent": 100 * (current_ms / baseline_ms - 1),
        "timing_scope": timing["aggregation"],
        "report_build_training_performed": False,
        "external_unified_quality_or_latency_measured": False,
        "external_capacity_ratios": {name: external[name]["parameters"] / parameters for name in ("DeepSfP", "DSINE")},
        "external_revisions": {name: external[name]["revision"] for name in ("DeepSfP", "DSINE")},
        "added_figures": ["normal_path", "normal_gains", "normal_external_capacity", "lighting_levels"],
    }
    source = "images/opening_v3/normal_optimization_summary_v1.json"
    clock_source = "images/opening_v3/normal_interleaved_latency_v1.json"
    external_source = "images/opening_v3/external_normal_baselines_v1.json"
    chain(
        "normal_path",
        [["四幅 RGB 分析器 PNG → appearance + 有符号 Q/U"],
         ["冻结 MiT-B0 视觉流", "12 通道 Q/U adapter → scalar addition"],
         ["32 / 64 / 160 / 256 四尺度 → 原 64 宽法向头"],
         ["FP32 粗单位法向 + 六通道 Q/U → 小型切向残差细化"],
         ["不门控 + 再归一化 → 最终单位法向；校准 sidecar 另计"]],
        "本图对应 19.432°、5.090M 与 3.8713 ms；教师和投影器仅用于蒸馏组训练",
        [source, "冻结 normal_optimization 源码哈希见汇总；非共享物理 gate 结构"],
        height=3.1, kind="最新正式实验的实际法向部署路径",
    )
    comparisons = (
        ("qu_refine_minus_baseline", "Q/U − 基线"),
        ("qu_minus_rgb_guidance", "Q/U − 同容量 RGB"),
        ("confidence_minus_ungated_qu", "门控 − 不门控 Q/U"),
        ("feature_distill_minus_baseline", "特征蒸馏 − 基线"),
        ("distill_confidence_minus_baseline", "组合 − 基线"),
    )
    fig, ax = plt.subplots(figsize=(6.4, 2.85), layout="constrained")
    for index, (key, label) in enumerate(comparisons):
        comparison = quality["paired_selected"][key]
        delta = comparison["delta"]["mean"]
        color = "#2878b5" if delta["mean"] < 0 else "#bc526b"
        points = [row["delta"]["mean"] for row in comparison["rows"]]
        ax.scatter(points, index + np.array([-0.12, 0, 0.12]), s=18, color=color, alpha=0.55)
        ax.errorbar(delta["mean"], index, xerr=delta["sample_sd"], fmt="D", color=color, capsize=3, markersize=4)
        ax.text(0.068, index, f"{delta['mean']:+.3f}°；{comparison['overall_improved_seeds']}/3 改善", fontsize=8, va="center")
    ax.axvline(0, color="#64748b", linewidth=0.9)
    ax.set(yticks=np.arange(len(comparisons)), yticklabels=[label for _, label in comparisons],
           xlim=(-0.115, 0.14), xlabel="配对 Δ group-macro MAE / °（负值更好）")
    ax.invert_yaxis(); ax.grid(axis="x", alpha=0.2)
    ax.set_title("3 个配对 seed 散点；菱形与误差线为均值 ± sample SD")
    save(fig, "normal_gains", [source], "最新 synthetic development 配对法向结果")

    names = ("当前 Q/U 细化", "DeepSfP 官方结构", "DSINE 官方 v02")
    counts = (parameters, external["DeepSfP"]["parameters"], external["DSINE"]["parameters"])
    fig, ax = plt.subplots(figsize=(6.4, 2.65), layout="constrained")
    ax.barh(np.arange(3), np.array(counts) / 1e6, color=("#2878b5", "#64748b", "#bc526b"), height=0.5)
    for index, count in enumerate(counts):
        ax.text(count / 1e6 + 1.1, index, f"{count / 1e6:.3f}M  /  {count / parameters:.2f}×", va="center", fontsize=9)
    ax.set(yticks=np.arange(3), yticklabels=names, xlim=(0, 94), xlabel="完整实例参数 / M（包含冻结 backbone，不计 buffer）")
    ax.invert_yaxis(); ax.grid(axis="x", alpha=0.2)
    ax.set_title("外部容量已核验；同协议外部质量与同硬件时延尚待测量")
    save(fig, "normal_external_capacity", [source, external_source, "文献[2,9]"], "官方结构／checkpoint 的 CPU 容量审计")

    chain(
        "lighting_levels",
        [["L0：环境光\n被动偏振观测", "L1：受控光源\n非偏振入射", "L2：同源几何\n受控偏振入射"],
         ["相同对象 / 视角 / GT / 共同 mask；L1/L2 匹配光谱与到物体辐射预算"],
         ["同曝光 / 同观测次数 → S₀ 与偏振模型配对 → 最终法向与完整成本"],
         ["L1−L0：可控照明变化", "L2−L1：入射偏振的增量与适用域"]],
        "K=1 是一个照明状态的一次曝光；四分析器不是四照明状态。L2 先审计物理先验",
        ["拟执行 L0/L1/L2 配对协议", "文献[9,10,12,16–18]"],
        height=2.85, kind="拟执行受控偏振照明研究方案",
    )
    TABLES["normal_protocol"] = markdown_table(
        ["项目", "冻结设置", "评价／解释"],
        [["数据与分组", "fit 17,970／development 2,007；组 3,372／368", "numeric-source 组互斥；发布 PNG 单位"],
         ["配对预算", "6 模式 × 3 seed；每 run 3,000 步", "18/18 完成；同 seed 初始化与观测配对"],
         ["训练／评价", "batch 8、256²裁剪；完整512²开发评价", "600／1200／1800／2400／3000步"],
         ["选择与聚合", "最低 group-macro MAE；RMSE破同分", "逐图 → 组内平均 → 组等权；另列末步"]],
    )
    TABLES["normal_quality"] = markdown_table(
        ["模式", "整体MAE°", "边界MAE°", "RMSE°", "<22.5° %", "末步MAE°"],
        [[label] + [normal_stat(selected[mode]["metrics"][metric]) for metric in ("mean", "boundary_mean", "rmse")]
         + [normal_stat(selected[mode]["metrics"]["acc_22_50"], scale=100), normal_stat(quality["fixed_endpoint"][mode]["metrics"]["mean"])]
         for mode, label in zip(NORMAL_MODES, NORMAL_LABELS)],
    )
    TABLES["normal_paired"] = markdown_table(
        ["配对比较（前−后）", "整体ΔMAE°", "边界ΔMAE°", "整体／边界改善seed"],
        [[label, normal_stat(quality["paired_selected"][key]["delta"]["mean"], 6),
          normal_stat(quality["paired_selected"][key]["delta"]["boundary_mean"], 6),
          f"{quality['paired_selected'][key]['overall_improved_seeds']}/3；{quality['paired_selected'][key]['boundary_improved_seeds']}/3"]
         for key, label in comparisons],
    )
    TABLES["normal_cost"] = markdown_table(
        ["模式", "法向参数", "法向＋校准参数", "法向ms", "法向＋校准ms"],
        [[label, f"{selected[mode]['parameters']['normal_path_parameters']:,}",
          f"{selected[mode]['parameters']['normal_and_confidence_parameters']:,}",
          normal_stat(timing["modes"][mode]["normal"], 4), normal_stat(timing["modes"][mode]["normal_and_confidence"], 4)]
         for mode, label in zip(NORMAL_MODES, NORMAL_LABELS)],
    )
    TABLES["normal_external_capacity"] = markdown_table(
        ["模型", "完整法向参数", "相对当前路径", "实现／权重核验"],
        [["当前 Q/U 细化", f"{parameters:,}", "1.00×", "3个Q/U选中权重；6模式共18个"],
         ["DeepSfP", f"{external['DeepSfP']['parameters']:,}", f"{external['DeepSfP']['parameters'] / parameters:.2f}×", "官方 SfPNet＋发布配置；官方预训练权重未取得"],
         ["DSINE", f"{external['DSINE']['parameters']:,}", f"{external['DSINE']['parameters'] / parameters:.2f}×", "官方 v02／B5／NF2048／5迭代；checkpoint键与形状核验"]],
    )
    literature_rows = [["本项目", "SfPUEL synthetic development；组等权", f"{current['metrics']['mean']['mean']:.6f}"]]
    for name in ("DeepSfP", "DSINE"):
        for item in external[name]["paper_mae"]:
            literature_rows.append([name, item["dataset"] + ("；原论文协议" if name == "DeepSfP" else "；pixel-pooled"), f"{item['mae_degrees']:.2f}"])
    TABLES["normal_literature_mae"] = markdown_table(["结果来源", "数据／聚合口径", "MAE°（各自协议）"], literature_rows)


def source_chapter() -> str:
    path = contained(REPORT / "opening_report_v3_chapter1.md", REPORT)
    chapter = path.read_text(encoding="utf-8").strip()
    if not chapter.startswith("# 选题背景、意义\n"):
        raise ValueError("The editable first chapter has an unexpected heading")
    if not all(key in chapter for key in ("共享偏振表征与跨任务复用", "偏振信息前处理与物理引导", "可控偏振照明")):
        raise ValueError("The three research directions are missing from the editable first chapter")
    PROVENANCE["first_chapter"] = {
        "source": path.name,
        "source_sha256": sha256(path),
        "archived_input": "开题报告_v3.docx",
        "archived_input_sha256": sha256(REPORT / "开题报告_v3.docx"),
        "revision_summary": "Condensed background and significance; two 2026 overlapping methods, one source-attributed figure, and the compact normal path as a controlled-acquisition starting point",
        "citation_policy": "Use the v2 bibliography numbers in editable sources, then globally renumber by first appearance",
    }
    return chapter + "\n\n"


CITATION = re.compile(r"(?<![!\\])\[(\d+(?:\s*[-,]\s*\d+)*)\]")


def expand_citation(text: str) -> list[int]:
    values = []
    for item in text.split(","):
        limits = [int(x.strip()) for x in item.split("-")]
        if len(limits) == 2:
            if limits[0] > limits[1]: raise ValueError("Reverse citation range")
            values.extend(range(limits[0], limits[1] + 1))
        else: values.append(limits[0])
    return values


def renumber_references(text: str) -> str:
    original = (REPORT / "紧凑偏振三维开题报告-v2.md").read_text(encoding="utf-8")
    references = {int(number): entry for number, entry in re.findall(r"^\[(\d+)\]\s+(.+)$", original, flags=re.M)}
    order = []
    for match in CITATION.finditer(text):
        for number in expand_citation(match.group(1)):
            if number not in references: raise ValueError(f"Unknown reference {number}")
            if number not in order: order.append(number)
    mapping = {old: new for new, old in enumerate(order, 1)}
    def convert(match):
        values = sorted({mapping[x] for x in expand_citation(match.group(1))})
        groups = []
        start = end = values[0]
        for number in values[1:]:
            if number == end + 1: end = number
            else:
                groups.append(str(start) if start == end else f"{start}-{end}"); start = end = number
        groups.append(str(start) if start == end else f"{start}-{end}")
        return "[" + ",".join(groups) + "]"
    text = CITATION.sub(convert, text)
    PROVENANCE["reference_mapping_old_to_new"] = mapping
    return text.rstrip() + "\n\n# 参考文献 {.unnumbered}\n\n" + "\n\n".join(f"[{mapping[old]}] {references[old]}" for old in order) + "\n"


def assemble() -> None:
    # Text/figure changes invalidate the preceding binary-artifact acceptance.
    PROVENANCE.pop("artifacts", None)
    template = safe_child(REPORT, "opening_report_v3_body.md").read_text(encoding="utf-8")
    def table(match):
        name = match.group(1)
        if name not in TABLES: raise ValueError(f"Missing numeric table {name}")
        return TABLES[name]
    body = re.sub(r"\{\{table:([a-z][a-z0-9_]*)\}\}", table, template)
    text = renumber_references(source_chapter() + body)
    if "{{" in text: raise ValueError("Unresolved report placeholder")
    for name in re.findall(r"\]\(images/opening_v3/([a-z][a-z0-9_]*)\.png\)", text):
        if name not in FIGURES: raise ValueError(f"Missing report figure {name}")
        path = contained(REPORT / FIGURES[name]["path"], ASSETS)
        if sha256(path) != FIGURES[name]["sha256"]:
            raise ValueError(f"Report figure hash mismatch: {path}")
    for prefix in ("图", "表"):
        numbers = re.findall(rf"^{prefix}(\d+)-(\d+)\s", text, re.M)
        groups = defaultdict(list)
        for chapter, number in numbers: groups[chapter].append(int(number))
        for chapter, values in groups.items():
            if values != list(range(1, len(values) + 1)): raise ValueError(f"Non-contiguous {prefix} numbering in chapter {chapter}")
        PROVENANCE["figure_count" if prefix == "图" else "table_count"] = len(numbers)
    path = REPORT / "开题报告_v3_完整版.md"
    path.write_text(text, encoding="utf-8")
    PROVENANCE["markdown_sha256"] = sha256(path)
    PROVENANCE["figure_table_count"] = PROVENANCE["figure_count"] + PROVENANCE["table_count"]
    PROVENANCE["generation_input_sha256"] = {
        str(source.relative_to(REPORT)): sha256(source)
        for source in (Path(__file__).resolve(), REPORT / "opening_normal_evidence.py", REPORT / "build_opening_report.py", REPORT / "verify_opening_report_v3.py", REPORT / "opening_report_v3_chapter1.md", REPORT / "opening_report_v3_body.md", REPORT / "紧凑偏振三维开题报告-v2.md")
    }
    PROVENANCE["supplementary_evidence_sha256"] = {
        name: sha256(safe_child(ROOT, name)) for name in (
            "polar_representation/evidence/multitask_shared_encoder_summary_v3.json",
            "polar_representation/evidence/dinov3_sfp_release_audit_v1.json",
            "polar_representation/P19_MULTITASK_SHARED_ENCODER.md",
        )
    }
    PROVENANCE["supporting_artifact_sha256"] = {
        name: sha256(contained(ASSETS / name, ASSETS))
        for name in ("numeric_tables.json", "qualitative_metrics.json", "selection_before_inference.json", "selection_before_simulation_inference.json")
    }
    PROVENANCE["figure_source_reference_numbering"] = "Original v2 bibliography in manifest; SOURCES.md translates citations to the complete v3 report"
    write_json(ASSETS / "manifest.json", PROVENANCE)
    sources = "# v3 完整报告图像与数值来源\n\n生成脚本：`../../make_opening_report_v3.py`。每幅复合图按一个图号计数，子图不额外计数。定量图来自冻结结果，定性图的样本、seed、checkpoint 哈希和逐样本指标见本目录 JSON。表中引用编号对应完整版 v3；原 v2 编号及映射保存在 `manifest.json`。\n\n| 图文件 | 证据类型 | 来源 |\n|---|---|---|\n"
    mapping = {int(old): new for old, new in PROVENANCE["reference_mapping_old_to_new"].items()}
    def translate_source(match):
        values = sorted({mapping[number] for number in expand_citation(match.group(1).replace("–", "-"))})
        return "文献[" + ",".join(str(number) for number in values) + "]"
    for name, data in FIGURES.items():
        provenance = re.sub(r"文献\[([\d,–-]+)\]", translate_source, "；".join(data["sources"]))
        sources += f"| `{name}.png` | {data['kind']} | {provenance} |\n"
    sources += (
        "| `phoenix_polarized_product.jpg` | 厂商产品图（非本项目实物照片） | LUCID Vision Labs，https://thinklucid.com/wp-content/uploads/2018/01/phoenix-camera-c-mount-model-polarized.jpg |\n"
        "| `tspot4_product.jpg` | 厂商TSPOT4系列产品图（候选配置，非本项目实物照片） | TPL Vision，https://www.tpl-vision.com/wp-content/uploads/2026/03/TPL_TSPOT4.jpg；项目候选订货号为`TSPOT4-WHI-9-POL`，实际到货标签待核验 |\n"
    )
    first = PROVENANCE["first_chapter"]
    sources += ("\n## 最新法向与外部参照证据\n\n"
                "三份报告专用 JSON 的固定 SHA-256 见 `normal_evidence_sha256`；"
                "`opening_normal_evidence.py`独立复算六模式、三seed及全部配对差值，并核对54个交错测速block与质量checkpoint绑定。"
                "19.431524°、5,089,819参数与3.8713 ms均对应legacy Q/U＋不门控局部细化，"
                "不是历史共享物理gate结构。参数含冻结主干；共同校准sidecar另计。"
                "DeepSfP官方结构和DSINE官方checkpoint容量已在CPU核验，具体revision、源码及权重哈希见`external_normal_baselines_v1.json`。"
                "外部论文MAE仅作各自数据／聚合口径的文献参照；本轮报告构建未执行外部统一质量、GPU测速或训练。"
                "L0/L1/L2及10°目标是下一阶段研究方案。\n")
    sources += ("\n## 第一章编辑记录\n\n"
                f"第一章由`{first['source']}`维护，已精简背景与意义并加入两篇2026年相近工作；"
                "原`开题报告_v3.docx`继续作为受保护的封面与历史输入，不被覆盖。"
                "可编辑源使用v2参考文献编号，完整版仍按首次出现顺序统一重编号。\n")
    if "evidence_reuse" in PROVENANCE:
        sources += ("\n## 历史结果与当前实现边界\n\n"
                    f"本次复用提交`{HISTORICAL_REVISION}`对应的历史数值与CPU FP32定性图，未重新训练或重放推理。"
                    "`verified_inference_implementation`和`historical_evidence_sha256`按该提交的Git blob核验；"
                    "这些是原运行记录的哈希，不补称为完整源码闭包。`evidence_sha256`记录当前证据文件，"
                    "其中两个汇总仅增加历史／当前状态说明及配置路径迁移，全部历史结果内容核对不变。"
                    "`current_recorded_implementation_sha256`单列整合后对应源码哈希，"
                    "`current_code_revalidated=false`表示未复验完整18／24-run。\n\n"
                    "`--assemble-only`不重放推理，并重建论文复合图与组件／装配图；"
                    "`--refresh-hardware`另外更新采集拓扑和进度图。"
                    "硬件源文件哈希见`hardware_source_sha256`。完整历史推理重放必须使用原提交的源码与冻结环境，"
                    "当前源码的严格审计会拒绝直接把旧运行当作新实现复验。\n")
    else:
        sources += "\n复现：在仓库根目录使用离线 polrep 环境执行生成脚本；`--device cpu`在与记录源码一致的环境重放FP32定性推理，`--assemble-only`只重组已有图表与正文。\n"
    sources += "\n实机精度、多帧质量、完整冻结迁移及Speos结果仍按报告中的阶段状态解释。\n"
    (ASSETS / "SOURCES.md").write_text(sources, encoding="utf-8")
    print(f"Assembled {path}: {PROVENANCE['figure_count']} figures + {PROVENANCE['table_count']} tables", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assemble-only", action="store_true", help="Rebuild without model inference; refresh literature and component/CAD composites")
    parser.add_argument("--refresh-hardware", action="store_true", help="With --assemble-only, also refresh the platform and timeline figures")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto", help="Use CUDA only when at least 2 GiB is free in automatic mode")
    args = parser.parse_args()
    if args.refresh_hardware and not args.assemble_only:
        parser.error("--refresh-hardware requires --assemble-only")
    if not ASSETS.parent.is_dir(): raise ValueError("Report image parent is missing")
    ASSETS.mkdir(exist_ok=True)
    contained(ASSETS, REPORT)
    if args.assemble_only:
        previous = read_json(ASSETS / "manifest.json")
        PROVENANCE.update(previous); FIGURES.update(previous["figures"]); PROVENANCE["figures"] = FIGURES
        for figure in FIGURES.values():
            figure["path"] = figure["path"].replace("\\", "/")
        TABLES.update(read_json(ASSETS / "numeric_tables.json")["tables"])
        audit_reused_evidence(previous)
        configure_font()
        literature_figures()
        hardware_and_timeline(include_timeline=args.refresh_hardware)
        updated = set(previous["evidence_reuse"].get("updated_figures", []))
        updated.update({
            "literature_2026", "review_problem", "review_sharing", "review_physics",
            "review_lighting", "hardware_selection", "hardware_cad",
        })
        if args.refresh_hardware:
            platform_figure()
            updated.update({"platform", "gantt"})
        order = (
            "literature_2026", "review_problem", "review_sharing", "review_physics",
            "review_lighting", "platform", "hardware_selection", "hardware_cad", "gantt",
        )
        PROVENANCE["evidence_reuse"]["updated_figures"] = [name for name in order if name in updated]
    else:
        configure_font()
        k1 = read_json(EVIDENCE / "shared_encoder_k1_summary_v1.json")
        physics = read_json(EVIDENCE / "simulation_physics_ablation_summary_v1.json")
        reps = read_json(EVIDENCE / "sfpuel_geometry_representation_summary_v1.json")
        robust = read_json(EVIDENCE / "sfpuel_corruption_robustness_summary_v1.json")
        audit_evidence(k1, physics)
        planned_figures()
        statistical_figures(k1, physics, reps, robust)
        inference_figures(k1, physics, reps, robust, device_preference=args.device)
        hardware_and_timeline()
        write_json(ASSETS / "numeric_tables.json", {"tables": TABLES})
    normal_report_updates()
    write_json(ASSETS / "numeric_tables.json", {"tables": TABLES})
    assemble()


if __name__ == "__main__":
    main()
