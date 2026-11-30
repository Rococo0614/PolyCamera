# 开题汇报图片来源

本目录中的论文图只用于学术汇报和方法比较，版权归原作者及出版方；它们不是本项目实验结果。

| 文件 | 来源 | 处理 |
|---|---|---|
| `02-physical-separation.webp` | Y. Y. Schechner, J. Shamir, N. Kiryati, “Polarization-Based Decorrelation of Transparent Layers,” ICCV 1999，Figs. 5、7；作者PDF：`references/pdfs/schechner1999_iccv_decorrelation.pdf` | 节选两幅偏振观测与分离结果，统一灰度并排；沿用原清华风PPT中已有的授权记录 |
| `02-polarfree-pipeline.webp` | M. Yao et al., “PolarFree,” CVPR 2025，Fig. 5；论文PDF：`references/pdfs/yao2025_cvpr_polarfree.pdf` | 从论文第5页裁取推理与两阶段训练框图，去除正文与页码，未修改图内内容 |
| `02-paper-nayar1997.webp` | S. K. Nayar, X.-S. Fang, T. Boult, “Separation of Reflection Components Using Color and Polarization,” IJCV 1997，Fig. 10；作者PDF：`references/pdfs/nayar1997_color_polarization_reflection.pdf` | 从论文第14页裁取原图、最小镜面观测、漫反射分量和镜面分量结果，统一放入16:10白底画布 |
| `02-paper-schechner2000.webp` | Y. Y. Schechner, J. Shamir, N. Kiryati, “Polarization and Statistical Analysis of Scenes Containing a Semireflector,” JOSA A 2000，Fig. 10；作者PDF：`references/pdfs/schechner2000_josa_semireflector.pdf` | 从论文第8页裁取真实透射对象与虚反射对象的重建结果，统一放入16:10白底画布 |
| `02-paper-schechner2001.webp` | Y. Y. Schechner, S. G. Narasimhan, S. K. Nayar, “Instant Dehazing of Images Using Polarization,” CVPR 2001，Fig. 4；作者PDF：`references/pdfs/schechner2001_cvpr_instant_dehazing.pdf` | 从论文第5页裁取去雾结果主图，统一放入16:10白底画布 |
| `02-paper-schechner2003.webp` | Y. Y. Schechner, S. G. Narasimhan, S. K. Nayar, “Polarization-Based Vision Through Haze,” Applied Optics 2003，Fig. 5；作者PDF：`references/pdfs/schechner2003_haze.pdf` | 从论文第8页裁取最佳偏振状态与去雾结果，横向组合到16:10白底画布 |
| `02-paper-atkinson2006.webp` | G. A. Atkinson, E. R. Hancock, “Recovery of Surface Orientation from Diffuse Polarization,” TIP 2006，Figs. 9–10；机构仓储PDF：`references/pdfs/atkinson2006_surface_orientation.pdf` | 从论文第10页裁取四类物体深度图与局部法向场，统一放入16:10白底画布 |
| `03-dino-sfp-architecture.webp` | C. Li et al., “Revisiting Shape from Polarization in the Era of Vision Foundation Models,” arXiv:2603.04817v1，Fig. 2；论文PDF：`references/pdfs/li2026_dinov3_shape_from_polarization.pdf` | 论文HTML/PDF中的冻结DINO特征、偏振分支与增强流程图，缩放转为WebP |
| `03-general-restoration-priors.webp` | C. Li et al., “Learning Polarization Image Restoration with General Restoration Priors,” arXiv:2609.30728v1，Fig. 3；论文PDF：`references/pdfs/li2026_general_restoration_priors.pdf` | 论文中的强度—偏振双分支和通用恢复先验适配框图，缩放转为WebP |
| `03-lei-two-stage.webp` | C. Lei et al., “Polarized Reflection Removal With Perfect Alignment in the Wild,” CVPR 2020，Fig. 5；论文PDF：`references/pdfs/lei2020_cvpr_polarized_reflection_removal.pdf` | 节选四方向预处理、RNet与TNet两阶段架构，裁除正文和图注后转为WebP |
| `03-deepsfp-network.webp` | Y. Ba et al., “Deep Shape from Polarization,” ECCV 2020，Fig. 2；论文PDF：`references/pdfs/ba2020_deep_shape_from_polarization.pdf` | 从论文第4页裁取物理候选法向、四方向输入与法向恢复网络，去除正文 |
| `03-dehaze-network.webp` | C. Zhou et al., “Learning to Dehaze with Polarization,” NeurIPS 2021，Fig. 2；论文PDF：`references/pdfs/zhou2021_neurips_dehaze.pdf` | 从论文第5页裁取透射光估计与场景辐射重建网络，保留原图注上部结构 |
| `04-sharecmp-rgbp.webp` | Z. Liu et al., “ShareCMP,” TCSVT 2025 / arXiv:2312.03430v3，Fig. 3；论文PDF：`references/pdfs/liu2025_sharecmp_arxiv_v3.pdf` | 节取UPLight同场景四方向偏振图像区域，缩放转为WebP |
| `04-polaranything-framework.webp` | X. Zhang et al., “PolarAnything: Diffusion-Based Polarimetric Image Synthesis,” ICCV 2025，Fig. 2；论文PDF：`references/pdfs/polaranything2025_iccv.pdf` | 从论文第3页裁取偏振信息编码与扩散生成框架，去除正文 |

第二页DoFP产品结构、Bayer×MPFA组合采样和方向处理链为本项目依据LUCID PHX050S技术文档及Sony Polarsens名义布局重绘；它不是芯片版图或逐机标定结果。
