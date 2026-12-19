# 开题汇报与报告图像来源

本目录保存当前“紧凑可控照明偏振三维”PPT和Word报告引用的图。论文图仅用于学术汇报，版权归原作者及出版方；它们不是本项目实验结果。

| 文件 | 来源 | 用途与边界 |
|---|---|---|
| `02-method-landscape.svg` | Metric3D v2、DSINE、MoGe-2、结构光计量、SfPUEL、DINOv3-SfP、Poppy的方法边界 | `make_3d_plan_figures.py`原创重绘，只表示输入、输出和协议关系，不跨论文排名 |
| `02-dehaze-comparison.webp` | Schechner等，*Polarization-Based Vision Through Haze*，Applied Optics 2003，Fig. 5 | 裁取“最佳偏振观测/物理恢复”示例；仅说明候选散射任务输出形态 |
| `03-dehaze-network-focus.webp` | Zhou等，*Learning to Dehaze with Polarization*，NeurIPS 2021，Fig. 2 | 当前文献页中的受控偏振成像链示例，不代表本项目装置 |
| `03-dino-sfp-architecture.webp` | Li等，*Revisiting Shape from Polarization in the Era of Vision Foundation Models*，arXiv:2603.04817v1，Fig. 2 | 冻结VFM与偏振分支的论文示例；无公开权重时只作能力锚点 |
| `04-ppft-architecture.webp` | Ikemura等，*Robust Depth Enhancement via Polarization Prompt Fusion Tuning*，CVPR 2024，Fig. 3 | 偏振提示与预训练深度融合的论文示例 |
| `03-reflectnet-architecture-result.webp` | Wieschollek等，*Separating Reflection and Transmission Images in the Wild*，ECCV 2018，Figs. 4、7 | 去反光候选迁移任务的论文示例，不是本地冻结迁移结果 |
| `04-controlled-lighting-rig.svg` | 本项目冻结的600 mm装置边界 | `make_3d_plan_figures.py`原创规划图；不是已加工装置照片或完成状态 |
| `06-geometry-shared-architecture.svg` | 本项目当前VFM＋polar adapter＋light FiLM＋几何头方案 | 同一脚本原创重绘；明确标为拟执行首版，不冒充已实现网络 |
| `opening_report_v2_route.png` | 本项目v7模式A、冻结v6模式B、统一线性观测、共享偏振编码器与独立任务头的研究方案 | `make_opening_report_route.py`原创绘制，用于Word报告图3-1；完整实机路线为拟研究方案，已完成的软件/机械证据见报告第四章 |
| `speos_polarization_matrix_evidence.png` | 本项目冻结的v7 TT03 Speos原始源层NPZ与独立validation JSON | `make_speos_polarization_matrix_figure.py`确定性读取四组源偏振对、四个规范检偏通道、积分通量与DoLP；每个通道是612×512完整传感器平面，不代表真实2×2 DoFP RAW或实机单曝光 |
