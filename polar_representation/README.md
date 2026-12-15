# 紧凑偏振三维实验包

本目录维护紧凑可控照明偏振三维及跨任务共享偏振骨架：

1. 同传感器S₀ RGB公开几何基线；
2. S₀/repeat/raw4/Q-U/Q-U＋valid同预算法向表示矩阵；
3. DoFP响应、Stokes协方差和偏振误差传播；
4. 透视法向积分、真实尺度锚和几何指标；
5. P19共享编码器负结果摘要；
6. 换机、数据和完整run迁移清单。
7. 统一线性偏振输入、空间保留的变长照明帧集合、双流物理引导融合，以及几何/去散射头的共享接口。
8. SfPUEL、UMPD、Cityscapes 的独立 K=1 同预算三 seed 编码器对照。
9. 已知相机型面与线性偏振散射的24组物理损失配对消融、质量/残差统一审计及实拍接续计划。

新增网络结构详见[`NETWORK_DESIGN.md`](NETWORK_DESIGN.md)。共享patch embedding与固定query沿帧集合聚合，方向/强度/位置使用显式已知mask；单帧与多帧接同一MiT，物理probe逐帧重投影，既有头接口保持四尺度tuple。源分支记录99项测试、CPU 128/CUDA 512五帧结构smoke、六个现存数据端到端smoke及18个基础K=1 run。基础结构对照的散射PSNR提高，但法向、SSIM与执行成本存在退化，见[`SHARED_ENCODER_K1_RESULTS.md`](SHARED_ENCODER_K1_RESULTS.md)。

受控仿真的八种三步CUDA smoke与24个正式物理损失run也已完成。额外损失降低probe残差，全部损失相对task-only仍使法向MAE增加6.330°、去雾PSNR下降0.428 dB，均0/3 seed改善；clear保真提高，degraded SSIM与形成残差退化。整合后已修复无效像素多尺度不确定度池化并收紧源码/骨干审计，旧18/24-run摘要因此保留为`ee664da`历史快照，而非当前源码复验结果。细节见[`SIMULATION_PHYSICS_ABLATION_RESULTS.md`](SIMULATION_PHYSICS_ABLATION_RESULTS.md)。

2026-12-15整合后Linux CPU完整套件共105项：104项通过，1项CUDA专用测试跳过。

大数据、外部仓库、权重、checkpoint和逐样本完整输出位于：

```text
/mnt/ssd/polycamera_offline/
```

## 结构

```text
src/polrep/
  physics.py       理想线偏振分析与Stokes基础
  measurement.py   非理想响应、WLS Stokes、协方差与传感器噪声
  geometry.py      法向/深度指标、透视积分、尺度锚与对齐
  pilot.py         MiT-B0同预算S₀/raw4/Q-U表示与轻量adapter
  polar_input.py   跨任务单色/RGB、Stokes、缺失观测与协方差契约
  polar_set.py     变长照明帧/灯列表、Fourier元数据与空间集合注意力
  polar_encoder.py 双流交互、合法Stokes瓶颈与物理引导融合
  polar_constraints.py 通用测量闭环及几何/去散射物理约束
  calibrated_simulation.py 已知型面、线性散射与校准raw4传感器模拟
  physics_regularization.py 配对测量权重、透视可积性与最终恢复形成损失
  dehaze_synthetic.py 历史Cityscapes确定性synthetic raw3生成器

scripts/
  audit_sfpuel_training.py
  freeze_sfpuel_training_split.py
  run_sfpuel_attribution.py
  summarize_sfpuel_geometry_representation.py
  prepare_rgb_geometry_baseline_inputs.py
  run_dsine_baseline.py
  run_metric3d_baseline.py
  run_measurement_uncertainty_sweep.py
  run_normal_integration_sweep.py
  run_normal_integration_supplement.py
  run_generic_central_official_smoke.py
  run_color_dofp_sampling_sweep.py
  run_analytic_sfp_baseline.py
  run_moge_baseline.py
  run_sfpuel_corruption_robustness.py
  summarize_public_polar_capability.py
  summarize_supplementary_software.py
  run_frozen_transfer_harness_smoke.py
  run_near_field_light_coverage.py
  run_shared_encoder_smoke.py
  run_shared_encoder_k1.py
  summarize_shared_encoder_k1.py
  run_simulation_physics_ablation.py
  summarize_simulation_physics_ablation.py
  build_device_migration_inventory.py

configs/      当前冻结协议
evidence/     当前紧凑证据、split、环境与迁移清单
tests/        测量、几何、表示、共享网络与冻结接口单元测试
```

## 当前结果

完整数字和边界见：

- `RESULTS.md`
- `P19_MULTITASK_SHARED_ENCODER.md`
- `P20_COMPACT_3D_SOFTWARE_PREPARATION.md`
- `P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md`
- `SHARED_ENCODER_K1_RESULTS.md`
- `SIMULATION_PHYSICS_ABLATION_RESULTS.md`

核心结果：

- SfPUEL synthetic development三seed：S₀ `24.526°`、repeat `24.499°`、raw4 `22.224°`、Q/U `19.519°`、Q/U＋固定valid `19.631°`；
- Q/U三seed均胜S₀/repeat/raw4；固定解析valid未稳定胜Q/U；
- Metric3D v2与DSINE已在13个同传感器S₀能力样本上跑通，但使用假设FOV，只作能力诊断；
- MoGe v1、MoGe-2 ViT-S/L将同一能力集均值推进到13.572°、14.436°和10.878°；Poppy＋MoGe-2 ViT-L为8.965°，但需约42.73 s逐样例优化，均不得用于选择最终VFM；
- RAW噪声传播与透视log-depth＋尺度锚软件链通过测试；
- 64组冻结抗扰动诊断中Q/U在多数扰动保持最佳，固定valid只在blur＋shift下有小幅收益，仍未形成统一可信度规则；
- P19共享M3减少63.21%常驻参数，但法向和反光稳定负迁移，共享Gate失败。
- 新K=1独立对照：法向MAE `19.518°→19.819°`、UMPD PSNR `19.480→20.168 dB`、Cityscapes PSNR `22.790→22.823 dB`；两个散射任务的平均SSIM下降，当前同步延迟约三倍。
- 新受控仿真：task-only/全部物理损失的法向MAE `20.623°/26.953°`，去雾PSNR `21.414/20.986 dB`；probe残差降低未转化为质量增量，软件闭环通过、附加损失质量Gate未通过。
- real1/sync历史公开测试差值的紧凑归档为`evidence/sfpuel_historical_public_attribution_v1.json`；它只作溯源，不再用于任何选择。

## 环境

```bash
export PYTHONPATH=$PWD/polar_representation/src
PY=/mnt/ssd/polycamera_offline/envs/polrep/bin/python
$PY -m unittest discover -s polar_representation/tests -p 'test_*.py'
```

精确环境：`evidence/p20_software_environment_v1.txt`。

## 当前命令

```bash
# RAW/Stokes不确定度
$PY polar_representation/scripts/run_measurement_uncertainty_sweep.py \
  --output polar_representation/evidence/measurement_uncertainty_sweep_v1.json

# 透视法向积分
$PY polar_representation/scripts/run_normal_integration_sweep.py \
  --output polar_representation/evidence/normal_integration_synthetic_sweep_v1.json

# 聚合B0--B4表示矩阵
$PY polar_representation/scripts/summarize_sfpuel_geometry_representation.py \
  --existing-root /mnt/ssd/polycamera_offline/runs/sfpuel_attribution_calibration_v2 \
  --new-root /mnt/ssd/polycamera_offline/runs/sfpuel_geometry_representation_v1 \
  --output polar_representation/evidence/sfpuel_geometry_representation_summary_v1.json

# 未训练共享编码器：单色/RGB、五帧聚合、逐帧物理与完整冻结
$PY polar_representation/scripts/run_shared_encoder_smoke.py \
  --device cpu --size 128 --frames 5
$PY polar_representation/scripts/run_shared_encoder_smoke.py \
  --device cuda --size 512 --frames 5

# 现存数据K=1冻结审计、独立端到端smoke与18个正式配对run
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
$PY polar_representation/scripts/run_shared_encoder_k1.py --task all --audit-only
$PY polar_representation/scripts/run_shared_encoder_k1.py --task all --mode all --smoke-steps 3
$PY polar_representation/scripts/run_shared_encoder_k1.py --task all --mode all
$PY polar_representation/scripts/summarize_shared_encoder_k1.py \
  --task all --output polar_representation/evidence/shared_encoder_k1_summary_v1.json

# 独立受控仿真：冻结审计、八种smoke与24个正式物理损失run
$PY polar_representation/scripts/run_simulation_physics_ablation.py --task all --audit-only
$PY polar_representation/scripts/run_simulation_physics_ablation.py --task all --mode all --smoke-steps 3
$PY polar_representation/scripts/run_simulation_physics_ablation.py --task all --mode all
$PY polar_representation/scripts/summarize_simulation_physics_ablation.py \
  --task all --output polar_representation/evidence/simulation_physics_ablation_summary_v1.json
```

## 主张边界

- real1/sync及其他已查看test不再选择表示、预算、checkpoint或valid阈值；
- 当前Metric3D/DSINE内参来自假设FOV，不作度量深度结论；
- Q/U优势目前仅来自合成development，必须由自有RAW重测；
- 固定valid没有额外收益，不声称质量门控成立；
- 受控仿真为oracle-noise、已配准raw4，未含实际DoFP采样/去马赛克或近场LED；物理残差和最终质量共同决定收益，旧raw3/UMPD结果不与新仿真直接相减；
- K=1配置中的绝对SSD/模型路径属于原运行溯源；换机后应复制协议并产生新配置哈希，不能修改旧协议后沿用旧摘要；
- 18/24-run紧凑摘要记录原提交数值；当前源码只有在外部完整run重新通过更严格哈希与配对审计后才能标记为复验；
- 扫描仪作为GT时，不声称本方法比扫描仪本身更准确；
- 完整run和原始数据保留SSD，Git只保存当前代码、配置、哈希与紧凑证据。

## 换机

- `DEVICE_MIGRATION_GUIDE.md`
- `configs/device_migration_v1.json`
- `evidence/device_migration_inventory_v1.json`
- `evidence/device_migration_checksums_v1.sha256`
