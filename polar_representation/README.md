# polar_representation

共享偏振表示新主线的P0--P10前置实验与轻量源任务pilot实验包。当前已完成数据冻结、
RAW/processed测量链、无学习与官方基线、物理一致性、解析仿真、质量风险、MiT-B0归因、
DINOv3关键组和同预算一致性正则对照。结果不把仿真或公开数据表述为自有相机结果，也不把
条件性源任务增量表述为跨任务共享已经成立。完整结果与停止判断见[`RESULTS.md`](RESULTS.md)。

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
$PY -m unittest discover -s polar_representation/tests
```

## P4--P10：RAW、质量、归因与正则对照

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
- `evidence/p0_p10_evidence_index_v2.json`
