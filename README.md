# PolyCamera：双模式可控照明偏振计算成像

## 透明物体表面三维重建 · 导师汇报

本轮用稀疏编码照明和偏振相机测量已知折射率的实心透明物体。汇报先介绍单个高光的测距原理，再展示多视角重建结果。

- [最新版汇报 PPT](demo/开题答辩第二回文件/答辩ppt/Dec31.pptx) 共 29 页，第 14 页给出从线偏振度到反射角、斜距及三维坐标的推导。导师汇报目录内另存了 27 页早期稿。
- [开题报告初稿](demo/开题答辩第二回文件/答辩word/开题报告_基于稀疏编码照明的透明物体表面三维重建_初稿.docx) · [研究综述与文献对照](literature/)
- [透明球逐灯测距](RESULTS.md) · [兔子多视角对照](experiments/10_multiview/supplement/above/README.md) · [20 个样件的 14 机位结果](experiments/11_solids/README.md) · [单点测距示例](experiments/11_solids/mechanism.md)
- [PC08 机械设计与尺寸](hardware/cad/PC08/PC08_review.pdf) · [装配模型与零件图](hardware/cad/PC08/) · [LED 灯板逐帧点亮演示](hardware/cad/PC08/led-panel-control.html)

下载仓库后，在浏览器中打开 [三维对照页面](experiments/11_solids/viewer.html)，保留同目录下的 `assets` 文件夹。Speos 原始光线、XMP 和独立 PLY 文件保存在实验工作站。

## 前期双模式平台与共享偏振骨架

> **同一可标定机械平台支持斜向偏振三维与球顶远距去散射，并以共享偏振骨架连接不同任务头。**

本仓库维护以下相互关联、但证据分别验收的内容：

1. **双模式硬件：**模式A在`theta=45 deg, phi=45 deg`固定斜向相机下用电动转台采集八个样件姿态；模式B沿用v6球顶朝外`+Z`快换工位，配长焦镜头、环灯和主动偏振补光执行远距去雾/水下去散射；
2. **光学验证：**在Speos中分别建立近距三维和远距散射场景，检查完整视场遮挡、照度、偏振光路和背向散射；
3. **共享软件骨架：**统一偏振输入与物理信息接口，连接几何或去散射任务头，并比较参数量、显存、速度和同数据集精度；
4. **执行分工：**本机负责机械、光学仿真、标定接口和硬件证据；网络训练与SOTA对比在外部训练设备执行。

机械框架、LED、DoFP单曝光、FiLM、多头和法向积分均不是单独创新。机械合理性、光学有效性和网络性能必须分别用结构验证、Speos/实测光学证据及同预算学习对照支持，不能互相替代。

## 当前范围与版本

- v5和v6保持冻结；v7只替代模式A机械主线，不覆盖旧文件，模式B继续作为未改动的v6参考；
- 600 mm框架实体外径、约680 x 680 mm公共底架和LED有效半径约280 mm作为v6起始约束；
- 彩色偏振相机已选为LUCID `PHX050S-QC`（Sony `IMX250MYR`）；连接器完整订货配置和逐机标定仍待冻结；
- 模式A相机机械工位保持`theta=45 deg, phi=45 deg`固定不动；Zaber `X-RST120AK-DE50`把样件分度到0--315 deg八个45 deg姿态，每个姿态稳定后采集一次DoFP曝光；这不自动等同于全360 deg融合或完整物体重建；
- v7整机验收要求为每个工位`max(abs(measured error)) + U <= 0.05 deg`，`U`为预先声明的扩展测量不确定度；选型依据为DE50公开0.01 deg单向精度，目录指标不替代带负载、夹具的整机验收；
- v7权威CAD为23组件模块化SolidWorks总装，已完成354实体STEP独立回读和48秒组件讲解视频；官方转台几何可追溯，但自制板件、孔系、紧固件和公差仍不是加工发布；
- 模式B机械工位冻结为球顶朝外`+Z`，干式相机/灯通过窗口工作；首轮参考为Kowa `LM50JC10M`，1 m水中光程和3 m雾光程是可校验筛选基线而非实测场景；
- 标准CCS `LDR2-90SW2`环灯不自带偏振片；有效候选`TSPOT4-WHI-9-POL`按2头表征/原型试点加2头可选扩展管理，机械保留四灯位和四通道。解析扫描不证明二灯满足部署要求；首轮外置偏振片载具为空，真实配光、SPD、POL通量、Stokes、扫掠包络和线缆仍须检查；
- 样件直径≤120 mm、高度≤80 mm；
- 首轮程序目标为球体和阶梯，分别比较20% Lambertian塑料与光滑N-BK7；透明目标是探索项，不自动扩展正式三维指标范围；
- 三维输出为法向、真实锚深度、可见表面点云、可信度和边界；远距输出为彩色偏振去雾/水下去散射及物理量；
- 结构光扫描仪只生成离线GT，不进入部署输入；
- v7机械与转台决策见`hardware/cad/polycamera_concept_v7_manifest.json`和`hardware/turntable/README.md`；v6历史计划见`hardware/dual_mode_v6_design_plan.md`，机器可读首轮光学输入仍见`hardware/simulation/speos/optical_baseline_v1.json`。

## 仓库结构

```text
demo/pre_unit/          开题报告、PPT、实验协议、参考文献审计与页面资源
polar_representation/   当前算法、配置、测试、紧凑证据与迁移清单
hardware/               机械CAD、BOM、坐标、灯控固件和标定资料契约
```

大数据、外部模型、checkpoint和完整run不进入Git，统一位于：

```text
/mnt/ssd/polycamera_offline/
```

## 已有软件证据

以下内容保留为论文和外部训练设备的可复现基础，不是本机最近一周的执行重点：

- DSINE、Metric3D v2、MoGe/MoGe-2同传感器S₀能力基线；
- 解析SfP、SfPUEL官方checkpoint与Poppy直接竞争能力线；
- SfPUEL B0 S₀、B1 repeat、B2 raw4、B3 Q/U、B4 Q/U＋valid三seed development矩阵；
- RAW/Stokes协方差及Q/U、DoLP、AoLP噪声传播；
- 彩色DoFP采样/去马赛克、表示抗扰动与风险—覆盖诊断；
- 透视log-depth、官方BiNI、中心射线控制、真实深度锚和断层敏感性扫描；
- P19共享编码器参数收益与负迁移摘要。

状态、数字和边界见：

- `polar_representation/RESULTS.md`
- `polar_representation/P19_MULTITASK_SHARED_ENCODER.md`
- `polar_representation/P20_COMPACT_3D_SOFTWARE_PREPARATION.md`
- `polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md`
- `polar_representation/SHARED_ENCODER_K1_RESULTS.md`
- `polar_representation/SIMULATION_PHYSICS_ABLATION_RESULTS.md`

## 当前网络结构优化

当前软件已加入统一线性偏振输入、单帧/变长照明集合、共享视觉/偏振patch前端、空间保留的集合聚合、四尺度物理引导融合，以及几何/恢复任务头兼容接口。结构与输入契约见`polar_representation/NETWORK_DESIGN.md`。

分支快照记录了18个K=1基础对照和24个受控物理损失run。结果是混合/负结论：共享结构提高两个散射任务的PSNR，但法向、SSIM和执行成本退化；附加物理损失降低probe残差，却没有提高最终任务质量。整合审查随后修复了无效像素对多尺度不确定度的污染，并补齐源码与视觉主干配对审计。由于完整run位于外部SSD且本机未重跑，现有数字保留为提交`ee664daf088ec3efd173bc2a40661e63f96d3aa5`的历史快照，不标记为当前源码已复验。

## 开题材料

- 当前v3完整版：`demo/pre_unit/开题报告_v3_完整版.md`、同名DOCX/PDF
- 原始v3输入：`demo/pre_unit/开题报告_v3.docx`；完整版保留原封面、第一章论述和三个研究方向顺序
- 图表来源与验收：`demo/pre_unit/images/opening_v3/SOURCES.md`、`VALIDATION.md`、`manifest.json`
- 构建说明：`demo/pre_unit/OPENING_REPORT_BUILD.md`；v2工作文件保留本地编辑，远端已发布v2快照由`opening_report_v2_build.json`记录并从Git历史核验
- HTML/PPTX：`demo/pre_unit/index.html`、`demo/pre_unit/单曝光偏振计算成像系统开题汇报.pptx`
- 实验与采集协议：`polar_representation/configs/`、`hardware/coordinate_convention.md`

v3完整版已同步v7模式A、冻结v6模式B和Speos阶段证据。既有v2、HTML/PPTX保留历史表述，当前转台采购与验收以v7机械和采集契约为依据。

## 环境与测试

推荐环境快照：

```text
polar_representation/evidence/p20_software_environment_v1.txt
```

运行完整`unittest`套件：

2026-12-15 Linux CPU核验：105项中104项通过，1项CUDA专用测试跳过。

```bash
export PYTHONPATH=$PWD/polar_representation/src
/mnt/ssd/polycamera_offline/envs/polrep/bin/python \
  -m unittest discover -s polar_representation/tests -p 'test_*.py'
```

## 换机与数据

- 人工指南：`polar_representation/DEVICE_MIGRATION_GUIDE.md`
- 机器清单：`polar_representation/configs/device_migration_v1.json`
- 实测体积：`polar_representation/evidence/device_migration_inventory_v1.json`
- 关键校验：`polar_representation/evidence/device_migration_checksums_v1.sha256`

当前SSD约311 GB；新设备便携必需集约48.0 GiB，连同即用附加集约87.6 GiB。旧SSD保留为冷归档，不清理原始数据和完整run。

## 数据与主张边界

- 已查看test不得继续选择表示、灯位、checkpoint或阈值；
- SfPUEL real1/sync上的公开RGB结果只作能力诊断；
- Metric3D/DSINE当前使用假设FOV，不作度量深度结论；
- 扫描网格作为GT时，不声称本方法比扫描仪本身更准确；
- `synthetic raw3`、`B2d derived-polarization`和measured raw4严格分开；
- 外部run摘要必须同时匹配配置、完整源码清单和配对骨干审计，历史快照不自动代表当前源码复验；
- 论文结果、本地复现、已有P19证据和拟执行实验严格分层。
