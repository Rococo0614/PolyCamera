# 当前结果摘要

**更新：** 2026-12-14

**主线：** 600 mm紧凑可控照明、单帧彩色DoFP、VFM＋偏振adapter＋light FiLM、可信可见表面。

> **整合审计边界：**下列18/24-run数字来自提交`ee664daf088ec3efd173bc2a40661e63f96d3aa5`的外部运行快照。整合后修复了无效像素的多尺度不确定度处理并补齐源码/视觉主干审计，完整run未在本机重跑；历史数值与负结果保留，但`current_code_revalidated=false`。

## 1. 当前可用证据

| 模块 | 状态 | 结果与边界 |
|---|---|---|
| SfPUEL数据冻结 | 完成 | 19,977完整训练样本；17,970/2,007 fit/development；real1/sync已历史查看，不再选表示 |
| RGB公开基线 | 能力链完成 | Metric3D v2、DSINE、MoGe及MoGe-2补充锚完成13样本运行；假设FOV，只作能力线 |
| S₀/repeat/raw4 | 完成 | synthetic development三seed：24.526°/24.499°/22.224° |
| Q/U | development通过 | 19.519°；逐seed同时胜S₀、repeat和raw4 |
| Q/U＋固定valid | 未获额外增量 | 19.631°；未稳定胜纯Q/U |
| RAW不确定度 | 软件链通过 | WLS Stokes、协方差、Q/U/DoLP/AoLP传播和shot/read/量化/饱和仿真完成 |
| 透视法向积分 | 软件链通过 | log-depth、mask/confidence、真实锚、深度/法向指标完成；公开BiNI等仍待接入 |
| P19共享编码器 | Gate失败 | 63.21%常驻参数节省；法向+2.029°、反光−0.420 dB，均0/3改善 |
| Poppy直接竞争 | 能力诊断完成 | 官方MoGe-2 ViT-L＋100步优化平均8.965°，相对匹配RGB主干10/13改善；约42.73 s/样本 |
| 彩色DoFP采样 | 合成诊断完成 | 低照时透明插值/原生超像素AoLP MAE约15.96°/18.90°；阵列与阈值待实机替换 |
| 积分补充 | 合成诊断完成 | 50 mm台阶＋5°噪声下中心射线控制RMSE约2.06 mm；不作公开方法优越性主张 |
| 冻结表示抗扰动 | 合成诊断完成 | 64组×三seed下Q/U相对raw4在七种条件均3/3改善；低信号相对clean退化1.10°，raw4退化2.22°；固定valid仍无统一增量 |
| 新共享结构K=1独立对照 | 18-run历史快照 | 法向MAE +0.301°；UMPD/Cityscapes PSNR +0.688/+0.033 dB，但SSIM下降、UMPD clean保真退化、延迟约三倍 |
| 受控仿真物理损失消融 | 24-run历史快照已审计 | 全部损失相对task-only：法向MAE +6.330°、去雾PSNR −0.428 dB，均0/3改善；probe残差降低，最终质量Gate未通过 |

## 2. RGB能力线

使用SfPUEL real1/sync四方向均值生成同传感器S₀显示图。公开包无标定内参，统一假设60°水平FOV；结果不能用于度量深度主张或模型选择。

| 模型 | real1 MAE↓ | sync MAE↓ | 总均值 | 平均纯模型时间 |
|---|---:|---:|---:|---:|
| Metric3D v2 ViT-S | 44.402° | 35.453° | 39.583° | 约103.5 ms（含首帧warmup） |
| DSINE | 44.506° | 36.290° | 40.082° | 约78.0 ms（含首帧warmup） |
| MoGe v1 ViT-L | 11.783° | 15.106° | 13.572° | 约109.2 ms（含首帧warmup） |
| MoGe-2 ViT-S | 13.855° | 14.935° | 14.436° | 约67.4 ms（含首帧warmup） |
| MoGe-2 ViT-L | **10.893°** | **10.866°** | **10.878°** | 约180.7 ms（含首帧warmup） |

证据：`evidence/metric3d_v2_sfpuel_capability_v1.json`、`evidence/dsine_sfpuel_capability_v1.json`及三份`moge*_sfpuel_capability_v1.json`。这些跨模型能力数字不是同架构偏振归因，不能选择最终VFM。

## 3. 偏振表示矩阵

相同冻结MiT-B0、12通道adapter、64宽法向头、3000步和三配对seed：

| 模式 | 输入 | development MAE↓ |
|---|---|---:|
| B0 | S₀ | 24.526° |
| B1 | repeat S₀ | 24.499° |
| B2 | raw4 | 22.224° |
| B3 | Q/U | **19.519°** |
| B4 | Q/U＋固定低S₀/饱和/合法域＋signal quality | 19.631° |

B3相对B0、B1和B2均为3/3 seed改善，平均比raw4低约2.706°。B4未稳定胜B3。该结果仅限合成development，不外推到真实DoFP。

证据：`evidence/sfpuel_geometry_representation_summary_v1.json`。

## 4. RAW不确定度

在DoLP=0.1、AoLP=30°、无分析器角度偏差的仿真中：

| S₀ | AoLP Monte-Carlo MAE | 预测AoLP std | DoLP RMSE |
|---:|---:|---:|---:|
| 0.03 | 23.90° | 26.63° | 0.0891 |
| 0.12 | 11.37° | 13.00° | 0.0437 |
| 0.50 | 5.06° | 6.33° | 0.0212 |

趋势支持低S₀时归一化偏振角不可靠，但参数仍为仿真值，必须由实机暗场、灰板和旋转偏振片重标定。

证据：`evidence/measurement_uncertainty_sweep_v1.json/.csv`。

## 5. 法向积分

透视log-depth在无噪倾斜平面上RMSE约`4.6e-7`，5°法向噪声下约`7.1e-4`；连续型面无噪约`1.5e-4`。台阶型面对法向噪声更敏感，正式实验必须接入断层边界和公开积分方法。

`naive_orthographic_pixel_height`只作为把透视法向错误套入像素高度积分的误用控制，不是公平基线。

证据：`evidence/normal_integration_synthetic_sweep_v1.json/.csv`。

## 6. 新共享结构K=1基础对照

源提交中的三个任务各自独立训练，原任务头、采样计划和预算逐seed配对；在同一冻结fit/development上重新执行旧结构作对照。

| 任务 | legacy | shared | shared−legacy | 主指标改善seed |
|---|---:|---:|---:|---:|
| SfPUEL group-macro MAE ↓ | 19.518° | 19.819° | +0.301° | 1/3 |
| UMPD degraded scene-macro PSNR ↑ | 19.480 dB | 20.168 dB | +0.688 dB | 3/3 |
| Cityscapes city-macro PSNR ↑ | 22.790 dB | 22.823 dB | +0.033 dB | 3/3 |

UMPD/Cityscapes SSIM分别从0.58189/0.81046降至0.57690/0.80854。UMPD选中checkpoint均满足30 dB clean门槛，但clean PSNR从37.084降至32.239 dB、SSIM从0.89360降至0.61076。新encoder参数增加约4.55%，同步batch-1延迟与训练/验证峰值显存约三倍，不能只以散射PSNR增量宣称统一质量提升。

源提交对18个run的完整预算、development ID、配对头初始化、采样计划及选中checkpoint哈希完成了审计；视觉主干冻结、shared前端更新，公开test观测及模型指标未读取。整合后的更严格源码/主干检查仍须访问外部完整run后重放。详细参数、逐seed质量、执行成本及复现命令见[`SHARED_ENCODER_K1_RESULTS.md`](SHARED_ENCODER_K1_RESULTS.md)，紧凑证据为`evidence/shared_encoder_k1_summary_v1.json`。本轮仅覆盖三个独立K=1任务，不给出联合训练或完整冻结迁移结论。

## 7. 受控仿真物理损失消融

源提交按冻结协议`configs/simulation_physics_ablation_v1.json`执行两任务×四模式×三配对seed，共24个run；每run 800步、batch 4、128输入，在200/400/600/800步评价。所有模式保留同一共享encoder、硬Stokes合法域和原64宽头，仅开启额外损失。几何使用1,024/128个已知透视型面；散射使用Cityscapes train-city缓存的2,637 fit、338 degraded development和48 clear条件，按线性辐射重新合成raw4。

| 模式 | 几何 instance-macro MAE ↓ | 散射 city-macro PSNR ↑ | degraded SSIM ↑ | clear PSNR ↑ |
|---|---:|---:|---:|---:|
| task_only | **20.623±0.277°** | **21.414±0.206 dB** | **0.41278** | 31.612 dB |
| measurement | 26.952±0.114° | 21.043±0.167 dB | 0.36752 | 31.623 dB |
| measurement_noise | 26.952±0.114° | 21.054±0.172 dB | 0.36854 | 31.640 dB |
| measurement_noise_task | 26.953±0.112° | 20.986±0.163 dB | 0.38062 | **37.065 dB** |

上述为冻结质量选择checkpoint，全部合格。几何按MAE最小选择，散射按degraded PSNR最大且clear PSNR≥30 dB选择。均值±样本标准差为三seed描述统计。

全部损失使几何probe标准化RMS `95.284→10.940`、curl_abs `1.396084→0.333826`，但MAE增加6.329645°；散射probe RMS `81.883→12.418`，最终恢复图的formation RMS却 `6.029432→6.455356`，PSNR下降0.428178 dB、SSIM下降0.032164。clear PSNR提高5.452563 dB，不能替代degraded质量。两任务主指标均0/3改善；局部噪声权重相对均匀控制只有0.010797 dB的散射增量，仍低于task-only。

固定800步的全部损失−task-only为几何MAE +6.432940°、curl_abs −1.077354；散射PSNR −0.426369 dB、formation RMS +0.377185，质量仍均0/3改善。源提交中的24-run实际观测/完整初始化配对、容量、主干冻结、前端/probe更新、逐实例聚合与checkpoint文件哈希均通过审计；2026-12-15整合后Linux CPU完整套件105项中104项通过，1项CUDA专用测试跳过。

本轮为oracle-noise、已配准分析器的受控仿真，未模拟实际DoFP采样/去马赛克和完整近场LED。软件闭环通过，附加损失质量Gate未通过；新结果不能与旧processed-image raw3或UMPD实测指标直接相减。完整质量、残差、成本和复现命令见[`SIMULATION_PHYSICS_ABLATION_RESULTS.md`](SIMULATION_PHYSICS_ABLATION_RESULTS.md)，紧凑证据为`evidence/simulation_physics_ablation_summary_v1.json`。旧18run和冻结协议保持原证据口径。

## 8. 下一Gate

1. 用户完成相机、标准件、结构光扫描仪和机械结构；
2. 实测相机响应矩阵、噪声和灯光近场模型；
3. 标定内参/射线和分析器参考系，用球、平面和台阶建立扫描与配准误差底线；
4. 以标准件核验仿真—实测的S₀、带符号Q/U及物理残差；
5. 在新自采fit/development上重新比较S₀/repeat/raw4与Q/U，再以同encoder/原头检验额外loss开关，同时要求最终质量与物理证据成立；
6. 接入MoGe、BiNI、Auxiliary Edges和通用中心相机积分，完成采集/RAW/网络/积分分层计时；
7. 几何主线通过后，才启动去反光＋一个散射任务的完整冻结迁移。

补充软件实验的完整数字、代码边界和SSD输出位置见`P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md`。
