# P17：偏振去雾实验

**冻结日期：** 2026-12-02
**状态：** 官方checkpoint便利样例复核与Cityscapes synthetic-raw3同预算三seed归因均完成；B2相对B0稳定为正，但相对repeat仅2/3 seed为正，严格Gate失败。
**官方revision：** `f2eda37cb7015fc3d255f0d6c1f658e558fbe6f0`。

## 1. 官方checkpoint复核

官方`full.pth` SHA-256为
`83b2392a62110e57c251547eded2854ee01e3b5dcf9fd0717ccbfc052aeaeb3e`；模型44,712,239参数。
公开便利样例使用240×496输入，float RGB [0,1]：

| 已训练checkpoint输入 | PSNR↑ | SSIM↑ | LPIPS↓ | CIEDE2000↓ |
|---|---:|---:|---:|---:|
| 完整`Iα + Î + ΔÎ` | **31.918** | **0.9440** | **0.0329** | **2.337** |
| RGB-repeat：`Î/2`重复，`ΔÎ=0` | 25.924 | 0.9135 | 0.0578 | 3.579 |
| 错误样本偏振＋当前Î | 16.073 | 0.5361 | 0.4713 | 11.649 |

完整偏振相对repeat的6张PSNR差均为正，平均`+5.994 dB`；纯模型计算p95约11.05 ms。该结果说明发布
checkpoint强依赖对应偏振输入，但repeat/shuffle均为**推理时替换**，不是同预算重新训练，不能作为
最终偏振因果增量。论文完整合成test报告28.32 dB；本地6张31.92 dB只代表便利样例，不能替代主表。

6张真实样例无GT，只保存输出与输入敏感性图。当前环境重跑结果相对作者发布`.npy`输出的平均绝对差约
`8.60e-4`，支持结果级复核；不据此报告PSNR。真实512×608纯模型p95约23.1 ms，但不含`.npy`
读取、偏振预处理、相机采集和保存，因此只能称30 FPS计算预算通过，不能称端到端实时。

证据：

- `evidence/dehaze_polarization_official_synth6_v1.json`
- `evidence/dehaze_polarization_official_real6_v1.json`
- `evidence/images/dehaze_v1/synthetic_six.png`
- `evidence/images/dehaze_v1/real_six.png`

## 2. Cityscapes三包审计与冻结划分

正式许可包与公开DBF包均已通过哈希和全量ZIP CRC：

| 包 | 字节数 | MD5 | 必需文件 |
|---|---:|---|---:|
| `leftImg8bit_trainvaltest.zip` | 11,592,327,197 | `0a6e97e94b616a514066c9e2adb0c97f` | 5,000 clear RGB |
| `gtFine_trainvaltest.zip` | 252,567,705 | `4237c19de34c8a376e9ba46b495d6f66` | 5,000 labelIds |
| `leftImg8bit_trainvaltest_transmittance.zip` | 3,577,975,059 | `aa5793f8f1e393ef881f48b60c79230d` | 15,000 maps / 3 beta |

5,000个ID在clear、labelIds和`beta=0.005/0.01/0.02` transmittance间完整一一配对；25,000个正式
所需PNG全部解码为2048×1024 uint8，0失败。31.23 GB的`leftImg8bit_foggy`只是普通RGB预渲染雾图，
不含偏振输入，未用于本归因线。

Cityscapes train按城市冻结为2,637 fit / 338 development；development为cologne、darmstadt、
krefeld。官方val 500与test 1,525在预算、模式和checkpoint冻结前不读取模型结果。预处理严格按发布脚本：
四边裁32像素、nearest缩放0.5倍至480×992；缓存保留clear RGB、labelIds和`beta=0.01`
transmittance。

证据：`evidence/cityscapes_dehaze_release_audit_v1.json`、
`evidence/cityscapes_dehaze_split_v1.json`。

## 3. 同预算synthetic-raw3归因

论文数据并不含实测偏振。每个patch由clear RGB、语义标签和DBF深度按作者公开模型在线生成0°、45°、
90°三幅偏振雾图、估计非偏振强度和偏振差分幅值。三组使用冻结ImageNet MiT-B0、相同12通道adapter、
恢复头、1,500步和checkpoint规则：

| 模式 | 主干输入 | 12通道adapter输入 |
|---|---|---|
| B0 intensity | 估计非偏振雾图 | 全零 |
| B1 repeat3 | 同B0 | `I/2`重复三次＋零块 |
| B2 synthetic-raw3 | 同B0 | `I0/I45/I90`＋派生`delta_I_hat` |

校准seed的三组1200→1500步PSNR变化绝对值均小于0.15 dB，预算稳定。development三seed中B2相对
B0/B1分别平均`+0.139/+0.077 dB`，均为3/3 seed正，因此冻结checkpoint后一次性打开val/test。

### 3.1 正式结果（city-macro，三seed均值）

| subset / 模式 | PSNR↑ | seed std | SSIM↑ | MS-SSIM↑ | LPIPS↓ |
|---|---:|---:|---:|---:|---:|
| val B0 | 23.582 | 0.079 | 0.81585 | 0.86739 | 0.21203 |
| val B1 repeat | 23.707 | 0.065 | 0.82032 | 0.87241 | 0.20698 |
| val B2 raw3 | **23.817** | 0.024 | **0.82161** | **0.87522** | **0.20469** |
| test B0 | 23.319 | 0.021 | 0.80695 | 0.85684 | 0.23213 |
| test B1 repeat | 23.426 | 0.047 | 0.81075 | 0.86105 | 0.22667 |
| test B2 raw3 | **23.488** | 0.005 | **0.81121** | **0.86376** | **0.22561** |

test上B2相对B0为`+0.169 dB / +0.00426 SSIM`，三个seed均为正；但更严格的B2−B1为：

- PSNR差：`−0.00036 / +0.07748 / +0.11124 dB`，均值`+0.06279 dB`，仅2/3 seed为正；
- SSIM均值差`+0.00046`，MS-SSIM均值差`+0.00271`，LPIPS均值差`−0.00106`；
- 以三seed均值逐图比较，B2在884/1,525图提高PSNR；18个city-seed配对中14个为正。

因此**严格synthetic-polarization Gate失败**：额外三角度偏振相对纯强度有稳定增量，但相对同容量repeat
只有很小均值收益，且未达到每个seed方向一致的预注册要求。去雾不作为第三个合格任务进入共享编码器训练，
也不开放B3--B5。该结论不否定44.7M参数官方任务模型的能力，只约束当前紧凑归因协议。

证据：`evidence/cityscapes_dehaze_calibration_summary_v1.json`、
`evidence/cityscapes_dehaze_attribution_summary_v1.json`、
`evidence/images/dehaze_v2/test_examples_seed20261209.png`。

## 4. 正式实验边界

论文完整模型的`28.32 dB`与本项目紧凑模型的`23.49 dB`参数量、结构和训练预算不同，不直接排名。
论文中相对单幅RGB方法的`+1.38 dB`也不是同结构模态消融。本项目test现已查看，后续不得用它调整预算、
表示、checkpoint、合成范围或阈值；任何改进需新冻结外测或新合成协议。

真实雾只作无GT外测，UIQM/UCIQE或视觉改善不能证明清晰场景辐射恢复正确。
