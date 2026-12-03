#!/usr/bin/env python3
"""Generate the P19 architecture and comparison figures used by the opening deck."""

from __future__ import annotations

from html import escape
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SUMMARY = (
    ROOT
    / "polar_representation/evidence/multitask_shared_encoder_summary_v3.json"
)
OUTPUT = HERE / "images"

ACCENT = "#660874"
ACCENT_2 = "#850d88"
ACCENT_SOFT = "#f2eaf3"
INK = "#252229"
INK_SOFT = "#524d56"
MUTED = "#77717b"
LINE = "#ddd5df"
LINE_STRONG = "#b7aab9"
PAPER_SOFT = "#fbf9fb"
INFO = "#315f8d"
INFO_SOFT = "#eaf1f8"
SUCCESS = "#2e705e"
SUCCESS_SOFT = "#eaf4f1"
DANGER = "#b7353d"
DANGER_SOFT = "#fbebec"
AMBER = "#8b6f35"
AMBER_SOFT = "#fff7e5"


def svg_start(width: int, height: int, *, chart: bool = False) -> str:
    sizes = (
        {"title": 32, "sub": 30, "body": 30, "small": 28, "tiny": 28, "kicker": 28}
        if chart
        else {"title": 30, "sub": 24, "body": 22, "small": 20, "tiny": 20, "kicker": 20}
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<defs>
  <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="{ACCENT}"/></marker>
  <style>
    text{{font-family:"Microsoft YaHei UI","Noto Sans CJK SC","Noto Sans SC",Arial,sans-serif;fill:{INK}}}
    .mono{{font-family:"JetBrains Mono",Consolas,monospace}}
    .title{{font-size:{sizes['title']}px;font-weight:700}}
    .sub{{font-size:{sizes['sub']}px;font-weight:600}}
    .body{{font-size:{sizes['body']}px;font-weight:500;fill:{INK_SOFT}}}
    .small{{font-size:{sizes['small']}px;font-weight:500;fill:{MUTED}}}
    .tiny{{font-size:{sizes['tiny']}px;font-weight:600;fill:{MUTED}}}
    .kicker{{font-size:{sizes['kicker']}px;font-weight:700;letter-spacing:1.4px;fill:{ACCENT}}}
  </style>
</defs>
<rect width="100%" height="100%" fill="#ffffff"/>
'''


def write_svg(name: str, content: str) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / name).write_text(content + "</svg>\n", encoding="utf-8")


def architecture_figure() -> None:
    parts = [svg_start(1800, 700)]
    parts.append(f'<text x="28" y="34" class="kicker">P19-E0 · IMPLEMENTED M3</text>')
    parts.append(f'<text x="28" y="66" class="title">归一化Stokes双路编码、逐尺度融合、共享E后任务条件</text>')

    # Inputs.
    parts.append(f'<rect x="25" y="112" width="220" height="150" fill="{INFO_SOFT}" stroke="{INFO}" stroke-width="2"/>')
    parts.append(f'<text x="45" y="140" class="kicker" fill="{INFO}">INTENSITY INPUT</text>')
    parts.append('<text x="45" y="177" class="title">RGB / S₀</text>')
    parts.append('<text x="45" y="208" class="body">3ch · IN norm</text>')
    parts.append('<text x="45" y="234" class="small">强度主输入</text>')
    parts.append(f'<rect x="25" y="368" width="220" height="150" fill="{SUCCESS_SOFT}" stroke="{SUCCESS}" stroke-width="2"/>')
    parts.append(f'<text x="45" y="396" class="kicker" fill="{SUCCESS}">POLAR INPUT</text>')
    parts.append('<text x="45" y="433" class="title">q / u / DoLP / 0</text>')
    parts.append('<text x="45" y="464" class="body">12通道公共偏振接口</text>')
    parts.append('<text x="45" y="490" class="small">1×1 map · 144 params</text>')

    # Shared encoder boundary.
    parts.append(f'<rect x="285" y="88" width="850" height="470" rx="3" fill="{PAPER_SOFT}" stroke="{ACCENT}" stroke-width="3" stroke-dasharray="10 7"/>')
    parts.append(f'<rect x="305" y="98" width="258" height="34" fill="{ACCENT}"/>')
    parts.append('<text x="325" y="122" font-size="17" font-weight="700" style="fill:#ffffff">共享编码器 E · 一份跨任务权重</text>')
    parts.append('<text x="1110" y="122" text-anchor="end" class="small">4.686M shared parameters</text>')

    stages = [
        (330, "STAGE 1", "1/4 · C32"),
        (515, "STAGE 2", "1/8 · C64"),
        (700, "STAGE 3", "1/16 · C160"),
        (885, "STAGE 4", "1/32 · C256"),
    ]
    for index, (x, label, shape) in enumerate(stages):
        parts.append(f'<rect x="{x}" y="164" width="145" height="78" fill="{INFO_SOFT}" stroke="{INFO}"/>')
        parts.append(f'<text x="{x+72.5}" y="191" text-anchor="middle" class="sub">MiT-B0</text>')
        parts.append(f'<text x="{x+72.5}" y="218" text-anchor="middle" class="small">{escape(shape)}</text>')
        parts.append(f'<rect x="{x}" y="396" width="145" height="78" fill="{SUCCESS_SOFT}" stroke="{SUCCESS}"/>')
        parts.append(f'<text x="{x+72.5}" y="423" text-anchor="middle" class="sub">Polar Conv</text>')
        parts.append(f'<text x="{x+72.5}" y="450" text-anchor="middle" class="small">{escape(shape)}</text>')
        parts.append(f'<line x1="{x+72.5}" y1="242" x2="{x+72.5}" y2="294" stroke="{INFO}" stroke-width="2"/>')
        parts.append(f'<line x1="{x+72.5}" y1="396" x2="{x+72.5}" y2="346" stroke="{SUCCESS}" stroke-width="2"/>')
        parts.append(f'<circle cx="{x+72.5}" cy="320" r="22" fill="#ffffff" stroke="{ACCENT}" stroke-width="3"/>')
        parts.append(f'<text x="{x+72.5}" y="328" text-anchor="middle" font-size="26" font-weight="700" fill="{ACCENT}">＋</text>')
        parts.append(f'<text x="{x+72.5}" y="367" text-anchor="middle" class="tiny">F{index+1}=RGB+α{index+1}·P</text>')
        if index < len(stages) - 1:
            next_x = stages[index + 1][0]
            parts.append(f'<line x1="{x+145}" y1="203" x2="{next_x-8}" y2="203" stroke="{INFO}" stroke-width="2" marker-end="url(#arrow)"/>')
            parts.append(f'<line x1="{x+145}" y1="435" x2="{next_x-8}" y2="435" stroke="{SUCCESS}" stroke-width="2" marker-end="url(#arrow)"/>')

    parts.append(f'<line x1="245" y1="187" x2="320" y2="187" stroke="{INFO}" stroke-width="3" marker-end="url(#arrow)"/>')
    parts.append(f'<line x1="245" y1="443" x2="320" y2="443" stroke="{SUCCESS}" stroke-width="3" marker-end="url(#arrow)"/>')
    parts.append(f'<rect x="1050" y="222" width="62" height="194" fill="{ACCENT_SOFT}" stroke="{ACCENT}"/>')
    parts.append('<text x="1081" y="264" text-anchor="middle" class="sub">F₁</text>')
    parts.append('<text x="1081" y="305" text-anchor="middle" class="sub">F₂</text>')
    parts.append('<text x="1081" y="346" text-anchor="middle" class="sub">F₃</text>')
    parts.append('<text x="1081" y="387" text-anchor="middle" class="sub">F₄</text>')
    parts.append(f'<line x1="1030" y1="320" x2="1042" y2="320" stroke="{ACCENT}" stroke-width="3" marker-end="url(#arrow)"/>')

    # Task conditioning and heads.
    parts.append(f'<line x1="1135" y1="320" x2="1200" y2="320" stroke="{ACCENT}" stroke-width="3" marker-end="url(#arrow)"/>')
    parts.append(f'<rect x="1210" y="190" width="250" height="260" fill="{AMBER_SOFT}" stroke="{AMBER}" stroke-width="2"/>')
    parts.append(f'<text x="1232" y="220" class="kicker" fill="{AMBER}">AFTER SHARED E</text>')
    parts.append('<text x="1232" y="255" class="title">任务条件 FiLM</text>')
    parts.append('<text x="1232" y="290" class="body">γtask / βtask</text>')
    parts.append('<text x="1232" y="319" class="small">零初始化 · 初始恒等</text>')
    for y, label in ((350, "玻璃分割"), (386, "表面法向"), (422, "反光辅助")):
        parts.append(f'<rect x="1232" y="{y-23}" width="202" height="29" fill="#ffffff"/>')
        parts.append(f'<text x="1333" y="{y-3}" text-anchor="middle" class="small">{label}</text>')

    parts.append(f'<line x1="1460" y1="320" x2="1518" y2="320" stroke="{ACCENT}" stroke-width="3" marker-end="url(#arrow)"/>')
    heads = [
        (1518, 144, DANGER_SOFT, DANGER, "玻璃分割头", "mask · +0.182M"),
        (1518, 280, INFO_SOFT, INFO, "表面法向头", "3ch normal · +0.403M"),
        (1518, 416, SUCCESS_SOFT, SUCCESS, "反光恢复头", "RGB T · +0.182M"),
    ]
    for x, y, fill, stroke, title, subtitle in heads:
        parts.append(f'<rect x="{x}" y="{y}" width="250" height="104" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
        parts.append(f'<text x="{x+20}" y="{y+37}" class="sub">{title}</text>')
        parts.append(f'<text x="{x+20}" y="{y+70}" class="small">{subtitle}</text>')

    # Bottom boundary.
    parts.append(f'<rect x="25" y="594" width="1743" height="76" fill="{ACCENT_SOFT}"/>')
    parts.append(f'<rect x="25" y="594" width="8" height="76" fill="{ACCENT}"/>')
    parts.append('<text x="52" y="623" class="sub">E0已实现</text>')
    parts.append('<text x="168" y="623" class="body">公共Stokes接口 · 任务1×1映射 · 双路四尺度 · 学习融合系数 · E后FiLM · 按需轻量头</text>')
    parts.append(f'<text x="52" y="652" class="sub" fill="{DANGER}">尚未计入</text>')
    parts.append('<text x="168" y="652" class="body">相机SDK / RAW拆分 / 质量门控 / T-R物理重组 / 法向积分后处理</text>')
    write_svg("07-p19-e0-architecture.svg", "".join(parts))


def quality_figure(summary: dict) -> None:
    aggregate = summary["aggregates"]
    m0 = aggregate["M0_separate"]["metrics"]
    m3 = aggregate["M3_shared_conditioned"]["metrics"]
    diff = summary["m3_paired_differences"]["M0_separate"]
    panels = [
        {
            "title": "玻璃分割 · IoU↑",
            "m0": m0["glass_iou"]["mean"],
            "m3": m3["glass_iou"]["mean"],
            "delta": diff["glass_iou"]["mean"],
            "unit": "pp",
            "direction": "2/3 seed更优",
            "good": True,
            "decimals": 3,
        },
        {
            "title": "表面法向 · MAE↓",
            "m0": m0["normal_mae"]["mean"],
            "m3": m3["normal_mae"]["mean"],
            "delta": diff["normal_mae"]["mean"],
            "unit": "°",
            "direction": "0/3 seed更优",
            "good": False,
            "decimals": 3,
        },
        {
            "title": "反光恢复 · PSNR↑",
            "m0": m0["reflection_psnr"]["mean"],
            "m3": m3["reflection_psnr"]["mean"],
            "delta": diff["reflection_psnr"]["mean"],
            "unit": "dB",
            "direction": "0/3 seed更优",
            "good": False,
            "decimals": 3,
        },
    ]
    parts = [svg_start(1280, 560, chart=True)]
    parts.append('<text x="28" y="38" class="kicker">QUALITY COMPARISON · FULL DEVELOPMENT</text>')
    parts.append('<text x="28" y="76" class="title">M3共享模型相对三套独立M0的任务质量</text>')
    for index, item in enumerate(panels):
        x = 28 + index * 414
        status = SUCCESS if item["good"] else DANGER
        status_soft = SUCCESS_SOFT if item["good"] else DANGER_SOFT
        parts.append(f'<rect x="{x}" y="112" width="390" height="355" fill="#ffffff" stroke="{LINE}"/>')
        parts.append(f'<rect x="{x}" y="112" width="390" height="7" fill="{status}"/>')
        parts.append(f'<text x="{x+22}" y="154" class="sub">{item["title"]}</text>')
        values = [item["m0"], item["m3"]]
        maximum = max(values) * 1.05
        for row, (name, value, color) in enumerate((("M0 独立", values[0], LINE_STRONG), ("M3 共享", values[1], ACCENT))):
            y = 205 + row * 86
            width = 300 * value / maximum
            parts.append(f'<text x="{x+22}" y="{y}" class="small">{name}</text>')
            parts.append(f'<rect x="{x+22}" y="{y+16}" width="300" height="25" fill="{PAPER_SOFT}"/>')
            parts.append(f'<rect x="{x+22}" y="{y+16}" width="{width:.1f}" height="25" fill="{color}"/>')
            parts.append(f'<text x="{x+340}" y="{y+36}" text-anchor="end" class="mono body">{value:.{item["decimals"]}f}</text>')
        sign = "+" if item["delta"] >= 0 else "−"
        delta_abs = abs(item["delta"])
        parts.append(f'<rect x="{x+22}" y="369" width="346" height="70" fill="{status_soft}"/>')
        parts.append(f'<text x="{x+38}" y="400" font-size="28" font-weight="800" fill="{status}">Δ {sign}{delta_abs:.3f} {item["unit"]}</text>')
        parts.append(f'<text x="{x+38}" y="426" class="small">{item["direction"]}</text>')
    parts.append(f'<rect x="28" y="489" width="1218" height="45" fill="{DANGER_SOFT}"/>')
    parts.append(f'<text x="48" y="518" font-size="28" font-weight="700" fill="{DANGER}">结论：玻璃均值基本保持；法向和反光均0/3改善；参数节省不能替代质量Gate。</text>')
    write_svg("09-p19-quality-comparison.svg", "".join(parts))


def system_figure(summary: dict) -> None:
    aggregate = summary["aggregates"]
    variants = [
        ("M0", "M0_separate", LINE_STRONG),
        ("M1", "M1_shared_early", INFO),
        ("M2", "M2_shared_dual", SUCCESS),
        ("M3", "M3_shared_conditioned", ACCENT),
    ]
    params = [aggregate[key]["metrics"]["resident_parameters"]["mean"] / 1e6 for _, key, _ in variants]
    m0 = aggregate["M0_separate"]["metrics"]
    m3 = aggregate["M3_shared_conditioned"]["metrics"]
    parts = [svg_start(1280, 560, chart=True)]
    parts.append('<text x="28" y="38" class="kicker">SYSTEM COST · RTX 5090 D v2</text>')
    parts.append('<text x="28" y="76" class="title">常驻参数显著下降，但单任务p95并未全面加速</text>')

    parts.append('<text x="42" y="126" class="sub">三任务总常驻参数 / M</text>')
    max_param = 16.0
    for index, ((short, _, color), value) in enumerate(zip(variants, params)):
        y = 165 + index * 68
        width = 430 * value / max_param
        parts.append(f'<text x="42" y="{y+20}" class="mono body">{short}</text>')
        parts.append(f'<rect x="96" y="{y}" width="430" height="30" fill="{PAPER_SOFT}"/>')
        parts.append(f'<rect x="96" y="{y}" width="{width:.1f}" height="30" fill="{color}"/>')
        parts.append(f'<text x="{106+width:.1f}" y="{y+21}" class="mono body">{value:.3f}</text>')
    parts.append(f'<rect x="42" y="450" width="485" height="60" fill="{ACCENT_SOFT}"/>')
    parts.append(f'<text x="60" y="486" font-size="23" font-weight="800" fill="{ACCENT}">M3 vs M0：−63.21%</text>')

    parts.append(f'<line x1="620" y1="118" x2="620" y2="518" stroke="{LINE}"/>')
    parts.append('<text x="660" y="126" class="sub">batch1纯模型p95 / ms</text>')
    tasks = [
        ("玻璃 416²", m0["glass_p95_ms"]["mean"], m3["glass_p95_ms"]["mean"]),
        ("法向 512²", m0["normal_p95_ms"]["mean"], m3["normal_p95_ms"]["mean"]),
        ("反光 384²", m0["reflection_p95_ms"]["mean"], m3["reflection_p95_ms"]["mean"]),
    ]
    max_latency = 4.2
    for index, (label, value0, value3) in enumerate(tasks):
        y = 170 + index * 100
        parts.append(f'<text x="660" y="{y}" class="body">{label}</text>')
        for offset, (name, value, color) in enumerate((("M0", value0, LINE_STRONG), ("M3", value3, ACCENT))):
            yy = y + 18 + offset * 31
            width = 410 * value / max_latency
            parts.append(f'<text x="790" y="{yy+17}" class="tiny">{name}</text>')
            parts.append(f'<rect x="830" y="{yy}" width="410" height="21" fill="{PAPER_SOFT}"/>')
            parts.append(f'<rect x="830" y="{yy}" width="{width:.1f}" height="21" fill="{color}"/>')
            parts.append(f'<text x="{838+width:.1f}" y="{yy+16}" class="mono small">{value:.2f}</text>')
    parts.append(f'<rect x="660" y="474" width="580" height="60" fill="{INFO_SOFT}"/>')
    parts.append(f'<text x="680" y="500" font-size="28" font-weight="700" fill="{INFO}">≈3.5 ms：MiT-B0＋BF16＋GPU驻留</text>')
    parts.append(f'<text x="680" y="529" font-size="28" font-weight="700" fill="{INFO}">不含SDK / RAW / I/O；共享≠单头加速</text>')
    write_svg("09-p19-system-comparison.svg", "".join(parts))


def main() -> None:
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    architecture_figure()
    quality_figure(summary)
    system_figure(summary)
    print("wrote P19 deck figures")


if __name__ == "__main__":
    main()
