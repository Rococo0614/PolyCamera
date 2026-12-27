# 实验 02　前表面反射与照明布局

[打开本轮中文报告](runs/verified_20261226_0044/report.md) · [覆盖对照图](runs/verified_20261226_0044/comparison.png) · [偏振筛选](runs/verified_20261226_0044/decision.png) · [所有工况](runs/verified_20261226_0044/summary.csv) · [安装坐标](runs/verified_20261226_0044/layouts.csv)

## 本机复跑

在 PolyCamera 根目录用 PowerShell 执行下列任一条命令。运行生成独立目录，旧目录不覆盖。第一条重新计算几何并读取本轮的原始 Speos 文件，第二条另外启动本机 Speos 重新求解新增灯位。原灯组的对照帧来自实验 01。第三条仅生成几何数组和表格。

```powershell
python experiments/02_reverse_trace/solve.py --optics experiments/02_reverse_trace/runs/verified_20261226_0044
python experiments/02_reverse_trace/solve.py
python experiments/02_reverse_trace/solve.py --geometry-only
```

- 主解释器为 Windows Miniconda Python 3.13.13，软件版本见 [requirements.txt](requirements.txt)。本机只给该实验的 `.deps` 增加 embreex，未修改现有环境。若未带此目录，可用主解释器执行 `python -m pip install --no-deps --only-binary=:all: --target experiments/02_reverse_trace/.deps embreex==4.4.0.post1`。图件使用 Microsoft YaHei。
- 原生计算复用根目录 `.venv-speos261/Scripts/python.exe` 和 ansys-speos-core 0.10.0，启动独立 Speos 261 实例。需要本机 RPC 和可用许可。既有 CAD、服务与实验 01 的结果无需改动。若只复核已归档 XMP 和 RAY，第一条命令不启动 Speos。
- 输入包括 [基准](config.json)、[需求](brief.md)、[设备坐标](../../hardware/coordinate_convention.md)、[镜头目录参数](../../hardware/simulation/speos/optical_baseline_v1.json)、[CAD](../../hardware/cad/)、[原灯表](../../PolyCamera100/arc100.csv) 与 [原生工程](../../PolyCamera100/)。原生工程中用到的脚本与旧结果位置可查 [verify_optics.py](verify_optics.py)。方向约定和真值用途见报告。此处 350 mm 不是实测入瞳半径。
- [geometry.py](geometry.py) 做解析回归、点反射和圆片积分。[meshes.py](meshes.py) 实现闭合网格和相交。[screens.py](screens.py) 负责遮挡、碰撞和贪心。[evaluate.py](evaluate.py) 生成逐像素结果和 Fresnel 条件预测。[diagnostics.py](diagnostics.py) 从原生 XMP 复核亮斑、Stokes 与光路，再对独立反演结果评分。[figures.py](figures.py) 和 [publish.py](publish.py) 生成图表与报告。
- 全流程默认使用随附设计参数。报告模板中的硬件结论、图例和装配推荐针对这份参数。修改屏幕、噪声、网格或安装假设进行对照时，使用 `--geometry-only` 查看新目录的数值表，避免把既有原生观测和硬件建议套用到另一配置上。灯表、球和相机的验收项固定于实验基准。
- 每个完整目录约 1.1 GB，推荐留足两轮空间。`runs/`、`.deps/` 与 Python 缓存留在工作站，未进入 Git。归档转移时要同时带走完整结果目录及项目依赖。

## 核对数据

```powershell
$env:CHECK_RUN = (Resolve-Path experiments/02_reverse_trace/runs/verified_20261226_0044).Path
python -m unittest discover -s experiments/02_reverse_trace -v
```

测试覆盖坐标与高光往返、封闭网格、索引与逐圆片对照、开孔与连通域、背板与遮挡、局部灵敏度有限差分，以及两档分辨率下每件每个布局的数据一致性。单独运行时若未指定 CHECK_RUN 则跳过整个结果目录复核。

### 文件与数组

- `summary.csv` 中 scale=1 为全分辨率，4 为缩小四倍的预筛。所有 pct 和 coverage 为百分数。每行 hit 加六类盲区等于 visible。`ranking.csv` 只统计全分辨率。`layouts.csv` 给出实际屏幕中心、法向、水平、竖向、尺寸和顺序。`candidates.csv` 含剔除原因和每件低分辨率覆盖。`sweep_both.csv` 中 retro_fixed 的路径指单屏沿固定组的工位移动。`pair_check.csv` 确认能否共存。
- `low/<样件>` 和 `full/<样件>` 的原始数组以可见像素顺序存储，`truth.npz` 的 (v,u) 为同一像素在完整图像内的整数索引，`shape` 是 (高,宽)。P、n、d、l、Q 分别为前交点、外法向、相机出射方向、所需光源方向和虚拟球壳位置。slant 为斜距，axial 为光轴深度，tQ 从 P 起算。未命中物体的背景不在稀疏表中。
- `coverage.npz` 的每个键为布局名。0 可达，1 无发光区，2 再次碰撞或面元无效，3 视线受挡，4 机架挡光，5 其他屏挡光，6 发光开孔。`polar.npz` 的布局后缀 `_mask` 存稳定单正解位图，`_two` 存命中像素中的双正解位图，`_sigma` 是命中像素对应的斜距标准差。先按对应数量解包，见下面示例。`truth.npz` 内的偏振角度和误差字段针对理想球壳。
- `directions.npz` 为按 β、φ 排列的计数、每格 sr 及每 sr 像素密度。`screen_xy.npz` 的 `_index` 对应真值数组下标，`_xy_mm` 是该次命中位置在屏心坐标中的两个分量。`axial.npz` 同时保存两个位置掩膜、交集、交点和交会角。`disk_masks.npz` 的 index 为全图行优先线性下标，d1_k8 等为各候选像素内命中子射线数，未列出像素均为零。
- `native/` 含 13 帧辐亮度及 4 次偏振对照的原生文件、空帧、强度候选、光路评分、未评分两支解和独立评分。`new1024` 为本轮新增逆向帧，`air` 为空气对照，`reverse` 为互易求解。其余三组从实验 01 原样复制。`solver.log` 记录本轮调用和求解，`tests.log` 为回归检查。`code/` 是本轮代码副本，运行入口位于实验目录。

```python
from pathlib import Path
import numpy as np
p = Path("experiments/02_reverse_trace/runs/verified_20261226_0044/full/sphere")
g, m, s = [np.load(p/(k+".npz")) for k in ("truth", "coverage", "polar")]
k = "retro_fixed_as_move"
w = m[k]
stable = np.unpackbits(s[k+"_mask"], count=len(w)).astype(bool)
two = np.unpackbits(s[k+"_two"], count=int((w==0).sum())).astype(bool)
image = np.full(tuple(g["shape"]), 255, np.uint8)
image[g["v"], g["u"]] = w
print((w==0).sum(), stable.sum(), two.sum(), np.percentile(s[k+"_sigma"], [50,95]))
```
