# P0–P13 前置实验、源任务表示、时延与冻结迁移结果

**日期：** 2026-11-10；P0--P3于2026-11-26前完成；RAW、全split、官方基线和MiT pilot于2026-11-29至30日完成

**状态：** 数据、RAW/processed测量链、全split物理审计、官方PolarFree、RGB-only参照、
无学习风险分析、MiT-B0三seed源任务表示test、原生尺寸时延和ZJU七组冻结迁移已完成；额外偏振
输入Gate通过，raw4唯一表示选择、方向映射特异性、物理正则、四文件前端30 FPS和跨任务冻结
迁移严格Gate均未通过

## 1. P0：release 与场景划分

- Hugging Face revision：`ea2829b16b02a25183708702b73592577ae9c313`；
- 数据许可：CC BY-NC 4.0；
- 33,055 个 processed LFS 文件，合计 `64,846,736,102` bytes；
- 6,500 个输入 captures；所有组均包含 `000/045/090/135/rgb`；
- 发布版实际为 59 个 train 场景、8 个 test 场景，不是论文所写的 56/11；
- train/test GT 五文件哈希签名完全相同的场景数为 0；
- easy/hard 重叠的 44 个 train GT 已确认逐表示相同；
- 冻结 split：fit/validation/test = `49/10/8` 场景；
- 远端 manifest 33,055 条，gzip SHA-256：
  `7a0a833919a24b94d120dc378584a5ca50425724533e0722731f0ecb57c01bc4`。

证据：

- `evidence/polargb_release_v1.json`
- `evidence/polargb_scene_split_v1.json`
- 仓库外 `/mnt/ssd/polycamera_offline/manifests/polargb_processed_v1.tsv.gz`

完整 processed release 已下载到 `/mnt/ssd`。独立复核严格按冻结元数据读取 33,055 个
train/test 文件，并逐文件核对 size、SHA-256 与全像素 PNG 解码：33,055 个通过，missing、
size mismatch、hash mismatch 和 decode error 均为 0。证据：
`evidence/polargb_local_integrity_v1.json`。

## 2. P1：无学习 probe 与 fit-frozen 对照

最终简单基线使用冻结 split：49 个 fit 场景的 5,352 个输入只用于选择固定方向及拟合
scene-equal、逐 RGB 通道的全局 affine；10 个 validation 场景未用于选择；release test 的
188 captures / 8 场景只报告一次。表中区间均按 test 场景聚类重抽样。

| 方法 | PSNR micro | PSNR scene-macro | 配对 PSNR 差（95% CI） | SSIM micro |
|---|---:|---:|---:|---:|
| RGB identity | 15.68 | 17.24 | — | 0.7839 |
| mean4 / S0 强度 | 15.66 | 17.20 | 对 RGB −0.03 [−0.04, −0.02] | 0.7841 |
| fit 选定固定方向 0° | 15.26 | 16.87 | 对 RGB −0.43 [−2.26, +1.48] | 0.7359 |
| RGB + fit-fitted affine | 16.44 | 18.25 | 对 RGB **+0.76** [+0.25, +1.26] | 0.7946 |
| min4 | 18.76 | 19.64 | 对 RGB **+3.08** [+1.22, +4.95] | 0.8178 |
| virtual_min | 18.38 | 19.38 | 对 RGB **+2.70** [+1.19, +4.25] | 0.8169 |
| min4 + fit-fitted affine | 18.85 | 19.86 | 对 RGB+affine **+2.41** [+0.67, +4.09] | 0.8199 |
| virtual_min + fit-fitted affine | 18.50 | 19.66 | 对 RGB+affine **+2.07** [+0.66, +3.42] | 0.8190 |

解读：

1. fit 场景按 scene-macro PSNR 选择的是 0°，但冻结 test 上它没有优于 RGB；test-only
   diagnostic 中较高的 90° 不能再作为可部署固定方向。这显示固定方向存在场景迁移风险；
2. fit-only RGB affine 只带来 +0.76 dB，明显低于逐测试图利用 GT 拟合的 +2.62 dB oracle。
   后者仍只作颜色/曝光混杂上界；
3. 两侧都使用 fit-only affine 后，`min4/virtual_min` 的 PSNR 配对区间仍高于 0，排除了
   “一个在 fit 场景拟合的全局逐通道 affine 已解释全部增益”，但不能据此证明真实 T/R 层分离；
4. 对应的 SSIM 配对增量分别为 +0.0253 [−0.0040, +0.0517] 和
   +0.0244 [−0.0013, +0.0480]，场景区间均跨 0；只有 8 个 test 场景，结论必须保持条件性；
5. 无玻璃 GT 上 `min4` 只有 31.47 dB / SSIM 0.9614，而 mean4 为 53.40 dB /
   SSIM 0.9985。简单最暗方向会改变干净图像，必须加入质量门控与回退。

证据：

- `evidence/polargb_test_probe_v1.json`（test-only diagnostic ceilings）
- `evidence/polargb_no_learning_baselines_v1.json`（fit-frozen final simple controls）

## 3. P2：processed test 偏振一致性

### Mixed input（188 captures）

| 量 | sample mean | sample p95 |
|---|---:|---:|
| stored 正交对相对残差 | 0.0481 | 0.1293 |
| 强制 sRGB inverse 后残差 | 0.0946 | 0.2318 |
| 四方向重投影 RMSE | 0.0189 | 0.0560 |
| RGB 与 mean4 MAE | 0.00166 | 0.00171 |
| median DoLP | 0.1272 | 0.2835 |
| 饱和比例 | **6.92%** | **19.92%** |

### Transmission-only GT（8 场景）

| 量 | scene mean | scene p95 |
|---|---:|---:|
| stored 正交对相对残差 | 0.0280 | 0.0316 |
| 强制 sRGB inverse 后残差 | 0.0531 | 0.0587 |
| 四方向重投影 RMSE | 0.00677 | 0.00851 |
| median DoLP | 0.0729 | 0.1949 |
| 饱和比例 | 1.84% | 5.24% |

解读：

- stored 值域比 sRGB inverse 更符合正交对约束，因此当前主分析保留 stored 域；后续196个
  RAW test文件已完成方向身份与processed关系审计，但这仍不是逐机响应标定；
- `_rgb` 几乎等于四方向均值，适合作为同一观测的强度基线；
- mixed 中平均约 6.9% 的方向/颜色样本达到 255，个别 capture 接近 20%，饱和不是边缘问题；
- mixed 的残差、DoLP 和饱和均高于 transmission GT，但这些量同时包含真实反射、插值和裁剪。

证据：

- `evidence/polargb_test_physics_audit_v2.json`
- `evidence/polargb_test_gt_physics_audit_v1.json`

## 4. P3：解析层仿真

当前为 96×96 灰度 Stokes 层仿真，包含 T/R 纹理、DoLP/AoLP、分析器、噪声、增益/偏置、
角度误差和单色 MPFA 双线性重建。它只验证趋势，不代表真实相机。

### 4.1 透射不偏振时

- reflection DoLP = 0：`virtual_min` 相对 mean4 为 0 dB，偏振没有可用分离信号；
- reflection DoLP 从 0.1 增至 1.0，增益随之增加；
- 在当前纹理和强度网格中，30 个组合有 25 个增益超过 0.1 dB；
- 最高增益约 +35.2 dB，出现在高偏振、较弱且未严重裁剪的反射条件。

### 4.2 透射本身偏振时

固定 reflection DoLP = 0.75、AoLP 差 45°：

- 36 个 `transmission DoLP × reflection ratio` 组合中，仅 50% 的增益超过 0.1 dB；
- 增益范围从 **−19.37 dB 到 +12.04 dB**；
- 反射较弱而 transmission DoLP 较高时，`virtual_min` 会把目标自身的偏振成分误删；
- 随反射变强，最暗角重新可能成为有利表示。

### 4.3 噪声、仪器和 MPFA

- 在不饱和的理想四通道条件下 Stokes 可数值精确恢复；
- 噪声 sigma 从 0 增至 0.04 时，`virtual_min` 增益由约 +12.0 dB 降至 +1.8 dB；
- 当前高频纹理上，四张完整图的 +12.0 dB 在按真实奇偶方向布局进行单色MPFA双线性重建后
  变成 **−2.07 dB**；旧v1中的−0.78 dB来自已纠正的方向映射；
- 这不是对真实彩色 DoFP 的数值预测，但证明去马赛克不能被视为中性预处理。

### 4.4 Fresnel 入射角依据

空气到折射率 1.5 的无吸收介质，固定观测反射强度比为 0.25、只让 reflected DoLP 按 Fresnel
变化：法向入射 DoLP 为 0，`virtual_min` 增益为 0 dB；30° 为 +4.16 dB，45° 为 +14.18 dB；
在 Brewster 角约 56.31°，反射 DoLP 达 1，增益峰值约 +23.51 dB；继续增大入射角后 DoLP 与增益
再次下降。该扫描把“偏振帮助反光分离”限定为与入射角相关的条件性结论，而不是普遍结论。

证据：

- `evidence/p3_forward_simulation_v2.json`
- `evidence/images/p3_v2/virtual_min_gain_reflection_sweep.png`
- `evidence/images/p3_v2/virtual_min_gain_ambiguity_sweep.png`

## 5. P4：RAW—processed测量链与MPFA修正

- RAW test共196个BMP、982,858,072字节，全部通过远端SHA-256和全像素解码；
- RAW奇偶位置到processed方向在196/196样本上的最佳映射均为
  `(00,01,10,11) -> (090,045,135,000)`，与LUCID IMX250MYR公开布局一致；
- 输入RAW与对应processed方向的平均相关系数为`0.99853`；MAE仍为`0.0699`，反映去马赛克、
  响应和颜色处理差异，不能解释为辐射复现误差；
- 公开PolarFree预处理脚本使用了错误奇偶标签，并把`i45_rgb`写入`_090`，但当前processed
  release的045/090文件既不重复，且与RAW的正确物理方向一致，因此公开脚本错误不能直接归因于release；
- 修正解析仿真的MPFA奇偶布局后，`virtual_min`在当前高频纹理的双线性MPFA条件下相对完整
  四方向基线由旧误映射的`−0.78 dB`修正为`−2.07 dB`，失败趋势更强。

证据：

- `evidence/polargb_raw_test_integrity_v1.json`
- `evidence/polargb_raw_test_input_audit_v2.json`
- `evidence/polargb_raw_test_gt_audit_v2.json`
- `evidence/polarfree_preprocess_source_audit_v1.json`
- `evidence/p3_forward_simulation_v2.json`

## 6. P5：fit/validation/test全量processed审计

| split | captures | stored正交对残差均值 | median DoLP均值 | 任一方向饱和像素比例 |
|---|---:|---:|---:|---:|
| fit | 5,352 | 2.98% | 0.0751 | 5.19% |
| validation | 960 | 2.80% | 0.0693 | 3.91% |
| test | 188 | 4.81% | 0.1272 | 11.50% |

三个split均支持stored域而非强制sRGB反变换。test在残差、DoLP和饱和方面明显更难，说明
validation阈值不能假定覆盖test分布。GT侧fit/validation/test的stored正交对残差约为
2.86%/2.82%/2.80%，表明约2.8%的processed残差底噪同时存在于无玻璃图。

证据：

- `evidence/polargb_fit_physics_audit_v1.json`
- `evidence/polargb_validation_physics_audit_v1.json`
- `evidence/polargb_test_physics_audit_v2.json`
- `evidence/polargb_split_quality_summary_v1.json`

## 7. P6：官方与强RGB参考基线

PolarFree官方revision `f19001e5657306b9f644476a8ce590614754de3c`的三个checkpoint均可严格
加载。官方test配置写场景`1..8`，当前release实际为`00..07`；修正接口后，seed 100的uint8
PSNR为`22.4428 dB`，与论文`22.44 dB`一致。三个扩散seed的sample-micro PSNR范围为
`22.4300--22.4447 dB`，SSIM约`0.8626`；单图跨seed PSNR标准差均值为`0.050 dB`。

附加clean preservation诊断把8个无玻璃GT场景的四方向与RGB同时作为输入，并仍以GT RGB为
目标。PolarFree三个seed的PSNR为`26.35--26.42 dB`、SSIM为`0.9771--0.9774`，而恒等输入为
99 dB/1.0。这说明任务专用强模型也会明显修改干净图像；该诊断不是上游论文报告的基准。

RGB-only RobustSIRR官方checkpoint在其原生短边360测试预处理下为`17.51 dB / 0.7996`，
相对同分辨率RGB输入提高`+1.70 dB`。它是跨数据集能力参照，不是同数据同预算对照。
保留原像素尺度、仅把1224宽中心裁为1216以满足16倍对齐时，PSNR/SSIM为
`17.36 dB / 0.8084`，相对同尺寸RGB提高`+1.67 dB`。因此增益不是短边360缩放才出现；
该原分辨率检查不是上游官方测试预处理。

证据：

- `evidence/polarfree_official_test_v1.json`
- `evidence/polarfree_official_clean_preservation_v1.json`
- `evidence/robustsirr_official_test_resize360_v1.json`
- `evidence/robustsirr_official_test_native_crop16_v1.json`

## 8. P7：质量风险与回退

以fit-frozen `virtual_min`相对RGB的负增益为失败标签，联合`q_meas+q_pol`逻辑回归在
validation/test的AUROC为`0.677/0.692`；test最低风险25%覆盖内失败率为0。但validation冻结
回退在test的scene-macro PSNR为`19.39 dB`，低于始终使用`virtual_min`的`19.66 dB`；GT Oracle
仅为`19.70 dB`。因此风险排序条件性有效，但当前简单方法没有足够回退上限。

该风险模型迁移到MiT C5相对各控制的失败检测时AUROC多为`0.39--0.55`，不能跨方法复用。

证据：

- `evidence/polargb_quality_risk_no_learning_summary_v1.json`
- `evidence/polargb_mit_b0_quality_diagnostic_v1.json`

## 9. P8：MiT-B0三seed输入归因pilot

固定配置为：冻结ImageNet MiT-B0强度主干、同一12通道adapter、同一恢复头、500步、20% clean
场景均衡采样和三seed。所有checkpoint只由validation mixed scene-macro PSNR与clean PSNR不低于
30 dB选择。

### 9.1 Validation

正确C5 `$Q/U$`相对C0强度、C1重复、C2匹配噪声和C3同场景错配的三seed差值均为正，
均值分别为`+0.512/+0.278/+0.324/+0.319 dB`。合法45°坐标循环与C5几乎等价；非法方向组合
相对C5的均值差仅`0.046 dB`且非所有seed为正。C6原始四方向的validation均值最高
（`22.91 dB`），高于C5（`22.69 dB`），所以不能预设人工Stokes表示最优。

### 9.2 一次性Test

| 方法 | test scene-macro PSNR（3 seed均值） | SSIM | clean PSNR |
|---|---:|---:|---:|
| C0 S0/RGB | 17.96 | 0.8250 | 32.02 |
| C1 repeat | 18.10 | 0.8261 | 33.41 |
| C2 noise | 17.88 | 0.8261 | 32.59 |
| C3 shuffle | 17.99 | 0.8235 | 32.92 |
| C4b illegal | 18.09 | 0.8220 | 33.89 |
| C5 correct Q/U | **18.23** | 0.8214 | **35.04** |

C5相对C0的pooled seed--scene PSNR差为`+0.266 dB`，95%区间`[+0.175,+0.565]`；相对
C1/C2/C3的区间也高于0。但相对C1和C3并非每个seed都为正，C5的SSIM未优于C1/C2，且
3/8场景相对C0平均为负。相对非法方向的pooled差为`+0.134 dB [+0.047,+0.296]`，主要由
一个seed驱动。

因此只支持：**冻结轻量主干下存在条件性的样本对应偏振增量**。不支持：稳定方向物理归因、
任务最优性能、跨任务共享或通用编码器已经成立。绝对性能仍低于简单`virtual_min`和官方PolarFree。

证据：

- `configs/mit_b0_attribution_v4_frozen.json`
- `evidence/polargb_mit_b0_v4_validation_summary_v1.json`
- `evidence/polargb_mit_b0_v4_test_v1.json`
- `evidence/polargb_mit_b0_v4_scene_heterogeneity_v1.json`

## 10. P9：DINOv3 ConvNeXt-Tiny强底座复核

冻结DINOv3 ConvNeXt-Tiny强度主干，使用同一adapter/head、训练步数、clean采样和三seed，只在
validation执行C0/C1/C2/C3/C5关键矩阵：

| 方法 | validation scene-macro PSNR（3 seed均值） |
|---|---:|
| C0 S0/RGB | 22.50 |
| C1 repeat | 22.71 |
| C2 noise | 22.60 |
| C3 shuffle | 22.68 |
| C5 correct Q/U | **22.92** |

C5相对C0、C2、C3的三seed差值均为正，均值为`+0.415/+0.312/+0.233 dB`；相对C1的
均值为`+0.208 dB`，但第三个seed为`−0.024 dB`。按照预先冻结的“每个seed均优于重复输入”
停止条件，强底座Gate未通过，因此没有查看DINO test。

这支持“趋势部分复现”，不支持“强预训练下稳定偏振增量”。

证据：

- `configs/dinov3_convnext_tiny_attribution_v1.json`
- `evidence/polargb_dinov3_convnext_tiny_v1_validation_summary.json`

## 11. P10：普通一致性与Stokes旋转一致性

在相同C5、初始化、训练预算和第二次前向计算量下比较：任务损失only、adapter小高斯扰动的普通
输出一致性、合法`(Q,U)->(U,-Q)`参考坐标旋转的输出一致性。

| 版本 | validation scene-macro PSNR（三seed逐seed值） |
|---|---|
| task only | 22.861 / 22.630 / 22.572 |
| generic noise consistency | 22.818 / 22.603 / 22.588 |
| Stokes rotation consistency | 22.591 / 22.271 / 22.350 |

Stokes旋转项在三个seed上均低于task only，平均`−0.284 dB`；相对普通一致性平均`−0.266 dB`。
物理特异增量Gate未通过，因此未查看该组test。该实验只覆盖坐标旋转一致性，不能外推为所有
重投影或合法域损失均无效；但当前实现不能写成有效贡献。

证据：

- `configs/mit_b0_regularizer_v1.json`
- `evidence/polargb_mit_b0_regularizer_v1_validation_summary.json`

## 12. P11：raw4与周期解析表示的冻结test

C6 raw4与C7 `DoLP/cos2φ/sin2φ`均使用validation已选定的MiT-B0三seed checkpoint，在相同
188 captures / 8 test场景上补充一次冻结评测。C0--C5沿用既有test证据，不重新选checkpoint。

| 方法 | test scene-macro PSNR（3 seed均值） | SSIM | clean PSNR |
|---|---:|---:|---:|
| C0 S0/RGB | 17.960 | 0.8250 | 32.02 |
| C1 repeat | 18.098 | **0.8261** | 33.41 |
| C2 noise | 17.879 | **0.8261** | 32.59 |
| C3 shuffle | 17.992 | 0.8235 | 32.92 |
| C5 Q/U | 18.226 | 0.8214 | 35.04 |
| C6 raw4 | 18.374 | 0.8249 | **36.66** |
| C7 DoLP/cos2φ/sin2φ | **18.387** | 0.8196 | 34.49 |

- C6相对C0/C1/C2/C3的三seed scene-macro差均为正，三seed均值分别为
  `+0.414/+0.276/+0.496/+0.382 dB`；
- C7相对相同四类对照也均为3/3 seed正增量，对应均值为
  `+0.426/+0.289/+0.508/+0.394 dB`；
- C6相对C7只有`−0.012 dB`，场景聚类区间跨0且seed方向变化。C7的平均PSNR略高，C6的
  SSIM与clean preservation更好，不能把任一表示写成唯一最优；
- 因此当前支持“保留额外偏振路径”，并据此把架构改为raw4方向保持支路＋周期/Stokes解析候选
  支路；**尚未实验混合支路是否优于单支路**。

证据：

- `evidence/polargb_mit_b0_representation_test_v1.json`
- `evidence/polargb_mit_b0_representation_test_summary_v1.json`

## 13. P12：1224×1024原生尺寸CUDA复测

使用C6 seed 20261130的validation冻结checkpoint，在RTX 5090 D v2上以batch 1、bfloat16、
10次warmup＋50次计时重复三轮。输入为驻留GPU的合成四方向张量；`*_from_angles`包含四方向均值与
表示构造，但不含采集、解码、host-to-device传输和应用I/O。复测期间另一个GPU驻留服务存在，
已在每份证据中记录。

| 模块 | 三轮mean均值 | 三轮最大p95 | 最大进程内峰值显存 |
|---|---:|---:|---:|
| 四方向映射 | 0.212 ms | 0.217 ms | 0.294 GB |
| 含映射raw4输入头 | 0.994 ms | 1.004 ms | 0.324 GB |
| MiT-B0强度主干 | 12.635 ms | 15.479 ms | 1.162 GB |
| 含映射融合编码器E | 14.079 ms | 17.020 ms | 1.238 GB |
| 含映射完整恢复pilot | 14.789 ms | 17.626 ms | 1.238 GB |

adapter为`1.366M`参数，相对`3.319M`参数的MiT-B0主干并非参数可忽略；其平均CUDA时间约为
强度主干的`7.9%`。完整pilot均值约`67.6 FPS`。按纯计算p95，30 FPS
预算通过、60 FPS预算未通过。由于相机采集、RAW/processed读取、解码和数据搬运未纳入，
`end_to_end_camera_realtime_pass`保持`null`，不能把本结果写成端到端实时。

### 13.1 四文件归档前端诊断

补充使用ZJU official validation的50组1224×1024四方向文件，实际执行Pillow解码、NumPy/Torch
打包、pageable host-to-device复制、raw4表示构造和完整恢复pilot。每轮先warmup 5组，再测50组，
共重复三轮。ZJU的`.png`实际为JPEG码流；该诊断是当前归档文件路径，不是相机SDK或生产零拷贝链。

| 阶段 | 三轮mean均值 | 三轮最大p95 | mean占总时延 |
|---|---:|---:|---:|
| 四文件解码/打包 | 47.722 ms | 56.843 ms | 70.4% |
| host-to-device | 6.253 ms | 9.400 ms | 9.2% |
| 表示构造＋完整pilot | 13.812 ms | 15.414 ms | 20.4% |
| 总链路 | 67.787 ms | **79.833 ms** | 100% |

总链路平均约`14.75 FPS`，30/60 FPS文件前端诊断均未通过。它说明当前网络之外的文件解码和
搬运是主要瓶颈，但不能替代真实相机曝光、SDK采集、RAW去马赛克、显示与应用I/O测试；
`camera_end_to_end_realtime_pass`仍为`null`。

证据：

- `evidence/polargb_mit_b0_raw4_native_latency_v1.json`
- `evidence/polargb_mit_b0_raw4_native_latency_rep2_v1.json`
- `evidence/polargb_mit_b0_raw4_native_latency_rep3_v1.json`
- `evidence/polargb_mit_b0_raw4_native_latency_summary_v1.json`
- `evidence/zju_raw4_file_frontend_latency_v1.json`
- `evidence/zju_raw4_file_frontend_latency_rep2_v1.json`
- `evidence/zju_raw4_file_frontend_latency_rep3_v1.json`
- `evidence/zju_raw4_file_frontend_latency_summary_v1.json`

## 14. P13：ZJU完整编码器冻结迁移pilot

ZJU官方344张train按采集日期冻结为265张fit与79张`20200609`日期留出dev；50张官方validation
只在dev选定任务头checkpoint后评一次。七组编码器完整冻结，仅训练同一四尺度、宽64的
181,129参数分割头；随机crop 256²、batch 4、600步、bfloat16、三组配对source/head seed。
禁止翻转或旋转，以免在没有同步变换偏振坐标时破坏方向含义。

| 冻结编码器 | official validation mIoU均值 | seed标准差 | 三seed值 |
|---|---:|---:|---|
| 原始ImageNet E（adapter关闭） | 61.662% | 0.704 pp | 60.670 / 62.222 / 62.095 |
| C0 S₀＋零偏振adapter | 61.644% | 0.606 pp | 60.850 / 62.320 / 61.762 |
| C1 repeat-S₀ | 61.675% | 0.615 pp | 61.040 / 62.507 / 61.478 |
| C6 raw4随机adapter | 61.755% | 0.550 pp | 61.025 / 62.355 / 61.885 |
| C5 Q/U源任务adapter | **62.006%** | 0.701 pp | 61.014 / 62.508 / 62.495 |
| C6 raw4源任务adapter | 61.995% | **0.476 pp** | 61.496 / 62.636 / 61.852 |
| C7周期源任务adapter | 61.968% | 0.888 pp | 60.771 / 62.236 / 62.897 |

配对差值表明：

- raw4相对原始ImageNet E平均`+0.332 pp`，但三seed为`+0.826/+0.414/−0.243 pp`；
- raw4相对C0和C1平均`+0.351/+0.320 pp`，两组均为3/3 seed正增量；
- raw4相对随机adapter平均`+0.240 pp`，第三个seed为`−0.033 pp`；
- raw4相对Q/U与周期表示只有`−0.011/+0.027 pp`，没有唯一表示优势；
- Q/U相对原始E为3/3 seed正增量、均值`+0.343 pp`，但相对repeat与随机adapter均未保持
  3/3 seed为正。

因此七组均值总跨度只有`0.361 pp`。raw4主Gate要求同时在三seed上胜过原始E、C0、repeat和
随机adapter，当前因原始E与随机adapter各有一个seed为负而失败；raw4唯一表示Gate也失败。
这只留下弱均值趋势，不足以证明PolaRGB源任务学习到了可冻结共享表征。

此外21/21个任务头都在dev选择600步预算上限。固定预算保证比较公平，但不能证明任务头收敛；
官方validation已经查看，不能据此延长步数或修改头后把同一split继续当最终结果。ZJU无公开blind
test，最终主张必须使用新场景、设备或独立test。

证据：

- `configs/zju_frozen_transfer_v1.json`
- `evidence/zju_rgb_p_transfer_split_v1.json`
- `evidence/zju_frozen_transfer_summary_v1.json`
- 完整run记录：`/mnt/ssd/polycamera_offline/runs/zju_frozen_transfer_v1/`

## 15. 当前 Gate 判断

| Gate | 状态 | 判断 |
|---|---|---|
| P0 远端 release/split | 通过 | revision、manifest、59/8 和 49/10/8 已冻结 |
| P0 本地完整性 | 通过 | 33,055/33,055 的 size、SHA-256 与全像素 PNG 解码通过 |
| P1 test probe | 通过（只作诊断） | ceiling 不作为部署方法 |
| P1 fit-frozen 简单对照 | 完成（条件性） | 固定 0° 未增益；公平 affine 后 min4/virtual_min 的 PSNR 差仍为正，SSIM 区间跨 0且 clean damage 明显 |
| A3 无学习/参考基线 | 完成 | min4/virtual_min、颜色控制、官方PolarFree与RobustSIRR已复核 |
| P2 全split processed | 条件性通过 | stored域更自洽；test饱和和残差显著更高 |
| P3 解析仿真 | 通过（趋势） | 修正MPFA布局后可用区与失败区同时存在 |
| P4 RAW测量链 | 通过（方向身份） | 196/196映射一致；不等于逐机响应标定 |
| P7 质量排序 | 条件性通过 | 可排序简单方法风险，但冻结回退无增益且不能迁移到MiT |
| P8 MiT样本对应增量 | 条件性通过 | pooled PSNR为正；seed/场景/SSIM不完全一致 |
| P8 方向映射特异性 | 未通过 | 非法映射未在每seed稳定退化 |
| P9 DINO强底座 | 未通过严格Gate | 优于S0/noise/shuffle，但未在每seed优于repeat；未查看test |
| P10 Stokes旋转正则 | 未通过 | 三seed均低于task only和同预算generic；未查看test |
| P11 额外偏振表示 | 通过 | raw4与周期表示均在三seed上胜过S0/repeat/noise/shuffle |
| P11 raw4唯一选择 | 未通过 | raw4与周期表示PSNR基本打平且seed方向变化；保留双候选支路 |
| P12 30 FPS计算预算 | 通过 | 原生尺寸完整pilot最大p95 17.626 ms；仅CUDA驻留张量 |
| P12 60 FPS计算预算 | 未通过 | 最大p95高于16.67 ms |
| P12 四文件前端30 FPS | 未通过 | 三轮最大p95 79.833 ms；解码占mean的70.4% |
| P12 相机端到端实时 | 未评估 | 文件诊断不含曝光、SDK、RAW去马赛克、显示与应用I/O |
| P13 ZJU raw4冻结迁移 | 未通过严格Gate | 平均+0.332 pp，但未在三seed同时胜过原始E和随机adapter |
| P13 raw4唯一表示 | 未通过 | Q/U、raw4、周期均值基本打平；七组总跨度仅0.361 pp |

源任务补充test支持额外偏振输入，但不唯一选择raw4；CUDA复测只支持30 FPS纯计算预算，实际
四文件归档链未达到30 FPS；ZJU只呈约0.3 pp弱趋势且严格冻结迁移Gate失败。因此不扩大到大型
生成模型，不宣称方向物理、端到端实时、通用门控或共享编码器已经成立。UPLight数据许可仍未
闭环；下一次共享主张必须来自新场景、设备或独立test，而不是继续调整已查看的ZJU validation。
