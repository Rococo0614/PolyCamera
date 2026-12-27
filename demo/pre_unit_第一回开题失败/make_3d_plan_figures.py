#!/usr/bin/env python3
"""Generate planned-system figures for the polarization 3D proposal deck."""

from __future__ import annotations

from html import escape
from pathlib import Path


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "images"

ACCENT = "#660874"
ACCENT_2 = "#850d88"
ACCENT_SOFT = "#f2eaf3"
PAPER_SOFT = "#fbf9fb"
INK = "#252229"
INK_SOFT = "#524d56"
MUTED = "#77717b"
LINE = "#ddd5df"
LINE_STRONG = "#b7aab9"
INFO = "#315f8d"
INFO_SOFT = "#eaf1f8"
SUCCESS = "#2e705e"
SUCCESS_SOFT = "#eaf4f1"
DANGER = "#b7353d"
DANGER_SOFT = "#fbebec"
AMBER = "#8b6f35"
AMBER_SOFT = "#fff7e5"


def svg_start(width: int, height: int) -> str:
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<defs>
  <marker id="arrow-accent" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0 0L10 5L0 10Z" fill="{ACCENT}"/></marker>
  <marker id="arrow-info" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0 0L10 5L0 10Z" fill="{INFO}"/></marker>
  <marker id="arrow-success" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0 0L10 5L0 10Z" fill="{SUCCESS}"/></marker>
  <style>
    text{{font-family:"Microsoft YaHei UI","Noto Sans CJK SC","Noto Sans SC",Arial,sans-serif;fill:{INK}}}
    .title{{font-size:38px;font-weight:750}}
    .sub{{font-size:32px;font-weight:700}}
    .body{{font-size:29px;font-weight:550;fill:{INK_SOFT}}}
    .small{{font-size:25px;font-weight:550;fill:{MUTED}}}
    .kicker{{font-size:25px;font-weight:750;letter-spacing:1.5px;fill:{ACCENT}}}
    .mono{{font-family:"JetBrains Mono",Consolas,monospace}}
  </style>
</defs>
<rect width="100%" height="100%" fill="#ffffff"/>
'''


def write_svg(name: str, parts: list[str]) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / name).write_text("".join(parts) + "</svg>\n", encoding="utf-8")


def box(
    parts: list[str],
    x: int,
    y: int,
    w: int,
    h: int,
    title: str,
    body: str,
    *,
    fill: str = PAPER_SOFT,
    stroke: str = LINE_STRONG,
    title_color: str = INK,
    dashed: bool = False,
) -> None:
    dash = ' stroke-dasharray="10 8"' if dashed else ""
    parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" stroke="{stroke}" stroke-width="2"{dash}/>')
    parts.append(f'<text x="{x + 24}" y="{y + 43}" class="sub" style="fill:{title_color}">{escape(title)}</text>')
    lines = body.split("\n")
    for i, line in enumerate(lines):
        parts.append(f'<text x="{x + 24}" y="{y + 82 + i * 34}" class="body">{escape(line)}</text>')


def controlled_lighting_rig() -> None:
    parts = [svg_start(1600, 720)]
    parts.append('<text x="30" y="40" class="kicker">PLANNED SYSTEM · CONFIRMED EQUIPMENT IS MARKED SEPARATELY</text>')
    parts.append('<text x="30" y="83" class="title">600 mm紧凑近场照明、彩色DoFP与独立扫描真值</text>')

    # Planned LED arc and rays.
    parts.append(f'<path d="M430 262 Q800 48 1170 262" fill="none" stroke="{SUCCESS}" stroke-width="5"/>')
    lamp_positions = [(470, 238), (625, 142), (800, 108), (975, 142), (1130, 238)]
    for index, (cx, cy) in enumerate(lamp_positions, start=1):
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="31" fill="{SUCCESS_SOFT}" stroke="{SUCCESS}" stroke-width="3"/>')
        parts.append(f'<text x="{cx}" y="{cy + 9}" text-anchor="middle" class="body" style="fill:{SUCCESS}">L{index}</text>')
        parts.append(f'<line x1="{cx}" y1="{cy + 34}" x2="800" y2="408" stroke="{SUCCESS}" stroke-width="2.5" marker-end="url(#arrow-success)" opacity=".82"/>')
    parts.append(f'<rect x="562" y="214" width="476" height="52" fill="{SUCCESS_SOFT}"/>')
    parts.append(f'<text x="800" y="249" text-anchor="middle" class="body" style="fill:{SUCCESS}">有效半径280 mm：近轴环形通道＋50°斜照4</text>')

    # Existing camera.
    parts.append(f'<rect x="70" y="326" width="278" height="170" fill="{INFO_SOFT}" stroke="{INFO}" stroke-width="3"/>')
    parts.append(f'<circle cx="390" cy="411" r="43" fill="#ffffff" stroke="{INFO}" stroke-width="4"/>')
    parts.append(f'<circle cx="390" cy="411" r="18" fill="{INFO_SOFT}" stroke="{INFO}" stroke-width="3"/>')
    parts.append(f'<text x="94" y="368" class="sub" style="fill:{INFO}">已有彩色DoFP</text>')
    parts.append('<text x="94" y="407" class="body">LUCID / Sony传感器</text>')
    parts.append('<text x="94" y="445" class="small">SKU、RAW位深、ROI帧率</text>')
    parts.append('<text x="94" y="477" class="small">第1周实测核验</text>')
    parts.append(f'<line x1="438" y1="411" x2="674" y2="411" stroke="{INFO}" stroke-width="4" marker-end="url(#arrow-info)"/>')

    # Target and fixture.
    parts.append(f'<path d="M680 492 Q706 355 772 358 Q817 302 875 365 Q928 365 955 492Z" fill="{ACCENT_SOFT}" stroke="{ACCENT}" stroke-width="4"/>')
    parts.append(f'<rect x="645" y="492" width="345" height="46" fill="{PAPER_SOFT}" stroke="{INK}" stroke-width="3"/>')
    parts.append('<text x="818" y="578" text-anchor="middle" class="sub">≤120 mm物体＋150 mm重复定位台</text>')
    parts.append('<text x="818" y="613" text-anchor="middle" class="small">≤80 mm高 · 不透明塑料 / 陶瓷 / 涂层树脂</text>')

    # Scanner as offline GT.
    parts.append(f'<rect x="1235" y="326" width="292" height="170" fill="{AMBER_SOFT}" stroke="{AMBER}" stroke-width="3" stroke-dasharray="10 8"/>')
    parts.append(f'<path d="M1270 452L1318 372L1366 452Z" fill="#ffffff" stroke="{AMBER}" stroke-width="3"/>')
    parts.append(f'<line x1="1366" y1="410" x2="1210" y2="410" stroke="{AMBER}" stroke-width="3" stroke-dasharray="8 7"/>')
    parts.append(f'<text x="1390" y="367" class="sub" style="fill:{AMBER}">可借扫描仪</text>')
    parts.append('<text x="1390" y="407" class="body">离线几何真值</text>')
    parts.append('<text x="1390" y="445" class="small">不进入部署输入</text>')
    parts.append(f'<line x1="990" y1="512" x2="1220" y2="466" stroke="{AMBER}" stroke-width="3" stroke-dasharray="8 7" marker-end="url(#arrow-accent)"/>')

    # Controller and provenance chain.
    parts.append(f'<rect x="70" y="646" width="1457" height="48" fill="{ACCENT_SOFT}"/>')
    parts.append(f'<rect x="70" y="646" width="8" height="48" fill="{ACCENT}"/>')
    parts.append('<text x="100" y="679" class="body"><tspan font-weight="750">统一记录：</tspan> 相机时间戳 / frame ID / 灯位与强度 / 曝光增益 / 标定版本 / 样件与session</text>')
    write_svg("04-controlled-lighting-rig.svg", parts)


def geometry_shared_architecture() -> None:
    parts = [svg_start(1800, 720)]
    parts.append('<text x="30" y="40" class="kicker">PROPOSED FIRST RUNNABLE VERSION · NOT A COMPLETED RESULT</text>')
    parts.append('<text x="30" y="83" class="title">从单帧测量可信度到带尺度锚的可见表面，并保留冻结迁移接口</text>')

    # Input and preprocessing.
    box(parts, 28, 136, 225, 164, "DoFP RAW", "单帧彩色马赛克\n固定曝光 / 灯元数据", fill=INFO_SOFT, stroke=INFO, title_color=INFO)
    parts.append(f'<line x1="253" y1="218" x2="302" y2="218" stroke="{ACCENT}" stroke-width="4" marker-end="url(#arrow-accent)"/>')
    box(parts, 312, 118, 310, 200, "测量链", "黑电平与线性化\n颜色×方向重建\n响应 / 角度 / 有效域", fill=PAPER_SOFT, stroke=ACCENT)

    # Three explicit inputs.
    inputs = [
        (674, 108, 244, 94, "S₀ RGB", "强度主输入", INFO_SOFT, INFO),
        (674, 220, 244, 94, "Q/U 或 raw4", "公平候选，不预设胜负", SUCCESS_SOFT, SUCCESS),
        (674, 332, 244, 94, "条件与有效域", "视线 / 灯 / 噪声 / 饱和", AMBER_SOFT, AMBER),
    ]
    for x, y, w, h, title, body, fill, stroke in inputs:
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
        parts.append(f'<text x="{x + 20}" y="{y + 38}" class="sub" style="fill:{stroke}">{escape(title)}</text>')
        parts.append(f'<text x="{x + 20}" y="{y + 72}" class="small">{escape(body)}</text>')
        parts.append(f'<line x1="622" y1="218" x2="{x - 10}" y2="{y + h / 2}" stroke="{stroke}" stroke-width="2.5" marker-end="url(#arrow-accent)"/>')

    # Shared encoder.
    parts.append(f'<rect x="974" y="104" width="350" height="338" fill="{ACCENT_SOFT}" stroke="{ACCENT}" stroke-width="4" stroke-dasharray="12 8"/>')
    parts.append(f'<rect x="994" y="122" width="310" height="58" fill="{ACCENT}"/>')
    parts.append('<text x="1149" y="161" text-anchor="middle" class="sub" style="fill:#ffffff">统一多尺度编码接口 E</text>')
    box(parts, 1002, 200, 294, 98, "视觉基础模型", "冻结或受限调优的S₀先验", fill="#ffffff", stroke=INFO, title_color=INFO)
    box(parts, 1002, 316, 294, 98, "偏振adapter＋FiLM", "有效域 / 视线 / 灯状态", fill="#ffffff", stroke=SUCCESS, title_color=SUCCESS)
    for _, y, _, h, *_ in inputs:
        parts.append(f'<line x1="918" y1="{y + h / 2}" x2="966" y2="{y + h / 2}" stroke="{ACCENT}" stroke-width="3" marker-end="url(#arrow-accent)"/>')

    # Geometry heads.
    parts.append(f'<line x1="1324" y1="273" x2="1370" y2="273" stroke="{ACCENT}" stroke-width="4" marker-end="url(#arrow-accent)"/>')
    heads = [
        (1380, 104, "法向头", "n(u,v)"),
        (1380, 222, "初始深度头", "z₀(u,v)"),
        (1380, 340, "可信度 / 边界", "测量失效 ≠ 几何歧义"),
    ]
    for x, y, title, body in heads:
        parts.append(f'<rect x="{x}" y="{y}" width="376" height="96" fill="#ffffff" stroke="{LINE_STRONG}" stroke-width="2"/>')
        parts.append(f'<text x="{x + 22}" y="{y + 39}" class="sub">{escape(title)}</text>')
        parts.append(f'<text x="{x + 22}" y="{y + 73}" class="small">{escape(body)}</text>')

    # Geometry fusion.
    parts.append(f'<rect x="974" y="500" width="782" height="112" fill="{INFO_SOFT}" stroke="{INFO}" stroke-width="3"/>')
    parts.append(f'<text x="1000" y="542" class="sub" style="fill:{INFO}">透视几何一致性＋真实尺度锚＋断层保持</text>')
    parts.append('<text x="1000" y="581" class="body">输出：法向、深度、可见表面点云与失败标记</text>')
    for _, y, _, _ in heads:
        parts.append(f'<line x1="1568" y1="{y + 96}" x2="1568" y2="492" stroke="{INFO}" stroke-width="2.5" marker-end="url(#arrow-info)"/>')

    # Transfer lane.
    parts.append(f'<rect x="28" y="500" width="894" height="172" fill="{PAPER_SOFT}" stroke="{DANGER}" stroke-width="3" stroke-dasharray="11 8"/>')
    parts.append(f'<text x="52" y="541" class="sub" style="fill:{DANGER}">冻结迁移协议</text>')
    parts.append('<text x="52" y="580" class="body">主干＋偏振支路＋融合＋门控＋归一化状态全部冻结</text>')
    parts.append('<text x="52" y="619" class="body">仅训练同容量新头：去反光＋一个散射恢复任务</text>')
    parts.append('<text x="52" y="654" class="small">原始预训练、S₀几何源训练、普通偏振几何、所提机制四类编码器同协议比较</text>')
    parts.append(f'<line x1="1149" y1="442" x2="900" y2="492" stroke="{DANGER}" stroke-width="3" stroke-dasharray="9 7" marker-end="url(#arrow-accent)"/>')

    write_svg("06-geometry-shared-architecture.svg", parts)


def method_landscape() -> None:
    parts = [svg_start(1800, 650)]
    parts.append('<text x="30" y="40" class="kicker">THREE REFERENCE SYSTEMS · DIFFERENT CLAIMS AND PROTOCOLS</text>')
    parts.append('<text x="30" y="83" class="title">强RGB先验、结构光真值与偏振物理分别提供不同能力</text>')
    panels = [
        (30, INFO, INFO_SOFT, "RGB / VFM", "单幅S₀ RGB", "Metric3D v2 · DSINE · MoGe-2", "强开放域先验；仍有尺度、纹理复制和反射歧义"),
        (610, AMBER, AMBER_SOFT, "STRUCTURED LIGHT", "投影器＋相机序列", "离线扫描网格 · 真实尺度", "高精度GT；需要专用硬件、扫描和多视角配准"),
        (1190, SUCCESS, SUCCESS_SOFT, "POLARIMETRIC 3D", "单帧DoFP＋已知灯", "SfPUEL · DINOv3-SfP · Poppy", "表面方向物理增量；受光照、噪声、材质与歧义限制"),
    ]
    for x, stroke, fill, title, input_text, refs, boundary in panels:
        parts.append(f'<rect x="{x}" y="120" width="550" height="415" fill="#ffffff" stroke="{LINE}" stroke-width="2"/>')
        parts.append(f'<rect x="{x}" y="120" width="550" height="9" fill="{stroke}"/>')
        parts.append(f'<rect x="{x + 22}" y="151" width="506" height="70" fill="{fill}"/>')
        parts.append(f'<text x="{x + 42}" y="198" class="sub" style="fill:{stroke}">{title}</text>')
        parts.append(f'<text x="{x + 32}" y="275" class="small">输入 / 采集</text>')
        parts.append(f'<text x="{x + 32}" y="315" class="sub">{input_text}</text>')
        parts.append(f'<text x="{x + 32}" y="375" class="small">代表路线</text>')
        parts.append(f'<text x="{x + 32}" y="415" class="body">{refs}</text>')
        parts.append(f'<rect x="{x + 22}" y="455" width="506" height="58" fill="{PAPER_SOFT}"/>')
        parts.append(f'<text x="{x + 38}" y="491" class="small">{boundary}</text>')
    parts.append(f'<rect x="30" y="560" width="1710" height="62" fill="{DANGER_SOFT}"/>')
    parts.append(f'<rect x="30" y="560" width="9" height="62" fill="{DANGER}"/>')
    parts.append('<text x="62" y="600" class="sub" style="fill:#b7353d">本课题：同一VFM、同一曝光和同一预算下证明偏振净增量；扫描仪用于GT和系统取舍，不要求绝对精度胜出。</text>')
    write_svg("02-method-landscape.svg", parts)


def main() -> None:
    method_landscape()
    controlled_lighting_rig()
    geometry_shared_architecture()
    print("wrote 3 proposal figures")


if __name__ == "__main__":
    main()
