# 紧凑偏振三维实验包

本目录只维护当前紧凑可控照明偏振三维主线：

1. 同传感器S₀ RGB公开几何基线；
2. S₀/repeat/raw4/Q-U/Q-U＋valid同预算法向表示矩阵；
3. DoFP响应、Stokes协方差和偏振误差传播；
4. 透视法向积分、真实尺度锚和几何指标；
5. P19共享编码器负结果摘要；
6. 换机、数据和完整run迁移清单。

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
  build_device_migration_inventory.py

configs/      当前冻结协议
evidence/     当前紧凑证据、split、环境与迁移清单
tests/        当前26项单元测试
```

## 当前结果

完整数字和边界见：

- `RESULTS.md`
- `P19_MULTITASK_SHARED_ENCODER.md`
- `P20_COMPACT_3D_SOFTWARE_PREPARATION.md`
- `P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md`

核心结果：

- SfPUEL synthetic development三seed：S₀ `24.526°`、repeat `24.499°`、raw4 `22.224°`、Q/U `19.519°`、Q/U＋固定valid `19.631°`；
- Q/U三seed均胜S₀/repeat/raw4；固定解析valid未稳定胜Q/U；
- Metric3D v2与DSINE已在13个同传感器S₀能力样本上跑通，但使用假设FOV，只作能力诊断；
- MoGe v1、MoGe-2 ViT-S/L将同一能力集均值推进到13.572°、14.436°和10.878°；Poppy＋MoGe-2 ViT-L为8.965°，但需约42.73 s逐样例优化，均不得用于选择最终VFM；
- RAW噪声传播与透视log-depth＋尺度锚软件链通过测试；
- 64组冻结抗扰动诊断中Q/U在多数扰动保持最佳，固定valid只在blur＋shift下有小幅收益，仍未形成统一可信度规则；
- P19共享M3减少63.21%常驻参数，但法向和反光稳定负迁移，共享Gate失败。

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
```

## 主张边界

- real1/sync及其他已查看test不再选择表示、预算、checkpoint或valid阈值；
- 当前Metric3D/DSINE内参来自假设FOV，不作度量深度结论；
- Q/U优势目前仅来自合成development，必须由自有RAW重测；
- 固定valid没有额外收益，不声称质量门控成立；
- 扫描仪作为GT时，不声称本方法比扫描仪本身更准确；
- 完整run和原始数据保留SSD，Git只保存当前代码、配置、哈希与紧凑证据。

## 换机

- `DEVICE_MIGRATION_GUIDE.md`
- `configs/device_migration_v1.json`
- `evidence/device_migration_inventory_v1.json`
- `evidence/device_migration_checksums_v1.sha256`
