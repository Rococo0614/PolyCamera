# 透明物体的主动测距和图像引导重建

2026-12-26　·　PolyCamera 文献调研　·　[下载 22 篇文献的 RIS 题录](PolyCamera.ris)

## 结论

**主动点阵取得玻璃上的部分深度，再由 RGB 约束范围、补成稠密曲面，已有实物先例。** 最接近的是 Huang 等在 2023 年发表的偏振结构光系统。他们展示了玻璃门和球形玻璃展罩的前表面点云。把这套总体流程作为首创，依据不足。[Nature Communications 原文，图 2、6](https://pmc.ncbi.nlm.nih.gov/articles/PMC10611810/)

我们的设想还有一个可以单独检验的问题。面对形状未知、存在凹陷和台阶的透明件，一台偏振相机和一块近似非偏振屏，能否从稀疏高光中辨别直接前反射，在给定曝光数下获得带误差估计的绝对距离点？在此基础上，整体图像能否降低**误选光路**的概率，并提高**未照到位置**的重建精度？本次查到的论文分别解决了其中多项，尚未找到一篇在这组约束下把两项效果都独立验证的论文。这个判断有检索范围限制。

这里把“锚点”限定为有标定尺度、可追溯到观测、能说明落在哪个物理界面上的三维点。标定相机的像素给出视线，沿视线的斜距和沿光轴的深度需要按视线夹角换算。网络输出一个以毫米表示的深度、曲面拟合生成一个点、在原始观测中测得一个点，三者应分开计数。

## 最值得先读的一篇

**Huang、Wu 等，Nature Communications 14, 6855 (2023)**  
[Polarization structured light 3D depth image sensor for scenes with reflective surfaces](https://pmc.ncbi.nlm.nih.gov/articles/PMC10611810/)

| 顺着原文看 | 作者做了什么 | 对当前工作的意义 |
|---|---|---|
| 图 1 | 用 940 nm 偏振点阵投影器、带可旋转检偏器的红外相机和单独的 RGB 相机。已知点阵在图像中的位移给出深度。 | 主动照明带来绝对尺度。这里的测距量是图案位移，和从高光 DoLP 求反射角有区别。 |
| 图 2 | 取接收偏振方向相差 90° 的两幅深度图，用差异找出玻璃响应，再与 RGB 预测的玻璃区域结合，提取属于玻璃的深度点。 | RGB 参与判断点属于哪个区域，偏振帮助区分玻璃响应和后面的景物。 |
| 图 2、6 | 将有效点变换到三维空间拟合，再投影到彩色图，在玻璃边界内插值补全，转换回三维点云。 | 这已覆盖“主动测一部分、图像帮助补其余”的构想。RGB 在这里主要给边界，曲面形状还依赖拟合。 |
| 图 6 第二、三列 | 右侧玻璃门已打开，单靠图像分割仍误判有玻璃，深度变化帮助纠错。球形展罩使用二次曲面拟合，展示的是朝向相机的前表面。 | 图像可以帮助选点，实测点也能否决图像判断。球罩结果不足以推断任意凹凸面上的表现。 |
| 图 7、补充图 S17 | 八个场景用贴薄贴纸后重新测量并拟合的深度作参照。作者报告约 1 mm 量级的补全误差。鱼缸整体示例从四个方向采集。 | 不能把这个数当成每个高光的斜距 P95，也不能从单幅正面深度图推断背面已经测出。 |

直接对照透明球时，建议看 [图 6 第三列](https://pmc.ncbi.nlm.nih.gov/articles/PMC10611810/#Fig6)，先看第五行红色标出的提取区域，再看最后两行补全前后的点云。对照 [图 2](https://pmc.ncbi.nlm.nih.gov/articles/PMC10611810/#Fig2) 的流程，可以区分哪些位置有观测支持，哪些位置依赖拟合。

## 最接近本方案的另外七篇

| 论文 | 样本和观测 | 对本项目能支持到哪一步 |
|---|---|---|
| [Drouet 等，Optics Letters 2014，图 5](https://olivierlaligant.fr/wp-content/uploads/2026/02/opticaDrouet2014.pdf) | LED 阵列照明，从高光偏振及标定几何计算外表面和内表面的稀疏三维点。5 mm 透明板每面 32 点，直径 80 mm 的透明圆筒每面 12 点。 | **点测距依据。** 算法第一步包含灯源和界面关联。文中说明三个检偏角各做十次平均，不能据此断定逐灯曝光 32 次。圆筒内表面求解考虑了曲率。 |
| [Liu、Chen、Yang，CVPR 2014，§3.2–3.3](https://openaccess.thecvf.com/content_cvpr_2014/papers/Liu_Frequency-Based_3D_Reconstruction_2014_CVPR_paper.pdf) | 同侧投影器和相机。投影位置按时间频率编码，逐像素取频谱中的多个局部峰，三角化得到候选，再用前后次序与邻域一致性选择一次反射。 | **光源对应与光路选择。** 前表面回波可能弱于其他回波。论文的图案序列有 675 幅，能借鉴解码思路，帧数和几何需要重新设计。 |
| [Wang、Cossairt、Willomitzer，Optica 2025，图 1–2](https://doi.org/10.1364/OPTICA.538331) | BOOX Tab X 电子墨水屏显示已知图案，偏振相机得到屏幕对应和反射角，联合求表面位置与法线。展示金属轴承球和镀铬马、鸟。 | **最接近现有硬件。** 其中的屏幕对应、透视几何和角度分支处理很有参考价值。样件缺少透明件特有的内表面回波。[作者预印本](https://arxiv.org/html/2406.01994v1#S3) |
| [Hong 等，ClueDepth Grasp，2022，图 1–2](https://www.frontiersin.org/journals/neurorobotics/articles/10.3389/fnbot.2022.1041702/full) | 从 RGB-D 原始点云剔除漂移点，保留可信深度作为位置线索，从 RGB 提取法线和遮挡边界，融合后补全透明物体深度。 | **最接近“保留可信点再补全”。** 它从现有深度图筛点。我们的额外问题是如何从一簇高光产生可靠的点。 |
| [Shao 等，TransSfP，ICCV 2023](https://openaccess.thecvf.com/content/ICCV2023/papers/Shao_Transparent_Shape_from_a_Single_View_Polarization_Image_ICCV_2023_paper.pdf) | 单视图偏振估计透明表面法线。用物理先验置信度降低透射干扰区域的影响。 | **哪些偏振线索可以信。** 输出法线图，仍需其他信息来确定公制位置。 |
| [Dong 等，PolarDepth，ICML 2026](https://proceedings.mlr.press/v306/dong26i.html) | RGB、线偏振度 DoLP 和线偏振方向角 AoLP 输入，融合折射率、天顶角与方位角先验，预测稠密深度和透明区域。 | **检验主动照明是否带来额外价值的关键对照。** 论文给出单目深度估计，输入中没有我们这组逐灯标定的高光测距点。 |
| [Fan 等，DFA-Grasp，Robotics and Autonomous Systems 2026](https://doi.org/10.1016/j.robot.2026.105733) | 将观测分成可靠、折射污染、缺失三类。对低可靠区增加单目深度模型的影响，保护可靠的原始测量。 | **融合时如何保护可信深度也有先例。** 需专门比较高光来源、界面和角度分支的判别能否改进可靠性。 |

特别注意两篇 2014 年论文的评价口径。Drouet 等给出的透明板平均厚度为 4.98 mm，0.63 mm 是点到拟合平面距离的标准差。Liu 等解决的是候选路径的选择，使用投影三角测量。将他们拼成一套少帧偏振系统仍需重新验证。[OL 实验段](https://olivierlaligant.fr/wp-content/uploads/2026/02/opticaDrouet2014.pdf)　[CVPR 方法段](https://openaccess.thecvf.com/content_cvpr_2014/papers/Liu_Frequency-Based_3D_Reconstruction_2014_CVPR_paper.pdf)

## 按问题查阅的其余十四篇

### 怎样扩大观测范围，怎样分开两层反光

| 原文 | 可以借鉴的部分 | 使用边界 |
|---|---|---|
| [Saito 等，JOSA A 1999](https://opg.optica.org/josaa/abstract.cfm?uri=josaa-16-9-2286) | 使用球形扩展光源扩大可见高光范围，测透明表面朝向。 | 更多像素有偏振响应，并不自动给出每个像素对应的光源坐标。 |
| [Morris 与 Kutulakos，ICCV 2007](https://www.dgp.toronto.edu/~nmorris/Glass/07.iccv.scatter-trace.pdf) | 移动近场光源，观察同一像素随光源位置变化的响应轨迹，从复杂内部结构中分离直接反射，求外表面深度和法线。 | 可把逐灯序列看成对一条响应轨迹的采样。论文使用二维或三维的光源扫描，观测量不同于单屏十帧。 |
| [Xu、Qiao、Qiu，Optics Express 2017](https://pubmed.ncbi.nlm.nih.gov/29041288/) | 将面光源、偏振和光路三角化用于透明外表面。文中第 3 节用白光 LED 面光源、36 个检偏角，显式考虑前反射和后表面一次反射重叠。[实验段、图 6–10](https://www.researchgate.net/publication/320391801_Reconstructing_the_surface_of_transparent_objects_by_polarized_light_measurements) | 与此前“整屏全亮”的问题直接相关。作者对光源位置建模并对反射叠加作假设。无法由此推出均匀全亮屏自带逐像素身份。 |
| [张景华等，《光学学报》2021](https://www.researching.cn/ArticlePdf/m00006/2021/41/15/1526001.pdf) | 根据法线和像素位置建立反射、透射偏振度模型，以相关性约束分离两个图像分量。 | 可以借鉴其空间变化建模。把背景透射和反射分开后，反射分量里仍可能有多个界面。 |
| [Zheng 等，Optics Express 2022](https://pubmed.ncbi.nlm.nih.gov/36258493/) | 多频条纹偏折术获得前后表面的相位，结合逆向追迹和非线性优化测量两面。 | 适用于透明平板，可用作平板对照。面形残差和相机到表面的绝对距离误差是不同指标。 |
| [Zheng 等，Optics Letters 2024](https://pubmed.ncbi.nlm.nih.gov/38621093/) | 多频图案结合频域相关搜索，分离透明窗口前后两面的反射。 | 适合检验不同屏幕位置能否在同一像素分离，不能直接解开来自同一屏幕点的所有路径。 |

### 怎样把少量可靠三维信息变成稠密表面

| 原文 | 可以借鉴的部分 | 与本实验的差别 |
|---|---|---|
| [Kadambi 等，Polarized 3D，ICCV 2015](https://openaccess.thecvf.com/content_iccv_2015/papers/Kadambi_Polarized_3D_High-Quality_ICCV_2015_paper.pdf) | 将偏振法线和配准的粗深度图结合，处理法线歧义、恢复细节。 | 需要外部深度输入，面向一般深度增强。 |
| [Sajjan 等，ClearGrasp，ICRA 2020](https://research.google/pubs/cleargrasp-3d-shape-estimation-of-transparent-objects-for-manipulation/) | 从 RGB 估计透明区域、法线和遮挡边界，结合深度优化。 | 可用作没有专门高光测距的图像先验对照。 |
| [Xu 等，TranspareNet，第五届 CoRL，论文集 2022](https://proceedings.mlr.press/v164/xu22b.html) | 联合补全点云和深度图，实验包含带液体容器。[方法原文](https://openreview.net/pdf/cf8b8dac4c06624e0d47322d8c608e7b5b5c1249.pdf) | 中间的稀疏几何可以来自模型估计，不能当成逐点独立量测。 |
| [Ikemura 等，PPFT，CVPR 2024](https://openaccess.thecvf.com/content/CVPR2024/papers/Ikemura_Robust_Depth_Enhancement_via_Polarization_Prompt_Fusion_Tuning_CVPR_2024_paper.pdf) | 以偏振图和多类传感器的深度图改善困难区域的稠密深度。 | 输入本身已有深度，适合比较融合方式，不能验证单个高光是否测对。 |

### 自由曲面与多视角怎么处理

| 原文 | 可以借鉴的部分 | 与本实验的差别 |
|---|---|---|
| [Qian、Gong、Yang，CVPR 2016](https://openaccess.thecvf.com/content_cvpr_2016/papers/Qian_3D_Reconstruction_of_CVPR_2016_paper.pdf) | 用两台相机和显示器求折射路径，让三维位置与斯涅尔定律要求的法线一致。 | 依赖两次折射假设。可以借鉴位置和法线的联合约束，需要另行建立反射模型。 |
| [Li 等，NeTO，ICCV 2023](https://openaccess.thecvf.com/content/ICCV2023/papers/Li_NeTONeural_Reconstruction_of_Transparent_Objects_with_Self-Occlusion_Aware_Refraction-Tracing_ICCV_2023_paper.pdf) | 通过多视角、隐式曲面和考虑自遮挡的折射追迹，重建透明实物。 | 面向完整形状时可作参考。采集视角和路径种类超出单视角前反射。 |
| [Shao 等，IEEE Transactions on Multimedia 2024，作者稿](https://arxiv.org/abs/2208.11836) | 在多视角偏振逆渲染中估算反射占比，针对透射干扰给偏振误差加权。[期刊版](https://doi.org/10.1109/TMM.2024.3371792) | 反射占比可用于抑制不可信像素，同时还需判断反射来自哪个界面。 |
| [Wang 等，arXiv:2602.19470，2026 预印本](https://arxiv.org/abs/2602.19470) | 双编码器融合结构照明和偏振，单次曝光估计复杂镜面物体的法线。 | 这也限制了单靠“主动图案加偏振网络”主张创新的空间。直接输出法线与透明前界面公制测距仍有距离。 |

## 对眼前这套屏幕意味着什么

以下是结合论文和项目记录作出的推论，未增加新仿真或实物数据。

**第一，当前图案利用了空间布局和帧号，还缺少逐灯独立的时间标记。** 复核[实际灯位表](../03_coaxial/native/thirty/positions.csv)，300 个灯号各出现一次，10 帧每帧 30 个位置。若只看开关时序，第 1 帧的 30 个点都有同一条序列 1000000000。帧号能把候选缩小到 30 个，具体灯号仍靠 AoLP、几何或额外观测。球体使用凸面约束得到的点数不能外推到自由曲面。[实验 03](../03_coaxial/README.md)

**第二，认出灯号以后，仍可能量错表面。** 在静态场景、非相干叠加、响应线性、扣除固定背景、忽略光程时延的条件下，像素 $p$ 在第 $t$ 帧的线偏振 Stokes 向量可以写成

$$
\mathbf S_{p,t}=\sum_j c_{tj}\left(\sum_{k\in\mathcal P(p,j)}\mathbf S_{p,j,k}\right).
$$

$c_{tj}$ 是第 $j$ 个灯的亮度编码，$k$ 是该灯到这个像素的不同光路。比如两个灯分别通过不同光路落到一个像素上，合适的编码可能把它们拆开。若同一灯通过前反射和内反射落到同一像素上，两项都乘同一个 $c_{tj}$。即使逐灯亮、无噪声，时间解码得到的仍是两项之和。此时把混合后的 DoLP 代入单次反射公式，所得距离可能不落在任一真实表面上。上式对 Stokes 线性分量成立，不能直接套到 DoLP 或 AoLP 上。若两斑空间可分，仍需判断各自的界面身份。

**第三，整体图像最好在确定锚点之前就参与判断。** 例如透明阶梯有两个相邻台面，若先把错误深度固定，再用 RGB 补面，一颗落在错误台面上的高置信度点就会拉歪整片结果。可先保留多个“灯号、界面、反射角分支”候选，用同一台面内位置与法线的一致性排序，在疑似台阶边缘降低跨边平滑权重。透过玻璃看到的背景线条也会形成 RGB 边缘，应允许证据不足时放弃该点。这个策略是否优于已有工作需要消融实验。

目前[实验 04](../04_intensity/README.md)用的是单色强度图。固定 550 nm 下，四个检偏通道合成的总强度不能补出完整彩色信息。自由曲面首帧有 98.49% 的原生辐亮度落在简化两路径模型预测区域的 2 像素邻域之外，求解记录同时有 2.304% 的追迹错误或终止。该比例衡量图像与模型的差异，无法给出测距误判率，也无法把差异全部归因于某一种光路。[原始对照表](../04_intensity/run/speos_comparison.csv)

## 建议优先验证的研究问题

> 已知折射率、相机和单屏标定，未知物体形状，不用球心、全局凸性或样件类别。在相同曝光预算下，让 RGB 或总强度图参与选光路，能否在保留同样多有效测点时减少前表面误判？这些点能否改善未测区域，而不抹掉台阶和凹陷？

建议把“判断哪些点能信”和“从可信点重建”分两次比较，先用平板、圆柱、阶梯和带凹陷的自由曲面。球面只作标定对照。仿真真值或独立实测参考仅用于评分，不能用来选灯、选界面或调出测试样件专用的阈值。

| 对照 | 固定什么、改变什么 | 能回答什么 |
|---|---|---|
| 逐灯标识与多灯编码 | 先用逐灯作诊断，保留同灯的多个亮斑。另在相同帧数、光通量预算下比较现有分组和跨帧重复编码。 | 错误有多少来自认错灯，有多少在已知灯号后仍存在？ |
| 图像只用于补面与提前参与筛点 | 使用同一组高光和候选深度。先独立测距，再加入全图边界、局部法线和空缺选项。 | 相同保留覆盖率下，错误界面率和斜距 P95 能否下降？ |
| 无锚点、测量锚点和移除部分锚点 | 固定图像和重建器，改变输入的可靠深度。对整片未用来拟合的区域单独评分。 | 实测点是否带来可重复的公制精度增益？能否恢复台阶高度和凹陷深度？ |
| 单色与彩色 | 同一姿态下分别用总强度和实际彩色图，变换透射背景，保持样件不变。 | 是否把背景花纹错认成了样件边界？颜色本身带来多少贡献？ |

每次输出应分别标注**直接测量、补全估计、无支持区域**。直接测量报告灯号正确率、前界面精确率与召回率、有效点空间分布、斜距绝对误差中位数和 P95、0.1 mm 与 1 mm 达标比例。补全报告独立留出区深度误差、边界和台阶误差，区分可照未采样区与几何不可达区。整件三维重建还需另给不可见背面的证据，单视角前表面深度图不能同时承担这项验证。

## 检索与证据范围

本次面向研究方案选型，检索中英文公开论文、论文全文索引和作者公开稿。检索词覆盖 transparent object、polarization state of highlights、structured light、front and back reflection、deflectometry、sparse depth、RGB-D completion、confidence、透明物体、前后表面、偏振高光和反射分离。重点检查光源与传感器、距离来自什么观测、是否区分界面、RGB 实际作用、输出类型及验证对象。以能对照具体步骤的 22 篇为主，不作穷尽性或首创性保证。

核心的 Huang、Drouet、Liu、Wang 和 ClueDepth 已核对方法或实验正文。PolarDepth、DFA-Grasp、Saito、Zheng 两篇等依公开论文页或摘要限定结论。Wang 2026 按预印本列出。部分题录只列已核实字段。[RIS 题录](PolyCamera.ris)可导入 Zotero 等文献管理器。

<details>
<summary>按报告顺序查看 22 篇原文题名</summary>

1. Huang 等（2023）[Polarization structured light 3D depth image sensor for scenes with reflective surfaces](https://pmc.ncbi.nlm.nih.gov/articles/PMC10611810/)
2. Drouet 等（2014）[3D reconstruction of external and internal surfaces of transparent objects from polarization state of highlights](https://olivierlaligant.fr/wp-content/uploads/2026/02/opticaDrouet2014.pdf)
3. Liu 等（2014）[Frequency-Based 3D Reconstruction of Transparent and Specular Objects](https://openaccess.thecvf.com/content_cvpr_2014/papers/Liu_Frequency-Based_3D_Reconstruction_2014_CVPR_paper.pdf)
4. Wang 等（2025）[3D imaging of complex specular surfaces by fusing polarimetric and deflectometric information](https://doi.org/10.1364/OPTICA.538331)
5. Hong 等（2022）[ClueDepth Grasp: Leveraging positional clues of depth for completing depth of transparent objects](https://www.frontiersin.org/journals/neurorobotics/articles/10.3389/fnbot.2022.1041702/full)
6. Shao 等（2023）[Transparent Shape from a Single View Polarization Image](https://openaccess.thecvf.com/content/ICCV2023/papers/Shao_Transparent_Shape_from_a_Single_View_Polarization_Image_ICCV_2023_paper.pdf)
7. Dong 等（2026）[PolarDepth: Monocular Transparent Object Depth from Polar-Physics Priors](https://proceedings.mlr.press/v306/dong26i.html)
8. Fan 等（2026）[DFA-Grasp: Depth foundation model-augmented transparent object depth completion for robotic grasping](https://doi.org/10.1016/j.robot.2026.105733)
9. Saito 等（1999）[Measurement of surface orientations of transparent objects by use of polarization in highlight](https://opg.optica.org/josaa/abstract.cfm?uri=josaa-16-9-2286)
10. Morris 等（2007）[Reconstructing the Surface of Inhomogeneous Transparent Scenes by Scatter-Trace Photography](https://www.dgp.toronto.edu/~nmorris/Glass/07.iccv.scatter-trace.pdf)
11. Xu 等（2017）[Reconstructing the surface of transparent objects by polarized light measurements](https://pubmed.ncbi.nlm.nih.gov/29041288/)
12. 张景华 等（2021）[基于法向量估计的透明物体表面反射光分离](https://www.researching.cn/ArticlePdf/m00006/2021/41/15/1526001.pdf)
13. Zheng 等（2022）[Front and back surface measurement of the transparent planar element based on multi-frequency fringe deflectometry](https://pubmed.ncbi.nlm.nih.gov/36258493/)
14. Zheng 等（2024）[Frequency-domain searching algorithm in deflectometry for measuring the surface of a transparent planar element](https://pubmed.ncbi.nlm.nih.gov/38621093/)
15. Kadambi 等（2015）[Polarized 3D: High-Quality Depth Sensing with Polarization Cues](https://openaccess.thecvf.com/content_iccv_2015/papers/Kadambi_Polarized_3D_High-Quality_ICCV_2015_paper.pdf)
16. Sajjan 等（2020）[ClearGrasp: 3D Shape Estimation of Transparent Objects for Manipulation](https://research.google/pubs/cleargrasp-3d-shape-estimation-of-transparent-objects-for-manipulation/)
17. Xu 等（2022）[Seeing Glass: Joint Point-Cloud and Depth Completion for Transparent Objects](https://proceedings.mlr.press/v164/xu22b.html)
18. Ikemura 等（2024）[Robust Depth Enhancement via Polarization Prompt Fusion Tuning](https://openaccess.thecvf.com/content/CVPR2024/papers/Ikemura_Robust_Depth_Enhancement_via_Polarization_Prompt_Fusion_Tuning_CVPR_2024_paper.pdf)
19. Qian 等（2016）[3D Reconstruction of Transparent Objects with Position-Normal Consistency](https://openaccess.thecvf.com/content_cvpr_2016/papers/Qian_3D_Reconstruction_of_CVPR_2016_paper.pdf)
20. Li 等（2023）[NeTO: Neural Reconstruction of Transparent Objects with Self-Occlusion Aware Refraction-Tracing](https://openaccess.thecvf.com/content/ICCV2023/papers/Li_NeTONeural_Reconstruction_of_Transparent_Objects_with_Self-Occlusion_Aware_Refraction-Tracing_ICCV_2023_paper.pdf)
21. Shao 等（2024）[Polarimetric Inverse Rendering for Transparent Shapes Reconstruction](https://arxiv.org/abs/2208.11836)
22. Wang 等（2026）[Physics-informed Active Polarimetric 3D Imaging for Specular Surfaces](https://arxiv.org/abs/2602.19470)

</details>
