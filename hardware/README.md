# 硬件资料目录

本目录只保存轻量、可版本化的设计资料；实拍RAW、扫描点云和大标定文件放SSD。

建议结构：

```text
hardware/
  cad/          CAD源文件；同时导出STEP
  drawings/     带版本和尺寸的PDF工程图
  bom/          BOM、供应商、料号、价格和采购状态
  firmware/     灯控源码、编译说明和烧录文件
  calibration/  坐标约定、标定步骤和小型参数JSON
  turntable/    可选自动分度扩展资料；当前固定样件台主线不采购转台
```

转台集成资料见 `turntable/README.md`，当前状态为暂停采购，仅供未来自动分度扩展参考。现阶段优先完成双工位单相机快换接口、统一承力底座、固定重复定位台和远距光路。

`cad/polycamera_concept_v5.json`继续作为顶部固定相机概念基线。v6双模式机械概念已完成：同一物理相机卡匣在`theta=45 deg, phi=45 deg`近距固定座和球顶朝外`+Z`远距固定座之间换位，两模式共用底架、框架和可转向灯架。两态OEM装配均为12组件、零组件干涉，STEP已独立回读；详细边界见`dual_mode_v6_design_plan.md`，草案BOM见`bom/polycamera_v6_draft_bom.csv`。该结果仍不是生产发布，最终相机、镜头、接头、刚度、布线和Speos门槛未冻结。

必须记录：

- 600 mm外径、LED有效半径、相机工作距离和样件包络；
- `frame_id/mode_id/station_id/camera_id/lens_id/focus_id/light_state_id/medium_scene_id/calibration_id/acquisition_config_id`及夹具、扫描仪坐标定义；
- LED型号、光谱、透镜、驱动器、扩散片和偏振片；
- 装配版本、加工偏差、序列号和重新标定日期；
- 灯通道、恒流值、触发时序和frame ID绑定。

禁止把只有截图、没有源文件和尺寸的机械图当成可复现设计。
