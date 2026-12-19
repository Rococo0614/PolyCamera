# 硬件资料目录

本目录只保存轻量、可版本化的设计资料；实拍RAW、扫描点云和大标定文件放SSD。

建议结构：

```text
hardware/
  cad/          CAD源文件；同时导出STEP
  drawings/     带版本和尺寸的PDF工程图
  bom/          BOM、供应商、料号、价格和采购状态
  control/      算法到设备的采集契约、状态机和主控决策门槛
  firmware/     灯控源码、编译说明和烧录文件
  calibration/  坐标约定、标定步骤和小型参数JSON
  simulation/   Speos输入清单、环境审计和静态验证器；不保存大型求解缓存
  turntable/    v7模式A正式自动分度选型、集成、询价与验收资料
```

转台集成资料见`turntable/README.md`。v7模式A已正式选择Zaber `X-RST120AK-DE50`，要求八个45 deg工位的整机最大绝对角度误差不超过0.05 deg；采购、加工和生产使用仍受报价、图纸、安全、负载和实机验收门约束。模式B继续使用冻结的v6参考，不建立v7自动转台状态。

v7当前不选专用主控板。仿真和原型阶段由PC作为逻辑编排器：分别控制Zaber转台和LUCID相机，并通过尚待选型的灯控接口请求`light_state_id`。姿态、灯态和相机配置必须是三条独立轴；控制契约见`control/acquisition_contract_v1.json`，仿真优先路线见`simulation/v7_simulation_first_plan.md`，v7 Speos预注册输入与80例L0结果分别见`simulation/speos/optical_baseline_v2.json`、`simulation/speos/v7_mode_a_scene_matrix_v2.json`和`simulation/speos/v7_mode_a_l0_matrix_engineering_summary_v1.json`。当前80例均通过数值门，但阶梯六个姿态未通过5%逐边FOV余量，正式夹具/线缆遮挡和照明阈值仍未验收。只有算法和实测给出通道数、灯稳定时间、触发抖动及生产节拍后，才决定是否增加PLC、MCU或专用触发器；人员安全始终另立合格方案。

v6双模式机械概念保持冻结：同一物理相机卡匣在`theta=45 deg, phi=45 deg`近距座和球顶朝外`+Z`远距座之间换位。v7只替代模式A机械主线，在固定斜向相机下把样件分度到八个姿态；23组件权威总装、官方Zaber CAD、独立STEP回读和组件讲解视频已生成，见`cad/polycamera_concept_v7_manifest.json`、`cad/polycamera_concept_v7_mode_a_assembly_report.json`和`videos/README.md`，系统草案BOM见`bom/polycamera_v7_draft_bom.csv`。自制件仍为概念网格，真实孔系、材料、螺纹啮合、刚度、布线、负载沉降和发布图尚未冻结。

必须记录：

- 600 mm外径、LED有效半径、相机工作距离和样件包络；
- `frame_id/mode_id/camera_station_id/turntable_station_id/commanded_angle_deg/reported_angle_deg/approach_direction/index_sequence_id/homing_cycle_id/camera_id/lens_id/focus_id/light_state_id/medium_scene_id/calibration_id/acquisition_config_id`及夹具、扫描仪坐标定义；
- LED型号、光谱、透镜、驱动器、扩散片和偏振片；
- 装配版本、加工偏差、序列号和重新标定日期；
- 灯通道、恒流值、触发时序和frame ID绑定。

禁止把只有截图、没有源文件和尺寸的机械图当成可复现设计。
