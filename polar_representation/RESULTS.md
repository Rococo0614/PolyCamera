# 当前结果摘要

**更新：** 2026-12-04

**主线：** 600 mm紧凑可控照明、单帧彩色DoFP、VFM＋偏振adapter＋light FiLM、可信可见表面。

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

## 6. 下一Gate

1. 用户完成相机、标准件、结构光扫描仪和机械结构；
2. 实测相机响应矩阵、噪声和灯光近场模型；
3. 在新自采fit/development上重新比较raw4与Q/U；
4. 用球、平面和台阶建立扫描误差底线；
5. 接入MoGe、BiNI、Auxiliary Edges和通用中心相机积分；
6. 几何主线通过后，才启动去反光＋一个散射任务的完整冻结迁移。

补充软件实验的完整数字、代码边界和SSD输出位置见`P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md`。
