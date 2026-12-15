#!/usr/bin/env python3
"""Compose the PolyCamera v7 component walkthrough from SolidWorks captures."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont


WIDTH = 1920
HEIGHT = 1080
FPS = 30
BACKGROUND = (10, 17, 24)
WHITE = (242, 246, 249)
MUTED = (170, 184, 197)
CYAN = (39, 205, 218)
AMBER = (244, 174, 55)
RED = (221, 74, 70)
PANEL = (8, 15, 22, 226)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--poster", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--frame-manifest", type=Path, required=True)
    parser.add_argument("--assembly", type=Path, required=True)
    parser.add_argument("--assembly-report", type=Path, required=True)
    parser.add_argument("--ffmpeg", type=Path, required=True)
    return parser.parse_args()


def font_path(bold: bool = False) -> Path:
    names = ("msyhbd.ttc", "simhei.ttf") if bold else ("msyh.ttc", "simsun.ttc")
    for name in names:
        candidate = Path("C:/Windows/Fonts") / name
        if candidate.exists():
            return candidate
    raise FileNotFoundError("No Chinese font was found under C:/Windows/Fonts.")


REGULAR_FONT = font_path(False)
BOLD_FONT = font_path(True)


@lru_cache(maxsize=24)
def load_image(path_text: str) -> Image.Image:
    with Image.open(path_text) as source:
        return source.convert("RGB")


def ease(value: float) -> float:
    value = max(0.0, min(1.0, value))
    return value * value * (3.0 - 2.0 * value)


def cover(source: Image.Image, zoom: float = 1.0, pan: tuple[float, float] = (0.0, 0.0)) -> Image.Image:
    source_ratio = source.width / source.height
    target_ratio = WIDTH / HEIGHT
    if source_ratio > target_ratio:
        crop_height = source.height
        crop_width = round(crop_height * target_ratio)
    else:
        crop_width = source.width
        crop_height = round(crop_width / target_ratio)
    crop_width = max(2, round(crop_width / zoom))
    crop_height = max(2, round(crop_height / zoom))
    center_x = source.width / 2 + pan[0] * source.width
    center_y = source.height / 2 + pan[1] * source.height
    left = min(max(0, round(center_x - crop_width / 2)), source.width - crop_width)
    top = min(max(0, round(center_y - crop_height / 2)), source.height - crop_height)
    return source.crop((left, top, left + crop_width, top + crop_height)).resize(
        (WIDTH, HEIGHT), Image.Resampling.LANCZOS
    )


def darken(image: Image.Image, amount: float) -> Image.Image:
    return ImageEnhance.Brightness(image).enhance(max(0.0, 1.0 - amount))


def alpha_box(image: Image.Image, xy: tuple[int, int, int, int], fill: tuple[int, int, int, int], radius: int = 22) -> None:
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(xy, radius=radius, fill=fill)
    image.alpha_composite(overlay)


def text(
    draw: ImageDraw.ImageDraw,
    position: tuple[int, int],
    value: str,
    size: int,
    color=WHITE,
    bold: bool = False,
    anchor: str | None = None,
) -> None:
    draw.text(
        position,
        value,
        font=ImageFont.truetype(str(BOLD_FONT if bold else REGULAR_FONT), size),
        fill=color,
        anchor=anchor,
    )


def chrome(image: Image.Image, section: str) -> Image.Image:
    canvas = image.convert("RGBA")
    alpha_box(canvas, (48, 27, 720, 105), (8, 15, 22, 255), 16)
    alpha_box(canvas, (1580, 27, 1872, 102), (8, 15, 22, 255), 16)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, WIDTH, 9), fill=CYAN + (255,))
    text(draw, (72, 48), "POLYCAMERA V7", 26, WHITE, True)
    text(draw, (315, 51), "自动绝对角分度", 20, CYAN, True)
    text(draw, (WIDTH - 72, 52), section, 19, MUTED, False, "ra")
    text(draw, (72, HEIGHT - 44), "概念机械设计 · 自制件尚未加工发布", 17, MUTED)
    return canvas


def lower_third(image: Image.Image, title: str, subtitle: str, accent=CYAN) -> Image.Image:
    canvas = image.convert("RGBA")
    alpha_box(canvas, (64, 790, 1135, 991), PANEL, 22)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((92, 829, 102, 948), fill=accent + (255,))
    text(draw, (132, 817), title, 40, WHITE, True)
    text(draw, (132, 884), subtitle, 23, MUTED)
    return canvas


def info_panel(
    image: Image.Image,
    heading: str,
    model: str,
    rows: list[tuple[str, str]],
    accent=CYAN,
) -> Image.Image:
    canvas = image.convert("RGBA")
    alpha_box(canvas, (1080, 145, 1845, 918), PANEL, 26)
    draw = ImageDraw.Draw(canvas)
    text(draw, (1132, 193), heading, 35, WHITE, True)
    text(draw, (1132, 246), model, 22, accent, True)
    draw.rectangle((1132, 292, 1280, 298), fill=accent + (255,))
    y = 337
    for label, value in rows:
        text(draw, (1132, y), label, 20, MUTED, True)
        text(draw, (1132, y + 35), value, 24, WHITE)
        y += 105
    text(draw, (1132, 866), "参数为选型/公开规格；整机验收仍需实测", 16, MUTED)
    return canvas


def blend(first: Image.Image, second: Image.Image, amount: float) -> Image.Image:
    return Image.blend(first.convert("RGB"), second.convert("RGB"), ease(amount))


def title_frame(source: Image.Image, progress: float) -> Image.Image:
    base = darken(cover(source, 1.06 - 0.025 * ease(progress), (-0.04, 0.0)), 0.47)
    canvas = base.convert("RGBA")
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, 20, HEIGHT), fill=CYAN + (255,))
    text(draw, (112, 335), "紧凑偏振三维成像设备", 64, WHITE, True)
    text(draw, (116, 440), "模块化总装与组件巡视", 40, CYAN, True)
    text(draw, (116, 516), "Motorized Turntable Walkthrough", 25, MUTED)
    draw.rectangle((116, 591, 720, 597), fill=AMBER + (255,))
    text(draw, (116, 640), "MODE A · 八工位45°自动分度", 22, WHITE, True)
    text(draw, (116, 684), "Zaber X-RST120AK-DE50 · 23组件SolidWorks总装", 18, MUTED)
    return canvas


class Encoder:
    def __init__(self, executable: Path, output: Path):
        output.parent.mkdir(parents=True, exist_ok=True)
        command = [
            str(executable), "-y", "-loglevel", "warning",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s:v", f"{WIDTH}x{HEIGHT}",
            "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264",
            "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(output),
        ]
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE)
        self.frames = 0

    def write(self, frame: Image.Image) -> None:
        if self.process.stdin is None:
            raise RuntimeError("ffmpeg input pipe is unavailable.")
        self.process.stdin.write(frame.convert("RGB").tobytes())
        self.frames += 1

    def close(self) -> None:
        if self.process.stdin is not None:
            self.process.stdin.close()
        result = self.process.wait()
        if result != 0:
            raise RuntimeError(f"ffmpeg failed with exit code {result}.")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> None:
    args = parse_args()
    frame_manifest = json.loads(args.frame_manifest.read_text(encoding="utf-8"))
    if frame_manifest.get("source_assembly_sha256") != sha256(args.assembly):
        raise RuntimeError("The SolidWorks frames do not match the current v7 assembly.")
    if frame_manifest.get("source_assembly_report_sha256") != sha256(args.assembly_report):
        raise RuntimeError("The SolidWorks frames do not match the current v7 assembly report.")
    stills = {
        "iso": args.frames / "overview_isometric.png",
        "front": args.frames / "overview_top.png",
        "top": args.frames / "overview_front.png",
    }
    sequences = {
        name: sorted(args.frames.glob(f"{name}_*.png"))
        for name in ("camera", "ring", "spotlight", "turntable")
    }
    for path in stills.values():
        if not path.exists():
            raise FileNotFoundError(path)
    for name, paths in sequences.items():
        if len(paths) != int(frame_manifest["motion_frame_count_per_component"]):
            raise RuntimeError(f"The {name} frame count does not match the render manifest.")
    if not args.ffmpeg.exists():
        raise FileNotFoundError(args.ffmpeg)
    assembly_report = json.loads(args.assembly_report.read_text(encoding="utf-8"))
    if assembly_report.get("status") != "complete":
        raise RuntimeError("The v7 assembly report is not complete.")

    iso = load_image(str(stills["iso"]))
    front = load_image(str(stills["front"]))
    top = load_image(str(stills["top"]))
    encoder = Encoder(args.ffmpeg, args.output)

    def emit(count: int, factory) -> None:
        for index in range(count):
            progress = index / max(1, count - 1)
            encoder.write(factory(progress))

    def sequence_frame(name: str, progress: float, reverse: bool = False) -> Image.Image:
        paths = sequences[name]
        mapped = 1.0 - progress if reverse else progress
        index = min(len(paths) - 1, round(mapped * (len(paths) - 1)))
        return load_image(str(paths[index]))

    emit(60, lambda p: title_frame(iso, p))
    emit(90, lambda p: lower_third(
        chrome(cover(iso, 1.035 - 0.015 * ease(p)), "整机总览"),
        "统一坐标系下的模块化总装",
        "680 × 680 mm底架 · 半球光机结构 · 中央绝对角转台",
    ))

    overview_frames = [
        lower_third(chrome(cover(front, 1.02), "结构巡视"), "正视结构", "检查半球框架、相机工位与灯架承载路径"),
        lower_third(chrome(cover(top, 1.02), "结构巡视"), "俯视布局", "检查四灯方位、中心转台和底架占用"),
    ]
    previous = lower_third(chrome(cover(iso, 1.02), "结构巡视"), "等轴细节", "总装进入组件近距离巡视")
    for current in overview_frames:
        emit(15, lambda p, a=previous, b=current: blend(a, b, p))
        emit(60, lambda p, frame=current: frame)
        previous = current

    def camera_motion(progress: float, reverse: bool = False) -> Image.Image:
        source = sequence_frame("camera", progress, reverse)
        title = "相机回装" if reverse else "相机分离"
        subtitle = "沿定位路径返回快换接收座" if reverse else "从快换接收座沿相机轴向移出"
        return lower_third(chrome(cover(source, 1.0), "01 偏振相机"), title, subtitle, CYAN)

    emit(90, lambda p: camera_motion(p))
    camera_last = sequence_frame("camera", 1.0)
    emit(90, lambda p: info_panel(
        chrome(cover(camera_last, 1.0, (0.12, 0.0)), "01 偏振相机"),
        "彩色偏振相机",
        "LUCID PHX050S-QC",
        [
            ("传感器", "Sony IMX250MYR"),
            ("偏振方式", "彩色DoFP微偏振阵列"),
            ("镜头接口", "C-mount"),
            ("CAD边界", "PHX24机身包络，订货配置待核"),
        ],
    ))
    emit(75, lambda p: camera_motion(p, True))

    def ring_motion(progress: float, reverse: bool = False) -> Image.Image:
        source = sequence_frame("ring", progress, reverse)
        title = "环灯回装" if reverse else "环灯侧向分离"
        subtitle = "回到镜头近轴安装基准" if reverse else "避开相机轴线后展示环形出光结构"
        return lower_third(chrome(cover(source, 1.0), "02 近轴环灯"), title, subtitle, AMBER)

    emit(75, lambda p: ring_motion(p))
    ring_last = sequence_frame("ring", 1.0)
    emit(75, lambda p: info_panel(
        chrome(cover(ring_last, 1.0, (0.12, 0.0)), "02 近轴环灯"),
        "近轴均匀照明",
        "CCS LDR2-90SW2",
        [
            ("结构", "90 mm级环形光源"),
            ("布置", "与相机镜头近轴安装"),
            ("用途", "抑制方向性阴影，补充均匀照明"),
            ("偏振边界", "当前基线不加源端偏振片"),
        ],
        AMBER,
    ))
    emit(75, lambda p: ring_motion(p, True))

    def spot_motion(progress: float, reverse: bool = False) -> Image.Image:
        source = sequence_frame("spotlight", progress, reverse)
        title = "斜照灯回装" if reverse else "斜照灯径向分离"
        subtitle = "恢复局部方位/俯仰云台接口" if reverse else "选取设备正面-Y方位灯头展示两轴瞄准结构"
        return lower_third(chrome(cover(source, 1.0), "03 四向斜照灯"), title, subtitle, AMBER)

    emit(75, lambda p: spot_motion(p))
    spot_last = sequence_frame("spotlight", 1.0)
    emit(75, lambda p: info_panel(
        chrome(cover(spot_last, 1.0, (0.12, 0.0)), "03 四向斜照灯"),
        "可调斜入射照明",
        "TPL TSPOT4 × 4",
        [
            ("全局方位", "绕+Z轴0° / 90° / 180° / 270°"),
            ("局部运动", "每灯方位+俯仰两轴云台"),
            ("近场瞄准", "指向中央样件工作区"),
            ("远场能力", "概念行程覆盖远距+Z目标"),
        ],
        AMBER,
    ))
    emit(75, lambda p: spot_motion(p, True))

    turntable_first = sequence_frame("turntable", 0.0)
    emit(90, lambda p: info_panel(
        chrome(cover(turntable_first, 1.0, (0.13, 0.0)), "04 电动分度转台"),
        "绝对角分度核心",
        "Zaber X-RST120AK-DE50",
        [
            ("公开角度精度", "0.01°单向精度"),
            ("项目验收", "八工位最大绝对误差≤0.05°"),
            ("机械接口", "Ø120台面 / Ø50.8 H7通孔"),
            ("自制负载板", "Ø160 × 12 mm，顶面z=-40 mm"),
        ],
        RED,
    ))

    def turntable_explosion(progress: float) -> Image.Image:
        source = sequence_frame("turntable", progress)
        frame = chrome(cover(source, 1.0), "04 转台爆炸结构")
        if progress < 0.35:
            return lower_third(frame, "负载接口展开", "定位销、圆柱头M6代理和160 mm负载板向上分离", RED)
        if progress < 0.72:
            return lower_third(frame, "原厂转台保持基准", "官方45实体STEP保留在旋转轴与台面基准位置", CYAN)
        return lower_third(frame, "底座与紧固件展开", "转接板、台体M6和底架M8连接件分向展开", AMBER)

    emit(150, turntable_explosion)
    turntable_last = sequence_frame("turntable", 1.0)
    final_rows = [
        ("原厂运动件", "X-RST120AK-DE50官方STEP"),
        ("负载接口", "160 mm板 / 3定位件 / 4×M6"),
        ("底架接口", "220 × 300 × 18 mm概念转接板"),
        ("结构连接", "4×M6台体连接 / 4×M8底架连接"),
    ]
    emit(120, lambda p: info_panel(
        chrome(cover(turntable_last, 1.0, (0.13, 0.0)), "转台组件识别"),
        "七组件转台模块",
        "官方运动件 + 概念自制接口",
        final_rows,
        RED,
    ))

    def outro(progress: float) -> Image.Image:
        frame = darken(cover(iso, 1.02 + 0.025 * ease(progress)), 0.40 + 0.12 * ease(progress))
        canvas = chrome(frame, "设计状态")
        alpha_box(canvas, (370, 315, 1550, 775), (7, 13, 20, 230), 30)
        draw = ImageDraw.Draw(canvas)
        text(draw, (960, 380), "POLYCAMERA V7", 50, WHITE, True, "ma")
        text(draw, (960, 466), "模块化机械总装与绝对角转台", 34, CYAN, True, "ma")
        text(draw, (960, 548), "23个顶层组件 · 0项未分类干涉 · Zaber顶面误差0 mm", 22, WHITE, False, "ma")
        text(draw, (960, 612), "自制件孔差、螺纹啮合、布线、刚度与整机精度仍需发布图和实测", 19, MUTED, False, "ma")
        text(draw, (960, 680), "CONCEPT ONLY · NOT FOR FABRICATION", 18, RED, True, "ma")
        return canvas

    emit(75, outro)
    encoder.close()

    poster = info_panel(
        chrome(cover(turntable_last, 1.0, (0.13, 0.0)), "转台组件识别"),
        "七组件转台模块",
        "官方运动件 + 概念自制接口",
        final_rows,
        RED,
    ).convert("RGB")
    args.poster.parent.mkdir(parents=True, exist_ok=True)
    poster.save(args.poster, quality=95)

    repository_root = args.assembly.resolve().parents[2]

    def portable(path: Path) -> str:
        resolved = path.resolve()
        try:
            return resolved.relative_to(repository_root).as_posix()
        except ValueError:
            return str(resolved)

    manifest = {
        "schema_version": 1,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "source_assembly": portable(args.assembly),
        "source_assembly_sha256": sha256(args.assembly),
        "source_assembly_report": portable(args.assembly_report),
        "source_frame_manifest": portable(args.frame_manifest),
        "source_frame_manifest_sha256": sha256(args.frame_manifest),
        "source_frame_set_sha256": frame_manifest["frame_set_sha256"],
        "resolution": [WIDTH, HEIGHT],
        "fps": FPS,
        "frame_count": encoder.frames,
        "duration_seconds": round(encoder.frames / FPS, 3),
        "codec": "H.264 / yuv420p",
        "audio": False,
        "solidworks_motion_frame_count_per_component": len(sequences["camera"]),
        "video": {
            "path": portable(args.output),
            "size_bytes": args.output.stat().st_size,
            "sha256": sha256(args.output),
        },
        "poster": {
            "path": portable(args.poster),
            "size_bytes": args.poster.stat().st_size,
            "sha256": sha256(args.poster),
        },
        "segments": [
            "title",
            "assembled_overview_and_three_views",
            "camera_separate_parameters_reinstall",
            "ring_light_separate_parameters_reinstall",
            "spotlight_separate_parameters_reinstall",
            "turntable_parameters_and_exploded_module",
            "design_status",
        ],
        "turntable_selection": "Zaber X-RST120AK-DE50 for maximum absolute station error <= 0.05 deg",
        "engineering_boundary": "Official stage CAD; custom mechanics remain concept-only and are not a fabrication release.",
        "view_mapping": "SolidWorks Top = device front; SolidWorks Front = device top/plan.",
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
