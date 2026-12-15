# 共享偏振编码器：K=1 独立任务基础对照

**更新：** 2026-12-14。三个任务、两种编码器、三个配对 seed，共 **18 个正式 run 已完成**。

**结论：** 新结构提高了两个散射任务的 PSNR，但法向平均误差、散射 SSIM 和执行成本存在退化，当前证据不支持“统一质量提升”。UMPD 的清晰图虽然满足冻结的 30 dB 门槛，保真度仍明显低于旧结构。

> **整合审计边界：**下列数字是提交`ee664daf088ec3efd173bc2a40661e63f96d3aa5`产生的外部运行快照。后续整合审查发现，原K=1源码清单遗漏运行时依赖，配对摘要也未比较已记录的视觉主干哈希；当前脚本已补齐这些检查，因此旧run在重新审计或重跑前不再标记为“当前源码已复验”。历史数值和负结果保留，不据此伪造新结果。

当前审计器对仓库源码、JSON协议和冻结JSON清单按规范LF字节计算SHA-256，并由`.gitattributes`固定检出换行；checkpoint、完整result和数据仍按原始字节哈希。

## 1. 冻结协议与实际执行

- 协议：`configs/shared_encoder_k1_development_v1.json`；SHA-256 为 `56e68c7299410a2ef8b968e21c6b0b9602432c33da678836568915675570a027`。
- `legacy_polar`：原 MiT-B0、12 通道 adapter、scalar addition；SfPUEL 使用 Q/U，UMPD 使用实测 raw4，Cityscapes 使用历史 synthetic raw3＋差分幅度。
- `shared_k1`：统一 Stokes 输入、未知照明 singleton 集合前端、双流 `physics_gate` 融合，接原有任务头。
- 两种模型均冻结相同离线 MiT-B0 视觉主干；原 64 宽任务头的初始化和参数量逐 seed 相同，采样、裁剪及合成计划的 SHA-256 逐对相同。
- 每个任务独立训练自己的权重。K=1 表示一次捕获，不是一个分析器或一盏灯；本轮照明元数据未知。
- batch 8，AdamW，weight decay 0.01，warmup 100，gradient clip 1.0，CUDA BF16；仅使用对齐随机裁剪。
- 物理证据参与前向门控，附加测量/Fresnel/散射分解损失权重为 **0**，保留原任务监督。发布图像未建立完整辐射标定，不能据此声称实测线性物理闭环收益。

| 任务 | fit / development | 分组 | 正式预算 | 验证与 checkpoint 选择 |
|---|---|---|---|---|
| SfPUEL 合成法向 | 17,970 / 2,007 | 3,372 / 368 numeric-source groups | 3,000 步，256 patch，lr 0.0002 | 512 输入，每 600 步；最低 group-macro angular MAE，RMSE 破同分 |
| UMPD 实测水下 | 74 / 20 | 12 / 4 场景 | 1,000 步，256 patch，lr 0.00005 | 短边 384，每 200 步；最高 degraded scene-macro PSNR，且 clean scene-macro PSNR ≥30 dB |
| Cityscapes 合成去雾 | 2,637 / 338 | 15 / 3 城市 | 1,500 步，240 patch，lr 0.0001 | center 240×496，每 300 步；最高 city-macro PSNR，SSIM 破同分 |

UMPD 的 fit 为 62 个 degraded＋12 个 clear，development 为 16 个 degraded＋4 个 clear；采样冻结为 65% degraded scene-equal＋35% clear scene-equal。原生测量通道为 1，重复到 RGB 仅用于复用主干。Cityscapes 保留历史 0/45/90° 合成和 `I0+I90` 显示/残差尺度，不伪造第四分析器；其偏振不是相机实测。

仅使用冻结 fit/development（UMPD validation），公开 test 观测和模型指标未读取。下列对照是同预算重新执行的旧结构，历史结果不参与本轮差值。

## 2. 三 seed 质量

均值与样本标准差来自三个 seed 的 group-macro 指标；它们不是总体置信区间或显著性证明。差值均为 **shared−legacy**。

| 任务与主指标 | legacy | shared | 配对平均差值 | shared 改善 seed |
|---|---:|---:|---:|---:|
| SfPUEL MAE ↓ | 19.518±0.122° | 19.819±0.381° | **+0.301°** | 1/3 |
| UMPD degraded PSNR ↑ | 19.480±0.368 dB | 20.168±0.422 dB | **+0.688 dB** | 3/3 |
| Cityscapes PSNR ↑ | 22.790±0.004 dB | 22.823±0.019 dB | **+0.033 dB** | 3/3 |

配对主指标差值，按各任务冻结 seed 顺序：

- SfPUEL `[20261206, 20261207, 20261208]`：`[+0.4586, +0.4496, −0.0063]°`。
- UMPD `[20261202, 20261203, 20261204]`：`[+0.5449, +0.7490, +0.7697] dB`。
- Cityscapes `[20261209, 20261210, 20261211]`：`[+0.0383, +0.0150, +0.0467] dB`。

其他质量指标必须与 PSNR 一起解释：

| 指标 | legacy | shared | 观察 |
|---|---:|---:|---|
| SfPUEL angular RMSE ↓ | 25.001° | 25.241° | 平均退化 |
| UMPD degraded SSIM ↑ | 0.58189 | 0.57690 | 平均差 −0.00499；1/3 seed 改善 |
| UMPD clean PSNR ↑ | 37.084 dB | 32.239 dB | 六个选中 checkpoint 均满足 30 dB，但 shared 保真度更低 |
| UMPD clean SSIM ↑ | 0.89360 | 0.61076 | 清晰内容退化明显 |
| Cityscapes SSIM ↑ | 0.81046 | 0.80854 | 平均差 −0.00192；0/3 seed 改善 |

UMPD degraded 输入基线为 16.760 dB / 0.44753 SSIM，Cityscapes 输入为 11.533 dB / 0.68888 SSIM；两种结构都优于输入，但这不能替代新旧结构的质量比较。

## 3. 参数、显存与时长

| 模块 | legacy 参数 | shared 参数 |
|---|---:|---:|
| Encoder 总参数 | 4,685,796 | 4,898,952 |
| Encoder 可训练参数 | 1,366,404 | 1,579,560 |
| 原法向头 | 402,051 | 402,051 |
| 原恢复头 | 403,587 | 403,587 |

新 encoder 增加 213,156 参数，总量约 +4.55%。本轮不是容量匹配的物理组件归因，也不是三任务共用一套已训练权重的参数节省实验。

设备为 NVIDIA GeForce RTX 5090 D v2，torch 2.11.0+cu128。延迟为 batch 1、5 次 warmup 后 20 次同步 host wall time 的中位数，再对三个 run 取均值；包括输入适配、encoder 和原头，不含图像 IO。BF16 autocast，Stokes 计算 FP32，关闭 TF32 卷积。

| 任务（验证输入） | 延迟 ms：legacy / shared | 训练＋验证峰值 MiB：legacy / shared | 单 run 平均训练＋验证 s：legacy / shared |
|---|---:|---:|---:|
| SfPUEL（512×512） | 3.562 / 11.171 | 302.1 / 965.7 | 305.8 / 379.9 |
| UMPD（384×459） | 3.649 / 10.718 | 314.0 / 928.3 | 89.9 / 91.6 |
| Cityscapes（240×496） | 4.516 / 13.668 | 284.8 / 849.2 | 121.0 / 125.7 |

显存取三 seed 的最大值，包含训练和验证，不是部署推理显存。训练时长包括 scheduled development 和 checkpoint 保存，排除模型构建和最终延迟 benchmark；18 个 run 累计约 55.7 分钟。当前延迟与峰值显存约为旧结构的三倍，需要与质量增量共同权衡。

## 4. 验证与复现

- 本轮验收时 **82 项单元测试通过**，包括完整观测快路径与逐像素 WLS 的解/梯度一致性、原生 raw3 重投影、分组指标、UMPD eligibility 和配对采样独立性；后续加入受控仿真测试后，完整套件为99项且通过。
- 六个现存数据端到端 `--smoke-steps 3` 通过，使用独立目录，不作为正式质量结果。
- 原提交对18个正式run的完整预算和每次development样本ID进行了核对，并重放采样计划、头初始化、checkpoint选择和权重哈希；整合后的更严格源码/主干检查仍需访问外部完整run后重新执行。
- 每次训练的冻结视觉主干 SHA-256 不变，主干无梯度；shared 集合前端实际更新，裁剪梯度有限。

仓库根目录执行：

```bash
export PYTHONPATH=$PWD/polar_representation/src
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
PY=/mnt/ssd/polycamera_offline/envs/polrep/bin/python

$PY polar_representation/scripts/run_shared_encoder_k1.py --task all --audit-only
$PY polar_representation/scripts/run_shared_encoder_k1.py --task all --mode all --smoke-steps 3
$PY polar_representation/scripts/run_shared_encoder_k1.py --task all --mode all
$PY polar_representation/scripts/summarize_shared_encoder_k1.py \
  --task all --output polar_representation/evidence/shared_encoder_k1_summary_v1.json
```

完整 run、逐样本 development 指标、`best.pt` / `diagnostic_best.pt` 和可恢复的 `last.pt` 保留在：

```text
/mnt/ssd/polycamera_offline/runs/shared_encoder_k1_development_v1/
```

紧凑证据：[`evidence/shared_encoder_k1_summary_v1.json`](evidence/shared_encoder_k1_summary_v1.json)，其中保留原数字并显式记录当前未复验状态。结构说明：[`NETWORK_DESIGN.md`](NETWORK_DESIGN.md)。

## 5. 后续判断

本轮证明三个独立 K=1 任务能够接入同一结构并完成真实预算训练；没有解决统一质量问题。下一轮应先用容量匹配的 canonical/additive、learned-gate 和 physics-gate 对照定位法向退化，并同时评估 UMPD 的清晰保真和 SSIM，再考虑多帧或完整冻结迁移。跨照明、联合训练、迁移和标定物理收益仍需各自对应的实验。

后续独立协议已完成24个受控仿真物理损失run：额外测量监督降低probe残差，但全部损失相对同结构task-only的法向MAE +6.330°、散射PSNR −0.428 dB，均0/3改善。软件闭环通过，质量Gate未通过；细节及实拍接续见 [`SIMULATION_PHYSICS_ABLATION_RESULTS.md`](SIMULATION_PHYSICS_ABLATION_RESULTS.md)。两轮数据/辐射口径不同，各自保留原冻结协议与证据。
