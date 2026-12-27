# PolyCamera　透明球逐灯偏振测距

**本包包含可供 Ansys Speos 使用的输入、Windows 脚本和一组独立光学计算。** 100 个点源逐灯切换，一次只亮一盏。相机与样件固定。当前独立 Linux 工作区尝试连接本地服务时超时，未连接到你的 Windows 工作站，尚无 Speos 求解器生成的 .speos 或 .xmp 文件。下列数值均为独立计算。Windows 端仍需检查许可、软件版本与数值收敛性。

![不同灯位的像面分布](PolyCamera_100.png)

## 连接已经运行的 SpeosRPC

- **Windows**　将本包完整解压到本地可写目录。已有默认服务时，双击 **CONNECT_055.cmd** 就会连接本机默认 50098 接口并提交第 55 灯的 Direct 任务。无需填写 Ansys 安装目录。已有其他端口时，用 **START.cmd**，选 1 → A → 实际端口。选 8 → A 可只检查连接。任务结束后断开本次客户端连接，保留原服务。
- **WSL 调用 Windows 上的 Speos**　把本包解压到 Windows 盘，在 WSL 中切换至对应目录，如 `cd /mnt/d/PolyCamera100`，执行 `bash START_WSL.sh`。它通过 cmd.exe 使用 Windows 端 Python。Windows 进程和 WSL 中的 Linux 进程默认采用不同的本地传输。请勿为本实验开放外网端口。
- **Windows 只打开了 Speos 桌面窗口**　该窗口不一定提供 RPC。用 **START.cmd** 选 1 → L，在本机另选可用端口启动独立服务。如果有自定义路径，见下方命令。
- **有单独的 Linux SpeosRPC**　仅当求解服务本身与 Python 在同一 Linux 环境运行，且当前 Python 有兼容客户端时，用 `python3 start.py`。在此模式使用 Linux 的本地套接字。
- **已有可用 Python 项目**　当前 Python 有对应 PySpeos 0.10.0 时，可在解压目录直接运行 `python start.py --led55`。使用不同版本时优先保留原环境，启动器会单独创建 .venv。没有客户端的机器第一次需要联网下载依赖。程序不会从这里向外传送实验结果。
- **诊断**　查看 `results/时间戳/run.log`。Windows 服务应当显示 Windows WNUA 和所选端口。Linux UDS 表示运行在 Linux 解释器内。连接测试只验证通道。真正的求解还需 CPU 作业成功、返回非空 XMP 以及检查高光。可参考 [PySpeos 连接已有服务](https://speos.docs.pyansys.com/version/stable/getting_started/existing/index.html) 和 [Microsoft WSL 互操作](https://learn.microsoft.com/en-us/windows/dev-environment/wsl-interop)。

## 先在 Windows 复核 55 号灯

1. 完整解压到可写目录，如 `D:\PolyCamera100`，保留所有子目录。准备 64 位 Python，建议 3.11 或 3.12。双击 **START.cmd**。若当前 Python 没有 0.10.0 版客户端，首次运行会在解压目录建立 .venv 并从 PyPI 安装 ansys-speos-core 0.10.0。此客户端需要本机另有 Speos 求解器与许可。
2. 输入 **1** 检查本机 SpeosRPC 并运行第 55 灯的 Direct 偏振仿真。输入 **3** 单独运行 Inverse 成像。两个实验使用相同的球、相机、灯位，但源的立体角和探测方式不同，不能直接对比亮度。
3. 第 55 灯的独立参考值为像素 **(1424.184, 805.499)**、线偏振度 **0.476902**、相机到反射点的斜距 **315.751 mm**，三维坐标约 **(0.818, 19.608, 74.855) mm**。原图左上角像素中心为 (0,0)，u 向右、v 向下。先检查像面方向、灯号、光斑和偏振度，再加密网格和增加光线检验收敛。这些值不应作为图像寻峰的输入。Direct 的入口面 XMP 不是相机图像，不能从它直接读上述像素位置。
4. 输入 **2** 跑 100 灯 Direct，或输入 **4** 跑 100 张裁切版 Inverse。后者耗时和存储量较大。输入 **5** 仅导出第 55 灯两种 .speos 求解文件，也需要 SpeosRPC。输入 **6** 可离线验证输入。Polarization 图层需要 Speos Premium 或更高许可。输入 **7** 仅取消分层请求，实际可用的偏振光线导出取决于本机许可与版本。
5. Direct 输出在 `results`，Inverse 输出在 `inverse/results`，按时间和灯号分目录。请保留原始 XMP、接收光线和日志。若图像为空、光线不足或 Stokes 分层缺失，应如实记录，不能按有效点计数。

**只有桌面界面时**，按 [Direct 操作说明](speos/README.md) 导入 `sphere.step` 和 `speos/rays/LED055.ray`。按 [Inverse 操作说明](inverse/README.md) 做成像时，可直接导入 `GUI_055.step`，它已包含直径 1 mm 的发光圆片几何。另有 `GUI_100.step`，其中 LED001 至 LED100 均已定位，便于检查布局。STEP 仅包含几何，需要另设材料、源、传感器和仿真。不要在同一工况叠加两套源。手动切换时仅保留本帧的有效源与对应几何，避免未点亮的圆片造成遮挡。

**自定义安装**可在解压目录的 PowerShell 中运行以下命令。如果沿用已有解释器，请将下文的 `.\.venv\Scripts\python.exe` 换成 `python`。将路径替换为本机可信的实际安装位置。默认启动器需要相应版本支持本机 RPC。仅装有 Speos 界面不能保证服务已安装。

```powershell
.\.venv\Scripts\python.exe speos/targeted.py run --ids 55 --out direct55 --rpc "D:\Ansys\v261\Optical Products\SPEOS_RPC\SpeosRPC_Server.exe"
.\.venv\Scripts\python.exe inverse/image_scan.py --first 55 --passes 16 --rpc "D:\Ansys\v261\Optical Products\SPEOS_RPC\SpeosRPC_Server.exe"
```

## 两种仿真各能检验什么

| 实验 | 照明与接收 | 可以检验 | 仍需另行验证 |
| --- | --- | --- | --- |
| Speos Direct | 每盏灯 8,192 条非偏振光线。以理论前反射方向为中心，半锥角 0.04 mrad。接收面 2 × 2 mm | 方向、偏振、材料和坐标系 | 瞄准使用已知球面。无法证明未知物体的高光发现率或多径亮度比 |
| Speos Inverse | 每灯用直径 1 mm 的圆片近似点源，朝向球心。光谱辐亮度传感器 | 在全图寻找亮斑，检查位置、个数、大小与邻近反射 | 这一路只给辐亮度，一张图不足以算出偏振度。圆片尺寸需要做收敛检查 |
| 独立光路计算 | 无穷小入瞳、各向同性理想点源，求前反射和最多 7 次球内反射 | 理论位置、候选路径、Fresnel 偏振、测距敏感度、单色 DoFP 示例 | 解析真值与合成误差模型不能代替原生求解或实拍 |

**收敛建议**　先用第 55 灯、两端的 1 和 100 号灯测试。把 Direct 每灯发射光线数从 8,192 加到 131,072，用两级球面网格复核。Inverse 从 16 加到 128 passes，把发光直径依次取 2、1 和 0.5 mm。记录预设工作距离范围内的所有候选，分别统计未检出、误检和无法消歧的结果。不要用理论真值从候选中挑出最近点再计算误差。用多次独立仿真检验随机误差，不能用离散光线的发射总数代替相机有效电子数。

## 回收三维点

Direct 的带偏振接收光线可用 Speos Ray File Editor 导出为 14 列文本。按灯号命名为 LED001.txt 至 LED100.txt，集中放入 `detectors`，允许缺灯。世界坐标用 world，接收器局部坐标用 sensor。只有接收面输出可以放在这里。发射 .ray 文件没有测量结果。

```powershell
.\.venv\Scripts\python.exe recover.py --detectors detectors --frame world --out measured_run1
```

如果已有独立测量的像素质心与偏振度，可给出四列 CSV，表头为 `id,u_px,v_px,rho`，rho 用 0 到 1 的比例。按同一 ROI 先求 Stokes 分量之和，再算 rho = hypot(ΣS1, ΣS2)/ΣS0。切勿对逐像素偏振度直接求均值。对裁切的逆向图，质心还原到全图时 u 加 632、v 加 432。两路观测须确认对应同一高光。

```powershell
.\.venv\Scripts\python.exe recover.py --csv measurements.csv --out measured_run2
```

程序只用灯位、视线、折射率和偏振度反演，默认低于布儒斯特角。随后才读取真值评分。输出 points.csv、points.ply，报告绝对斜距误差和径向误差。valid 只表示存在正的数值解，不代表路径已识别正确。原 45° 灯板上 10 个前表面解越过布儒斯特角，低角分支会选错。脚本不会用真值替换或补点。

## 独立计算结果

几何沿用原工位。球心 O=(0,0,40) mm，半径 40 mm，实心均匀 PMMA，n=1.49，空气 n=1，表面光滑，无吸收。相机 C=(175,175,287.4874) mm，朝向 O。图像 2448 × 2048，中心平面视场宽 180 mm，等效焦距 4760 px。为隔离反射，本次用 550 nm 非偏振光、暗背景，没有工件台、支架、镜头杂散光、色散或实际 LED 配光。

三块对照灯板的方位角均为 225°，极角从 +Z 量起。板中心距 O 为 290 mm，10 × 10 个点源，行列首尾跨度均 120 mm。弧形组为本轮新增候选，100 个灯位均距 O 为 290 mm。以 OC 为轴，5 个夹角分别为 46°、52°、58°、64°、70°。每条半圆弧由相机上方向左右各展开 90°，包括两端共 20 点。未检查实际安装件干涉。

| 灯位文件 | 布局 | 前表面入射角 | 超过 56.13° | 投影凸包比 | 斜距误差 P95 |
| --- | --- | --- | ---: | ---: | ---: |
| panel45.csv | 45° 板 | 44.1–56.8° | 10 | 1.47% | 13.12 mm |
| lights.csv | 30° 板 | 35.8–48.7° | 0 | 1.54% | 0.69 mm |
| panel14.csv | 14° 板 | 26.9–40.1° | 0 | 1.59% | 0.70 mm |
| arc100.csv | 5 条半圆弧 | 26.2–39.6° | 0 | 20.08% | 0.72 mm |

以上均在已认对前表面光斑的条件下，固定取低角分支。每灯 1,000 次，独立零均值高斯噪声，DoLP 的绝对标准差 0.001、质心每轴 0.1 px。P95 为所有有效结果的绝对斜距误差第 95 百分位。45° 板约 5.01% 的观测超出物理偏振度范围，未计入其 P95，在达标率中按失败处理。凸包比为图像中 100 个测点围成的凸包面积除以球的投影圆盘面积，包含尚未采样的部分。

- 弧形组 100 个前反射解均在画内。不同灯的前反射位置最小间距 25.13 px。同一灯在已计算阶数中，最近其他路径相隔至少 14.51 px，最大单条副路径通量约为前反射的 0.60%。这两个间距的含义不同。30° 板有 10 个灯位的副路径比前反射强，不宜简单取最亮点。
- 弧形组在上述误差条件下，22.59% 的试次达到 0.1 mm，99.04% 达到 1 mm。把 DoLP 标准差降低到 0.0001 且保持定位噪声不变时，P95 约 0.073 mm。若反演折射率从 1.490 改为 1.491，即使没有其他噪声，P95 已约 0.123 mm。0.1 mm 是比较用的误差预算。
- 另做一组单色 DoFP 采样压力测试。用 2 × 2 排列的 0°、45°、135°、90° 检偏器，按像素面积积分高斯光斑。假定最亮像元的期望信号为 8,000 个电子，泊松统计与 2 电子读噪声，无增益误差、背景、截断或量化。每灯重复 100 次。ROI 以已知最强光路居中。光斑 σ=0.85 px 时，单张直接积分的 P95 为 22.46 mm，按已知光斑校正奇偶像素采样后为 6.48 mm，校正并平均 16 张后为 1.63 mm。σ=2 px 时校正后单张为 2.90 mm，16 张均值为 0.72 mm。两档分别调到同一峰值，宽光斑收集的总电子约为窄光斑的 5 倍，改善包含更高曝光的贡献。以上均非实机指标，原装置彩色偏振阵列还含拜耳采样。
- 建议先在固定弧形灯位上确认偏振度偏差、重复性和高光定位，再考虑多灯同时点亮。100 个离散点只能描述局部外表面。球心、半径或球面拟合不得替代单点测距精度。

## 复算与数据字典

```powershell
.\.venv\Scripts\python.exe -m pip install scipy matplotlib
.\.venv\Scripts\python.exe experiment.py
.\.venv\Scripts\python.exe figure.py
```

以上命令重建 reference 和图件，建议在副本中运行。geometry 文件已附，无需为运行 Speos 安装 CadQuery。若需重新生成含灯位的 STEP，可另装 cadquery 2.7.0，运行 make_cad.py。改动灯位后须同步重建对应发射文件，不能沿用旧 .ray。

- `reference/summary.csv` 汇总几何，`noise.csv` 记录噪声和折射率实验，`arc100/detector.csv` 记录微偏振阵列测距实验。P95、med 为绝对误差，径向误差为 |‖P−O‖−R|。
- 各组 `front.csv` 保存归一化四方向强度、真值、低角估计与高角候选。PLY 均用 mm。ideal_low_branch 为无噪声反演，sample_001 为带噪声的一次扫描。dofp、fit 分别表示直接积分和光斑校正。roi 数据为合成裁块期望电子数、左上像素坐标与各像素的偏振器方向。
- `paths.csv` 的 p 表示球内弦段数，p=0 是外表面反射，1 是直接穿透，2 是一次内反射，以此类推到 p=8。x,y,z 是沿相机射线首先遇到的球面点。S0 是按单位辐射强度归一的入口面通量密度，q、t 为归一化 S1、S2，relative_flux 是同灯相对前表面通量。各路径按 Fresnel 能量系数并计入发射立体角到入瞳面积的雅可比。点源极限下未作焦散展宽。
- `optics.py` 在每一阶解球心平面内的角度约束，再由相机反向逐次使用 Snell 定律和反射定律检查是否回到灯位。令 v 为相机指向高光的单位向量，a=(L−C)·v，b=‖(L−C)×v‖。由反射线偏振度求入射角 θ，再计算 d=a+b cot(2θ)，P=C+dv。代码未使用球半径选反演分支。
- `fit_patch.py` 通过各奇偶采样组的条件质心反演亚像素位置，再校正四路能量。随机种子 20261225。独立计算使用 Python 3.12、NumPy 2.3.5、SciPy 1.17.0。相机方向与弧线坐标见 layout.py。

## 参考

[Drouet 等，Optics Letters 39, 2955–2958 (2014)](https://doi.org/10.1364/OL.39.002955) 给出已知灯位下由高光偏振测距的思路和低角假设。本文球面光路、高阶路径、布局和噪声参数为本轮独立计算。另见 [Ansys 本机服务](https://speos.docs.pyansys.com/version/stable/getting_started/launcher/index.html) 与 [Ansys 偏振测量与许可](https://optics.synopsys.com/hc/en-us/articles/51203148914835-Getting-started-with-polarization)。
