# polar_representation

共享偏振表示新主线的P0--P13前置实验与轻量源任务pilot实验包。当前已完成数据冻结、
RAW/processed测量链、无学习与官方基线、物理一致性、解析仿真、质量风险、MiT-B0归因、
DINOv3关键组、同预算一致性正则、raw4/周期表示test、原生尺寸时延和ZJU七组冻结迁移。
结果不把仿真或公开数据表述为自有相机结果，也不把源任务增量或约0.3 pp下游均值趋势表述为
跨任务共享已经成立。完整结果与停止判断见[`RESULTS.md`](RESULTS.md)。换机所需的代码、数据、权重、
run、环境与自采硬件资料分层清单见[`DEVICE_MIGRATION_GUIDE.md`](DEVICE_MIGRATION_GUIDE.md)，机器可读
体积清单见[`evidence/device_migration_inventory_v1.json`](evidence/device_migration_inventory_v1.json)。

相关物理、反光分离、偏振恢复和跨任务论文分层见 `LITERATURE.md`。
通用预训练模型的偏振能力、2026 年直接竞争工作、底座选型与公平评测方案见
[`FOUNDATION_MODELS.md`](FOUNDATION_MODELS.md)（文献调研，不是本项目训练结果）。
后续反光恢复、玻璃分割、水下恢复、偏振去雾和表面法向的统一B0--B5协议、论文内RGB-P增量、
数据状态与同设备时延计划见[`MULTITASK_BENCHMARK.md`](MULTITASK_BENCHMARK.md)，机器可读冻结配置为
[`configs/multitask_benchmark_v1.json`](configs/multitask_benchmark_v1.json)。

## 环境

根分区空间不足，数据、缓存、临时文件和完整运行结果均放：

```text
/mnt/ssd/polycamera_offline/
```

运行时使用：

```bash
export PYTHONPATH=/home/jiangrui/PolyCamera/polar_representation/src
PY=/mnt/ssd/polycamera_offline/envs/industrial-reading/bin/python
PY_ML=/mnt/ssd/polycamera_offline/envs/polrep/bin/python
```

## P0：冻结 release 与场景 split

```bash
$PY polar_representation/scripts/freeze_polargb_release.py \
  --metadata /mnt/ssd/polycamera_offline/cache/polargb/hf_dataset_metadata.json \
  --summary polar_representation/evidence/polargb_release_v1.json \
  --manifest /mnt/ssd/polycamera_offline/manifests/polargb_processed_v1.tsv.gz \
  --split polar_representation/evidence/polargb_scene_split_v1.json
```

完整 processed release 下载并逐文件校验：

```bash
$PY polar_representation/scripts/download_polargb.py \
  --metadata /mnt/ssd/polycamera_offline/cache/polargb/hf_dataset_metadata.json \
  --root /mnt/ssd/polycamera_offline/datasets/polargb \
  --workers 12 --verify-existing
```

下载结束后，使用独立进程再次执行冻结清单哈希与全像素 PNG 解码：

```bash
$PY polar_representation/scripts/verify_polargb_local.py \
  --metadata /mnt/ssd/polycamera_offline/cache/polargb/hf_dataset_metadata.json \
  --root /mnt/ssd/polycamera_offline/datasets/polargb \
  --output polar_representation/evidence/polargb_local_integrity_v1.json \
  --workers 8
```

## P1：无学习基线

需要完整 train/test：

```bash
$PY polar_representation/scripts/run_polargb_baselines.py \
  --metadata /mnt/ssd/polycamera_offline/cache/polargb/hf_dataset_metadata.json \
  --root /mnt/ssd/polycamera_offline/datasets/polargb \
  --split polar_representation/evidence/polargb_scene_split_v1.json \
  --output polar_representation/evidence/polargb_no_learning_baselines_v1.json
```

固定方向选择和颜色 affine 只使用 fit 场景；release test 只用于最终汇总。

## P2：辐射/偏振一致性

```bash
$PY polar_representation/scripts/audit_polargb_physics.py \
  --metadata /mnt/ssd/polycamera_offline/cache/polargb/hf_dataset_metadata.json \
  --root /mnt/ssd/polycamera_offline/datasets/polargb \
  --subset test --side input \
  --output polar_representation/evidence/polargb_test_physics_audit_v1.json
```

## P3：解析前向仿真

```bash
$PY polar_representation/scripts/run_forward_simulation.py \
  --output polar_representation/evidence/p3_forward_simulation_v2.json \
  --image-dir polar_representation/evidence/images/p3_v2
```

## 测试

```bash
$PY_ML -m unittest discover -s polar_representation/tests
```

## P4--P12：RAW、质量、归因、正则、表示与计算开销

约1 GB的RAW test已经完成完整性、2×2方向排列和processed关系审计。后续轻量网络实验的冻结
配置、聚合结果与停止规则分别位于`configs/`、`scripts/aggregate_*.py`和`evidence/`。关键证据：

- `evidence/polargb_raw_test_input_audit_v2.json`
- `evidence/polargb_split_quality_summary_v1.json`
- `evidence/polarfree_official_test_v1.json`
- `evidence/polarfree_official_clean_preservation_v1.json`
- `evidence/robustsirr_official_test_native_crop16_v1.json`
- `evidence/polargb_quality_risk_no_learning_summary_v1.json`
- `evidence/polargb_mit_b0_v4_validation_summary_v1.json`
- `evidence/polargb_mit_b0_v4_test_v1.json`
- `evidence/polargb_dinov3_convnext_tiny_v1_validation_summary.json`
- `evidence/polargb_mit_b0_regularizer_v1_validation_summary.json`
- `evidence/polargb_mit_b0_representation_test_summary_v1.json`
- `evidence/polargb_mit_b0_raw4_native_latency_summary_v1.json`
- `evidence/zju_raw4_file_frontend_latency_summary_v1.json`
- `evidence/zju_frozen_transfer_summary_v1.json`
- `evidence/p0_p13_evidence_index_v1.json`

raw4、Q/U和周期表示test只聚合validation已冻结checkpoint：

```bash
$PY_ML polar_representation/scripts/summarize_mit_representation_test.py \
  --input polar_representation/evidence/polargb_mit_b0_v4_test_v1.json \
  --input polar_representation/evidence/polargb_mit_b0_representation_test_v1.json \
  --output polar_representation/evidence/polargb_mit_b0_representation_test_summary_v1.json
```

原生尺寸CUDA复测的三轮证据由`benchmark_feature_head.py`生成，再由
`aggregate_latency_benchmarks.py`聚合。它不包含相机采集和文件I/O，不能作为端到端实时结论。
实际四文件归档诊断由`benchmark_file_frontend.py`与`aggregate_file_frontend_benchmarks.py`
生成；它包含Pillow解码和pageable搬运，但仍不是相机SDK或生产零拷贝链。

## P13：ZJU完整编码器冻结迁移pilot

先冻结训练集内部的采集日期留出：

```bash
$PY_ML polar_representation/scripts/freeze_zju_transfer_split.py \
  --manifest /mnt/ssd/polycamera_offline/manifests/zju_rgb_p_samples_canonical_v1.tsv.gz \
  --development-date 20200609 \
  --output polar_representation/evidence/zju_rgb_p_transfer_split_v1.json
```

七组编码器使用同一181,129参数任务头、600步和三seed；完整编码器始终冻结。官方50张
validation只在日期留出dev选定任务头checkpoint后评一次：

```bash
$PY_ML polar_representation/scripts/run_zju_transfer_matrix.py \
  --source-root /mnt/ssd/polycamera_offline/runs/polrep_mit_b0_v4 \
  --manifest /mnt/ssd/polycamera_offline/manifests/zju_rgb_p_samples_canonical_v1.tsv.gz \
  --root /mnt/ssd/polycamera_offline/datasets/zju_rgb_p \
  --output-root /mnt/ssd/polycamera_offline/runs/zju_frozen_transfer_v1 \
  --mode C0_s0 --mode C1_repeat --mode C5_qu --mode C6_raw4 --mode C7_dolp_cossin \
  --random-adapter-mode C6_raw4 --no-adapter-mode C0_s0 --steps 600
```

聚合并核对冻结config与split：

```bash
$PY_ML polar_representation/scripts/aggregate_zju_transfer.py \
  --run-root /mnt/ssd/polycamera_offline/runs/zju_frozen_transfer_v1 \
  --reference-mode C6_raw4 \
  --config polar_representation/configs/zju_frozen_transfer_v1.json \
  --split-evidence polar_representation/evidence/zju_rgb_p_transfer_split_v1.json \
  --output polar_representation/evidence/zju_frozen_transfer_summary_v1.json
```

raw4平均比原始ImageNet E高`0.332 pp`，但只在2/3 seed为正，也未在3/3 seed胜过随机adapter，
严格迁移Gate未通过。ZJU没有公开独立test split，且21/21个头都在600步预算边界被选择；不得用
已查看的官方validation继续调参后重报同一split。

## P20：紧凑偏振三维软件前置

用户采购相机/标准件/扫描仪并绘制机械结构期间，软件侧固定推进RGB几何基线、偏振表示、法向积分和
RAW不确定度。完整状态与边界见[`P20_COMPACT_3D_SOFTWARE_PREPARATION.md`](P20_COMPACT_3D_SOFTWARE_PREPARATION.md)。

```bash
# 同传感器S0输入契约（公开SfPUEL只作能力诊断）
$PY_ML polar_representation/scripts/prepare_rgb_geometry_baseline_inputs.py \
  --data-root /mnt/ssd/polycamera_offline/datasets/sfpuel/test_data \
  --output-root /mnt/ssd/polycamera_offline/cache/geometry_baseline_inputs/sfpuel_v1 \
  --subsets real1 sync

# RAW/Stokes不确定度和法向积分合成扫描
PYTHONPATH=polar_representation/src $PY_ML \
  polar_representation/scripts/run_measurement_uncertainty_sweep.py \
  --output polar_representation/evidence/measurement_uncertainty_sweep_v1.json
PYTHONPATH=polar_representation/src $PY_ML \
  polar_representation/scripts/run_normal_integration_sweep.py \
  --output polar_representation/evidence/normal_integration_synthetic_sweep_v1.json

# SfPUEL合成development的Q/U与Q/U+valid表示；real1/sync保持关闭
PYTHONPATH=polar_representation/src $PY_ML \
  polar_representation/scripts/summarize_sfpuel_geometry_representation.py \
  --existing-root /mnt/ssd/polycamera_offline/runs/sfpuel_attribution_calibration_v2 \
  --new-root /mnt/ssd/polycamera_offline/runs/sfpuel_geometry_representation_v1 \
  --output polar_representation/evidence/sfpuel_geometry_representation_summary_v1.json
```

外部DSINE、Metric3D和MoGe仓库/权重只保存在SSD；Git保存冻结revision、统一输入/输出契约和紧凑证据。

## P15：玻璃反光恢复能力与输入归因

完整协议、表格、失败边界和设备条件见[`P15_REFLECTION_BENCHMARK.md`](P15_REFLECTION_BENCHMARK.md)。
能力线分别保留官方native、共同384×480和论文报告协议；不同协议不直接排名。关键证据：

- `evidence/dirs_polarized_official_test_384_v1.json`
- `evidence/dirs_polarized_official_test_384_bilinear_common_v1.json`
- `evidence/polarfree_common_384_v1.json`
- `evidence/reflection_capability_bilinear_common_summary_v1.json`
- `evidence/polarapp_dfp_release_audit_summary_v1.json`
- `evidence/polarapp_dfp_official_corrected_native_v1.json`
- `evidence/dirs_reflection_calibration_summary_v2.json`
- `evidence/images/reflection_common_v1/`
- `evidence/images/reflection_v1/selections.json`
- `evidence/images/reflection_mit_v1/`

全尺寸DIRS配对校准只读取fit与冻结validation：

```bash
$PY_ML polar_representation/scripts/run_dirs_reflection_attribution.py \
  --config polar_representation/configs/reflection_dirs_calibration_v2.json \
  --repo /mnt/ssd/polycamera_offline/cache/dirs/repo \
  --data-root /mnt/ssd/polycamera_offline/datasets/polargb \
  --mode B2_raw4 --seed 20261129 \
  --run-dir /mnt/ssd/polycamera_offline/runs/dirs_reflection_calibration_v2/B2_raw4/seed_20261129
```

2000步时三组曲线仍未稳定，因此B0/B1/B2的微小差异被判为未决，未启动全尺寸三seed、B3--B5或
模块消融。紧凑三seed因果证据沿用预注册MiT-B0矩阵：raw4相对RGB-only/repeat的PSNR均值分别
`+0.414/+0.276 dB`，但SSIM无增量，且raw4与周期表示基本打平。

## P15B：RGBP-Glass玻璃分割

完整数据审计、官方PGSNet复核和同预算三seed结果见
[`P15B_GLASS_SEGMENTATION_BENCHMARK.md`](P15B_GLASS_SEGMENTATION_BENCHMARK.md)。官方checkpoint在
1,304张test上复核为`81.084 IoU / 0.8407 weighted-F / 0.09194 MAE / 9.626 BER`，与论文表格
一致。紧凑MiT-B0归因线中，发布AoLP/DoLP的周期表示相对RGB/repeat分别提高
`+1.877/+1.809 IoU pp`，三seed方向均正且BER、Boundary-F同步改善。

发布包不含四方向原始测量，因此该结果严格记为B2d derived-polarization，不能称measured raw4。
test现已执行，后续不得继续用它选择B3--B5表示、阈值或预算。

## P16--P18：水下、去雾与几何

执行状态和严格边界分别见：

- [`P16_UNDERWATER_BENCHMARK.md`](P16_UNDERWATER_BENCHMARK.md)
- [`P17_DEHAZE_BENCHMARK.md`](P17_DEHAZE_BENCHMARK.md)
- [`P18_GEOMETRY_BENCHMARK.md`](P18_GEOMETRY_BENCHMARK.md)

当前已完成的紧凑证据：

- `evidence/senior_underwater_output_reevaluation_v1.json`
- `evidence/dehaze_polarization_official_synth6_v1.json`
- `evidence/dehaze_polarization_official_real6_v1.json`
- `evidence/cityscapes_dehaze_release_audit_v1.json`
- `evidence/cityscapes_dehaze_calibration_summary_v1.json`
- `evidence/cityscapes_dehaze_attribution_summary_v1.json`
- `evidence/polarapp_sfp_real1_v1.json`
- `evidence/polarapp_sfp_sync_v1.json`
- `evidence/polarapp_sfp_real2_fullres_oom_v1.json`
- `evidence/sfpuel_official_summary_v1.json`
- `evidence/sfpuel_attribution_summary_v1.json`
- `evidence/umpd_v1_audit.json`
- `evidence/umpd_calibration_summary_v2.json`
- `evidence/umpd_test_access_incident_v1.json`
- `evidence/rgbpglass_attribution_summary_v1.json`
- `evidence/pgsnet_official_test_v1.json`
- `evidence/images/underwater_v1/`
- `evidence/images/dehaze_v1/`
- `evidence/images/dehaze_v2/`
- `evidence/images/sfp_v1/`
- `evidence/images/rgbpglass_v1/`

UMPD使用公开ScienceDB文件树逐文件下载并在完成后校验总字节数与SHA-256：

```bash
$PY_ML polar_representation/scripts/download_umpd.py \
  --output-root /mnt/ssd/polycamera_offline/datasets/umpd --workers 2
```

UMPD下载、290文件/方向/split/cache审计及两轮fit-development B0/B1/B2校准均已完成。v2最佳B2
相对B0/B1为`−0.501/−0.277 dB`且B0/B2未稳定，因此关闭learned test、三seed和B3--B5；详见
`P16_UNDERWATER_BENCHMARK.md`。去雾Cityscapes三包和25,000 PNG审计、同预算三seed及正式test均已
完成；B2相对B0均值`+0.169 dB`且3/3 seed为正，但相对repeat仅`+0.063 dB`且2/3为正，因此严格
synthetic-polarization Gate失败并停止B3--B5。

SfPUEL原始官方checkpoint已复核：real1三seed MAE `11.160°`，与论文一致。训练归档SHA/CRC及
139,908 PNG解码通过；19,977个完整样本的紧凑B0/B1/B2三seed归因完成。raw4相对S0/repeat在
real1改善`4.772/3.601°`、sync改善`2.470/2.351°`，几何Gate通过。DINOv3-SfP截至2026-12-01
仍未发现作者代码或方法checkpoint。

## P19-E0：共享任务条件编码器探索

fit/development-only的M0--M3探索见
[`P19_MULTITASK_SHARED_ENCODER.md`](P19_MULTITASK_SHARED_ENCODER.md)。两主任务v2与反光辅助v3均
完成三seed；v3的M3常驻参数比三套独立模型少`63.21%`，但法向与反光相对M0均0/3 seed改善，
正式共享Gate失败。该结果不改变“当前只有两个明确PASS任务”的入口规则。

关键证据与复跑入口：

- `configs/multitask_shared_encoder_exploration_v2.json`
- `configs/multitask_shared_encoder_exploration_v3.json`
- `scripts/run_multitask_shared_encoder.py`
- `scripts/summarize_multitask_shared_encoder.py`
- `evidence/multitask_shared_encoder_summary_v2.json`
- `evidence/multitask_shared_encoder_summary_v3.json`
