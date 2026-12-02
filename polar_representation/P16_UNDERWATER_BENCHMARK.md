# P16：偏振水下增强与去散射实验

**冻结日期：** 2026-12-01
**状态：** 师姐历史资产统一复评、UMPD完整性/方向审计及B0/B1/B2 fit-development校准已完成；B2未通过Gate，停止learned test与B3--B5。
**主设备：** NVIDIA GeForce RTX 5090 D v2，24,455 MiB；PyTorch 2.11.0+cu128。

## 1. 任务与证据边界

本任务以清水参考为GT，分别报告PSNR、SSIM和灰度复制三通道后的LPIPS。UMPD主相机为
IMX250MZR单色DoFP，原始TIFF是8-bit灰度，因此CIEDE2000、UIQM和UCIQE对该主协议不适用，不能为了
凑指标伪造色彩结论。不同浊度、距离、目标偏振类别、非均匀散射和照明增强必须分层。水下分割数据
UPLight不能充当清晰图像GT。

正式数据采用UMPD：ScienceDB DOI `10.57760/sciencedb.019z3`，CC BY 4.0，287幅图像和2段30 FPS
原始视频，元数据总量7,869,206,747 bytes。主实验包含21个场景、20个清水参考、44个Unmixed条件和
139个实测NTU条件；S11没有清水参考，S19目标重定位样本不能直接做逐像素GT评价。

## 2. 课题组师姐工作的定位

林滢舒的硕士论文《基于偏振成像的水下图像去散射技术研究》是本课题的直接前期基础：

- 搭建主动偏振照明、水槽和DoFP相机平台；
- 采集不同浑浊度、距离和材质目标；
- 探索复平面偏振线、DoLP衰减与消色差先验；
- 设计共享ResNet-50编码器及局部透射率、全局背景光参数头。

但当前收到的快照没有第4章网络代码、checkpoint、四方向训练数据、场景split和指标脚本；`RCPI.m`
损坏且入口依赖缺失。因此只能将其作为硬件/物理接口与历史输出证据，不能写成“本地复现成功”。

## 3. 师姐历史输出统一复评

对归档的9组同场景输出统一采用一个1224×1024清水参考、float RGB、PIL bicubic尺寸对齐，并重算
PSNR、skimage SSIM、LPIPS-Alex和CIEDE2000。样本08与GT字节完全一致，主结果排除该恒等清水样本，
使用其余8个退化输入：

| 归档方法 | PSNR↑ | 相对输入 | SSIM↑ | 相对输入 |
|---|---:|---:|---:|---:|
| 原始退化输入 | 15.364 | — | 0.5455 | — |
| 师姐 color-line | 13.137 | −2.228 | 0.5145 | −0.0310 |
| Polarization line | 11.419 | −3.945 | 0.4737 | −0.0718 |
| Deep Energy Dehazing | 14.257 | −1.107 | 0.5475 | +0.0020 |
| SCLAHE | 13.864 | −1.501 | 0.5089 | −0.0366 |
| FUnIE-GAN | 13.534 | −1.830 | 0.4396 | −0.1059 |
| Ucolor | **15.729** | **+0.365** | **0.6126** | **+0.0671** |

color-line在部分样本（例如78）明显改善，但在高散射样本中过增强并产生严重颜色/亮度偏差，导致平均
全参考指标下降。该负结果不否定论文方法，因为缺少原始指标实现、输入和运行日志；它说明历史汇总值
不能直接迁入新协议，也说明clean preservation与失败尾部必须进入B5。重建的理想Stokes、Q/U、
AoLP周期、低信号/饱和mask与复平面直线坐标共5项物理单元测试全部通过，但它们不是原算法复现。

证据：

- `evidence/senior_underwater_output_reevaluation_v1.json`
- `evidence/images/underwater_v1/senior_output_audit.png`
- `demo/前人巨作/林滢舒-课题资料/repro/evidence/asset_audit_v1.json`

## 4. UMPD完整性、方向与split审计

- ScienceDB manifest：290文件、`7,869,206,747` bytes，与元数据逐字节总量一致；
- 203张主实验TIFF、44张时域TIFF、40张系统对照BMP全部解码为2048×2448 8-bit单色；
- 两段无压缩AVI分别389/502帧，均为2448×2048、30 FPS，首帧可解码；
- 主实验为20个有清水GT场景＋S11无GT场景；统一NTU主协议有100个可配对退化样本；
- IMX250MZR奇偶布局冻结为`[[90°,45°],[135°,0°]]`：8种旋转偏振片系统对照中6种与聚合分配一致，
  且聚合结果与厂商公开布局一致，方向Gate通过；
- 四方向cache保留实测奇偶平面，在1224×1024半分辨率上工作，不伪造全分辨率测量。

scene split在任何模型结果前按目标偏振类别分层冻结：fit 12场景（H/L/M=`1/7/4`）、validation
4场景（`0/2/2`）、test 4场景（`1/2/1`）；S11排除。完整审计见：

- `evidence/umpd_v1_audit.json`
- `evidence/umpd_scene_split_v1.json`
- `evidence/umpd_angle_cache_v1.json`

## 5. UMPD B0/B1/B2校准结果

| 版本 | 输入 | 目的 |
|---|---|---|
| B0 | clear/turbid强度S0，偏振adapter关闭 | RGB/强度恢复基线 |
| B1 | S0重复进入同一12通道adapter | 容量与通道控制 |
| B2 | 正确四方向raw4 | 偏振测量增量 |
| B3 | raw4与Q/U/周期表示的预算匹配候选 | 输入头增量 |
| B4 | 重投影或水下成像参数目标，并对比普通正则 | 物理目标归因 |
| B5 | 低信号/饱和/高散射质量估计与S0回退 | 失败尾部与安全性 |

Tier-A使用冻结ImageNet MiT-B0、相同12通道adapter/恢复头、统一NTU配对和scene-macro指标。v1的500步
B1/B2末段未稳定且clean preservation失败；因此只用development冻结v2：1000步、所有模式相同的35%
清水采样、clean PSNR≥30 dB checkpoint约束。v2最佳合格checkpoint为：

| 模式 | 选中步数 | validation mixed PSNR↑ | 相对B0 | clean PSNR↑ |
|---|---:|---:|---:|---:|
| B0 S0 | 200 | **19.923 dB** | — | 32.025 dB |
| B1 repeat | 400 | 19.699 dB | −0.224 dB | 37.351 dB |
| B2 raw4 | 400 | 19.423 dB | **−0.501 dB** | 37.606 dB |

B2相对B1也为`−0.277 dB`。此外，v2末200步B0变化`+0.418 dB`、B2变化`+0.283 dB`，仍高于
预注册`0.15 dB`稳定阈值；只有B1通过稳定检查。validation原始S0 identity为`16.760 dB / 0.4475
SSIM`，说明三组学习恢复相对输入均有改善，但没有建立偏振相对RGB/repeat的增量。

因此Gate结论为：**当前紧凑协议未通过B2模态增量与稳定性要求，停止learned test、三seed扩展和
B3--B5。**这是一条协议/计算受限负结果，不否定主动偏振去散射的物理价值，也不能与师姐缺失网络的
历史输出混为一谈。

证据：`evidence/umpd_calibration_summary_v2.json`、
`evidence/umpd_identity_validation_v1.json`。

## 6. Test访问边界与后续

在生成identity诊断时，一次性脚本误将循环范围写成fit/validation/test，因而查看了test的**无学习S0
identity**汇总（`16.688 dB / 0.4199 SSIM`），但没有运行任何learned checkpoint。该访问发生在v2模式、
预算、clean采样和停止Gate全部冻结之后，且未改变任何选择；仍必须将UMPD test标记为已查看：

- 不再用这4个test场景选择预算、表示、checkpoint或阈值；
- 不运行B3--B5后再回看该test；
- 若未来改进水下协议，需新的盲测/外测场景；
- 30 FPS视频仅在已有冻结模型需要部署审计时使用，不能替代新的质量盲测。

事件记录：`evidence/umpd_test_access_incident_v1.json`。
