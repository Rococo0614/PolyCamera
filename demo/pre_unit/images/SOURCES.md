# 开题汇报图片来源

本目录中的论文图只用于学术汇报和方法比较，版权归原作者及出版方；它们不是本项目实验结果。

| 文件 | 来源 | 处理 |
|---|---|---|
| `02-physical-separation.webp` | Y. Y. Schechner, J. Shamir, N. Kiryati, “Polarization-Based Decorrelation of Transparent Layers,” ICCV 1999，Figs. 5、7；作者PDF：`references/pdfs/schechner1999_iccv_decorrelation.pdf` | 节选两幅偏振观测与分离结果，统一灰度并排；沿用原清华风PPT中已有的授权记录 |
| `02-polarfree-pipeline.webp` | M. Yao et al., “PolarFree,” CVPR 2025，Fig. 5；论文PDF：`references/pdfs/yao2025_cvpr_polarfree.pdf` | 从论文第5页裁取推理与两阶段训练框图，去除正文与页码，未修改图内内容 |
| `02-paper-nayar1997.webp` | S. K. Nayar, X.-S. Fang, T. Boult, “Separation of Reflection Components Using Color and Polarization,” IJCV 1997，Fig. 10；作者PDF：`references/pdfs/nayar1997_color_polarization_reflection.pdf` | 从论文第14页裁取原图、最小镜面观测、漫反射分量和镜面分量结果，统一放入16:10白底画布 |
| `02-reflection-comparison-focus.webp` | 同上，Nayar et al. 1997，Fig. 10 | 从既有裁图紧裁四幅输入/分量结果，去除大面积页边留白以提高投影尺寸；未修改图内结果 |
| `02-paper-schechner2000.webp` | Y. Y. Schechner, J. Shamir, N. Kiryati, “Polarization and Statistical Analysis of Scenes Containing a Semireflector,” JOSA A 2000，Fig. 10；作者PDF：`references/pdfs/schechner2000_josa_semireflector.pdf` | 从论文第8页裁取真实透射对象与虚反射对象的重建结果，统一放入16:10白底画布 |
| `02-paper-schechner2001.webp` | Y. Y. Schechner, S. G. Narasimhan, S. K. Nayar, “Instant Dehazing of Images Using Polarization,” CVPR 2001，Fig. 4；作者PDF：`references/pdfs/schechner2001_cvpr_instant_dehazing.pdf` | 从论文第5页裁取去雾结果主图，统一放入16:10白底画布 |
| `02-paper-schechner2003.webp` | Y. Y. Schechner, S. G. Narasimhan, S. K. Nayar, “Polarization-Based Vision Through Haze,” Applied Optics 2003，Fig. 5；作者PDF：`references/pdfs/schechner2003_haze.pdf` | 从论文第8页裁取最佳偏振状态与去雾结果，横向组合到16:10白底画布 |
| `02-dehaze-comparison.webp` | 同上，Schechner et al. 2003，Fig. 5 | 从既有论文图中紧裁“最佳偏振状态／去雾恢复”并排区域，使光学滤波与物理反演的差异在投影中可直接辨认；未修改图内结果 |
| `02-paper-underwater2005.webp` | Y. Y. Schechner, N. Karpel, “Recovery of Underwater Visibility and Structure by Polarization Analysis,” IEEE Journal of Oceanic Engineering 2005，Fig. 11；论文PDF：`references/pdfs/schechner2005_underwater_visibility.pdf` | 从第9个PDF页面裁取最佳/最差偏振状态、恢复结果和细节放大图，保留论文图内标注 |
| `02-paper-atkinson2006.webp` | G. A. Atkinson, E. R. Hancock, “Recovery of Surface Orientation from Diffuse Polarization,” TIP 2006，Figs. 9–10；机构仓储PDF：`references/pdfs/atkinson2006_surface_orientation.pdf` | 从论文第10页裁取四类物体深度图与局部法向场，统一放入16:10白底画布 |
| `02-sfp-normal-field.webp` | 同上，Atkinson & Hancock 2006，Fig. 10 | 从既有论文图紧裁每像素法向针状场，用于说明局部微分朝向 |
| `02-sfp-integrated-height.webp` | 同上，Atkinson & Hancock 2006，Fig. 9 | 从既有论文图紧裁由needle map平滑与积分得到的可见表面高度图；页面明确限定为正交投影下的2.5D形貌 |
| `03-reflectnet-architecture.webp` | P. Wieschollek et al., “Separating Reflection and Transmission Images in the Wild,” ECCV 2018，Fig. 4；论文PDF：`references/pdfs/reflectnet2018_eccv.pdf` | 从项目既有已审计图像资产复制，保留canonical projection与T/R残差编码器框图 |
| `03-reflectnet-architecture-result.webp` | 同上，Wieschollek et al. 2018，Figs. 4、7 | 上半保留网络结构，下半从论文第11个PDF页面裁取真实对齐场景的GT、观测、本文结果及三种对比方法；只做垂直拼接和尺寸统一 |
| `03-aodnet-architecture.webp` | B. Li et al., “AOD-Net: All-In-One Dehazing Network,” ICCV 2017，Fig. 4；官方CVF PDF：`references/pdfs/li2017_aodnet.pdf` | 从第4个PDF页面裁取K-estimation与清晰图重组框图，未修改图内内容 |
| `03-uwcnn-architecture.webp` | S. Anwar et al., “Deep Underwater Image Enhancement,” arXiv:1807.03528，Fig. 3；论文PDF：`references/pdfs/anwar2018_uwcnn.pdf` | 从第4个PDF页面裁取密集连接残差CNN框图，保留原图注上沿 |
| `03-sfsnet-architecture.webp` | S. Sengupta et al., “SfSNet: Learning Shape, Reflectance and Illuminance of Faces in the Wild,” CVPR 2018，Fig. 2；官方CVF PDF：`references/pdfs/sengupta2018_sfsnet.pdf` | 从第2个PDF页面裁取法向、反照率、光照与重建信息流，保留原始图内示例 |
| `03-dino-sfp-architecture.webp` | C. Li et al., “Revisiting Shape from Polarization in the Era of Vision Foundation Models,” arXiv:2603.04817v1，Fig. 2；论文PDF：`references/pdfs/li2026_dinov3_shape_from_polarization.pdf` | 论文HTML/PDF中的冻结DINO特征、偏振分支与增强流程图，缩放转为WebP |
| `03-general-restoration-priors.webp` | C. Li et al., “Learning Polarization Image Restoration with General Restoration Priors,” arXiv:2609.30728v1，Fig. 3；论文PDF：`references/pdfs/li2026_general_restoration_priors.pdf` | 论文中的强度—偏振双分支和通用恢复先验适配框图，缩放转为WebP |
| `04-general-restoration-results.webp` | 同上，C. Li et al. 2026，Fig. 5 | 从第8个PDF页面裁取强度、DoLP与AoP在复合退化下的多方法定性对比，去除正文 |
| `05-dinov3-sfp-results.webp` | C. Li et al., “Revisiting Shape from Polarization in the Era of Vision Foundation Models,” arXiv:2603.04817v1，Fig. 4 | 从第10个PDF页面裁取真实物体RGB、GT、完整模型、无偏振消融、MoGe2、Diffusion与SfPUEL法向对比 |
| `03-lei-two-stage.webp` | C. Lei et al., “Polarized Reflection Removal With Perfect Alignment in the Wild,” CVPR 2020，Fig. 5；论文PDF：`references/pdfs/lei2020_cvpr_polarized_reflection_removal.pdf` | 节选四方向预处理、RNet与TNet两阶段架构，裁除正文和图注后转为WebP |
| `03-deepsfp-network.webp` | Y. Ba et al., “Deep Shape from Polarization,” ECCV 2020，Fig. 2；论文PDF：`references/pdfs/ba2020_deep_shape_from_polarization.pdf` | 从论文第4页裁取物理候选法向、四方向输入与法向恢复网络，去除正文 |
| `03-dehaze-network.webp` | C. Zhou et al., “Learning to Dehaze with Polarization,” NeurIPS 2021，Fig. 2；论文PDF：`references/pdfs/zhou2021_neurips_dehaze.pdf` | 从论文第5页裁取透射光估计与场景辐射重建网络，保留原图注上部结构 |
| `03-dehaze-network-focus.webp` | 同上，Zhou et al. 2021，Fig. 2 | 从既有裁图进一步去除正文图注，只保留三角度偏振输入和两阶段网络信息流，便于投影阅读 |
| `03-underwater-untrained-network.webp` | Y. Zhu et al., “Full Scene Underwater Imaging with Polarization and an Untrained Network,” Optics Express 2021，Fig. 3；论文PDF：`references/pdfs/zhu2021_full_scene_underwater.pdf` | 从第6个PDF页面裁取0°/45°/90°输入、未训练U-Net、水下IFM与重渲染损失闭环，保留图注标题 |
| `03-underwater-untrained-network-focus.webp` | 同上，Zhu et al. 2021，Fig. 3 | 从既有裁图去除图注正文，仅保留偏振输入、网络、IFM与重渲染闭环 |
| `04-sharecmp-rgbp.webp` | Z. Liu et al., “ShareCMP,” TCSVT 2025 / arXiv:2312.03430v3，Fig. 3；论文PDF：`references/pdfs/liu2025_sharecmp_arxiv_v3.pdf` | 节取UPLight同场景四方向偏振图像区域，缩放转为WebP |
| `04-sharecmp-architecture.webp` | Z. Liu et al., “ShareCMP,” TCSVT 2025 / arXiv:2312.03430v3，Fig. 2；论文PDF：`references/pdfs/liu2025_sharecmp_arxiv_v3.pdf` | 从论文第4个PDF页面裁取PGA、共享双分支编码器、CPAAHead与分割解码器完整框图，未修改图内内容 |
| `04-ppft-architecture.webp` | K. Ikemura et al., “Robust Depth Enhancement via Polarization Prompt Fusion Tuning,” CVPR 2024，Fig. 3；论文PDF：`references/pdfs/ikemura2024_cvpr_ppft.pdf` | 从论文第4个PDF页面裁取PPFT主框图，保留偏振Prompt、PPFB与预训练深度主干，未修改图内内容 |
| `04-polaranything-framework.webp` | X. Zhang et al., “PolarAnything: Diffusion-Based Polarimetric Image Synthesis,” ICCV 2025，Fig. 2；论文PDF：`references/pdfs/polaranything2025_iccv.pdf` | 从论文第3页裁取偏振信息编码与扩散生成框架，去除正文 |
| `06-senior-network-architecture.webp` | 林滢舒，《基于偏振成像的水下图像去散射技术研究》，硕士学位论文，Fig. 4.1；本地PDF：`demo/前人巨作/林滢舒-课题资料/基于偏振成像的水下图像去散射技术研究+2023214568+林滢舒+周倩.pdf` | 从第64个PDF页面裁取四方向输入、Stokes/DoLP/AoLP、共享ResNet-50、T-Net、B-Net和物理恢复模块 |
| `06-senior-network-results.webp` | 同上，林滢舒硕士论文，Fig. 4.5 | 从第73个PDF页面裁取低浑浊度场景的多方法恢复结果与GT；仅作论文报告展示，不冒充本地网络复现 |
| `07-p19-e0-architecture.svg` | 本项目P19-E0实现：`polar_representation/src/polrep/multitask_encoder.py` | 依据实际MiT-B0、PolarPyramidAdapter、逐尺度融合、E后FiLM及三个轻量头重绘；不包含未实现的SDK和物理闭环 |
| `09-p19-quality-comparison.svg` | `polar_representation/evidence/multitask_shared_encoder_summary_v3.json` | 由`demo/pre_unit/make_p19_figures.py`生成M0与M3三seed完整development质量对比 |
| `09-p19-system-comparison.svg` | 同上，P19-E0 v3参数与RTX5090 D v2计时证据 | 由同一脚本生成M0–M3常驻参数及M0/M3三任务纯模型p95对比；不含相机SDK和I/O |
| `02-method-landscape.svg` | Metric3D v2、DSINE、MoGe、结构光综述、DeepSfP、SPW与Polar-PS的方法边界 | 由`demo/pre_unit/make_3d_plan_figures.py`重绘三类系统关系；只表示输入、输出与协议差异，不复用论文结果图或跨协议排榜 |
| `04-controlled-lighting-rig.svg` | 本项目2026-12-04讨论稿及后续冻结的600 mm紧凑装置边界 | 由同一脚本重绘；绿色灯架为拟搭建，彩色DoFP与可借扫描仪为已确认条件；不是装置照片或完成状态 |
| `06-geometry-shared-architecture.svg` | `polarization_3d_experiment_plan.docx`中的主系统、几何头和冻结迁移定义 | 由同一脚本重绘首个可运行方案；明确标为拟执行，不冒充已实现网络 |

第四页DoFP演进、2×2名义方向布局和处理链为本项目依据LUCID PHX050S技术文档及Sony Polarsens公开布局重绘；它不是芯片版图或逐机标定结果。
