# P15B：RGBP-Glass玻璃分割RGB—偏振对照

**冻结日期：** 2026-12-01
**状态：** 官方PGSNet能力线复核完成；紧凑MiT-B0同预算B0/B1/B2d三seed矩阵完成并通过derived-polarization Gate。
**任务角色：** 玻璃分割是材料/边界表征探针，不是图像恢复质量指标。

## 1. 数据、许可与完整性

数据通过作者官网正式申请页取得，实体只保存在SSD，不随Git分发。代码仓库使用BSD风格许可，但下载包
没有数据`LICENSE`条目，因此不把代码许可外推为数据许可；本项目只作已获准的研究使用并引用CVPR 2022
论文。

| 包 | 官方文件ID | 字节数 | SHA-256 | 样本 |
|---|---|---:|---|---:|
| train.zip | `1L7M3DlSeIeFr7eqDFfp5X_9UH6Qr-tPB` | 11,992,356,496 | `43c40cfd...9bee2d5` | 3,207 |
| test.zip | `1RyIAPN9xZLe6GPeDmPrU2RJ9fbBroga8` | 4,705,216,920 | `26a777be...5375c4` | 1,304 |

训练包的RGB、AoLP、DoLP、mask、edge、reflection六类ID一一配对；测试包四类ID一一配对，5,216个
测试模态文件全部解码成功。训练包存在两个上游坏样本，均整样本排除且不插值修复：

1. `20210808013065`：RGB条目CRC错误；从官方Google Drive重新按字节区间读取后与本地损坏payload
   哈希相同，证明不是本次传输错误；
2. `20210811002205`：ZIP CRC通过，但AoLP TIFF内部LZW流不可解码。

因此有效训练样本为3,205。按样本ID前12位近似采集序列分组，并在每个采集日期内用冻结哈希规则划分
2,487 fit / 718 development；官方test在预算、表示、checkpoint和阈值全部冻结后才执行。

证据：`evidence/rgbpglass_release_audit_v1.json`、
`evidence/rgbpglass_train_development_split_v1.json`、
`evidence/rgbpglass_test_decode_audit_v1.json`。

## 2. 官方PGSNet能力线

官方revision `84c66e2d4b0ba6a40038047b378de64c93e4ff46`，checkpoint SHA-256
`625b1a58...9abbba`。严格执行发布的416² RGB归一化、AoLP/DoLP通道反序、PIL输出和逐图`mat2gray`
协议：

| 协议 | IoU↑ | weighted-F↑ | MAE↓ | BER↓ |
|---|---:|---:|---:|---:|
| 论文表格 | 81.08 | 0.842 | 0.091 | 9.63 |
| 本地官方checkpoint，1,304张 | **81.084** | **0.8407** | **0.09194** | **9.626** |

结果与论文四项指标一致到报告精度附近，官方能力复核通过。模型约309.2M参数；RTX 5090 D v2上
416²纯模型p95为40.75 ms、峰值显存约1.55 GB。该计时不含TIFF读取、偏振预处理、指标和保存，故连
纯模型都未通过33.3 ms的30 FPS预算。

该能力线使用专用大模型，不能与下节紧凑MiT-B0绝对分数直接排名，也不能替代RGB—偏振同底座归因。

证据：`evidence/pgsnet_official_test_v1.json`。

## 3. 同预算紧凑归因线

RGBP-Glass发布包只有RGB、三色AoLP和三色DoLP，没有测得的`I0/I45/I90/I135`。因此本任务不能执行
全局协议中的measured raw4 B2；第三组严格记为**B2d derived-polarization**：

| 版本 | 冻结输入 | 说明 |
|---|---|---|
| B0 RGB | RGB主干＋全零12通道adapter | RGB基线 |
| B1 repeat | RGB重复四次进入同一adapter | 通道/容量控制 |
| B2d periodic | `[DoLP·cos(2AoLP), DoLP·sin(2AoLP), DoLP, 0]` | 发布派生偏振的周期表示 |

三组共享冻结ImageNet MiT-B0、相同1.547M可训练adapter/融合/分割头、2,400步、采集组均衡取样、
416²推理、固定0.5阈值和三组配对seed。test结果为逐图宏平均：

| 版本 | IoU↑ | seed std | weighted-F↑ | MAE↓ | BER↓ | Boundary-F↑ |
|---|---:|---:|---:|---:|---:|---:|
| B0 RGB | 53.987 | 0.092 | 0.5435 | 0.3293 | 28.740 | 0.3169 |
| B1 repeat | 54.055 | 0.173 | 0.5443 | 0.3309 | 28.885 | 0.3203 |
| B2d periodic | **55.864** | 0.306 | **0.5631** | **0.3128** | **27.432** | **0.3312** |

B2d相对B0的三seed IoU增量为`+1.627/+1.818/+2.185 pp`，均值`+1.877 pp`；相对B1为
`+1.635/+1.829/+1.963 pp`，均值`+1.809 pp`。同时：

- BER相对B0/B1平均降低`1.308/1.453 pp`；
- weighted-F平均提高`0.0195/0.0188`；
- Boundary-F平均提高`0.0143/0.0109`；
- 三个seed的IoU方向全部为正，且没有BER或边界均值回退。

预注册derived-polarization Gate通过。紧凑模型seed 20261203的416²纯模型p95约5.07 ms、峰值显存约
84 MB；仍不等于含TIFF解码和AoLP/DoLP构造的端到端相机时延。

证据：`evidence/rgbpglass_calibration_summary_v2.json`、
`evidence/rgbpglass_attribution_summary_v1.json`及九个
`evidence/rgbpglass_test_v1_*.json`。

## 4. 结论边界与后续Gate

当前能严谨支持：**在RGBP-Glass发布的派生AoLP/DoLP协议下，周期偏振表示对紧凑玻璃分割头提供了
稳定、同预算、三seed的约1.8--1.9 IoU百分点增量。**不能据此声称：

- measured raw4已经通过Gate；发布包没有四方向原始数据；
- 分割提高等于图像质量提高；
- 紧凑模型优于PGSNet；两条线架构和协议不同；
- 对无玻璃图像安全；RGBP-Glass每张图至少含一个玻璃目标。

官方test现已查看，不能再用它选择B3表示、B4目标、B5阈值或训练预算。因此本轮在B2d后停止；后续
B3--B5若要进入正式结果，必须先在development上独立预注册，并使用新的盲测/外测数据，而不能继续
利用这1,304张test调参。

定性图采用样本ID哈希选择而非按误差挑图：
`evidence/images/rgbpglass_v1/attribution_and_capability.png`。
