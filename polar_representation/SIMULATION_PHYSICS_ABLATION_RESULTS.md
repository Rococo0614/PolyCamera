# 受控仿真：物理损失配对消融结果

**更新：** 2026-12-14。两任务、四种损失模式、三个配对 seed，共 **24 个正式 run 完成并通过统一审计**。

**结论：** 测量重投影监督降低了编码器 Stokes probe 的残差，但额外物理损失没有带来最终任务质量增量。全部损失相对 `task_only` 的法向 MAE 增加 **6.330°**，去雾 PSNR 下降 **0.428 dB**，两个任务均为 **0/3 seed 改善**。去雾清晰保真提高，但退化图像的 PSNR、SSIM 和形成闭环残差同时变差。软件闭环已经验收，附加损失的质量 Gate 未通过。

> **整合审计边界：**下列数字是提交`ee664daf088ec3efd173bc2a40661e63f96d3aa5`产生的外部运行快照。整合后修复了共享输入和一致性损失中的无效像素多尺度不确定度池化；当前源码哈希因此与原run不同。完整外部run未在本机重跑，原负结果继续作为历史快照保留，但不标记为“修复后代码已复验”。

## 1. 冻结协议与对照含义

- 协议：[`configs/simulation_physics_ablation_v1.json`](configs/simulation_physics_ablation_v1.json)，SHA-256：`c5bee878c4c02701f3472f02a19db7cb985b6cf88e6faeb2ca2ca5fe137e64d1`。
- 沿用基础协议的共享 `physics_gate` 编码器和原 64 宽任务头；旧协议 SHA-256 仍为 `56e68c7299410a2ef8b968e21c6b0b9602432c33da678836568915675570a027`。
- 所有模式具有相同偏振输入、集合前端、双流融合和硬 Stokes 合法域。`task_only` 是关闭附加损失的同结构偏振基线；本实验归因额外损失，与历史 S₀/raw4/Q-U 输入对照互补。
- 两任务各自训练独立权重，K=1 表示一次捕获。四个分析器属于同一帧；当前精度结果只覆盖单帧路径。
- 配对 seed：`[20261221, 20261222, 20261223]`；每个 run 固定 **800 步、batch 4、128×128**，在 **200/400/600/800** 步评价。
- 相同离线 ImageNet MiT-B0 视觉主干冻结；完整模型/任务头初始化、训练采样、实际噪声观测和 development 观测逐 seed 配对。
- AdamW、weight decay 0.01、warmup 50、gradient clip 1.0、CUDA BF16，物理计算 FP32；几何/散射学习率分别为 0.0002/0.0001。

| 模式 | 测量项系数 | 方差权重 | 任务物理项实际系数 |
|---|---:|---|---|
| `task_only` | 0 | — | 0 |
| `measurement` | 0.001 | 每 sample/analyzer/band 空间均匀 | 0 |
| `measurement_noise` | 0.001 | 局部校准方差 | 0 |
| `measurement_noise_task` | 0.001 | 局部校准方差 | 几何 0.0002 / 散射 0.001 |

均匀控制也使用校准噪声尺度，两种测量模式只改变权重的空间分布。四尺度 Smooth-L1 重投影仅聚合有效观测，空间方差采用保守统计，不作独立像素均值方差假设。

## 2. 仿真、数据与选择规则

### 2.1 已知相机的几何型面

- fit/development 为 **1,024/128** 个合成实例，分为实际透视平面、平滑 log-depth quadratic、waves 和 bowl；development 每类 32 个。
- 128 输入的焦距为 409.6 pixel，中心深度 0.35–0.45 m；已知介质漫反射偏振，折射率 1.5，配非偏振方向光和随机纹理/曝光。
- 保留 masked cosine 法向监督，附加任务项为真实透视 log-depth 梯度的可积性；采用有符号分母 floor 0.2 和中心/四邻域共同有效域。
- 按 development **instance-macro angular MAE 最小**选择 checkpoint，angular RMSE 破同分。本文的 MAE/RMSE 均以度计。

这里具有已知型面、内参和射线，尚未模拟完整近场 LED/pBRDF、遮挡或断层；可积性结果不等同毫米级表面精度。

### 2.2 线性偏振散射

- 使用既有 Cityscapes **train-city** 冻结缓存：**2,637 fit**、**338 degraded development**；在三个 development 城市各取 16 个来源实例生成清晰保真子集，共 **48 clear**。这 48 个是 development 来源的清晰条件，不是额外独立来源。
- 逆 sRGB 的清晰图作为假想线性辐射；缓存 `t_ref` 通过 `-log(t_ref)/0.01` 提供合成深度。训练随机 128 crop，development 固定 128 中心 crop；清晰训练混合概率 35%。
- 最终清晰 RGB 使用 MSE＋0.1 L1 监督。形成项由最终恢复图、已知合成 clean Q/U、透射率和积累背散射重建到达传感器的 Stokes，再投影回分析器。
- `clean_qu`、`transmission`、`backscatter` 是 loss/诊断标签；推理只读取模拟观测、观测估计的显示图及校准响应/方差，组件标签不进入编码器。
- 按 degraded **city-macro PSNR 最大**且 clear **city-macro PSNR ≥30 dB**选择，SSIM 破同分；无合格 checkpoint 则仅保留诊断。本次全部 12 个散射选中 checkpoint 和固定 800 步 checkpoint 均合格。
- PSNR/SSIM 比较的是**最终恢复图与清晰 GT**，在线性 RGB、data range 1 上计算；probe 指标只诊断测量拟合。

本轮是新生成的 calibrated raw4 散射，不能与历史 processed-image synthetic raw3 的 PSNR 直接相减，也不代表真实 Cityscapes 或水下辐射。

### 2.3 传感器边界

四方向为 0/45/90/135°，包含已知角偏差、方向/波段增益和二向色性；photon scale 8,000、读噪声 2 electron、12-bit 量化。方差在模拟期望辐射处计算，属于 **oracle-noise** 条件；裁剪与量化端点显式 mask。分析器图像已配准，未包含 DoFP 空间采样和去马赛克。网络使用 S₀/S₁/S₂、带符号 Q/U 和 DoLP，不宣称完整 Stokes DoP。

## 3. 质量选择 checkpoint 的结果

均值±样本标准差来自三个 seed；它们是描述性统计，不构成显著性结论。物理残差在同一质量选择 checkpoint 上汇报。

### 3.1 几何

| 模式 | MAE ↓ | angular RMSE ↓ | probe 标准化 RMS ↓ | curl_abs ↓ |
|---|---:|---:|---:|---:|
| `task_only` | **20.623±0.277°** | 21.448° | 95.284 | 1.396084 |
| `measurement` | 26.952±0.114° | 27.528° | 10.580 | 0.411705 |
| `measurement_noise` | 26.952±0.114° | 27.527° | 10.564 | 0.411720 |
| `measurement_noise_task` | 26.953±0.112° | 27.528° | 10.940 | 0.333826 |

全部损失相对基线：MAE **+6.329645±0.386803°**，probe RMS **−84.344277**，curl_abs **−1.062258**；质量改善 0/3，probe 和 curl 残差降低均为 3/3。GT 的 curl_abs 为 `8.20956e-6`；预测仍远离该水平。curl 使用归一化相机坐标，数值不具毫米误差含义。

### 3.2 散射恢复

| 模式 | degraded PSNR ↑ | degraded SSIM ↑ | clear PSNR ↑ | clear SSIM ↑ |
|---|---:|---:|---:|---:|
| `task_only` | **21.414±0.206 dB** | **0.41278** | 31.612±1.202 dB | 0.72867 |
| `measurement` | 21.043±0.167 dB | 0.36752 | 31.623±1.356 dB | 0.73632 |
| `measurement_noise` | 21.054±0.172 dB | 0.36854 | 31.640±1.653 dB | 0.73558 |
| `measurement_noise_task` | 20.986±0.163 dB | 0.38062 | **37.065±1.087 dB** | **0.88568** |

| 模式 | probe 标准化 RMS ↓ | 最终恢复图的 formation 标准化 RMS ↓ |
|---|---:|---:|
| `task_only` | 81.883 | **6.029432** |
| `measurement` | 12.306 | 6.437897 |
| `measurement_noise` | 12.357 | 6.431499 |
| `measurement_noise_task` | 12.418 | 6.455356 |

全部损失相对基线：PSNR **−0.428178±0.055875 dB**，SSIM **−0.032164**，clear PSNR **+5.452563 dB**、clear SSIM **+0.157010**。probe RMS 降低 3/3，但 degraded formation RMS **+0.425925**，三个 seed 均变差。最终恢复图的物理闭环没有改善，不能将 probe 的改善推广到整个任务。

degraded 输入为 12.161 dB / 0.47005 SSIM；四组恢复 PSNR 均高于输入，SSIM 均低于输入。GT formation 标准化 RMS 为 **1.000041**，与传感器噪声尺度相符；预测残差仍约为其六倍。

### 3.3 逐层增量与选中时刻

差值均为 **后者−前者**；改善数按 MAE 降低 / degraded PSNR 提高计，全部配对均 eligible。

| 对照 | 几何 MAE 差值 | 改善 seed | 散射 PSNR 差值 | 改善 seed |
|---|---:|---:|---:|---:|
| `measurement` − `task_only` | +6.328835° | 0/3 | −0.371222 dB | 0/3 |
| `measurement_noise` − `task_only` | +6.328770° | 0/3 | −0.360425 dB | 0/3 |
| 全部损失 − `task_only` | +6.329645° | 0/3 | −0.428178 dB | 0/3 |
| `measurement_noise` − `measurement` | −0.000065° | 2/3 | +0.010797 dB | 3/3 |
| 全部损失 − `measurement_noise` | +0.000875° | 1/3 | −0.067753 dB | 0/3 |

局部噪声权重相对均匀控制的散射增量很小，且仍低于 task-only。可积性使 curl_abs 额外降低 0.077894（3/3），法向没有稳定增量；散射形成项改善 clear 保真和相对 noise 模式的 degraded SSIM，但 PSNR 退化，degraded formation RMS 平均增加 0.023857。

| 任务 / 模式 | seed 20261221 | seed 20261222 | seed 20261223 |
|---|---:|---:|---:|
| geometry / `task_only` | 800 | 800 | 800 |
| geometry / `measurement` | 600 | 200 | 600 |
| geometry / `measurement_noise` | 600 | 200 | 600 |
| geometry / 全部损失 | 600 | 200 | 600 |
| dehaze / `task_only` | 600 | 800 | 800 |
| dehaze / `measurement` | 800 | 800 | 600 |
| dehaze / `measurement_noise` | 800 | 800 | 600 |
| dehaze / 全部损失 | 800 | 800 | 800 |

## 4. 固定 800 步结果

不同模式的质量最优时刻不同，因此另外保留全部模式在相同最终预算上的质量和残差。

| 几何模式 | MAE ↓ | probe 标准化 RMS ↓ | curl_abs ↓ |
|---|---:|---:|---:|
| `task_only` | **20.623016°** | 95.284 | 1.396084 |
| `measurement` | 27.053099° | 7.324 | 0.401536 |
| `measurement_noise` | 27.053833° | 7.422 | 0.401383 |
| 全部损失 | 27.055956° | 7.820 | 0.318731 |

| 散射模式 | degraded PSNR ↑ | degraded SSIM ↑ | clear PSNR ↑ | probe RMS ↓ | formation RMS ↓ |
|---|---:|---:|---:|---:|---:|
| `task_only` | **21.412632 dB** | **0.40228** | 31.868 dB | 81.583 | **6.078171** |
| `measurement` | 21.039487 dB | 0.37343 | 31.857 dB | 12.105 | 6.405515 |
| `measurement_noise` | 21.049703 dB | 0.37436 | 31.862 dB | 12.164 | 6.398597 |
| 全部损失 | 20.986263 dB | 0.38062 | **37.065 dB** | 12.418 | 6.455356 |

全部损失−task-only：几何 MAE **+6.432940°**、curl_abs **−1.077354**；散射 PSNR **−0.426369 dB**、SSIM **−0.021665**、clear PSNR **+5.196787 dB**、formation RMS **+0.377185**。两个任务仍为 0/3 主指标改善；与质量选择结果的方向一致。

## 5. 容量与执行成本

四模式的 encoder 均为 **4,898,952** 参数，其中可训练 **1,579,560**；法向头 **402,051**，恢复头 **403,587**，两个头的全部参数可训练。原头容量与基础实验一致。

设备为 RTX 5090 D v2，torch 2.11.0+cu128。时长为每 run 的训练、四次 development 和阶段 checkpoint 写盘，不含模型构建和最终审计；显存为训练/验证峰值，取三 seed 最大值。

| 模式 | geometry 平均 s / 峰值 MiB | dehaze 平均 s / 峰值 MiB |
|---|---:|---:|
| `task_only` | 52.19 / 4530.7 | 64.48 / 4550.1 |
| `measurement` | 48.89 / 4530.5 | 61.70 / 4548.8 |
| `measurement_noise` | 49.65 / 4530.5 | 61.71 / 4548.8 |
| 全部损失 | 51.07 / 4530.5 | 63.10 / 4548.8 |

24 个 run 累计训练/development wall time **1,358.375 s，约 22.64 分钟**。本轮未测部署推理延迟，时长不能解释为帧率或严格的损失项加速收益。

## 6. 审计、证据与复现

- 八种独立三步 CUDA smoke 及其配对汇总通过；smoke 单独保存，只作为执行检查。
- 全部 **99 项单元测试通过**。新增 17 项覆盖非理想响应的带符号 Stokes 恢复、噪声统计、真正透视平面、可积/不可积解析控制、缺失方差聚合、形成项对最终预测的梯度、组件标签隔离、采样配对和审计错误拒绝。
- 24 个正式 run 的配置/训练代码 SHA-256、800 步观测记录和四次 development ID/聚合均通过核对。
- 重放采样计划，核对实际逐 batch 哈希和完整初始化；同 seed 四模式容量、训练和 development 观测一致。
- 视觉主干未变化且无梯度，集合前端实际更新，梯度有限；测量开启组四个 physical probe 均有非零梯度并实际更新。
- 从逐实例指标重算 instance/city macro，重放 checkpoint 选择，核对选中权重文件和完整 result SHA-256。全部 24 个选中 checkpoint 合格。
- 仅使用合成几何和既有 Cityscapes train-city fit/development；公开 test 观测与模型指标未访问。

仓库根目录运行：

```bash
export PYTHONPATH=$PWD/polar_representation/src
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
PY=/mnt/ssd/polycamera_offline/envs/polrep/bin/python

$PY polar_representation/scripts/run_simulation_physics_ablation.py --task all --audit-only
$PY polar_representation/scripts/run_simulation_physics_ablation.py --task all --mode all --smoke-steps 3
$PY polar_representation/scripts/run_simulation_physics_ablation.py --task all --mode all
$PY polar_representation/scripts/summarize_simulation_physics_ablation.py \
  --task all --output polar_representation/evidence/simulation_physics_ablation_summary_v1.json
$PY -m unittest discover -s polar_representation/tests -p 'test_*.py'
```

训练入口验证完成 run 的 provenance 后自动跳过；部分 run 从同目录 `last.pt` 恢复。完整 run、逐实例 development、`best.pt` / `diagnostic_best.pt` / `last.pt` 保留在 `/mnt/ssd/polycamera_offline/runs/simulation_physics_ablation_v1/`，smoke 位于其 `execution_smoke_3/` 子目录。Git 只保存代码、冻结配置和紧凑汇总。

紧凑证据：[`evidence/simulation_physics_ablation_summary_v1.json`](evidence/simulation_physics_ablation_summary_v1.json)，其中显式记录当前未复验状态。旧18-run基础对照：[`SHARED_ENCODER_K1_RESULTS.md`](SHARED_ENCODER_K1_RESULTS.md)。

## 7. 软件收束与实拍接续

当前证据支持“物理规则已真实进入训练、可微且可审计”，尚不支持“物理残差下降必然改善输出”。错误但可积的法向也能有小 curl；probe 拟合的是传感器 Stokes，不能替代法向或清晰图质量。现有日志没有定位唯一退化机制，后续若研究容量/融合/梯度权衡，应另立只使用 fit/development 的冻结协议。

本轮权重、预算和负结果作为软件基线归档。实拍从测量与模型适用性开始，保留当前 encoder/原头作对照，再决定附加损失是否适合实机数据。

| 顺序 | 实拍工作 | 可验收交付物 |
|---|---|---|
| 1. 采集条件冻结 | 按 `hardware/dual_mode_v6_design_plan.md` 的 G0/G5 确认实际相机 SKU、单色/彩色、镜头/对焦、工位、RAW/触发、曝光/功率和介质条件 | 相机/灯/样件坐标链与不可变采集配置；名义 CAD 变换和实测变换分开 |
| 2. 测量标定 | 暗场、多曝光平场、旋转偏振片和重复观测；估计黑电平、线性、角零点、响应矩阵、shot/read 噪声及温漂 | 实测 A、噪声/协方差、坏点/饱和 mask；原生 DoFP 与去马赛克误差单独诊断 |
| 3. GT 与射线 | 标定内参/射线和分析器参考系；球、平面、台阶重扫/拆装/配准，记录独立真实尺度锚 | 扫描与配准误差底线、固定共同有效域、相机坐标 GT |
| 4. 仿真—实测匹配 | 用实测响应/噪声/射线另立标定匹配仿真；核验实际入射偏振、材料与近场灯模型的适用性 | 标准件的 S₀、带符号 Q/U、残差和法向误差对照；模型不适用域显式记录 |
| 5. 自采配对训练 | 按对象身份冻结 fit/development/test；先比较 S₀/repeat/raw4/Q-U，再以同 encoder/原头比较附加 loss 开关 | 同预算三 seed 的最终质量＋测量/任务残差；参数、阈值和 checkpoint 规则在 test 前冻结 |
| 6. 单曝光系统验收 | 离线固定灯配置后 K=1 捕获；分层计时采集、RAW/Stokes、网络、积分和显示 | 法向、真实锚深度/可见表面、覆盖率、失败区和端到端延迟；顺序多灯另列上界 |
| 7. 有限散射/迁移 | 几何 Gate 通过后，接入一个真实散射任务与完整冻结迁移 | 独立清晰/介质参考、模型可辨识条件及同容量新头质量；合成 oracle 分量不充当实机输入 |

每帧绑定 `frame_id/mode_id/station_id/camera_id/lens_id/focus_id/light_state_id/medium_scene_id/calibration_id/acquisition_config_id`。连续帧用于测噪声，独立对象/session 用于统计；已查看公开 test 不参与后续选择。实拍物理收益必须同时满足质量和测量/几何证据。
