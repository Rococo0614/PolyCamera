# P20：紧凑偏振三维软件前置实验

**冻结日期：** 2026-12-04

**范围：** 用户负责设备采购、标准件、结构光相机和机械图；本阶段只推进RGB几何基线、偏振表示、法向积分和RAW不确定度软件链。

## 1. RGB公开基线准备

官方仓库已缓存到SSD，不写入Git：

| 方法 | revision | 角色 | 状态 |
|---|---|---|---|
| DSINE | `ef0c2afa...` | 单RGB法向 | 官方checkpoint已下载并完成13样本能力运行 |
| Metric3D v2 | `eb5b6fac...` | 单RGB度量深度＋法向 | ViT-S checkpoint已下载并完成13样本能力运行 |
| MoGe | `74fbce05...` | 单RGB点图 | 原始ViT-L checkpoint及13样本能力运行已完成；MoGe-2另作补充能力锚 |

同一输入契约由`prepare_rgb_geometry_baseline_inputs.py`生成：四方向RGB均值得到同传感器$S_0$显示图，并保存GT法向、mask和相机JSON。当前SfPUEL release无标定内参，能力运行统一假设60°水平FOV；因此深度不作为度量结论，正式自采数据必须使用实测$K$。

在已被历史查看的SfPUEL real1/sync 13样本上，结果仅作能力诊断：

| 模型 | real1 MAE↓ | sync MAE↓ | 13样本均值 | 纯模型平均时间 |
|---|---:|---:|---:|---:|
| Metric3D v2 ViT-S | 44.402° | 35.453° | 39.583° | 约103.5 ms（含首帧warmup） |
| DSINE | 44.506° | 36.290° | 40.082° | 约78.0 ms（含首帧warmup） |

两模型明显弱于偏振专网和本地B2 raw4，说明这些对象上单RGB零样本法向仍有较大空间；但数据和test已查看，不能据此挑VFM或结构。新自采对象上将使用实测内参、固定全局法向坐标转换和预注册模型版本。

证据：

- `evidence/metric3d_v2_sfpuel_capability_v1.json`
- `evidence/dsine_sfpuel_capability_v1.json`
- SSD完整输出：`runs/geometry_rgb_baselines/`

## 2. 偏振输入表示开发集矩阵

在冻结的SfPUEL synthetic fit/development、MiT-B0、相同12通道adapter、64宽法向头、3000步和三配对seed下，补充B3/B4：

| 模式 | 输入 | development MAE↓ |
|---|---|---:|
| B0 | $S_0$ | 24.526° |
| B1 | repeat $S_0$ | 24.499° |
| B2 | raw4 | 22.224° |
| B3 | RGB-wise $Q/U$ | **19.519°** |
| B4 | $Q/U$＋固定低$S_0$/饱和/合法域＋signal quality | 19.631° |

B3相对B0、B1和B2在三个seed上均改善，平均比raw4低约2.706°。B4没有在三个seed上稳定胜过B3，说明当前固定解析valid规则不提供额外收益，不能写成质量门控已成立。

该结果只来自合成development。real1/sync继续关闭，不允许用它们选择表示、valid阈值、预算或checkpoint。正式自采RAW需重新验证Q/U是否优于raw4。

紧凑证据：`evidence/sfpuel_geometry_representation_summary_v1.json`；六个单seed完整结果与checkpoint保留在SSD的`runs/sfpuel_geometry_representation_v1/`。

## 3. RAW噪声传播仿真

`measurement.py`实现：

- 非理想方向增益/角度零点响应矩阵；
- 加权最小二乘Stokes；
- Stokes协方差；
- Q/U、DoLP和AoLP一阶误差传播；
- shot noise、read noise、量化、低截断和饱和仿真。

在DoLP=0.1、AoLP=30°、无角度偏差的示例中：

| $S_0$ | AoLP Monte-Carlo MAE | 预测AoLP std | DoLP RMSE |
|---:|---:|---:|---:|
| 0.03 | 23.90° | 26.63° | 0.0891 |
| 0.12 | 11.37° | 13.00° | 0.0437 |
| 0.50 | 5.06° | 6.33° | 0.0212 |

趋势支持“低$S_0$时归一化偏振角不可靠”，但参数仍为仿真值，不能替代实机暗场、灰板和已知偏振角标定。

证据：`evidence/measurement_uncertainty_sweep_v1.json/.csv`。

## 4. 法向积分与尺度锚

`geometry.py`实现：

- 正交法向积分；
- 透视对数深度梯度；
- mask与置信度加权稀疏最小二乘；
- 真实深度锚；
- 深度到法向、法向/深度指标和scale-shift Oracle。

合成平面、连续型面和带台阶型面已完成噪声与无效区扫描。透视log-depth在无噪倾斜平面上RMSE约`4.6e-7`，5°法向噪声下约`7.1e-4`；连续型面无噪约`1.5e-4`。带台阶表面对法向噪声敏感，说明正式实验必须比较BiNI、Auxiliary Edges和通用中心相机积分，并显式使用边界/断层信息。

`naive_orthographic_pixel_height`只作为把透视法向错误套入像素高度积分的误用控制，不是公平的正交基线。

证据：`evidence/normal_integration_synthetic_sweep_v1.json/.csv`。

## 5. 当前结论与下一入口

1. RGB公开基线代码链已跑通三项；补充实验进一步加入MoGe-2、Poppy和解析SfP能力线；
2. 合成development上Q/U成为新的双候选之一，但不打开公开真实test；
3. 固定解析valid未通过额外增量，正式可信度必须由自有RAW噪声和几何误差重新建立；
4. 透视积分和尺度锚实现已通过单元测试，公开积分方法待接入；
5. 等用户完成相机、标准件、扫描仪和机械结构后，直接接入同一manifest、坐标和输出契约，不重新扩展实验方向。

后续S1--S5补充实验、彩色DoFP采样、公开积分对照、冻结契约和灯位覆盖见`P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md`。
