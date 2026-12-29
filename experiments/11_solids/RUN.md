# 实验 11 的复核方法

从 [本轮结果](README.md) 进入。实验输出保存在本目录。旧的单灯球面、单视角和转姿兔子实验没有改写。运行时以本目录为工作目录，沿用项目的两个 Python 环境。复查已有成果不必再启动 Speos。

## 使用已存结果

1. 直接打开 [viewer.html](viewer.html)，无需服务器。页面按需读取本地 assets 目录。主视图按“水平 12、加斜上、再加正上方”的顺序累积。左图可点击高光，中图可反查最近三角顶点或所点网格对应的高光。中图的面片模式只画实际三角形。网格误差模式包含尚未连成三角形的孤立点。右图是参考面采样点。空间旋转和缩放只影响显示。
2. [spot.html](spot.html) 展示一个真实仿真高光及其两个可行灯号。扰动滑块只改演示中的局部代入，不改原始测量或评分。计算过程、RGB 先验在旧实验中的位置和反例见 [mechanism.md](mechanism.md)。
3. 每件数据放在 results/场景键 下。键名见 [summary.csv](summary.csv) 首列。高光表的 view 从 0 开始，frame 和 lamp 从 1 开始，lamp 跨整套 300 个灯全局编号。range_mm 是相机中心到光斑的斜距，axial_mm 是沿当前光轴的投影，x、y、z 是统一参考系中的坐标。range_error_mm 带符号，正值表示比 GT 首交距离远。angle_only_lamp 表示通过共面和屏幕后方检验、角度残差最小的灯号。角度候选数在屏幕后方检验之前计数。
4. [evidence.csv](evidence.csv) 中的 source 相对于项目 experiments 目录。每帧的 Stokes 图、接收记录及求解报告分别在 source 下 camera/LEDnnn 的 Entrance.xmp、Entrance.ray 和 FrontCheck.html。输入为 input1 下的同号文件。未发射时保留 .empty 标记。原生 XMP 遵循原实验归档位置，读取时不改写。逐帧总数见 [jobs.csv](jobs.csv)，按机位的筛点进度和缺失原因见 [views.csv](views.csv)。
5. 每个样件每个机位的连通区、假设及种子复核结果在 jobs/场景键_p机位/points/原生目录名 内，分别为 blobs.csv、hypotheses.csv 和 selected.csv。这三个表的帧和灯号从 0 开始。points/场景键_p机位/optical.npz 保存去重后候选 a、跨帧复核前后的 prelim 和 ok、支持数、深度和网格。面片索引按原始网格遍历次序保存，不在机位间连三角形。
6. results 下逐件 raw.npz 的 xyz、view 为保留的高光位置和机位号，patch、pview、tri 为原始面片。winners.npz 的 index 是每个网格点对应的高光行下标，从 0 开始，dist 是像素距离，uses 是每个高光成为中位数取值来源的次数。slant.npz 的 accepted 和 supported_grid 分别为上述两组带符号的斜距误差。evaluation.npz 的 p、gtmask、gaps 分别为 GT 采样点、评分范围和三种视角组合的覆盖缺口。
7. propagation.npz 的 grid 按视角堆叠两个分支的网格并集，列为最小方向残差分支的支持掩膜、原分支支持掩膜、两分支斜距误差和 GT 命中标记。sensitivity 四列依次为 u 加 0.1 px、v 加 0.1 px、DoLP 加 0.001 与减 0.001 后的绝对距离变化，单位 mm。

## 复现与校验

在项目根目录的 PowerShell 中进入实验 11。系统 Python 用于生成输入、读图、重建、渲染和评分，Speos Direct 沿用项目专用虚拟环境。C# 小程序只用于计算最近点到三角形的欧氏距离。自检会复算转姿兔子的 2,000 个参考点，并与另一实现核对。

~~~powershell
Set-Location -LiteralPath experiments/11_solids
$env:OPENBLAS_NUM_THREADS='1'
$env:OMP_NUM_THREADS='2'
& 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe' /nologo /optimize+ /out:SurfaceDistance.exe SurfaceDistance.cs
python metric11.py
~~~

[batch.py](batch.py) 保留实验 07 和 08 所有主场景的首个姿态，以及 10 中转姿兔子的 13 个补充姿态，新增另外 247 个姿态。姿态索引 0 到 11 的方位角依次为 0° 到 330°，索引 12 和 13 的仰角为 45°、90°。生成器利用正交变换把同一物体旋转到标称姿态，成像后再按逆变换统一坐标。转姿兔子与此前存档逐项核对。以下命令会跳过相应的完整结果。如果只复查整批已有输出，可以从更下方的独立检查命令开始。

~~~powershell
python -u batch.py emit 0 1
& '..\..\.venv-speos261\Scripts\python.exe' -u batch.py solve 0 1
python -u decode11.py
python -u evaluate11.py
python -u trace_effect.py
python -u winner11.py
python -u controls11.py 0 1
python -u verify11.py
~~~

运行记录中，发射输入按 2 组生成，原生求解按 4 组分开执行，对照重放分 2 组。参数 i 和 n 表示任务序列从下标 i 开始、每次下标加 n。每组只处理自己的机位。原生任务独立启动本地求解实例。decode、evaluate、trace_effect、winner、controls、verify 可以按前序成果到达次序处理。首轮汇总在写 JSON 时遇到 NumPy 整数的序列化问题，已在 [evaluate11.py](evaluate11.py) 修复，成功重跑日志为 summary.log。该问题没有影响原生文件或解码。现有阶段文件均保留，命令默认只处理缺少输出的阶段。

独立检查会读取已有全部测量、面片、摘要和原生文件，以下命令不会再求解光路。使用最后一组命令可从数据重新导出报告与图。

~~~powershell
python -c "from verify11 import *; [check_case(s) for s in ORDER]; summarize()"
python example.py
python spot_region.py
python build_spot.py
python plate_audit.py
python diagnostic11.py
python figures11.py
python pack11.py --force
python report11.py
node test_spot.js
node test_viewer.js
~~~

[几何评分](evaluate11.py) 先保存并计算解码与 PLY 的摘要，随后才读取 GT 首交和表面距离。[对照重放](controls11.py) 的每个分支先独立生成全套机位输出，然后调用同一套表面距离定义。original 重放严格核对相同的 GT 采样点到面片距离，并核对面积加权平均、P95、覆盖和面片达标率。结果中某一位小数的变化不代表通过了显著性检验。
