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
        {"title": 32, "sub": 29, "body": 29, "small": 29}
        if chart
        else {"title": 39, "sub": 36, "body": 35, "small": 35}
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
  </style>
</defs>
<rect width="100%" height="100%" fill="#ffffff"/>
'''


def write_svg(name: str, content: str) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / name).write_text(content + "</svg>\n", encoding="utf-8")


def architecture_figure() -> None:
    parts = [svg_start(1800, 500), '<g transform="translate(0 -70)">']

    # Inputs.
    parts.append(f'<rect x="25" y="112" width="238" height="188" fill="{INFO_SOFT}" stroke="{INFO}" stroke-width="2"/>')
    parts.append(f'<text x="43" y="151" class="sub" style="fill:{INFO}">强度输入</text>')
    parts.append('<text x="43" y="196" class="title">RGB / S₀</text>')
    parts.append('<text x="43" y="237" class="body">3通道归一化</text>')
    parts.append('<text x="43" y="278" class="small">ImageNet</text>')
    parts.append(f'<rect x="25" y="349" width="238" height="188" fill="{SUCCESS_SOFT}" stroke="{SUCCESS}" stroke-width="2"/>')
    parts.append(f'<text x="43" y="388" class="sub" style="fill:{SUCCESS}">偏振输入</text>')
    parts.append('<text x="43" y="435" class="sub">q/u/DoLP/0</text>')
    parts.append('<text x="43" y="478" class="body">12通道偏振</text>')
    parts.append('<text x="43" y="519" class="small">1×1 映射</text>')

    # Shared encoder boundary.
    parts.append(f'<rect x="285" y="88" width="850" height="470" rx="3" fill="{PAPER_SOFT}" stroke="{ACCENT}" stroke-width="3" stroke-dasharray="10 7"/>')
    parts.append(f'<rect x="305" y="99" width="266" height="48" fill="{ACCENT}"/>')
    parts.append('<text x="325" y="133" class="sub" style="fill:#ffffff">共享编码器 E</text>')
    parts.append('<text x="1110" y="133" text-anchor="end" class="small">跨任务共享 · 4.686M</text>')

    stages = [
        (330, "1/4", "C32"),
        (515, "1/8", "C64"),
        (700, "1/16", "C160"),
        (885, "1/32", "C256"),
    ]
    parts.append(f'<path d="M436.5 359 H1032 V320 H1060" fill="none" stroke="{ACCENT}" stroke-width="3" marker-end="url(#arrow)"/>')
    for index, (x, resolution, channels) in enumerate(stages):
        center = x + 72.5
        for y, fill, stroke, label in (
            (162, INFO_SOFT, INFO, "MiT-B0"),
            (376, SUCCESS_SOFT, SUCCESS, "偏振卷积"),
        ):
            parts.append(f'<rect x="{x-10}" y="{y}" width="165" height="126" fill="{fill}" stroke="{stroke}"/>')
            parts.append(f'<text x="{center}" y="{y+35}" text-anchor="middle" class="sub">{label}</text>')
            parts.append(f'<text x="{center}" y="{y+74}" text-anchor="middle" class="small">{escape(resolution)}</text>')
            parts.append(f'<text x="{center}" y="{y+114}" text-anchor="middle" class="small">{escape(channels)}</text>')
            if index < len(stages) - 1:
                next_x = stages[index + 1][0]
                parts.append(f'<line x1="{x+155}" y1="{y+63}" x2="{next_x-12}" y2="{y+63}" stroke="{stroke}" stroke-width="2" marker-end="url(#arrow)"/>')
        parts.append(f'<line x1="{center}" y1="288" x2="{center}" y2="298" stroke="{INFO}" stroke-width="2"/>')
        parts.append(f'<line x1="{center}" y1="342" x2="{center}" y2="376" stroke="{SUCCESS}" stroke-width="2"/>')
        parts.append(f'<circle cx="{center}" cy="320" r="22" fill="#ffffff" stroke="{ACCENT}" stroke-width="3"/>')
        parts.append(f'<text x="{center}" y="320" text-anchor="middle" dominant-baseline="central" class="sub" style="fill:{ACCENT}">+</text>')
        parts.append(f'<path d="M{center+22} 320 h12 v39" fill="none" stroke="{ACCENT}" stroke-width="2"/>')

    parts.append(f'<line x1="263" y1="225" x2="318" y2="225" stroke="{INFO}" stroke-width="3" marker-end="url(#arrow)"/>')
    parts.append(f'<line x1="263" y1="439" x2="318" y2="439" stroke="{SUCCESS}" stroke-width="3" marker-end="url(#arrow)"/>')
    parts.append(f'<rect x="1063" y="222" width="53" height="194" fill="{ACCENT_SOFT}" stroke="{ACCENT}"/>')
    for y, label in ((262, "F₁"), (305, "F₂"), (348, "F₃"), (391, "F₄")):
        parts.append(f'<text x="1089.5" y="{y}" text-anchor="middle" class="sub">{label}</text>')
    parts.append('<text x="715" y="542" text-anchor="middle" class="body">逐尺度融合：F = RGB + α · P</text>')

    # Task conditioning and heads.
    parts.append(f'<line x1="1135" y1="320" x2="1200" y2="320" stroke="{ACCENT}" stroke-width="3" marker-end="url(#arrow)"/>')
    parts.append(f'<rect x="1210" y="155" width="250" height="328" fill="{AMBER_SOFT}" stroke="{AMBER}" stroke-width="2"/>')
    parts.append(f'<text x="1230" y="195" class="sub" style="fill:{AMBER}">共享 E 之后</text>')
    parts.append('<text x="1230" y="237" class="sub">FiLM 调制</text>')
    parts.append('<text x="1230" y="279" class="body">γ / β</text>')
    parts.append('<text x="1230" y="318" class="body">零初始化</text>')
    for y, label in ((352, "玻璃分割"), (398, "表面法向"), (444, "反光辅助")):
        parts.append(f'<rect x="1230" y="{y-19}" width="210" height="39" fill="#ffffff"/>')
        parts.append(f'<text x="1335" y="{y}" text-anchor="middle" dominant-baseline="central" class="small">{label}</text>')

    parts.append(f'<path d="M1460 320 H1488 M1488 186 V472" fill="none" stroke="{ACCENT}" stroke-width="3"/>')
    heads = [
        (124, DANGER_SOFT, DANGER, "玻璃分割头", "mask", "+0.182M"),
        (267, INFO_SOFT, INFO, "表面法向头", "3ch 法向", "+0.403M"),
        (410, SUCCESS_SOFT, SUCCESS, "反光恢复头", "RGB T", "+0.182M"),
    ]
    for y, fill, stroke, title, output, parameters in heads:
        parts.append(f'<line x1="1488" y1="{y+62}" x2="1516" y2="{y+62}" stroke="{ACCENT}" stroke-width="3" marker-end="url(#arrow)"/>')
        parts.append(f'<rect x="1518" y="{y}" width="250" height="124" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
        parts.append(f'<text x="1534" y="{y+38}" class="sub">{title}</text>')
        parts.append(f'<text x="1534" y="{y+75}" class="body">{output}</text>')
        parts.append(f'<text x="1534" y="{y+113}" class="small">{parameters}</text>')
    parts.append('</g>')
    write_svg("07-p19-e0-architecture.svg", "".join(parts))


def quality_figure(summary: dict) -> None:
    aggregate = summary["aggregates"]
    m0 = aggregate["M0_separate"]["metrics"]
    m3 = aggregate["M3_shared_conditioned"]["metrics"]
    diff = summary["m3_paired_differences"]["M0_separate"]
    panels = [
        ("玻璃分割 · IoU↑", "glass_iou", "pp", True),
        ("表面法向 · MAE↓", "normal_mae", "°", False),
        ("反光恢复 · PSNR↑", "reflection_psnr", "dB", True),
    ]
    seed_count = len(summary["seeds"])
    parts = [svg_start(720, 500, chart=True)]
    parts.append('<text x="20" y="39" class="title">任务质量 · 完整开发集</text>')
    for x, label, color in ((20, "M0 独立", LINE_STRONG), (200, "M3 共享", ACCENT)):
        parts.append(f'<rect x="{x}" y="57" width="24" height="16" fill="{color}"/>')
        parts.append(f'<text x="{x+34}" y="76" class="body">{label}</text>')
    parts.append('<text x="700" y="76" text-anchor="end" class="body">Δ = M3 − M0</text>')
    for index, (title, metric, unit, higher_is_better) in enumerate(panels):
        y = 100 + index * 128
        delta = diff[metric]["mean"]
        sign = "+" if delta >= 0 else "−"
        improves_mean = delta > 0 if higher_is_better else delta < 0
        status = SUCCESS if improves_mean else DANGER
        status_soft = SUCCESS_SOFT if improves_mean else DANGER_SOFT
        parts.append(f'<rect x="20" y="{y}" width="680" height="117" fill="#ffffff" stroke="{LINE}"/>')
        parts.append(f'<rect x="20" y="{y}" width="5" height="117" fill="{status}"/>')
        parts.append(f'<text x="36" y="{y+36}" class="sub">{title}</text>')
        values = (m0[metric]["mean"], m3[metric]["mean"])
        maximum = max(values)
        for row, (value, color) in enumerate(zip(values, (LINE_STRONG, ACCENT))):
            baseline = y + 71 + row * 34
            bar_width = 268 * value / maximum
            parts.append(f'<rect x="36" y="{baseline-19}" width="268" height="17" fill="{PAPER_SOFT}"/>')
            parts.append(f'<rect x="36" y="{baseline-19}" width="{bar_width:.1f}" height="17" fill="{color}"/>')
            parts.append(f'<text x="438" y="{baseline}" text-anchor="end" class="mono body">{value:.3f}</text>')
        parts.append(f'<rect x="455" y="{y+12}" width="231" height="93" fill="{status_soft}"/>')
        parts.append(f'<text x="469" y="{y+50}" class="sub" style="fill:{status}">{sign}{abs(delta):.3f} {unit}</text>')
        improved = diff[metric]["improved_seeds"]
        parts.append(f'<text x="469" y="{y+88}" class="body">{improved}/{seed_count} seed 改善</text>')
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
    savings = 1 - params[-1] / params[0]
    m0 = aggregate["M0_separate"]["metrics"]
    m3 = aggregate["M3_shared_conditioned"]["metrics"]
    parts = [svg_start(720, 500, chart=True)]
    parts.append('<text x="20" y="39" class="title">系统成本 · RTX 5090 D v2</text>')
    parts.append('<text x="20" y="80" class="sub">三任务总常驻参数（M）</text>')
    parts.append(f'<text x="700" y="80" text-anchor="end" class="sub" style="fill:{ACCENT}">−{savings:.2%}</text>')
    for index, ((short, _, color), value) in enumerate(zip(variants, params)):
        y = 99 + index * 37
        width = 470 * value / max(params)
        parts.append(f'<text x="20" y="{y+23}" class="mono body">{short}</text>')
        parts.append(f'<rect x="86" y="{y}" width="470" height="25" fill="{PAPER_SOFT}"/>')
        parts.append(f'<rect x="86" y="{y}" width="{width:.1f}" height="25" fill="{color}"/>')
        parts.append(f'<text x="700" y="{y+23}" text-anchor="end" class="mono body">{value:.3f}</text>')

    parts.append(f'<rect x="20" y="253" width="680" height="40" fill="{INFO_SOFT}"/>')
    parts.append('<text x="32" y="283" class="sub">纯模型 p95（ms）</text>')
    parts.append('<text x="437" y="283" text-anchor="middle" class="mono sub">M0</text>')
    parts.append('<text x="605" y="283" text-anchor="middle" class="mono sub">M3</text>')
    tasks = [
        ("玻璃 416²", m0["glass_p95_ms"]["mean"], m3["glass_p95_ms"]["mean"]),
        ("法向 512²", m0["normal_p95_ms"]["mean"], m3["normal_p95_ms"]["mean"]),
        ("反光 384²", m0["reflection_p95_ms"]["mean"], m3["reflection_p95_ms"]["mean"]),
    ]
    for index, (label, value0, value3) in enumerate(tasks):
        y = 332 + index * 44
        parts.append(f'<text x="32" y="{y}" class="body">{label}</text>')
        parts.append(f'<text x="437" y="{y}" text-anchor="middle" class="mono body">{value0:.2f}</text>')
        parts.append(f'<text x="605" y="{y}" text-anchor="middle" class="mono body">{value3:.2f}</text>')
        parts.append(f'<line x1="20" y1="{y+12}" x2="700" y2="{y+12}" stroke="{LINE}"/>')
    parts.append('<text x="20" y="477" class="small">batch 1 · BF16 · GPU 驻留；不含 SDK / RAW / I/O</text>')
    write_svg("09-p19-system-comparison.svg", "".join(parts))


def main() -> None:
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    architecture_figure()
    quality_figure(summary)
    system_figure(summary)
    print("wrote P19 deck figures")


if __name__ == "__main__":
    main()
