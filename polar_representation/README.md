# polar_representation

共享偏振表示新主线的P0--P13前置实验与轻量源任务pilot实验包。当前已完成数据冻结、
RAW/processed测量链、无学习与官方基线、物理一致性、解析仿真、质量风险、MiT-B0归因、
DINOv3关键组、同预算一致性正则、raw4/周期表示test、原生尺寸时延和ZJU七组冻结迁移。
结果不把仿真或公开数据表述为自有相机结果，也不把源任务增量或约0.3 pp下游均值趋势表述为
跨任务共享已经成立。完整结果与停止判断见[`RESULTS.md`](RESULTS.md)。

相关物理、反光分离、偏振恢复和跨任务论文分层见 `LITERATURE.md`。
通用预训练模型的偏振能力、2026 年直接竞争工作、底座选型与公平评测方案见
[`FOUNDATION_MODELS.md`](FOUNDATION_MODELS.md)（文献调研，不是本项目训练结果）。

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
