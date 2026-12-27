# v3 完整报告图像与数值来源

## 当前对照实验版

图3-6为实际条件编码与重建头（`draw_ablation.py`）。图4-4、4-5及表4-5为 Windows 光谱追迹下的 Bayer 与 DoFP 对照。图4-6、4-7及表4-6为原单色诊断。图4-8与4-9由 `surface_demo.py` 根据 WSL 预测和独立首交点几何生成。图4-10与表4-7至4-11使用 `controlled_results.py` 的留出结果，见 `../../dofp_geometry/README.md`。三、四章现按实验问题与实际结果重新编号，以下保留上版的资源来源。

## 照明与融合版（2026-12-20）

图3-2为 v7 正放装配示意。图3-3、图3-4和表3-4来自 Mitsuba 单灯正顶视模拟，不使用环形偏振光。`make_illumination_bridge.py` 从本地模拟 RAW 重建各方向灰度，与 `dofp_topview/preview.json` 的六组局部读数核对，并核验 `repeat.json` 中的方向差反转。图3-7为拟研究的彩色 DoFP 输入方案。表3-11为五组同容量对照；图3-10为配对训练。第4章图4-3及汇报第5页为 Speos 斜视双灯等效仿真，汇报第6、7页为上述单灯实验。下方旧版图号对应此前的统稿审阅版。

图1-1由`../../make_background_figure.py`生成。第二、三章新图使用`../../make_research_figures.py`。定性图的样本、seed、checkpoint 哈希和逐样本指标见本目录 JSON。表中引用编号对应研究方案修订版；原 v2 编号及映射保存在 `manifest.json`。旧图仍可用于历史版和PPT。

| 图文件 | 证据类型 | 来源 |
|---|---|---|
| `speos_polarization_matrix_evidence.png` | 报告图4-3，TT03四检偏等效仿真 | `../../make_speos_polarization_matrix_figure.py`从本地两个冻结NPZ重绘，先核对`v7_tt03_camera_polarization_matrix_validation_v1.json`中的SHA-256。原始NPZ位于本地仿真结果目录，路径见`manifest.json`。 |
| `v7_cad_level.png`、`v7_upright.png`、`v7_upright.mp4` | 第4页机械正放图与24秒演示 | `../../make_upright_views.py`由`cache/v7_l0_matrix`的fixed与rotating STL正投影生成。蓝色与绿色为位置示意着色；紫球与虚线为讲解标注。 |
| `v7_field_comparison.png` | 第6页八个台阶姿态的名义针孔投影 | 源提交0af8529中的`v7_mode_a_scene_matrix_v2.json`及`v7_l0_matrix_run_config_v1.json`。固定哑光塑料和环灯，按四级台阶几何重绘，不含遮挡。 |
| `v7_glass_comparison.png` | 第7页光滑N-BK7玻璃球的四检偏图 | `make_upright_views.py`将TT03原始源层按灯求和，正值全局P99归一化后开方显示。细线为同视角几何掩膜。相机行号正向对应世界上方，缩略图和轮廓同步转180°正放，线偏振轴按180°等价。积分DoLP取自独立验证记录。 |
| `background_scale_grasp.png` | 典型对象尺寸及两类抓取实验，按原文数据重绘 | [1] [YCB 表II](https://arxiv.org/pdf/1502.03143)，编号31、25、24；[2] [ClearGrasp 抓取实验](https://arxiv.org/pdf/1910.02550)。左右分图来自不同研究，右图为原作者的RGB-D实验。 |
| `illumination_controls.png` | 图2-1 近场照明变量示意 | 功率、入射方向与偏振轴独立调节，结合文献[25,28]重绘 |
| `dino_polar_review.png` | 图2-2 论文原图 | 文献[24] Fig. 2，来自 `../03-dino-sfp-architecture.webp` |
| `analyzer_response.png` | 图2-4 理想线检偏器示例 | `I/S₀=(1+ρ cos(2α−2ψ))/2`，两组取值为(0.60,20°)和(0.35,80°)，非实测数据 |
| `research_route.png` | 图3-1 总体研究路线 | 三个研究问题及独立评价，原创方案图 |
| `single_frame_fusion.png` | 图3-5 同一帧的双分支输入 | 外观与偏振分支拟研究方案 |
| `paired_normal_training.png` | 图3-8 两灯态独立前向与配对监督 | 同视角、同一网络，部署只需单帧，拟执行 |
| `review_problem.png` | 历史综述图 | 文献[24] Fig. 4；文献[42] Fig. 5 |
| `review_sharing.png` | 论文原图复合（非本项目结果） | 文献[38] Fig. 3；文献[39] Figs. 2-3 |
| `review_physics.png` | 论文原图复合（非本项目结果） | 文献[13] Figs. 9-10；文献[14] Fig. 2 |
| `review_lighting.png` | 论文原图复合（非本项目结果） | 文献[20] Fig. 4；文献[21] Fig. 11；文献[23] Fig. 2 |
| `route.png` | 原创研究方案示意 | 开题报告_v3.docx；polar_representation/NETWORK_DESIGN.md；hardware/dual_mode_v6_design_plan.md |
| `network.png` | 已实现软件架构原创图 | polar_representation/src/polrep/polar_input.py；polar_representation/src/polrep/polar_set.py；polar_representation/src/polrep/polar_encoder.py；polar_representation/scripts/run_shared_encoder_k1.py |
| `set_frontend.png` | 已实现软件结构原创图 | polar_representation/src/polrep/polar_set.py |
| `fusion.png` | 已实现软件结构原创图 | polar_representation/src/polrep/polar_encoder.py |
| `transfer.png` | 原创研究方案示意 | polar_representation/src/polrep/frozen_transfer.py；polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md |
| `measurement.png` | 原创研究方案示意 | polar_representation/src/polrep/polar_input.py；hardware/dual_mode_v6_design_plan.md |
| `geometry_chain.png` | 原创研究方案示意 | polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md；文献[52-56] |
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
| `geometry_schedule.png` | 图5-1及15页版第14页 | `../../make_opening_schedule.py`按表5-1的M0、M4、M9、M14、M18节点绘制 |
| `literature_2026.png` | 细化版PPT的论文原图复合 | 文献[24] Fig. 2；文献[42] Fig. 3 |
| `hardware_selection.png` | 选型对应的CAD与组件渲染（非实物照片） | hardware/videos/polycamera_concept_v7_mode_a_component_walkthrough.mp4；hardware/videos/polycamera_concept_v7_mode_a_component_walkthrough.json；hardware/bom/polycamera_v7_draft_bom.csv；hardware/turntable/README.md |
| `normal_path.png` | 最新正式实验的实际法向部署路径 | images/opening_v3/normal_optimization_summary_v1.json；冻结 normal_optimization 源码哈希见汇总；非共享物理 gate 结构 |
| `normal_gains.png` | 最新 synthetic development 配对法向结果 | images/opening_v3/normal_optimization_summary_v1.json |
| `normal_external_capacity.png` | 官方结构／checkpoint 的 CPU 容量审计 | images/opening_v3/normal_optimization_summary_v1.json；images/opening_v3/external_normal_baselines_v1.json；文献[9,14] |
| `lighting_levels.png` | 拟执行受控偏振照明研究方案 | 拟执行 L0/L1/L2 配对协议；文献[14,15,17,25,26,27] |
| `phoenix_polarized_product.jpg` | 厂商产品图（非本项目实物照片） | LUCID Vision Labs，https://thinklucid.com/wp-content/uploads/2018/01/phoenix-camera-c-mount-model-polarized.jpg |
| `tspot4_product.jpg` | 厂商TSPOT4系列产品图（候选配置，非本项目实物照片） | TPL Vision，https://www.tpl-vision.com/wp-content/uploads/2026/03/TPL_TSPOT4.jpg；项目候选订货号为`TSPOT4-WHI-9-POL`，实际到货标签待核验 |

## v7仿真与对照方案

取自`backup/polycamera-v7-mode-a-20261215`的`0af85290e46673c98d1ac4572a07e13c9a95518c`。表4-3及15页版第6页读取工程初筛汇总，表4-4和图4-3对应TT03配置与独立验证记录；检偏轴映射、几何标签分别以Malus和相机几何验证记录为准。五份JSON的路径及哈希见`hardware_source_sha256`。表3-9参考同一提交的`polar_representation/configs/surface_recovery_polarization_value_v1.json`，仅为预注册设计。实际L1／L2照明配对与五组法向对照均待执行。

## 最新法向与外部参照证据

三份报告专用 JSON 的固定 SHA-256 见 `normal_evidence_sha256`；`opening_normal_evidence.py`独立复算六模式、三seed及全部配对差值，并核对54个交错测速block与质量checkpoint绑定。19.431524°、5,089,819参数与3.8713 ms均对应legacy Q/U＋不门控局部细化，不是历史共享物理gate结构。参数含冻结主干；共同校准sidecar另计。DeepSfP官方结构和DSINE官方checkpoint容量已在CPU核验，具体revision、源码及权重哈希见`external_normal_baselines_v1.json`。外部论文MAE仅作各自数据／聚合口径的文献参照；本轮报告构建未执行外部统一质量、GPU测速或训练。L0/L1/L2及10°目标是下一阶段研究方案。

## 第一章编辑记录

本轮以`开题报告_v3_统稿审阅版.md`为可编辑源。表1-1综合文献[3-11]，透明表面偏振建模另参见文献[19]。平行双目算例使用 `Z=fB/d`，误差幅值一阶近似为 `Z²|δd|/(fB)`。取Z=350 mm、f=1000 px、|δd|=0.5 px，B分别为50和25 mm，得到1.225和2.45 mm。此处是说明基线约束的假设算例。“选题及意义”引用文献[24]说明预训练视觉特征在偏振形貌恢复中的用途。

第二章对照依据：[Ma等的四种球面梯度照明图案](https://vgl.ict.usc.edu/Research/FaceScanning/)、[正面闪光偏振成像](https://openaccess.thecvf.com/content/CVPR2021/html/Deschaintre_Deep_Polarization_Imaging_for_3D_Shape_and_SVBRDF_Acquisition_CVPR_2021_paper.html)、[PPFT使用深度传感器输入](https://openaccess.thecvf.com/content/CVPR2024/html/Ikemura_Robust_Depth_Enhancement_via_Polarization_Prompt_Fusion_Tuning_CVPR_2024_paper.html)。

## 历史结果与当前实现边界

本次复用提交`ee664daf088ec3efd173bc2a40661e63f96d3aa5`对应的历史数值与CPU FP32定性图，未重新训练或重放推理。`verified_inference_implementation`和`historical_evidence_sha256`按该提交的Git blob核验；这些是原运行记录的哈希，不补称为完整源码闭包。`evidence_sha256`记录当前证据文件，其中两个汇总仅增加历史／当前状态说明及配置路径迁移，全部历史结果内容核对不变。`current_recorded_implementation_sha256`单列整合后对应源码哈希，`current_code_revalidated=false`表示未复验完整18／24-run。

`--assemble-only`不重放推理，并重建论文复合图与组件／装配图；`--refresh-hardware`另外更新采集拓扑和进度图。硬件源文件哈希见`hardware_source_sha256`。完整历史推理重放必须使用原提交的源码与冻结环境，当前源码的严格审计会拒绝直接把旧运行当作新实现复验。

实机精度、多帧质量、完整冻结迁移及Speos结果仍按报告中的阶段状态解释。
