# PolyCamera｜透明球逐灯偏振测距实验

> **从这里接手。** 在安装 Ansys Speos 的 Windows 电脑上，先复用此前跑通过的 PySpeos 环境，用第 55 号灯完成一次原生求解。核对结果后继续逐灯扫描，最终回答能否由 100 次独立观测恢复可信的前表面三维点。请直接执行、排错并记录结果。

## 1. 实验目的

固定相机、透明球和世界坐标系。给每个位置已知的非偏振点光源分配一个灯号，每帧只亮一盏，共 100 帧。每帧从图像中找到前表面高光，测得像素位置和线偏振度（DoLP），独立反演相机到该点的斜距。将所有有效点合并到同一坐标系，检验能否恢复球面的局部形状。

第一轮重点回答三个问题。

1. 在不知道正确高光位置的情况下，每盏灯能否稳定找到前表面反射？哪些灯存在其他亮斑或光路歧义？
2. 当灯号已知时，单点测距误差主要来自高光定位、偏振估计，还是反射角分支选择？
3. 合并后得到多少个可信点，分布在哪里？精度和覆盖范围是否值得继续做多灯稀疏编码？

先建立逐灯基线。暂缓同时点亮多灯、复杂多径解混和稠密补全。已知球心和半径用于正向建模与独立评分，不能用于挑选正确亮斑、反演深度或把测点投回已知球面。

## 2. 当前进度与工作目录

- 用户在本机通过 OpenCode 使用过 PySpeos。已有 Windows 版 Ansys Speos，确切版本、解释器、端口及许可待本机核对。优先找项目内旧脚本和已成功的连接方式，保留原有环境与已有 CAD 文档。
- 上一会话在独立的 Debian 环境运行，已生成并回读 100 个点源文件，共 819,200 条发射光线。已完成独立光线追迹、合成观测反演及离线输入检查。尝试连接的是该环境自己的本地接口，未到达用户的工作站。
- **尚未取得本实验的 Speos 原生 XMP 或偏振接收光线。** 软件能启动、接口连通、生成输入文件、作业完成和得到有效光学观测是不同的检查项。
- 工作目录应同时包含 `arc100.csv`、`speos/targeted.py`、`inverse/image_scan.py`、`recover.py` 与 `README.md`。若只收到本文件，在项目中找 `PolyCamera_Speos_100_v2.zip` 或 `PolyCamera_Local.zip`，解压到新目录后进入 `PolyCamera100`。已有的运行结果先检查并保留。

## 3. 固定参数与灯位

| 项目 | 本轮约定 |
| --- | --- |
| 样件 | 直径 80 mm 的光滑实心亚克力球，球心 O = (0, 0, 40) mm |
| 材料 | 空气折射率 1，PMMA 折射率 1.49，无吸收，关闭色散，暗背景 |
| 相机 | C = (175, 175, 287.4874) mm，朝向 O，工作距离 350 mm |
| 像面 | 2448 × 2048，球心平面视场宽 180 mm，等效焦距 4760 px。左上像素中心为 (0, 0)，u 向右、v 向下 |
| 照明 | 550 nm 非偏振光，100 个灯位分别曝光。灯号从 1 到 100 |
| 默认布局 | `arc100.csv`，各灯距 O 为 290 mm。相对 OC 的夹角为 46°、52°、58°、64°、70°，每条半圆弧 20 点 |
| 对照布局 | `panel45.csv`、`lights.csv`、`panel14.csv` 分别对应极角 45°、30°、14° 的 10 × 10 灯板。切换布局需重新生成匹配的发射文件 |

弧形布局是本轮预筛后的候选。固定 100 个灯位的目的是检验稀疏点测距，不预设能够重建完整球面。

## 4. 本机执行顺序

### A. 确认解释器与已有服务

在项目根目录用 PowerShell 核对环境。下文用 `python` 代指本机实际可用的解释器，端口 50098 是默认值，旧项目有明确配置时沿用该配置。

```powershell
Get-Location
Get-Command python
python -c "import sys,platform,importlib.metadata as m; print(sys.executable,platform.system(),m.version('ansys-speos-core'))"
Get-Process -Name SpeosRPC_Server -ErrorAction SilentlyContinue
python speos/pc_session.py --attach --port 50098
```

优先从 Windows 原生 Python 连接 Windows 后台。若当前终端为 WSL 且求解器在 Windows，可在 Windows 盘上的项目目录执行 `bash START_WSL.sh`。已运行的后台使用 `--attach`，不重启或关闭用户的服务。若仅启动了桌面界面，可改用 `--launch` 启动独立实例。连接失败时核对实际的服务进程、接口、解释器和版本，再判断原因。

包内脚本按 PySpeos 0.10.0 编写。旧环境能工作时，先参考旧代码适配 API。若缺依赖，可用 `START.cmd` 创建隔离环境，避免覆盖原环境。菜单 8 只测连接，1 跑第 55 灯 Direct，3 跑第 55 灯 Inverse。手动复现见 [Direct 说明](speos/README.md) 和 [Inverse 说明](inverse/README.md)。

### B. 先跑第 55 灯，分开检查偏振与成像

```powershell
$run = Get-Date -Format 'yyyyMMdd_HHmmss'
python speos/targeted.py verify --ids 55
python inverse/image_scan.py --check
python speos/targeted.py run --ids 55 --attach --port 50098 --out "results/$run/direct55"
python inverse/image_scan.py --first 55 --passes 16 --attach --port 50098
```

| 实验 | 实际观测 | 如何解释 |
| --- | --- | --- |
| Direct | 点源发射文件，2 × 2 mm 入瞳接收面，检查偏振光线及可用的 Stokes 图层 | 发射锥瞄准已知球面的理论反射点，适合验证反射方向和偏振。无法验证未知亮斑的发现率。入口面 XMP 的坐标不能当成相机像素 |
| Inverse | 用直径 1 mm 的发光圆片近似点源，在全图寻找局部亮斑，保存光谱辐亮度 XMP | 用于检查亮斑位置、大小和多径。单张辐亮度图不足以反演 DoLP。若裁切，恢复全图坐标时 u 加 632、v 加 432 |

**第 55 灯的独立解析参考**仅在记录候选亮斑后用于核对。灯位为 (−131.4118, 104.1489, 276.6093) mm，预测像素 (1424.184, 805.499)，DoLP 为 0.476902，斜距 315.751 mm，反射点约为 (0.818, 19.608, 74.855) mm。

检查作业状态、非空原生输出、非零有效信号、坐标轴方向和偏振分量。遇到空图或偏差时，依次核对单位、材料、接收方向、光源朝向、网格与光线数。对照第 1、55、100 灯，可将网格由 7 级提高至 8 级，将逆向采样由 16 增至 128 passes。保存两档结果，判断是否收敛。若许可不支持偏振分层，可尝试 `--no-layers`，单独验证是否真的导出了带偏振的接收光线。

### C. 批量逐灯求解与点云恢复

确认单灯有效后继续，检查磁盘余量。已有一部分结果时按缺失灯号补跑。换一个输出目录可保留前一轮数据。

```powershell
$run = Get-Date -Format 'yyyyMMdd_HHmmss'
python speos/targeted.py run --all --attach --port 50098 --out "results/$run/direct100"
python inverse/image_scan.py --first 1 --last 100 --passes 128 --crop --attach --port 50098
```

先在图像中独立寻峰，记录所有候选及无法判断的灯号。对同一高光区域先求和各 Stokes 分量，再算 DoLP。若以两条仿真路线组合观测，注明各自来源并检查路径是否一致。若只有定向 Direct 数据，结论限于已知前反射路径的测距验证。

从原生数据整理 `measurements.csv`，表头为 `id,u_px,v_px,rho`，其中 rho 是 0 到 1 的比例。也可将接收面的偏振光线导出为 14 列文本并按 `LED001.txt` 至 `LED100.txt` 命名。按实际坐标系选 world 或 sensor。根据手中的数据选择下列一种输入。

```powershell
python recover.py --csv measurements.csv --out "results/$run/recovered_csv"
python recover.py --detectors detectors --frame world --out "results/$run/recovered_rays"
```

使用 [Drouet 等，Optics Letters 2014](https://doi.org/10.1364/OL.39.002955) 的高光偏振测距思路。以 v 表示从相机指向高光的单位向量，L 表示已知灯位。用 Fresnel 关系从 DoLP 解出入射角 θ，然后求

$$
a=(L-C)\cdot v,\quad b=\|(L-C)\times v\|,\quad
d=a+b\cot(2\theta),\quad P=C+dv.
$$

默认取低于布儒斯特角的解。弧形组理论入射角为 26.19° 至 39.61°。45° 对照板有 10 个点越过布儒斯特角，需报告分支歧义。真值只能在反演后用于评价。

## 5. 如何判断可行性

上一轮独立计算给出三个对照值。下列结果均未经过 Speos 或实物验证。

- 弧形组 100 个理论前反射点均入画，点集凸包约占投影圆盘 20.08%。凸包内存在空白，不能当作实测表面覆盖率。
- 假设已识别正确高光、DoLP 噪声标准差 0.001、质心每轴标准差 0.1 px，绝对斜距误差中位数约 0.24 mm，P95 约 0.72 mm。
- 单色微偏振阵列示例中，光斑标准差 0.85 px、峰值 8,000 电子、读噪声 2 电子，采用已知光斑模型校正后单帧 P95 约 6.48 mm。优先核查偏振测量的偏差和重复性。

**交付要求**　保留原生 XMP、偏振接收光线、求解日志、灯位表及运行参数。输出逐灯 CSV、PLY 点云、亮斑分布图与误差图，并在项目根目录新增 `RESULTS.md`。按 100 个灯位报告检出数、歧义数、有效点数、缺失原因，以及 0.1 mm 和 1 mm 两档斜距容差下的达标率。将斜距误差和球面径向误差分别报告中位数与 P95。两档容差用于比较，尚未约定最终验收标准。

结论分别交代光路与偏振是否可复现、全图能否独立找到前表面高光、三维测距是否可用。若受阻，写明最后成功的步骤、具体报错和已验证的排查结果。独立计算保存在 `reference/`，原生结果单独存放。不得用真值或合成数据填补缺失的原生结果。
