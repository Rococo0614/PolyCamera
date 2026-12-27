# 哪些步骤已有论文先例

问题是从当前物体的一张强度图和少数主动观测出发，决定下一帧该在同一块屏幕上点亮哪些位置，目标是提高透明前表面三维恢复的公制精度。以下按重合的步骤选取，未作穷尽性或首创性判定。

## 1　先用 RGB 决定哪些位置值得测

**Dai、Li、Cossairt、Katsaggelos，IEEE Transactions on Computational Imaging，2022。** 图 2 把 RGB 单图和采样预算映射成二值采样掩膜，按掩膜取得稀疏激光雷达深度，再与 RGB 融合恢复稠密图。这个处理顺序与本次提议高度重合。该工作通过联合训练得到掩膜和深度估计模块，本项目保留现成模型，用显式规则计算优先级。[Adaptive Illumination Based Depth Sensing Using Deep Superpixel and Soft Sampling Approximation](https://doi.org/10.1109/TCI.2022.3155377) · [论文图 2](https://www.qiqindai.com/wp-content/uploads/2022/07/2103.12297.pdf)

**Wolff 等，ICRA 2020。** 把 RGB 图划成超像素，在各区域重心附近取样，重心落在外部时选区域内的近邻。对台阶，这启发我们在边缘两侧各选择一小片区域，降低跨层观测混在同一亮斑中的风险。透明物上的纹理可能来自背景，分区本身还需几何证据。[Super-Pixel Sampler，采样步骤 S.2](https://guygilboa.net.technion.ac.il/files/2020/02/ICRA2020.pdf)

**Taguchi 等，WACV 2023。** 根据当前预测的不确定度选择可编程激光雷达下一批深度位置，再用新测量更新结果。可以借鉴的是按可能减小的误差安排采样。08 使用的单目网络并未给出校准后的逐像素不确定度，本次用两种深度估计的分歧作简单替代。[Uncertainty-Aware Interactive LiDAR Sampling for Deep Depth Completion](https://openaccess.thecvf.com/content/WACV2023/papers/Taguchi_Uncertainty-Aware_Interactive_LiDAR_Sampling_for_Deep_Depth_Completion_WACV_2023_paper.pdf)

## 2　根据之前的图像更新照明

**Chan 等，ICCV 2023。** ReLeaPS 结合已采集图像和已知照明方向，逐次选择有助于光度立体法线估计的照明方向。这里的相似性是照明决策会随物体和已获得的图像改变。它以法线估计为目标，采用强化学习，不能直接给出透明屏幕反射点的绝对斜距。[ReLeaPS，问题定义与图 3](https://openaccess.thecvf.com/content/ICCV2023/papers/Chan_ReLeaPS__Reinforcement_Learning-based_Illumination_Planning_for_Generalized_Photometric_Stereo_ICCV_2023_paper.pdf)

**Chang、Liu、Zhang，Optics Letters 2025。** 先用多尺度傅里叶并行单像素成像标出前后表面在屏幕上对应的区域，随后只在标记区域显示条纹，抑制寄生反射。这是与本项目硬件思路很近的例子。它用主动预扫描得到屏幕区域，在本次查到的摘要中没有采用单目 RGB 选稀疏灯点和 DoLP 公制测距。[Parasitic reflection elimination based on adaptive fringes](https://doi.org/10.1364/OL.577198) · [作者摘要](https://pubmed.ncbi.nlm.nih.gov/41325211/)

## 3　透明表面高光测距和后续补面

**Drouet 等，Optics Letters 2014。** 通过标定点光源反射高光的偏振状态和几何反演透明物体的外、内表面，给出本项目的稀疏测距基础。每帧多灯仍要解决身份和界面归属。[3D reconstruction of external and internal surfaces of transparent objects from polarization state of highlights](https://doi.org/10.1364/OL.39.002955)

**Huang 等，Nature Communications 2023。** 文中图 2 和图 6 通过两种偏振设置的深度差和 RGB 玻璃边界提取部分玻璃深度，再拟合补面。新设想把 RGB 使用时间提前到采样之前，同时继续用它筛点，两个环节需要分开比较。[Polarization structured light 3D depth image sensor for scenes with reflective surfaces](https://pmc.ncbi.nlm.nih.gov/articles/PMC10611810/)

## 本轮可以检验的差别

主动深度采样中常可以直接指定扫描方向。屏幕上的一个发光点却可能在透明物体上形成零个、一个或多个可见高光。能否把某个区域的测量需求映射成可辨别、对反演稳定、且能减少前表面距离误差的灯位组合，是这里需要检验的部分。单看亮点数量、相机图像覆盖或 RGB 相对深度的外观都不足以替代该检验。
