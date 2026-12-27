# 开题汇报与报告图像来源

本目录保存当前“紧凑可控照明偏振三维”PPT和Word报告引用的图。论文图仅用于学术汇报，版权归原作者及出版方；它们不是本项目实验结果。

| 文件 | 来源 | 用途与边界 |
|---|---|---|
| `02-method-landscape.svg` | Metric3D v2、DSINE、MoGe-2、结构光计量、SfPUEL、DINOv3-SfP、Poppy的方法边界 | `make_3d_plan_figures.py`原创重绘，只表示输入、输出和协议关系，不跨论文排名 |
| `02-paper-atkinson2006.webp` | Atkinson、Hancock，*Recovery of Surface Orientation from Diffuse Polarization*，TIP 2006，Figs. 9-10 | 从机构仓储PDF第10页裁取表面高度与局部法向场；仅作解析偏振形状文献示例 |
| `02-paper-schechner2001.webp` | Schechner等，*Instant Dehazing of Images Using Polarization*，CVPR 2001，Fig. 4 | 从作者PDF第5页裁取去雾结果；仅作经典偏振去雾文献示例 |
| `02-paper-underwater2005.webp` | Schechner、Karpel，*Recovery of Underwater Visibility and Structure by Polarization Analysis*，IEEE JOE 2005，Fig. 11 | 从论文PDF裁取最佳／最差偏振观测、恢复结果和细节放大；保留原图标注 |
| `02-dehaze-comparison.webp` | Schechner等，*Polarization-Based Vision Through Haze*，Applied Optics 2003，Fig. 5 | 裁取“最佳偏振观测/物理恢复”示例；仅说明候选散射任务输出形态 |
| `03-dehaze-network-focus.webp` | Zhou等，*Learning to Dehaze with Polarization*，NeurIPS 2021，Fig. 2 | 当前文献页中的受控偏振成像链示例，不代表本项目装置 |
| `03-dino-sfp-architecture.webp` | Li等，*Revisiting Shape from Polarization in the Era of Vision Foundation Models*，arXiv:2603.04817v1，Fig. 2 | 冻结VFM与偏振分支的论文示例；无公开权重时只作能力锚点 |
| `03-deepsfp-network.webp` | Ba等，*Deep Shape from Polarization*，ECCV 2020，Fig. 2 | 从论文PDF第4页裁取物理候选、四方向输入与法向恢复网络；非本项目实现 |
| `03-general-restoration-priors.webp` | Li等，*Learning Polarization Image Restoration with General Restoration Priors*，arXiv:2609.30728v1，Fig. 3 | 强度—偏振双分支和通用恢复先验适配框图；非本项目实现 |
| `04-general-restoration-results.webp` | 同上，Li等2026，Fig. 5 | 从论文PDF第8页裁取复合退化下的强度、DoLP和AoP多方法结果；非本项目结果 |
| `04-sharecmp-architecture.webp` | Liu等，*ShareCMP: Polarization-aware RGB-P Semantic Segmentation*，TCSVT 2025 / arXiv:2312.03430v3，Fig. 2 | 从论文PDF裁取PGA、共享双分支编码器和任务头；非本项目实现 |
| `04-sharecmp-rgbp.webp` | 同上，Liu等2025，Fig. 3 | 节取同场景四方向偏振观测区域，用于说明RGB-P输入；非本项目数据 |
| `04-ppft-architecture.webp` | Ikemura等，*Robust Depth Enhancement via Polarization Prompt Fusion Tuning*，CVPR 2024，Fig. 3 | 偏振提示与预训练深度融合的论文示例 |
| `03-reflectnet-architecture-result.webp` | Wieschollek等，*Separating Reflection and Transmission Images in the Wild*，ECCV 2018，Figs. 4、7 | 去反光候选迁移任务的论文示例，不是本地冻结迁移结果 |
| `05-dinov3-sfp-results.webp` | Li等，*Revisiting Shape from Polarization in the Era of Vision Foundation Models*，arXiv:2603.04817v1，Fig. 4 | 从论文PDF第10页裁取真实物体法向与消融／对比结果；非本项目结果 |
| `04-controlled-lighting-rig.svg` | 本项目冻结的600 mm装置边界 | `make_3d_plan_figures.py`原创规划图；不是已加工装置照片或完成状态 |
| `06-geometry-shared-architecture.svg` | 本项目当前VFM＋polar adapter＋light FiLM＋几何头方案 | 同一脚本原创重绘；明确标为拟执行首版，不冒充已实现网络 |
| `opening_report_v2_route.png` | 本项目v6双模式平台、统一线性观测、共享偏振编码器与独立任务头的研究方案 | `make_opening_report_route.py`原创绘制，用于v2 Word报告图3-1；完整实机路线为拟研究方案，已完成的软件/机械证据见报告第四章 |
