# 同视角照明组与单帧形貌恢复：复现说明

打开 [三维重建演示.html](三维重建演示.html) 可直接查看三个展示件的第一交点、RGB模型与DoFP模型的预测表面。可拖动、缩放、切换源状态和模型、导出毫米单位的PLY。该页内嵌点云，不依赖服务器。展示固定种子601、右侧灯、倾角45°、1倍功率，未以参考几何补点或对齐。误差按真值前景计算，画面采用各自的预测前景。散点稀疏或截断属于网络实际输出。

## 数据与任务

- 参数与训练划分：`polar_representation/configs/controlled_dofp_pilot.json`。按形状实例划分，36件训练、6件开发、12件留出、3件展示。台阶、PMMA球、空玻璃杯使用固定的材料族。没有跨材料或跨类别实机验证。
- Windows：Mitsuba 3.9.1，CUDA光谱偏振追迹，D65入射，使用同一姿态、光场与曝光参数生成普通RGB Bayer和交错DoFP。实际传感器响应、色散、读出与散粒噪声未标定。功率在传感器量化前缩放，正交源轴对照匹配透过功率。`../dofp_rgb_control/measurements.json`记录光学结果。`q,u`在低信号和边缘处可能出现插值偏差，未将超界偏振度解释为有效反射量。
- 光学对照612×512、每像素512样本。软件数据192×160、预测96×80；独立形状每像素128样本，展示件来自原光谱场的降采样。模型输入为RGB或CPFA帧与可选的灯态向量；相机方向、灯位、样件均与该组参考几何对齐。真值基于Windows端像素中心第一交点，不把背景或透射图像当作透明物体前表面。单目高度带有已知工位尺度先验。
- WSL2：Python 3.14.4，torch 2.10.0+cu128，transformers 4.57.6。固定ImageNet MiT-B0四层特征，训练双支路、7维灯态调制和像素重排解码器。各模型500步、三随机种子，共51次。网络输入不含工件身份或真值。K=1时前向不读相邻帧。K=4时仅对同一对象同姿态的四个不同灯位的空间特征求均值。每步均读16帧，分组数量不同。见 `training.json` 中的帧序、校验值与运行记录。

## 文件与统计

- `逐对象评价.csv`：U=普通光，P=两种源偏振轴等权，balanced=U与P各占一半；三个种子分别列出。`summary.json`：相同模型跨受控灯态的均值、按类别分层和按对象配对结果。平均高度误差与边界高度误差以mm计，法向平均角误差以度计，IoU无量纲。关闭辅助监督的法向输出不评价。
- `RGB`、`RGB_L`：普通Bayer相机无／有灯态。`J_L`：同一DoFP的强度重复。`raw_L`：方向强度。`qu_L`：归一化分量、线偏振度、有效标记与灯态。`qu_blind`、`qu_shuffle`：隐藏与错配灯态。`qu_add`、`qu_stack`：相加与早期拼接。`qu_noprior`：屏蔽主干特征。`qu_nohead`：关闭法向、边界监督，保留高度和前景。`qu_phys`、`qu_pair`、`qu_full`：分别再加重投影与切向约束、配对监督或两者。`K4_`前缀是静态四帧组。没有将这些配置等同于实物五单元预注册试验。
- `lamp_interventions.json`：固定权重后替换条件，轴角只交换45°和135°；灯位交换左右方位组或倾角组；功率交换0.5和2倍。统计仅包含实际被置换的帧。字段 `mean` 为错配减正确，顺序与 `training.json` 的 `metrics` 一致。另核验单帧批次隔离及保存权重复算。开发集选灯和条件干预均为探索性分析。
- 独立对象数是12，灯态和种子未当作独立对象。`paired` 区间为每类有放回重采样4件、重复10000次的2.5%和97.5%分位数，种子先平均。仅描述这批模拟对象间的变化，不含实机误差或多重比较校正。

## 命令

从仓库根目录运行。模型、光场与中间文件保存在 `cache/`；先导版结果在当前目录。重跑会更新同名实验结果，归档前请保留原始运行快照。

```powershell
# Windows：使用装有 Mitsuba 3.9.1、NumPy、SciPy、Pillow、opencv-python 的 Python 环境
python hardware/simulation/dofp_rgb_control.py --spp 512
python hardware/simulation/export_dofp_groups.py
python polar_representation/scripts/prepare_dofp_backbone.py
# WSL：本次项目虚拟环境。启动训练前确认 torch.cuda.is_available()。
wsl.exe --exec cache/wsl_dofp/bin/python polar_representation/scripts/run_controlled_surface.py --smoke
wsl.exe --exec cache/wsl_dofp/bin/python polar_representation/scripts/run_controlled_surface.py
wsl.exe --exec cache/wsl_dofp/bin/python polar_representation/scripts/audit_controlled_surface.py
# Windows：汇总、图片和离线演示
python demo/pre_unit/controlled_results.py
python demo/pre_unit/draw_ablation.py
python demo/pre_unit/surface_demo.py
python demo/pre_unit/make_pilot_deck.py
```

程序读取的公开模型为 `nvidia/mit-b0`，固定版本和权重SHA-256见配置。光谱场在 `cache/dofp_rgb_control`，帧组与真值在 `cache/dofp_geometry`，网络权重、逐帧评价与展示预测在 `cache/dofp_network`。页面展示不需要这些大文件。
