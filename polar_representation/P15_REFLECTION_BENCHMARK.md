# P15：玻璃反光恢复完整Benchmark与消融协议

**冻结日期：** 2026-12-01
**状态：** 能力线与紧凑三seed归因线已完成；全尺寸DIRS同架构归因在2000步仍未收敛，按冻结停止规则记为计算受限，不进入三seed扩展。
**主设备：** NVIDIA GeForce RTX 5090 D v2，24,455 MiB；Linux；CUDA 12.8；PyTorch 2.11.0。

## 1. 本实验回答什么

玻璃反光恢复实验分成两条互不替代的证据线：

1. **能力线：** 在公开checkpoint及其明确协议下复核当前任务上限，并保存表格、逐图结果和时延；
2. **归因线：** 在同一DIRS架构、同一数据划分、训练预算和任务损失下，比较纯RGB、容量控制、
   正确偏振以及错配/方向控制，回答增益是否真正来自当前样本的偏振测量。

能力线绝对分数不能替代归因线；跨数据集方法不能与PolaRGB结果直接排榜。

## 2. 当前SOTA审计

截至2026-12-01，在PolaRGB上找到的公开最高报告是DIRS-PAIR偏振扩展：

| 方法 | 数据/协议 | PSNR↑ | SSIM↑ | LPIPS↓ | 状态 |
|---|---|---:|---:|---:|---|
| PolarFree | 论文PolaRGB | 22.44 | 0.8681 | 0.1325 | CVPR 2025；官方代码/权重 |
| PolarAPP | 论文PolaRGB DfP | 22.90 | 0.871 | 0.129 | ECCV 2026；公开权重可加载，但本地发现RGB/BGR接口与100/188协议歧义 |
| DIRS-PAIR | 论文PolaRGB test | **25.73** | **0.925** | **0.065** | 2026预印本；官方代码/权重 |
| PSTM/PANet | GlassPol | 31.11 | 0.895 | 0.094 | CVPR 2026；不同数据集，不与PolaRGB排名 |

DIRS论文中的PolarFree为`22.90/0.878/0.103`，与PolarFree官方论文及本地执行不一致；因此必须在共同
输入分辨率和指标实现下重算，不直接采用论文差值。

## 3. 已完成本地能力复核

DIRS官方revision：`f80dd8e42497e5bcd6a202e947c4a530ded9c073`。
官方偏振checkpoint SHA-256：`245746cc1bdf98447b722712dfce74460ac9cd37b2ed0cdb1eafd838ba0f6880`。
Swin先验 SHA-256：`4f39390961a566201eb2b691f4608644abdeaf0b4fc318f9f386d44dd0cbbaf2`。

PolaRGB release test共188 captures / 8 scenes；四方向使用PIL bicubic缩放至384×480；输入为
`mean4`、`concat(I0,I90)`和`concat(I45,I135)`；FP32。

| 本地结果 | sample-micro | scene-macro | 8场景cluster 95%区间 |
|---|---:|---:|---:|
| DIRS PSNR | **25.573 dB** | 27.060 dB | [23.762, 29.378] |
| DIRS SSIM | **0.92520** | 0.93873 | [0.90752, 0.95738] |
| DIRS LPIPS | **0.06534** | 0.04596 | [0.02823, 0.08826] |
| DIRS CIEDE2000 | 4.261 | 3.701 | [2.794, 4.916] |
| stored RGB PSNR | 15.768 dB | 17.332 dB | [13.248, 18.798] |
| mean4 PSNR | 15.743 dB | 17.298 dB | [13.224, 18.766] |

本地结果与论文`25.73/0.925/0.065`基本一致。该比较是官方偏振模型相对输入图的能力增量，**不是**
同架构、同训练的RGB-only因果消融。

### 3.1 RTX 5090时延（384×480，batch 1，FP32）

| 阶段 | mean | p50 | p95 | max |
|---|---:|---:|---:|---:|
| 四文件解码/resize | 116.84 ms | 115.15 | 131.84 | 155.12 |
| pageable H2D | 45.91 ms | 52.12 | 60.22 | 78.47 |
| DIRS纯计算 | 122.80 ms | 121.42 | 133.14 | 136.07 |
| 顺序总链路 | 285.55 ms | 287.39 | 314.00 | 333.97 |

原生输入的单样本对齐resize为1056×1248，FP32峰值显存约15.72 GB，纯计算约1.36秒；这只是显存
边界诊断，正式原生协议将改用pad/crop后在原像素区域计分，避免把上采样称作native。

证据：`evidence/dirs_polarized_official_test_384_v1.json`；逐图输出在SSD：
`/mnt/ssd/polycamera_offline/runs/dirs_polarized_official_v1/outputs_384/`。

### 3.2 共同384×480 tensor-bilinear协议能力表

为避免把DIRS官方PIL-bicubic结果与PolarFree tensor-bilinear结果混为同一协议，另行重跑DIRS。下表
所有输入与GT均使用`torch bilinear, align_corners=False`至384×480，float RGB指标/LPIPS实现一致；
PolarFree执行三个扩散seed，DIRS为确定性checkpoint：

| 方法 | PSNR↑ | SSIM↑ | LPIPS↓ | CIEDE2000↓ |
|---|---:|---:|---:|---:|
| stored RGB input | 15.721 | 0.7693 | 0.2252 | 11.537 |
| mean4 input | 15.696 | 0.7690 | 0.2255 | 11.577 |
| PolarFree（3 seed均值） | 21.803 | 0.8454 | 0.1367 | 6.325 |
| DIRS-PAIR（同bilinear输入） | **25.103** | **0.9123** | **0.0673** | **4.369** |

按同一capture配对，DIRS相对PolarFree平均`+3.301 dB`，scene-macro差`+3.367 dB`，8场景cluster
95%区间`[+2.046,+4.832]`；PSNR在91.0%的captures为正。SSIM平均`+0.0669`，LPIPS平均
`−0.0694`，CIEDE2000平均`−1.956`。17个PSNR负差样本主要位于scene 06与01；固定失败图仍使用
预注册的官方PIL-bicubic DIRS选择，不据共同协议结果重新挑图。

共同resize使PolarFree从native官方约22.44 dB降至21.80 dB；因此论文native、共同resize与原生
部署三种协议继续分列，不能把共同resize结果替换成官方native结果。

证据：`evidence/polarfree_common_384_v1.json`、
`evidence/dirs_polarized_official_test_384_bilinear_common_v1.json`、
`evidence/reflection_capability_bilinear_common_summary_v1.json`。

### 3.3 已训练模型的输入敏感性诊断

以下操作都使用**已经以完整偏振训练好的checkpoint**，只说明模型依赖哪些输入，不是公平RGB重训练：

| DIRS checkpoint输入 | PSNR | 相对完整偏振 |
|---|---:|---:|
| 完整raw4 | 25.573 | — |
| 非物理配对`[I0,I45]/[I90,I135]` | 25.201 | −0.372 dB |
| 只保留`[I0,I90]`一组 | 24.989 | −0.584 dB |
| 同场景错误capture | 24.299 | −1.274 dB |
| stored RGB重复填满方向分支 | 22.395 | −3.178 dB |
| mean4重复填满方向分支 | 22.381 | −3.192 dB |
| 方向分支全零 | 8.058 | −17.515 dB |

PolarFree checkpoint在384协议下完整偏振为21.805 dB；RGB重复为21.566、零偏振为20.678、非法配对
为21.799。DIRS对样本对应与方向内容更敏感，PolarFree对非法配对几乎不敏感；但只有重新训练的
B0--B5矩阵才能作因果归因。

### 3.4 PolarAPP公开release审计

PolarAPP revision为`59ed5795ddb42990b46b6ed8a7fac85a05836a7a`；DemNet/TaskNet/FANet三个公开
checkpoint的SHA-256与Hugging Face模型卡完全一致。直接执行当前公开README命令，在完整188张上仅得
`15.8400 dB / upstream SSIM 0.7477 / LPIPS-Alex 0.3658`，并出现明显青色偏移，不能复现论文。

源/权重接口审计显示：当前PIL loader输出RGB，而发布DemNet每个三通道方向块输出BGR。只在
`DemNet → TaskNet`边界逐块交换R/B后，DemNet相对参考偏振的平均PSNR从`19.79`升至`30.74 dB`。
修复后的任务结果为：

| 本地协议 | PSNR↑ | SSIM（skimage）↑ | LPIPS-Alex↓ | CIEDE2000↓ |
|---|---:|---:|---:|---:|
| 前100张，3 seed均值 | **22.864** | **0.8697** | 0.1764 | 5.758 |
| 完整188张，3 seed均值 | 22.295 | 0.8271 | 0.2267 | 6.671 |

前100张PSNR/SSIM与论文`22.90/0.871`以及上游曾短暂写入README后又删除的
`22.8614/0.8701`高度吻合；完整188张明显下降。上游README从初始提交起同时提到“100-image
protocol”，但论文写6312/6500，即应有188张test。LPIPS还存在backbone歧义：公开代码用AlexNet；
本地SqueezeNet在前100张为约0.125，更接近论文0.129。故PolarAPP只分列为：**论文报告、公开代码
原样执行、接口修复前100张、接口修复完整188张**，不选择其中最好者与DIRS直接排名。

证据：`evidence/polarapp_dfp_release_audit_summary_v1.json`、
`evidence/polarapp_dfp_official_corrected_native_v1.json`。修复版seed 6逐图输出位于
`/mnt/ssd/polycamera_offline/runs/polarapp_dfp_official_corrected_v1/outputs_native_seed6/`。

## 4. 同架构输入归因矩阵

所有版本使用同一DIRS-PAIR-POLAR-LORS、同一Swin初始化、任务损失、crop、训练预算和seed：

| ID | S0/全局分支 | 两个6通道方向分支 | 目的 |
|---|---|---|---|
| B0-RGB | stored RGB | `RGB×2` / `RGB×2` | 纯RGB同结构基线 |
| B1-mean4 | mean4 | `mean4×2` / `mean4×2` | 同传感器强度、同容量控制 |
| B2-raw4 | mean4 | `[I0,I90]` / `[I45,I135]` | 官方正确偏振输入 |
| B3-shuffle | mean4 | 同场景错误capture的raw4 | 样本对应关系控制 |
| B4-illegal | mean4 | `[I0,I45]` / `[I90,I135]` | 非物理正交配对控制 |
| B5-one-pair | mean4 | `[I0,I90]`重复 / `[I0,I90]`重复 | 第二组方向信息的增量 |

所有训练版本均从相同初始化开始，不允许用官方B2 checkpoint初始化后再称公平RGB对照。

### 4.1 全尺寸DIRS配对校准结果

执行条件：冻结Swin-Large O365 prior；其余133,503,969参数训练；384² crop；batch 1；Adam
`1e-4`；完整上游7项损失；bf16混合精度；同一初始化哈希、同一scene-balanced采样与增强计划；
RTX 5090 D v2完整run峰值约20.2 GB、单步约255--269 ms、每组墙钟约10分钟。只读49个fit场景和
冻结的10场景/50张validation，不读release test。

| 2000步单seed validation | PSNR↑ | SSIM↑ | clean PSNR↑ |
|---|---:|---:|---:|
| B0 stored RGB | 18.433 | **0.7804** | **21.537** |
| B1 mean4 repeat | 18.336 | 0.7775 | 21.354 |
| B2 raw4 | **18.452** | 0.7783 | 21.508 |

配对差：B2−B0=`+0.019 dB`，10场景cluster 95%区间`[-0.138,+0.185]`，正样本占50%；
B2−B1=`+0.116 dB`，区间`[-0.026,+0.282]`。但1500→2000步三组仍分别增长
`+0.679/+0.516/+0.522 dB`，均高于冻结的0.25 dB稳定阈值。因此这是**未收敛、归因未决**，不把
小正差写成偏振增益，也不继续用已查看validation临时加预算。B3--B5和M0--M5全尺寸扩展被Gate阻塞。

证据：`evidence/dirs_reflection_calibration_summary_v2.json`；完整run位于
`/mnt/ssd/polycamera_offline/runs/dirs_reflection_calibration_v2/`。

### 4.2 已预注册紧凑MiT-B0归因矩阵

全尺寸DIRS计算Gate失败后，因果线回到此前已冻结并完成的MiT-B0矩阵：冻结ImageNet MiT-B0主干，
相同12通道adapter与恢复头、500步、3个配对seed；checkpoint只由10场景validation选择，之后一次性
评估188张release test。该线只回答“额外偏振测量是否贡献”，不代表SOTA绝对能力。

| 输入/控制 | test scene-macro PSNR↑ | seed std | SSIM↑ | clean PSNR↑ |
|---|---:|---:|---:|---:|
| C0 RGB-only（adapter全零） | 17.960 | 0.135 | 0.8250 | 32.020 |
| C1 RGB repeat容量控制 | 18.098 | 0.223 | **0.8261** | 33.410 |
| C2 matched noise | 17.879 | 0.103 | 0.8261 | 32.590 |
| C3 同场景错误capture | 17.992 | 0.143 | 0.8235 | 32.924 |
| C4b 非物理方向配对 | 18.092 | 0.148 | 0.8220 | 33.891 |
| C5 Q/U | 18.226 | 0.098 | 0.8214 | 35.039 |
| C6 raw4 | 18.374 | 0.120 | 0.8249 | **36.656** |
| C7 DoLP/cos2φ/sin2φ | **18.387** | 0.036 | 0.8196 | 34.489 |

raw4相对RGB-only、repeat、noise、shuffle的三seed PSNR方向均为正，平均scene-macro增量分别为
`+0.414/+0.276/+0.496/+0.382 dB`；相对非法配对也为3/3正（描述性结果）。但raw4没有SSIM增量，
且与周期表示平均只差`−0.012 dB`、seed方向变化。因此支持“额外偏振测量对PSNR有小幅贡献”，不支持
“raw4唯一最优”或“大幅恢复提升”。

证据：`evidence/polargb_mit_b0_representation_test_summary_v1.json`。

## 5. 模块与监督消融

只有全尺寸B2通过输入Gate后才按以下顺序执行；当前因收敛Gate失败，均未启动：

| ID | 相对完整B2的改动 | 回答的问题 |
|---|---|---|
| M0 | 只监督transmission T | 派生reflection监督是否必要 |
| M1 | 去掉`target_r=max(mean4−T,0)`监督 | processed sRGB中的伪线性R是否造成偏差 |
| M2 | 去掉Phi/Psi监督 | 非线性LORS变量是否真正贡献 |
| M3 | 去掉重组损失 | 输出是否需要满足模型闭环 |
| M4 | 去掉exclusion loss | 增益是否来自通用梯度去相关 |
| M5 | 冻结Swin prior | 通用语义先验与偏振输入的贡献分解 |

特别注意：官方代码用`target_r=clamp(mean4−T,0)`构造reflection监督，但processed sRGB不满足严格线性
叠加；M0/M1必须保留，不能默认该伪GT物理正确。

## 6. 数据划分与checkpoint

- fit/validation/test按场景固定为49/10/8；不按capture随机拆分；
- release test已经被历史查看，只作已知公开基准；正式论文需增加新相机/设备外测；
- Tier A使用冻结Swin主干，只训练偏振输入路径、交互/解码和任务输出；
- Tier B仅在B2通过后开放完整能力训练；
- 每个版本至少3个配对seed；
- checkpoint只按validation scene-macro PSNR选择，同时报告SSIM、LPIPS、色差和clean preservation；
- 训练过程中不得使用release test选择epoch、输入形式或阈值。

## 7. 图像反馈

定性结果固定包含：

1. 每个test场景一个预注册代表capture；
2. `stored RGB / I0 / I45 / I90 / I135 / RGB-only / raw4 / SOTA / GT / error map`；
3. 按validation冻结的强反射、尖锐反射、高光、低方向差和失败子集；
4. best/median/worst均展示，不只挑成功图；
5. 所有方法使用相同裁切、缩放和色域，不做单独美化。

已生成：

- `evidence/images/reflection_v1/selections.json`
- `evidence/images/reflection_common_v1/scene_representatives.png`
- `evidence/images/reflection_common_v1/hard_reflection_cases.png`
- `evidence/images/reflection_common_v1/dirs_failure_cases.png`
- `evidence/images/reflection_mit_v1/matched_representatives.png`
- `evidence/images/reflection_mit_v1/matched_hard_cases.png`
- `evidence/images/reflection_mit_v1/matched_control_ablation.png`

定性反馈与表格一致：raw4在scene 00/01/04/05及最强反光样本上常有可见或可测改善，但scene 02/06/07
存在持平或退化；紧凑模型对饱和反光仍大量残留，不能用平均`+0.4 dB`掩盖失败样本。

## 8. 设备与软件记录

- GPU：NVIDIA GeForce RTX 5090 D v2，24,455 MiB；
- CPU：Intel Core Ultra 9 285K，24个逻辑CPU；主存125 GiB；
- PyTorch 2.11.0+cu128；CUDA runtime 12.8；
- DIRS官方环境桥接：Lightning 2.6.6、timm 1.0.22、LPIPS 0.1；
- 每个run记录Git revision、配置/数据split/checkpoint SHA-256、并发GPU进程、峰值显存和墙钟时间；
- 统一计算协议与原生文件/相机链路分别报告，不能把CUDA kernel时间称作端到端实时。

## 9. 当前结论与下一步

1. 能力上限：DIRS公开checkpoint在其384协议下复核成功，明显强于同resize PolarFree，但约123 ms
   纯计算、286 ms文件链，不能称实时；
2. 论文/公开release一致性：PolarAPP存在RGB/BGR边界与100/188样本协议歧义，必须分列；
3. 输入归因：紧凑三seed矩阵支持小幅PSNR增量，不支持SSIM增量或raw4唯一性；
4. 全尺寸同架构归因：2000步仍未收敛，保留未决结果，不启动B3--B5和模块消融；
5. 下一步不再调已查看的release test；优先取得新设备/新场景外测，或在明确新增计算预算后预先冻结
   完整训练步数，再一次性重启全尺寸B0/B1/B2三seed；
6. 玻璃反光任务当前可转入数据外测与设备端协议，同时按总矩阵推进下一项玻璃分割实验。
