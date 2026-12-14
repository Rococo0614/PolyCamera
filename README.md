# PolyCamera：双模式可控照明偏振计算成像

## 当前协同主线

> **同一可标定机械平台支持斜向偏振三维与球顶远距去散射，并以共享偏振骨架连接不同任务头。**

本仓库维护以下相互关联、但证据分别验收的内容：

1. **双模式硬件：**同一台快换相机在`theta=45 deg, phi=45 deg`固定斜向工位执行偏振三维，在球顶朝外`+Z`工位配长焦镜头、环灯和主动偏振补光执行远距去雾/水下去散射；
2. **光学验证：**在Speos中分别建立近距三维和远距散射场景，检查完整视场遮挡、照度、偏振光路和背向散射；
3. **共享软件骨架：**统一偏振输入与物理信息接口，连接几何或去散射任务头，并比较参数量、显存、速度和同数据集精度；
4. **执行分工：**本机负责机械、光学仿真、标定接口和硬件证据；网络训练与SOTA对比在外部训练设备执行。

机械框架、LED、DoFP单曝光、FiLM、多头和法向积分均不是单独创新。机械合理性、光学有效性和网络性能必须分别用结构验证、Speos/实测光学证据及同预算学习对照支持，不能互相替代。

## 当前范围与版本

- v5保留为已完成CAD几何、OEM装配和包络检查的球顶固定相机概念基线；v6双模式机械概念已按独立文件名完成两态CAD、OEM装配、零组件干涉和STEP回读，不覆盖v5；
- 600 mm框架实体外径、约680 x 680 mm公共底架和LED有效半径约280 mm作为v6起始约束；
- 模式A机械工位冻结为从球顶`+Z`量起的`theta=45 deg, phi=45 deg`单固定座；当前12 mm镜头只作机械包络；
- 模式B机械工位冻结为球顶朝外`+Z`，干式相机/灯通过窗口工作；1 m水中光程、3 m雾光程和50 mm镜头均为待G0确认的占位值；
- 近轴环灯与四个斜照灯均需检查真实配光、源偏振片、扫掠包络和线缆；
- 样件直径≤120 mm、高度≤80 mm；
- 不透明塑料、陶瓷和涂层树脂；
- 三维输出为法向、真实锚深度、可见表面点云、可信度和边界；远距输出为灰度去雾/水下去散射及物理量；
- 结构光扫描仪只生成离线GT，不进入部署输入；
- 详细硬件要求和最近一周计划见`hardware/dual_mode_v6_design_plan.md`。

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

## 当前网络结构优化

统一输入、双流偏振物理融合与 K=1 独立任务结果见：

- `polar_representation/NETWORK_DESIGN.md`
- `polar_representation/SHARED_ENCODER_K1_RESULTS.md`
- `polar_representation/SIMULATION_PHYSICS_ABLATION_RESULTS.md`
- `polar_representation/src/polrep/polar_input.py`
- `polar_representation/src/polrep/polar_set.py`
- `polar_representation/src/polrep/polar_encoder.py`
- `polar_representation/src/polrep/polar_constraints.py`

同一观测接口支持单色/RGB、标定Stokes和缺失偏振；空间固定-query注意力将单帧/变长照明帧集合接入同一双流编码器，并编码方向、实测强度、近场位置及未知状态。每帧保留自己的Stokes重投影，输出原有四尺度特征；一帧内同时亮多盏灯不会被伪装成多帧。99项测试、CPU/CUDA五帧结构smoke及18个独立K=1基础run已完成。基础对照中新编码器的UMPD/Cityscapes PSNR平均增加0.688/0.033 dB，但法向MAE增加0.301°、两个散射任务SSIM下降，当前同步延迟约三倍。

新增的**24个受控仿真物理损失run已完成并通过统一审计**，保持同一encoder和原64宽头，逐层开启测量重投影、局部噪声权重及可积性/散射形成项。全部损失降低了probe残差，但相对task-only的法向MAE增加6.330°、去雾PSNR下降0.428 dB，均0/3 seed改善；散射clear PSNR提高5.453 dB，degraded SSIM和形成残差仍退化。固定800步结果方向一致。该oracle-noise、已配准raw4仿真完成软件闭环，物理损失质量Gate未通过；最终数字、证据和实拍接续计划见上述结果文档。

## 开题材料

- 报告源文件：`demo/pre_unit/紧凑偏振三维开题报告-v1.md`
- 报告DOCX/PDF：`demo/pre_unit/紧凑偏振三维开题报告-v1.docx`、`demo/pre_unit/紧凑偏振三维开题报告-v1.pdf`
- HTML/PPTX：`demo/pre_unit/index.html`、`demo/pre_unit/单曝光偏振计算成像系统开题汇报.pptx`
- 实验协议：`demo/pre_unit/紧凑偏振三维实验协议-v1.*`

## 环境与测试

推荐环境快照：

```text
polar_representation/evidence/p20_software_environment_v1.txt
```

运行全部单元测试：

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
- 论文结果、本地复现、已有P19证据和拟执行实验严格分层。
