# PolyCamera：紧凑可控照明偏振三维

## 当前唯一主线

> **面向单曝光可见表面重建的紧凑可控照明偏振成像与共享表征研究**

本仓库只维护以下三项研究内容：

1. **怎样采得更有用：**600 mm紧凑近场照明、彩色DoFP RAW标定、测量不确定度与偏振几何净增益；
2. **怎样恢复可靠几何：**一个视觉基础模型、偏振adapter、light FiLM、法向/深度/可信度/边界头，以及真实尺度锚和断层保持；
3. **怎样验证复用：**几何主线通过后，完整冻结编码器，以去反光和一个散射恢复任务做有限迁移。

机械半球架、LED、DoFP单曝光、FiLM、多头和法向积分均不是单独创新。成立证据必须来自同一VFM、同一曝光、同一预算下的偏振净增量、独立扫描真值和完整冻结迁移。

## 冻结范围

- 600 mm外径灯架，LED有效半径约280 mm；
- 1台彩色DoFP相机；
- 近轴环形通道＋四个约50°斜照LED；
- 样件直径≤120 mm、高度≤80 mm；
- 不透明塑料、陶瓷和涂层树脂；
- 输出法向、真实锚深度、可见表面点云、可信度和边界；
- 结构光扫描仪只生成离线GT，不进入部署输入；
- 只选1个VFM和2个迁移任务，不再增加传感器、材料主线或恢复方向。

## 仓库结构

```text
demo/pre_unit/          开题报告、PPT、实验协议、参考文献审计与页面资源
polar_representation/   当前算法、配置、测试、紧凑证据与迁移清单
hardware/               机械CAD、BOM、坐标、灯控固件和标定资料契约
```

大数据、外部模型、checkpoint和完整run不进入Git，统一位于：

```text
/mnt/ssd/polycamera_offline/
```

## 当前可复现实验

- DSINE、Metric3D v2、MoGe/MoGe-2同传感器S₀能力基线；
- 解析SfP、SfPUEL官方checkpoint与Poppy直接竞争能力线；
- SfPUEL B0 S₀、B1 repeat、B2 raw4、B3 Q/U、B4 Q/U＋valid三seed development矩阵；
- RAW/Stokes协方差及Q/U、DoLP、AoLP噪声传播；
- 彩色DoFP采样/去马赛克、表示抗扰动与风险—覆盖诊断；
- 透视log-depth、官方BiNI、中心射线控制、真实深度锚和断层敏感性扫描；
- P19共享编码器参数收益与负迁移摘要。

状态、数字和边界见：

- `polar_representation/RESULTS.md`
- `polar_representation/P19_MULTITASK_SHARED_ENCODER.md`
- `polar_representation/P20_COMPACT_3D_SOFTWARE_PREPARATION.md`
- `polar_representation/P21_SUPPLEMENTARY_SOFTWARE_EXPERIMENTS.md`

## 开题材料

- 报告源文件：`demo/pre_unit/紧凑偏振三维开题报告-v1.md`
- 报告DOCX/PDF：`demo/pre_unit/紧凑偏振三维开题报告-v1.docx`、`demo/pre_unit/紧凑偏振三维开题报告-v1.pdf`
- HTML/PPTX：`demo/pre_unit/index.html`、`demo/pre_unit/单曝光偏振计算成像系统开题汇报.pptx`
- 实验协议：`demo/pre_unit/紧凑偏振三维实验协议-v1.*`

## 环境与测试

推荐环境快照：

```text
polar_representation/evidence/p20_software_environment_v1.txt
```

运行当前26项测试：

```bash
export PYTHONPATH=$PWD/polar_representation/src
/mnt/ssd/polycamera_offline/envs/polrep/bin/python \
  -m unittest discover -s polar_representation/tests -p 'test_*.py'
```

## 换机与数据

- 人工指南：`polar_representation/DEVICE_MIGRATION_GUIDE.md`
- 机器清单：`polar_representation/configs/device_migration_v1.json`
- 实测体积：`polar_representation/evidence/device_migration_inventory_v1.json`
- 关键校验：`polar_representation/evidence/device_migration_checksums_v1.sha256`

当前SSD约307 GB；新设备便携必需集约41.9 GiB，连同即用附加集约81.5 GiB。旧SSD保留为冷归档，不清理原始数据和完整run。

## 数据与主张边界

- 已查看test不得继续选择表示、灯位、checkpoint或阈值；
- SfPUEL real1/sync上的公开RGB结果只作能力诊断；
- Metric3D/DSINE当前使用假设FOV，不作度量深度结论；
- 扫描网格作为GT时，不声称本方法比扫描仪本身更准确；
- `synthetic raw3`、`B2d derived-polarization`和measured raw4严格分开；
- 论文结果、本地复现、已有P19证据和拟执行实验严格分层。
