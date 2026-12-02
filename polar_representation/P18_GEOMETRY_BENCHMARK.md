# P18：表面法向与偏振三维几何实验

**冻结日期：** 2026-12-01
**状态：** SfPUEL原始官方checkpoint与PolarAPP-SfP checkpoint均已执行；19,977完整训练样本的紧凑B0/B1/B2三seed归因完成，raw4真实几何Gate通过；DeepSfP代码已冻结但其完整数据/权重尚未运行。
**定量角色：** 表面法向是几何表征探针，不属于图像恢复质量指标。

## 1. 数据与模型

SfPUEL测试包SHA-256：
`9c5f5daead5cff4fbe3572b2a7e500f9b983140b171c29da677422534944e381`。本地含：

- `real1`：6个真实物体，四方向、GT法向和mask；
- `sync`：7个同步/合成物体，四方向、GT法向和mask；
- `real2`：6个真实物体，仅四方向和mask，无GT。

PolarAPP revision `59ed5795ddb42990b46b6ed8a7fac85a05836a7a`；DemNet和TaskNet分别约3.82M与
4.09M参数，权重哈希已与官方模型卡核对。

## 2. 官方能力与输入敏感性

### 2.1 SfPUEL原始官方checkpoint

SfPUEL revision `5de7fad53971272d97197bb09bcb6990afb52a17`，166.1M参数，checkpoint SHA-256
`f71a41f8...e3e300`。发布实现会随机打乱有效像素后分块解码，因此按官方uint16法向保存/重读路径运行
3个推理seed：

| real1协议 | MAE↓ | MedAE↓ | RMSE↓ | Acc11.25↑ | Acc22.5↑ | Acc30↑ |
|---|---:|---:|---:|---:|---:|---:|
| 论文表格 | 11.160° | 9.464° | 13.940° | 61.20% | 92.20% | 96.90% |
| 本地三seed均值 | **11.160°** | 9.470° | 13.947° | 61.22% | 92.16% | 96.87% |

MAE seed标准差仅`0.0039°`，官方能力复核通过。额外sync七样本seed0为
`10.572° MAE / 7.586° MedAE / 15.306° RMSE`。real1纯模型p95约522 ms，sync约771 ms，峰值显存约
2.32 GB，远未达到30 FPS；模型的有效像素分块数量随mask变化，所以较小的512²输入不必然更快。

证据：`evidence/sfpuel_official_summary_v1.json`。

### 2.2 PolarAPP-SfP及输入敏感性

| 子集/输入 | MAE↓ | MedAE↓ | RMSE↓ | Acc11.25↑ | Acc22.5↑ | Acc30↑ |
|---|---:|---:|---:|---:|---:|---:|
| real1 完整偏振 | **12.039°** | **3.546°** | **21.638°** | **67.78%** | **82.11%** | **87.88%** |
| real1 RGB-repeat | 37.662° | 38.607° | 43.289° | 14.78% | 25.67% | 35.35% |
| real1 错误样本偏振 | 36.703° | 36.002° | 43.388° | 17.09% | 30.02% | 41.91% |
| sync 完整偏振 | **3.871°** | **0.703°** | **8.875°** | **90.36%** | **97.47%** | **98.64%** |
| sync RGB-repeat | 29.481° | 28.596° | 35.611° | 20.77% | 43.41% | 57.40% |
| sync 错误样本偏振 | 48.489° | 47.226° | 56.564° | 10.56% | 25.18% | 31.20% |

完整偏振在13/13样本上均降低MAE，说明发布模型确实读取偏振几何信息；但repeat/shuffle仍是已训练模型
输入替换，不是配对重训练，不能替代下节已完成的同底座B0/B1/B2归因。

工程上，512² sync纯模型链p95约130.6 ms；768² real1约296.9 ms、峰值显存约5.25 GB，均不满足
30 FPS。该计时不含文件读取、相机采集和法向积分。

证据：

- `evidence/polarapp_sfp_real1_v1.json`
- `evidence/polarapp_sfp_sync_v1.json`
- `evidence/images/sfp_v1/real1.png`
- `evidence/images/sfp_v1/sync.png`

### 2.3 同预算紧凑MiT-B0归因

训练归档SHA-256和ZIP CRC通过，139,908个PNG全部可解码。标称20K中，23个ID只有normal/mask/
material而缺全部四方向，故不补造输入，冻结19,977个完整样本；按数字源组划分17,970 fit / 2,007
development。三组共享冻结ImageNet MiT-B0、相同1.768M可训练adapter/法向头、3000步、masked cosine
loss和组级checkpoint规则：

| 子集/输入 | MAE↓ | seed std | MedAE↓ | RMSE↓ | Acc11.25↑ |
|---|---:|---:|---:|---:|---:|
| real1 B0 S0 | 26.522° | 0.203° | 24.920° | 29.897° | 14.06% |
| real1 B1 repeat | 25.350° | 0.115° | 23.760° | 28.635° | 15.24% |
| real1 B2 raw4 | **21.750°** | 1.261° | **19.604°** | **25.431°** | **23.40%** |
| sync B0 S0 | 22.970° | 0.218° | 17.131° | 29.965° | 33.95% |
| sync B1 repeat | 22.851° | 0.241° | 17.047° | 29.836° | 34.23% |
| sync B2 raw4 | **20.500°** | 0.363° | **14.662°** | **27.593°** | **40.17%** |

B2相对B0/B1的MAE平均增量为：

- real1：`−4.772° / −3.601°`；
- sync：`−2.470° / −2.351°`。

四组配对比较均在3/3 seed方向一致，且Acc11.25均值同步提高，raw4真实几何Gate通过。B1在real1
相对B0也有约`1.17°`容量/adapter收益，因此偏振净增量应优先看B2−B1，而非只看B2−B0。

紧凑链512²纯模型p95约5.7--10.5 ms、峰值显存约124--131 MB；不含四PNG读取、相机SDK和法向
后处理。它用于模态归因和实时候选，不与166M参数SfPUEL的`11.160°`绝对能力直接排名。

证据：`evidence/sfpuel_calibration_summary_v2.json`、
`evidence/sfpuel_attribution_summary_v1.json`。

## 3. “三维重建”的严格边界

本地从预测法向生成了正交投影、Frankot-Chellappa式积分的彩色高度图，只用于观察局部可积性。它没有
绝对尺度、透视相机模型、轮廓/遮挡约束或多视图融合，因此只能称**2.5D法向积分可视化**，不能称完整
三维重建或毫米级深度。

`real2`官方annotation-free路径会把768²输入放大到1536²；在RTX 5090 D v2 24 GB上首样本OOM，
已记录而未偷偷降分辨率冒充官方结果：`evidence/polarapp_sfp_real2_fullres_oom_v1.json`。

## 4. 与既有PPFT/HAMMER结果的关系

项目此前已在另一实验环境完整复核PPFT作者checkpoint：HAMMER官方test 946帧、三深度传感器合并
RMSE `28.634 mm`、MAE `14.167 mm`，与论文表格吻合。该线是“偏振辅助商品深度增强”，具有metric
depth GT；本节PolarAPP是“单目偏振表面法向”。两者输入、GT和主张不同，不能合并成一个三维分数。

## 5. 下一步

1. 冻结real1/sync之外的开发数据，不用这13个test调参；
2. raw4紧凑法向Gate已通过；下一阶段只在新盲测/同相机外测上预注册可积性目标、深度积分与质量回退，
   不再用已查看的real1/sync调预算或表示；
3. 截至2026-12-01，论文页与定向公开检索未发现DINOv3-SfP作者实现、方法checkpoint或DTC-p下载；
   当前只引用论文消融，不伪称本地复现。审计见`evidence/dinov3_sfp_release_audit_v1.json`。

SfPUEL训练归档元数据、完整性和split见`evidence/sfpuel_training_release_metadata_v1.json`、
`evidence/sfpuel_training_release_audit_v1.json`和`evidence/sfpuel_training_split_v1.json`。
