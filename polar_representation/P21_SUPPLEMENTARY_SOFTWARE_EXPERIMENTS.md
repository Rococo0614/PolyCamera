# P21：补充软件实验

**冻结日期：** 2026-12-04

**范围：** 补齐强RGB/直接偏振能力线、彩色DoFP采样、断层积分、冻结表示抗扰动，以及正式迁移和灯位pilot之前的软件契约。公开real1/sync已经历史查看，所有对应数字只作能力诊断。

## 1. S1：MoGe家族RGB能力线

相同13个SfPUEL同传感器$S_0$显示图、相同前景mask和假设60°水平FOV：

| 模型 | real1 MAE↓ | sync MAE↓ | 13样本均值↓ | 平均纯模型时间* |
|---|---:|---:|---:|---:|
| Metric3D v2 ViT-S | 44.402° | 35.453° | 39.583° | 约103.5 ms |
| DSINE | 44.506° | 36.290° | 40.082° | 约78.0 ms |
| MoGe v1 ViT-L，点图导出法向 | 11.783° | 15.106° | **13.572°** | 约109.2 ms |
| MoGe-2 ViT-S，原生法向头 | 13.855° | 14.935° | 14.436° | 约67.4 ms |
| MoGe-2 ViT-L，原生法向头 | **10.893°** | **10.866°** | **10.878°** | 约180.7 ms |

\* 均含首帧模型warmup，逐样本文件读取和保存不计入纯模型段。

这证明此前DSINE/Metric3D并不足以代表2025--2026强RGB能力线。它不证明MoGe具备本装置上的度量深度，也不能用这些已查看样本选择最终VFM。

证据：`evidence/moge_v1_sfpuel_capability_v1.json`、`evidence/moge2_vits_sfpuel_capability_v1.json`、`evidence/moge2_vitl_sfpuel_capability_v1.json`。完整点图、深度、法向和mask保存在SSD的`runs/geometry_rgb_baselines/`。

## 2. S2：解析SfP、SfPUEL与Poppy

### 2.1 解析SfP

- 固定漫反射＋mask中心凸性规则：13样本平均MAE `70.516°`；
- 两个漫反射＋四个镜面候选逐像素GT Oracle：平均MAE `18.288°`。

固定规则失败说明解析候选本身不能解决真实物体的反射类型和方位歧义；Oracle只描述候选集合的下界，读取GT，不能作为可部署结果。

### 2.2 公开学习方法能力线

| 方法 | real1 MAE↓ | sync MAE↓ | 角色 |
|---|---:|---:|---|
| SfPUEL官方checkpoint | 11.164° | 10.572° | 已发布偏振法向专网 |
| MoGe-2 ViT-L RGB | 10.893° | 10.866° | Poppy的匹配RGB主干 |
| Poppy＋MoGe-2 ViT-L | **8.768°** | **9.134°** | 官方默认100步测试时偏振优化 |

Poppy相对匹配MoGe-2在10/13样本改善，平均MAE降低约`1.913°`，但每样本平均优化时间约`42.73 s`，并在ballblack、kettle和loong上退化。它是必须面对的精度能力线，不是当前单帧前馈部署等价物。

证据：`evidence/analytic_sfp_sfpuel_capability_v1.json`、`evidence/public_polar_capability_summary_v1.json`。Poppy逐样本输出保存在SSD的`runs/geometry_polar_baselines/`。

## 3. S3：彩色DoFP采样与去马赛克

使用规范化合成$4\times4$彩色偏振阵列，对平滑、颜色边缘和偏振边缘场景比较十二通道透明插值与原生超像素Stokes：

| 条件 | 方法 | 偏振边缘Q RMSE↓ | AoLP MAE↓ | 解析候选Oracle法向MAE↓ |
|---|---|---:|---:|---:|
| clean | 十二通道tent插值 | 0.00035 | 0.648° | 0.575° |
| clean | 原生超像素Stokes | **0.00025** | **0.295°** | **0.329°** |
| nominal 12-bit | 十二通道tent插值 | **0.00674** | **6.229°** | **5.473°** |
| nominal 12-bit | 原生超像素Stokes | 0.00823 | 6.931° | 6.258° |
| low light | 十二通道tent插值 | **0.01450** | **13.494°** | **10.941°** |
| low light | 原生超像素Stokes | 0.01776 | 16.214° | 12.828° |

无噪时原生超像素避免了跨边缘混合；加入shot/read噪声后，空间插值的聚合会降低方差，但可能引入边缘偏差。因此实机不能默认“先去马赛克”或“永远保持原生超像素”之一无条件最优，必须在相机实测噪声和边缘区域分表验证。

本实验不是Qiu 2021复现，阵列相位也必须由采购SKU替换。

证据：`evidence/color_dofp_sampling_sweep_v1.json/.csv`。

## 4. S4：积分、断层和尺度锚

带50 mm真实台阶、5°法向噪声、3个无噪深度锚的合成控制：

| 方法 | 全域RMSE↓ | 边缘RMSE↓ | 估计台阶 | 时间 |
|---|---:|---:|---:|---:|
| 透视log-depth LS | 5.518 mm | 10.049 mm | 54.12 mm | 15.7 ms |
| 已知边界加权代理 | 5.000 mm | 9.515 mm | 56.92 mm | 17.2 ms |
| 中心相机ray-plane控制 | **2.063 mm** | **2.182 mm** | 52.14 mm | 38.2 ms |
| 官方BiNI，默认最多150次IRLS | 9.942 mm | 12.585 mm | 65.72 mm | 91.8 ms |

连续曲面5°噪声下，透视LS从1个锚的约1.18 mm降至3/5个锚的约0.59/0.58 mm；0.1 mm锚噪声在本合成设置中不是主要误差源。当前结果支持继续保留中心射线约束和多个真实锚，但不能跨数据声称优于BiNI。

BiNI来自冻结官方仓库。已知边界方法不是Auxiliary Edges复现；后者无官方代码。中心相机控制是独立紧凑实现，不是ICCV 2025官方代码的逐位复现。

另通过数据适配器实际执行了ICCV 2025冻结官方代码：倾斜平面无噪时官方generic/BiNI的scale-aligned MADE均约`1.51e-6 m`；5°法向噪声下分别约`0.323/0.348 mm`。这只证明官方代码接口和中心相机公式可执行，不是DiLiGenT等公开基准复现，也不参与上表台阶排名。

证据：`evidence/normal_integration_supplement_v1.json/.csv`、`evidence/generic_central_official_synthetic_smoke_v1.json`。

## 5. S5：冻结表示抗扰动与可信度

结果由现有B0--B4三seed checkpoint在64个确定性synthetic-development组上生成；不训练新模型，不访问公开real test，不选择新checkpoint。

三seed样本宏平均MAE：

| 表示 | clean | low signal | shot/read | 8-bit | 1°角偏差 | saturation | blur＋shift |
|---|---:|---:|---:|---:|---:|---:|---:|
| B0 S₀ | 22.661° | 24.813° | 22.787° | 22.661° | 22.752° | 22.830° | 24.523° |
| B1 repeat | 22.652° | 24.645° | 22.789° | 22.652° | 22.753° | 22.930° | 24.489° |
| B2 raw4 | 20.707° | 22.923° | 20.786° | 20.707° | 20.751° | 21.056° | 22.010° |
| B3 Q/U | **18.089°** | **19.186°** | **18.217°** | **18.089°** | **18.189°** | **18.564°** | 20.217° |
| B4 Q/U＋valid | 18.167° | 19.326° | 18.236° | 18.167° | 18.231° | 18.690° | **19.994°** |

在该冻结子集上，Q/U相对raw4在七种条件中均为3/3 seed改善，并在clean、低信号、shot/read、1°角偏差和饱和条件下保持最低均值；相对clean的低信号退化约`1.10°`，小于raw4的`2.22°`。blur＋shift是最强扰动，B4仅在这一项比B3均值好约`0.22°`，且只在2/3 seed改善；B4在低信号下为0/3改善，因此固定valid仍不能写成可信度增量。

8-bit行与clean相同，是因为SfPUEL发布PNG本身已经是8-bit，不能据此声称量化无影响；真实10/12-bit RAW仍需重新测量。软协方差代理在B3 clean/blur条件下的AURC约`12.91/15.09`，优于硬valid的`13.33/15.24`；但低信号下硬valid约`13.10`，优于软代理`13.51`。当前不存在跨扰动统一胜出的拒绝规则。

证据：`evidence/sfpuel_corruption_robustness_summary_v1.json/.csv`；完整逐样本结果保存在SSD的`runs/sfpuel_corruption_robustness_v1/`。

## 6. 两项准备工作

### 6.1 完整冻结迁移契约

toy encoder经过head-only优化前后SHA-256一致，encoder梯度全部为空；1/5/10/25/100%场景子集严格嵌套。该结果只验证未来迁移脚本能够审计“完整冻结”，不证明任何目标任务迁移有效。

证据：`evidence/frozen_transfer_harness_smoke_v1.json`。

### 6.2 近场灯位几何覆盖

280 mm有效半径、120×80 mm包络的几何仿真中，50°/70°四灯在上半球和圆柱侧面均达到完整的10%峰值覆盖；15°在圆柱侧面覆盖不足，50°的上半球均匀性优于15°/25°。该结果支持把50°保留为实机pilot中心候选，但不包含实测光谱、驱动、pBRDF、曝光或遮挡，不能冻结机械图和功率。

证据：`evidence/near_field_light_coverage_v1.json/.csv`。

## 7. 总边界

1. S1/S2不同模型的数据、训练和优化预算不匹配，只是能力线；
2. S3--S5与灯位覆盖均为合成诊断；
3. 这些结果不能代替E1相机标定、E2灯光标定、E3扫描误差底线；
4. 最终表示、VFM、可信度阈值、灯位和功率仍只能由自采fit/development按预注册协议冻结；
5. P3迁移必须等待唯一几何checkpoint产生后再正式执行。
