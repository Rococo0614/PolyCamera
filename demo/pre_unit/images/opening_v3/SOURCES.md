# v3 完整报告图像与数值来源

生成脚本：`../../make_opening_report_v3.py`。每幅复合图按一个图号计数，子图不额外计数。定量图来自冻结结果，定性图的样本、seed、checkpoint 哈希和逐样本指标见本目录 JSON。表中引用编号对应完整版 v3；原 v2 编号及映射保存在 `manifest.json`。

| 图文件 | 证据类型 | 来源 |
|---|---|---|
| `review_problem.png` | 论文原图复合（非本项目结果） | 文献[16] Fig. 4；文献[17] Fig. 5 |
| `review_sharing.png` | 论文原图复合（非本项目结果） | 文献[21] Fig. 3；文献[29] Figs. 2-3 |
| `review_physics.png` | 论文原图复合（非本项目结果） | 文献[6] Figs. 9-10；文献[7] Fig. 2 |
| `review_lighting.png` | 论文原图复合（非本项目结果） | 文献[12] Fig. 4；文献[13] Fig. 11；文献[15] Fig. 2 |
| `route.png` | 原创研究方案示意 | 开题报告_v3.docx；polar_representation/NETWORK_DESIGN.md；hardware/dual_mode_v6_design_plan.md |
| `network.png` | 已实现软件架构原创图 | polar_representation/src/polrep/polar_input.py；polar_representation/src/polrep/polar_set.py；polar_representation/src/polrep/polar_encoder.py；polar_representation/scripts/run_shared_encoder_k1.py |
| `set_frontend.png` | 已实现软件结构原创图 | polar_representation/src/polrep/polar_set.py |
| `fusion.png` | 已实现软件结构原创图 | polar_representation/src/polrep/polar_encoder.py |
| `transfer.png` | 原创研究方案示意 | polar_representation/src/polrep/frozen_transfer.py；polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md |
| `measurement.png` | 原创研究方案示意 | polar_representation/src/polrep/polar_input.py；hardware/dual_mode_v6_design_plan.md |
| `geometry_chain.png` | 原创研究方案示意 | polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md；文献[38,39,40,41,42] |
| `platform.png` | 原创研究方案示意 | hardware/cad/polycamera_concept_v7_manifest.json；hardware/coordinate_convention.md；hardware/turntable/integration_and_acceptance.md；hardware/dual_mode_v6_design_plan.md |
| `lighting_attribution.png` | 原创研究方案示意 | 开题报告 v3 研究方案；hardware/dual_mode_v6_design_plan.md |
| `k1_primary.png` | 本项目软件结果 | polar_representation/evidence/shared_encoder_k1_summary_v1.json |
| `k1_secondary.png` | 本项目软件结果 | polar_representation/evidence/shared_encoder_k1_summary_v1.json |
| `k1_cost.png` | 本项目软件结果 | polar_representation/evidence/shared_encoder_k1_summary_v1.json |
| `repr_metrics.png` | 本项目软件结果 | polar_representation/evidence/sfpuel_geometry_representation_summary_v1.json |
| `uncertainty.png` | 既有合成测量诊断 | polar_representation/evidence/measurement_uncertainty_sweep_v1.csv |
| `sampling.png` | 既有合成 DoFP 采样诊断 | polar_representation/evidence/color_dofp_sampling_sweep_v1.csv |
| `robustness.png` | 既有冻结权重抗扰动诊断 | polar_representation/evidence/sfpuel_corruption_robustness_summary_v1.json |
| `risk_coverage.png` | 既有冻结权重可信度诊断 | polar_representation/evidence/sfpuel_corruption_robustness_summary_v1.json |
| `physics_quality.png` | 本项目软件结果 | polar_representation/evidence/simulation_physics_ablation_summary_v1.json |
| `physics_residual.png` | 本项目软件结果 | polar_representation/evidence/simulation_physics_ablation_summary_v1.json |
| `physics_training.png` | 本项目软件结果 | polar_representation/evidence/simulation_physics_ablation_summary_v1.json；各 run 的 SHA-256 验证后 result.json/history |
| `integration.png` | 既有合成积分诊断 | polar_representation/evidence/normal_integration_supplement_v1.csv |
| `k1_normals.png` | 固定开发样本的保存权重推理 | selection_before_inference.json；shared_encoder_k1_summary_v1.json 中已核验 SHA-256 的 best.pt |
| `k1_underwater.png` | 固定开发样本的保存权重推理 | selection_before_inference.json；shared_encoder_k1_summary_v1.json 中已核验 SHA-256 的 best.pt |
| `k1_underwater_clean.png` | 固定开发样本的保存权重推理 | selection_before_inference.json；shared_encoder_k1_summary_v1.json 中已核验 SHA-256 的 best.pt |
| `k1_dehaze.png` | 固定开发样本的保存权重推理 | selection_before_inference.json；shared_encoder_k1_summary_v1.json 中已核验 SHA-256 的 best.pt |
| `repr_qualitative.png` | 固定开发样本的保存权重推理 | 固定 K1 法向开发样本；sfpuel_corruption_robustness_summary_v1.json 的 checkpoint 哈希 |
| `physics_normals_a.png` | 固定开发样本的保存权重推理 | selection_before_simulation_inference.json；simulation_physics_ablation_summary_v1.json 的 checkpoint 哈希 |
| `physics_normals_b.png` | 固定开发样本的保存权重推理 | selection_before_simulation_inference.json；simulation_physics_ablation_summary_v1.json 的 checkpoint 哈希 |
| `physics_dehaze.png` | 固定开发样本的保存权重推理 | selection_before_simulation_inference.json；simulation_physics_ablation_summary_v1.json 的 checkpoint 哈希 |
| `physics_formation.png` | 固定仿真样本的最终恢复形成残差 | selection_before_simulation_inference.json；simulation_physics_ablation_summary_v1.json 的 checkpoint 哈希；loss-only clean_qu/transmission/backscatter；仅诊断使用 |
| `hardware_cad.png` | v7 模式 A 与冻结 v6 模式 B 的机械概念装配图 | hardware/drawings/polycamera_concept_v7_mode_a_assembly_isometric.png；hardware/drawings/polycamera_concept_v6_mode_b_assembly_isometric.png |
| `gantt.png` | 拟执行进度图 | 开题报告 v3 后续研究计划 |
| `literature_2026.png` | 论文原图复合（非本项目结果） | 文献[16] Fig. 2；文献[17] Fig. 3 |
| `hardware_selection.png` | 选型对应的CAD与组件渲染（非实物照片） | hardware/videos/polycamera_concept_v7_mode_a_component_walkthrough.mp4；hardware/videos/polycamera_concept_v7_mode_a_component_walkthrough.json；hardware/bom/polycamera_v7_draft_bom.csv；hardware/turntable/README.md |
| `normal_path.png` | 最新正式实验的实际法向部署路径 | images/opening_v3/normal_optimization_summary_v1.json；冻结 normal_optimization 源码哈希见汇总；非共享物理 gate 结构 |
| `normal_gains.png` | 最新 synthetic development 配对法向结果 | images/opening_v3/normal_optimization_summary_v1.json |
| `normal_external_capacity.png` | 官方结构／checkpoint 的 CPU 容量审计 | images/opening_v3/normal_optimization_summary_v1.json；images/opening_v3/external_normal_baselines_v1.json；文献[2,7] |
| `lighting_levels.png` | 拟执行受控偏振照明研究方案 | 拟执行 L0/L1/L2 配对协议；文献[7,8,10,43,44,45] |
| `phoenix_polarized_product.jpg` | 厂商产品图（非本项目实物照片） | LUCID Vision Labs，https://thinklucid.com/wp-content/uploads/2018/01/phoenix-camera-c-mount-model-polarized.jpg |
| `tspot4_product.jpg` | 厂商TSPOT4系列产品图（候选配置，非本项目实物照片） | TPL Vision，https://www.tpl-vision.com/wp-content/uploads/2026/03/TPL_TSPOT4.jpg；项目候选订货号为`TSPOT4-WHI-9-POL`，实际到货标签待核验 |

## 最新法向与外部参照证据

三份报告专用 JSON 的固定 SHA-256 见 `normal_evidence_sha256`；`opening_normal_evidence.py`独立复算六模式、三seed及全部配对差值，并核对54个交错测速block与质量checkpoint绑定。19.431524°、5,089,819参数与3.8713 ms均对应legacy Q/U＋不门控局部细化，不是历史共享物理gate结构。参数含冻结主干；共同校准sidecar另计。DeepSfP官方结构和DSINE官方checkpoint容量已在CPU核验，具体revision、源码及权重哈希见`external_normal_baselines_v1.json`。外部论文MAE仅作各自数据／聚合口径的文献参照；本轮报告构建未执行外部统一质量、GPU测速或训练。L0/L1/L2及10°目标是下一阶段研究方案。

## 第一章编辑记录

第一章由`opening_report_v3_chapter1.md`维护，已精简背景与意义并加入两篇2026年相近工作；原`开题报告_v3.docx`继续作为受保护的封面与历史输入，不被覆盖。可编辑源使用v2参考文献编号，完整版仍按首次出现顺序统一重编号。

## 历史结果与当前实现边界

本次复用提交`ee664daf088ec3efd173bc2a40661e63f96d3aa5`对应的历史数值与CPU FP32定性图，未重新训练或重放推理。`verified_inference_implementation`和`historical_evidence_sha256`按该提交的Git blob核验；这些是原运行记录的哈希，不补称为完整源码闭包。`evidence_sha256`记录当前证据文件，其中两个汇总仅增加历史／当前状态说明及配置路径迁移，全部历史结果内容核对不变。`current_recorded_implementation_sha256`单列整合后对应源码哈希，`current_code_revalidated=false`表示未复验完整18／24-run。

`--assemble-only`不重放推理，并重建论文复合图与组件／装配图；`--refresh-hardware`另外更新采集拓扑和进度图。硬件源文件哈希见`hardware_source_sha256`。完整历史推理重放必须使用原提交的源码与冻结环境，当前源码的严格审计会拒绝直接把旧运行当作新实现复验。

实机精度、多帧质量、完整冻结迁移及Speos结果仍按报告中的阶段状态解释。
