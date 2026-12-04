# PolyCamera新设备迁移与存储指南

**冻结提交：** `11a85ff2ce2aa0c85cfd15eacc5379842216656a`
**机器清单：** `configs/device_migration_v1.json`
**实测体积：** `evidence/device_migration_inventory_v1.json`

## 1. 结论

当前`/mnt/ssd/polycamera_offline`总量约311 GB，其中数据集约259 GB、runs约19 GB、cache约32 GB。新三维主线不需要把全部历史文件复制到新工作盘。

推荐分为：

| 存储层 | 当前实测 | 用途 |
|---|---:|---|
| 便携必需集 | 约48.0 GiB | 代码离线备份、SfPUEL源档、RGB/偏振基线、P20/P21 runs和文献 |
| 可直接运行附加集 | 约39.6 GiB | 已解压SfPUEL训练数据、环境快照和P19完整run |
| 后续迁移任务数据 | 约127.6 GiB | PolaRGB及水下/去雾候选，按任务选择复制 |
| 历史冷归档 | 原SSD保留 | 玻璃分割、UPLight、ZJU和全部历史runs/cache |

推荐新设备至少配置：

- **2 TB NVMe**作为活跃实验盘；
- 原311 GB SSD不清理，作为只读冷归档；
- 另备2--4 TB移动盘或NAS保存自采RAW、扫描网格和机械资料；
- Git远端只保存代码、配置、哈希、紧凑证据和许可允许的文档。

## 2. 必须迁移到新设备的内容

### 2.1 代码与文档

优先从远端克隆并固定提交：

```bash
git clone git@github.com:Rococo0614/PolyCamera.git
git -C PolyCamera checkout 11a85ff2ce2aa0c85cfd15eacc5379842216656a
```

离线备份已生成：

```text
/mnt/ssd/polycamera_offline/migration/PolyCamera_11a85ff.bundle
/mnt/ssd/polycamera_offline/migration/PolyCamera_11a85ff.bundle.sha256
```

恢复：

```bash
sha256sum -c PolyCamera_11a85ff.bundle.sha256
git clone PolyCamera_11a85ff.bundle PolyCamera
```

必须保留的Git目录：

- `polar_representation/src/`：测量、表示、网络、几何积分；
- `polar_representation/scripts/`：数据冻结、训练、公开基线、仿真和聚合；
- `polar_representation/configs/`：冻结实验协议；
- `polar_representation/evidence/`：紧凑数值证据和split；
- `polar_representation/tests/`：单元测试；
- `demo/pre_unit/`：报告、PPT、实验协议和文献审计。

### 2.2 当前三维主线数据

便携迁移优先复制：

```text
/mnt/ssd/polycamera_offline/datasets/sfpuel/training/SfPUEL-training.zip
/mnt/ssd/polycamera_offline/datasets/sfpuel/test_data/
```

SfPUEL训练包已冻结：

- 41,099,532,434 bytes；
- SHA-256：`938c16c962cb581ec67ab904e7dd8ee9149f49428be9645d54ff4de2f453141d`；
- revision：`abedd44a2b24cb6d629b5114f6c282c5c29f42b1`；
- 19,977个完整训练样本；
- 数据集卡声明MIT。

两种选择：

1. **便携模式：**只复制39 GB ZIP，新设备另留约40 GB解压空间；
2. **即用模式：**ZIP和`training/data/`都复制，总计约78 GB。

### 2.3 RGB几何公开基线

```text
/mnt/ssd/polycamera_offline/cache/geometry_baselines/
/mnt/ssd/polycamera_offline/cache/geometry_baseline_inputs/
/mnt/ssd/polycamera_offline/cache/torch/
/mnt/ssd/polycamera_offline/cache/huggingface/
/mnt/ssd/polycamera_offline/cache/geometry_supplement/
```

其中固定revision：

- DSINE：`ef0c2afa32b4dd19cb8ca4567c652802cd92591c`；
- Metric3D：`eb5b6fac0dc155e4e52f576e304fbf11655ff339`；
- MoGe：`74fbce054ebed49800de42d0ad0e83495065719a`。

关键权重：

- DSINE exp001：`dsine.pt`，约291 MB；
- Metric3D ViT-S：`metric_depth_vit_small_800k.pth`，约150 MB；
- EfficientNet-B5 backbone：约122 MB；
- MoGe v1 ViT-L：约1.26 GB；
- MoGe-2 ViT-S normal：约141 MB；
- MoGe-2 ViT-L normal：约1.32 GB；
- Poppy、BiNI和通用中心相机积分官方仓库及补充依赖位于`cache/geometry_supplement/`。

### 2.4 当前完整run

必须保留：

```text
runs/sfpuel_attribution_calibration_v2/   # B0/B1/B2三seed
runs/sfpuel_geometry_representation_v1/  # B3/B4三seed
runs/geometry_rgb_baselines/             # DSINE/Metric3D/MoGe完整输出
runs/geometry_polar_baselines/           # Poppy完整能力输出
runs/sfpuel_corruption_robustness_v1/    # B0--B4冻结抗扰动逐样本结果
runs/generic_central_official_synthetic_smoke_v1/ # 官方积分smoke
```

建议保留：

```text
runs/multitask_shared_encoder_exploration_v3/  # P19负迁移完整证据
```

Git中的JSON不能替代这些目录中的checkpoint、逐样本预测和完整metadata。

### 2.5 文献与环境

```text
references/polarization_opening/
envs/polrep/                       # 同系统时可作应急快照
```

环境不建议作为唯一恢复方式。不同Linux/CUDA设备应重新创建环境，并以以下文件核对：

```text
polar_representation/evidence/p20_software_environment_v1.txt
```

当前核心环境：Python 3.10、PyTorch 2.11.0+cu128、CUDA runtime 12.8。外部repo和权重版本以`geometry_public_baselines_v1.json`为准。

## 3. 后续按需迁移，不要全部放活跃盘

### 3.1 若选择去反光作为必选迁移任务

复制：

```text
datasets/polargb/train/
datasets/polargb/test/
datasets/polargb_raw/
manifests/polargb_processed_v1.tsv.gz
```

约62 GB。PolaRGB已有test查看历史，新任务选择仍需自采或新盲测对象。

### 3.2 水下/去雾只选一个

- 选择水下：复制`datasets/umpd/`，约8 GB；
- 选择去雾：复制`datasets/cityscapes/`，约59 GB；正式名称仍为`synthetic raw3`；
- 未选择的数据集保留冷归档，不进入新设备活跃盘。

## 4. 仅保留在旧SSD冷归档

新三维主线暂时不依赖：

```text
datasets/rgbpglass/   # 33 GB
datasets/uplight/     # 17 GB
datasets/zju_rgb_p/   # 573 MB
datasets/pdd_2025/    # 1.1 GB
```

以及除P20/P19指定目录之外的大量历史训练run。不要删除；它们仍支撑既有报告和复现，但无需占用新工作盘。

## 5. 新设备上必须建立的自采数据目录

```text
/mnt/ssd/polycamera_offline/
  datasets/self_capture/
    raw/                # 相机原始RAW，只追加不覆盖
    calibration/        # 暗场、灰板、旋转偏振片、灯/扫描标定原始帧
    scanner/            # 每scan原始点云、网格、位姿、置信度
    derived/            # 可重建的S0/Q/U/depth/normal；可删除重算
  calibration/
    camera/
    lights/
    scanner/
  manifests/self_capture/
  runs/compact_polar_3d/
  hardware/
    cad/
    bom/
    firmware/
```

### 5.1 相机原始数据必须保存

- 原始RAW/厂商容器，不用JPEG替代；
- 曝光、增益、ROI、位深、时间戳和frame ID；
- 相机序列号、镜头、光圈、工作距离和固件/SDK；
- 灯通道、实际电流、稳定等待、环境光状态；
- object/session/pose/light_config身份；
- 标定文件版本和SHA-256。

S0、Q/U、DoLP/AoLP和去马赛克图属于派生数据，可以重算；原RAW和metadata不可重建，必须至少两份备份。

### 5.2 结构光数据必须保存

每次scan独立保存：

- 原始PLY/PCD浮点XYZ点云；
- 未强平滑/未补洞PLY或OBJ网格；
- 每scan的4×4位姿/配准变换；
- 法向、置信度和无效点标记；
- 单位、坐标系、工作距离、曝光、图案数、点间距；
- 标定文件、固件、SDK和所有滤波/融合参数；
- 允许时保存投影/相机原始帧。

只导出最终封闭STL或专有工程文件不满足正式GT要求。

### 5.3 机械与控制资料必须保存

- CAD源文件和中性格式STEP；
- 每次加工版本的PDF工程图；
- BOM、供应商、料号和成本；
- LED光谱、透镜、驱动器和偏振片规格书；
- 灯控固件源代码、编译环境和烧录文件；
- 相机/灯/夹具坐标约定；
- 实际装配偏差和重新标定记录。

## 6. 迁移命令

不使用`--delete`，避免覆盖新设备已有材料：

```bash
rsync -aH --partial --info=progress2 \
  /mnt/ssd/polycamera_offline/datasets/sfpuel/training/SfPUEL-training.zip \
  NEW_DISK/polycamera_offline/datasets/sfpuel/training/

rsync -aH --partial --info=progress2 \
  /mnt/ssd/polycamera_offline/cache/geometry_baselines/ \
  NEW_DISK/polycamera_offline/cache/geometry_baselines/
```

对大型单文件使用已有SHA-256；对新自采数据每次session生成manifest。迁移完成后运行：

```bash
PYTHONPATH=polar_representation/src \
/mnt/ssd/polycamera_offline/envs/polrep/bin/python \
-m unittest discover -s polar_representation/tests -p 'test_*.py'
```

并重新执行Metric3D/DSINE各一个样本的smoke test。

## 7. 备份策略

- **活跃副本：**新设备NVMe；
- **冷归档：**当前311 GB SSD，迁移后改为只读/不清理；
- **第二备份：**自采RAW、扫描网格、标定、CAD和固件同步到移动盘或NAS；
- **异地副本：**Git远端＋小型校准/manifest/文档；大数据不推Git。

最不可丢失的不是公开数据，而是：自采RAW、扫描原始点云、标定、夹具坐标、CAD/BOM、灯控固件和object/session manifest。
