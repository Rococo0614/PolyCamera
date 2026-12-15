# v3 完整报告图像与数值来源

生成脚本：`../../make_opening_report_v3.py`。每幅复合图按一个图号计数，子图不额外计数。定量图来自冻结结果，定性图的样本、seed、checkpoint 哈希和逐样本指标见本目录 JSON。表中引用编号对应完整版 v3；原 v2 编号及映射保存在 `manifest.json`。

| 图文件 | 证据类型 | 来源 |
|---|---|---|
| `review_problem.png` | 原创研究方案示意 | 开题报告_v3.docx，第一章 |
| `review_sharing.png` | 原创研究方案示意 | polar_representation/NETWORK_DESIGN.md；文献[29,30,31,32,33,34,35] |
| `review_physics.png` | 原创研究方案示意 | polar_representation/NETWORK_DESIGN.md；文献[14,15,16,36,37,38,41,42,43,44,45] |
| `review_lighting.png` | 原创研究方案示意 | hardware/dual_mode_v6_design_plan.md；文献[7,8,9,13,18,19,20] |
| `route.png` | 原创研究方案示意 | 开题报告_v3.docx；polar_representation/NETWORK_DESIGN.md；hardware/dual_mode_v6_design_plan.md |
| `network.png` | 已实现软件架构原创图 | polar_representation/src/polrep/polar_input.py；polar_representation/src/polrep/polar_set.py；polar_representation/src/polrep/polar_encoder.py；polar_representation/scripts/run_shared_encoder_k1.py |
| `set_frontend.png` | 已实现软件结构原创图 | polar_representation/src/polrep/polar_set.py |
| `fusion.png` | 已实现软件结构原创图 | polar_representation/src/polrep/polar_encoder.py |
| `transfer.png` | 原创研究方案示意 | polar_representation/src/polrep/frozen_transfer.py；polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md |
| `measurement.png` | 原创研究方案示意 | polar_representation/src/polrep/polar_input.py；hardware/dual_mode_v6_design_plan.md |
| `geometry_chain.png` | 原创研究方案示意 | polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md；文献[41,42,43,44,45] |
| `platform.png` | 原创研究方案示意 | hardware/dual_mode_v6_design_plan.md |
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
| `hardware_cad.png` | 既有 v6 CAD 机械概念装配图 | hardware/drawings/polycamera_concept_v6_mode_a_assembly_isometric.png；hardware/drawings/polycamera_concept_v6_mode_b_assembly_isometric.png |
| `gantt.png` | 拟执行进度图 | 开题报告 v3 后续研究计划 |

## 原始 v3 第一章处理记录

保留原封面及第一章论述与三个方向顺序；全文引用按首次出现重编号。仅作以下文字修正，原 DOCX 未覆盖：

| 原文 | 完整版文字 |
|---|---|
| 受到集合、材料 | 受到几何、材料 |
| 单在低纹理 | 但在低纹理 |
| 但真实测量不一致 | 但与真实测量不一致 |
| 近似为若偏振分量 | 近似为弱偏振分量 |
| 进行补充的结合 | 进行补充 |
| 学习式形式与材质估计 | 学习式形状与材质估计 |
| 低S0S0​ | 低$S_0$ |
| 低S0S0 | 低$S_0$ |
| 低信号和是失效区域 | 低信号和失效区域 |
| 搭建了一套可控偏振照明与双测量形态切换的装置 本课题 | 搭建可控偏振照明与双测量形态切换的装置。本课题 |

复现：在仓库根目录使用离线 polrep 环境执行生成脚本；`--device cpu` 重放本次 FP32 定性推理，`--assemble-only` 只重组已有图表与正文。实机精度、多帧质量、完整冻结迁移及 Speos 结果仍按报告中的阶段状态解释。
