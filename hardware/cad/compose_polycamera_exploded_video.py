#!/usr/bin/env python3
"""Compose annotated H.264 video from SolidWorks viewport captures."""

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
BACKGROUND = (13, 20, 29)
WHITE = (241, 245, 249)
MUTED = (177, 188, 201)
CYAN = (35, 205, 219)
AMBER = (245, 180, 64)
PANEL = (10, 17, 25, 218)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frames", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--poster", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--frame-manifest", type=Path, required=True)
    parser.add_argument("--assembly", type=Path, required=True)
    parser.add_argument("--state", choices=("mode_a", "mode_b"), required=True)
    parser.add_argument("--ffmpeg", type=Path, required=True)
    return parser.parse_args()


def font_path(bold: bool = False) -> Path:
    names = ("msyhbd.ttc", "simhei.ttf") if bold else ("msyh.ttc", "simsun.ttc")
    for name in names:
        path = Path("C:/Windows/Fonts") / name
        if path.exists():
            return path
    raise FileNotFoundError("No Chinese font was found under C:/Windows/Fonts.")


REGULAR_FONT = font_path(False)
BOLD_FONT = font_path(True)


@lru_cache(maxsize=10)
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
    left = round(center_x - crop_width / 2)
    top = round(center_y - crop_height / 2)
    left = min(max(0, left), source.width - crop_width)
    top = min(max(0, top), source.height - crop_height)
    cropped = source.crop((left, top, left + crop_width, top + crop_height))
    return cropped.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)


def darken(image: Image.Image, amount: float) -> Image.Image:
    return ImageEnhance.Brightness(image).enhance(max(0.0, 1.0 - amount))


def alpha_box(image: Image.Image, xy: tuple[int, int, int, int], fill: tuple[int, int, int, int], radius: int = 22) -> None:
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(xy, radius=radius, fill=fill)
    image.alpha_composite(overlay)


def text(draw: ImageDraw.ImageDraw, position: tuple[int, int], value: str, size: int, color=WHITE, bold: bool = False, anchor: str | None = None) -> None:
    draw.text(position, value, font=ImageFont.truetype(str(BOLD_FONT if bold else REGULAR_FONT), size), fill=color, anchor=anchor)


def chrome(image: Image.Image, section: str, state_label: str) -> Image.Image:
    canvas = image.convert("RGBA")
    alpha_box(canvas, (48, 27, 690, 105), (10, 17, 25, 255), 16)
    alpha_box(canvas, (1662, 27, 1872, 102), (10, 17, 25, 255), 16)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, WIDTH, 9), fill=CYAN + (255,))
    text(draw, (72, 48), "POLYCAMERA V6", 26, WHITE, True)
    text(draw, (310, 51), state_label, 20, CYAN, True)
    text(draw, (WIDTH - 72, 52), section, 19, MUTED, False, "ra")
    text(draw, (72, HEIGHT - 45), "概念机械设计 · 非加工发布版", 17, MUTED)
    return canvas


def lower_third(image: Image.Image, title: str, subtitle: str, accent=CYAN) -> Image.Image:
    canvas = image.convert("RGBA")
    alpha_box(canvas, (64, 782, 1045, 991), PANEL, 22)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((92, 824, 102, 946), fill=accent + (255,))
    text(draw, (132, 817), title, 42, WHITE, True)
    text(draw, (132, 886), subtitle, 24, MUTED)
    return canvas


def component_panel(image: Image.Image, heading: str, rows: list[tuple[str, str]], accent=CYAN) -> Image.Image:
    canvas = image.convert("RGBA")
    alpha_box(canvas, (1130, 154, 1845, 905), PANEL, 26)
    draw = ImageDraw.Draw(canvas)
    text(draw, (1182, 204), heading, 36, WHITE, True)
    draw.rectangle((1182, 266, 1302, 272), fill=accent + (255,))
    y = 322
    for index, (title, detail) in enumerate(rows, start=1):
        draw.ellipse((1182, y, 1232, y + 50), fill=accent + (255,))
        text(draw, (1207, y + 25), f"{index:02d}", 17, BACKGROUND, True, "mm")
        text(draw, (1260, y - 3), title, 26, WHITE, True)
        text(draw, (1260, y + 39), detail, 19, MUTED)
        y += 123
    return canvas


def title_frame(source: Image.Image, progress: float, state_label: str) -> Image.Image:
    base = darken(cover(source, 1.09 - 0.04 * ease(progress), (-0.06, 0.0)), 0.46)
    canvas = base.convert("RGBA")
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, 20, HEIGHT), fill=CYAN + (255,))
    text(draw, (112, 345), "紧凑偏振三维成像设备", 66, WHITE, True)
    text(draw, (116, 450), "机械总装 · 爆炸结构", 40, CYAN, True)
    text(draw, (116, 526), "Exploded Assembly Overview", 25, MUTED)
    draw.rectangle((116, 602, 680, 608), fill=AMBER + (255,))
    text(draw, (116, 650), state_label, 22, WHITE, True)
    text(draw, (116, 694), "SolidWorks 2026 / 12-component authoritative assembly", 18, MUTED)
    return canvas


def blend(first: Image.Image, second: Image.Image, amount: float) -> Image.Image:
    return Image.blend(first.convert("RGB"), second.convert("RGB"), ease(amount))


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
        raise RuntimeError("The SolidWorks frames do not match the current v6 assembly.")
    required = {
        "assembled_iso": args.frames / "assembled_isometric.png",
        "assembled_front": args.frames / "assembled_front.png",
        "assembled_top": args.frames / "assembled_top.png",
        "exploded": args.frames / "exploded_isometric.png",
    }
    explode_paths = sorted(args.frames.glob("explode_*.png"))
    if len(explode_paths) != int(frame_manifest["explosion_frame_count"]):
        raise RuntimeError("The explosion frame count does not match the render manifest.")
    for path in required.values():
        if not path.exists():
            raise FileNotFoundError(path)
    if not args.ffmpeg.exists():
        raise FileNotFoundError(args.ffmpeg)

    state_label = "MODE A · 近距偏振三维工位" if args.state == "mode_a" else "MODE B · 远距偏振去散射工位"
    iso = load_image(str(required["assembled_iso"]))
    # The assembly's native axes make the SolidWorks Top view the device front,
    # while the SolidWorks Front view is the device plan/top view.
    front = load_image(str(required["assembled_top"]))
    top = load_image(str(required["assembled_front"]))
    exploded = load_image(str(required["exploded"]))
    encoder = Encoder(args.ffmpeg, args.output)

    def emit(count: int, factory) -> None:
        for index in range(count):
            progress = index / max(1, count - 1)
            encoder.write(factory(progress))

    emit(75, lambda p: title_frame(iso, p, state_label))
    emit(90, lambda p: lower_third(
        chrome(cover(iso, 1.06 - 0.025 * ease(p), (-0.025, 0.0)), "整机总览", state_label),
        "统一承力的光机电总装",
        "680 × 680 mm底架 · 600 mm外径半球框架 · 固定样件台",
    ))

    def explosion_frame(progress: float) -> Image.Image:
        source_index = min(len(explode_paths) - 1, round(progress * (len(explode_paths) - 1)))
        source = load_image(str(explode_paths[source_index]))
        zoom = 1.18 - 0.18 * ease(progress)
        frame = chrome(cover(source, zoom, (-0.02 * (1.0 - progress), 0.0)), "爆炸展开", state_label)
        if progress < 0.34:
            return lower_third(frame, "01  成像链分离", "彩色偏振相机与近轴环形光源沿光轴展开", CYAN)
        if progress < 0.72:
            return lower_third(frame, "02  主动照明展开", "四组TSPOT4灯头沿各自径向依次分离", AMBER)
        return lower_third(frame, "03  控制组件展开", "四个灯控器从底架侧板向外展开", CYAN)

    emit(120, explosion_frame)
    rows = [
        ("成像组件", "PHX050S-QC相机 / 镜头包络 / 环灯"),
        ("主动照明", "4组两轴灯架 / TSPOT4 / 偏振片载具"),
        ("承力结构", "公共底架 / 半球主弧 / 四角支撑"),
        ("样件与接口", "固定样件台 / 双工位快换接收座"),
        ("控制组件", "4个底架侧置灯控器"),
    ]
    emit(180, lambda p: component_panel(
        chrome(cover(exploded, 1.0 + 0.018 * math.sin(p * math.pi), (-0.095, 0.0)), "零部件识别", state_label),
        "内部结构与零部件",
        rows,
    ))
    emit(120, lambda p: lower_third(
        chrome(cover(exploded, 1.03, (-0.04, 0.0)), "结构核心", state_label),
        "结构骨架保持连续承载",
        "灯架独立落到底架，不切断主弧；相机卡匣在两固定接收座间换位",
        AMBER,
    ))

    def reassembly_frame(progress: float) -> Image.Image:
        source_index = min(len(explode_paths) - 1, round((1.0 - progress) * (len(explode_paths) - 1)))
        source = load_image(str(explode_paths[source_index]))
        frame = chrome(cover(source, 1.0 + 0.18 * ease(progress), (-0.02 * progress, 0.0)), "反向整合", state_label)
        return lower_third(frame, "模块回装", "按灯控器、斜照灯、环灯和相机的逆序完成整合", CYAN)

    emit(120, reassembly_frame)

    view_specs = [
        (iso, "等轴观察", "同时检查外包络、灯架、相机工位和底架支撑"),
        (front, "正视观察", "检查半球主弧、样件台、斜照灯高度与控制器布局"),
        (top, "俯视观察", "检查四灯方位、中心工作区和公共底架占用"),
    ]
    previous = None
    for image, title, subtitle in view_specs:
        current = lower_third(chrome(cover(image, 1.035), "三角度观察", state_label), title, subtitle, CYAN)
        if previous is not None:
            emit(15, lambda p, a=previous, b=current: blend(a, b, p))
        emit(75, lambda p, frame=current: frame)
        previous = current

    def outro(progress: float) -> Image.Image:
        frame = darken(cover(iso, 1.035 + 0.025 * ease(progress)), 0.36 + 0.12 * ease(progress))
        canvas = chrome(frame, "设计状态", state_label)
        alpha_box(canvas, (390, 324, 1530, 758), (9, 15, 23, 224), 30)
        draw = ImageDraw.Draw(canvas)
        text(draw, (960, 390), "POLYCAMERA V6", 50, WHITE, True, "ma")
        text(draw, (960, 477), "爆炸结构与三角度总装观察", 34, CYAN, True, "ma")
        text(draw, (960, 558), "12个顶层组件 · 0项组件间干涉", 23, WHITE, False, "ma")
        text(draw, (960, 619), "概念验证状态，接头、刚度、布线与真实镜头CAD仍待冻结", 20, MUTED, False, "ma")
        return canvas

    emit(90, outro)
    encoder.close()

    poster = component_panel(
        chrome(cover(exploded, 1.0, (-0.095, 0.0)), "零部件识别", state_label),
        "内部结构与零部件",
        rows,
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
        "source_frame_manifest": portable(args.frame_manifest),
        "source_frame_manifest_sha256": sha256(args.frame_manifest),
        "source_frame_set_sha256": frame_manifest["frame_set_sha256"],
        "state": args.state,
        "resolution": [WIDTH, HEIGHT],
        "fps": FPS,
        "frame_count": encoder.frames,
        "duration_seconds": round(encoder.frames / FPS, 3),
        "codec": "H.264 / yuv420p",
        "audio": False,
        "solidworks_explosion_frame_count": len(explode_paths),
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
            "assembled_overview",
            "exploded_motion",
            "component_identification",
            "structural_core",
            "reassembly",
            "isometric_front_top_views",
            "design_status",
        ],
        "engineering_boundary": "Concept design only; not a fabrication release.",
        "view_mapping": "SolidWorks Top = device front; SolidWorks Front = device top/plan.",
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
