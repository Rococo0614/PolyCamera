# 共享偏振骨架：变长照明集合、双流交互与物理引导

**状态：** 提交`ee664daf088ec3efd173bc2a40661e63f96d3aa5`完成了18个基础K=1 run和24个受控仿真物理损失run；2026-12-15整合后Linux CPU完整套件为105项，其中104项通过、1项CUDA专用测试跳过。整合修复改变了相关源码哈希，完整外部run未在本机重跑，因此数值保留为历史快照而非当前源码复验结果。基础结构对照的散射PSNR有增量，法向、SSIM与执行成本存在退化；受控仿真中probe残差下降、最终质量仍退化。结果见 [`SHARED_ENCODER_K1_RESULTS.md`](SHARED_ENCODER_K1_RESULTS.md) 与 [`SIMULATION_PHYSICS_ABLATION_RESULTS.md`](SIMULATION_PHYSICS_ABLATION_RESULTS.md)。重点仍是输入与编码器。

## 1. 设计结论

三维重建与去雾/水下增强的场景和目标不同，但同一 DoFP 相机提供的**线偏振观测接口**相同。共享范围选择为：

1. 逐帧统一线性辐射、分析器参考系、Stokes 与观测可用性；
2. 用共享二维 patch embedding 和固定 query 的空间保留集合注意力，将单帧/变长照明序列接到同一编码器；
3. 视觉先验和偏振测量保留双流，在每个尺度交互；
4. 用逐帧可微分析器前向模型、Stokes 合法域、校准噪声和物理残差约束融合；
5. 输出原有四尺度特征，各任务头接入自己的监督与成像约束。

已有 P19 中，双流和 E 后 FiLM 仍有稳定负迁移；B4 固定 valid 也未稳定胜过 Q/U。因此这里保留共享特征接口，把**观测是否存在**与**观测是否值得信任**分开：前者明确标记，后者由物理证据和任务监督共同学习。

实现：

- `src/polrep/polar_input.py`：无学习参数的统一输入；
- `src/polrep/polar_set.py`：照明帧集合、方向/强度/位置元数据与空间集合注意力；
- `src/polrep/polar_encoder.py`：双流、物理瓶颈与逐尺度融合；
- `src/polrep/polar_constraints.py`：通用测量闭环及任务物理约束；
- `configs/shared_polar_encoder_v1.json`：结构和拟执行消融设置。
- `scripts/run_shared_encoder_k1.py` 与 `configs/shared_encoder_k1_development_v1.json`：现存数据 K=1 独立任务训练与冻结对照；
- `scripts/summarize_shared_encoder_k1.py`：预算、样本 ID、配对初始化和 checkpoint 哈希审计及三 seed 汇总。
- `src/polrep/calibrated_simulation.py`、`src/polrep/physics_regularization.py`：已知型面/线性散射与配对物理损失；
- `scripts/run_simulation_physics_ablation.py`、`scripts/summarize_simulation_physics_ablation.py` 与 `configs/simulation_physics_ablation_v1.json`：24run训练、实际观测/完整初始化配对和质量/残差审计。

## 2. 统一的是观测，不要求不同任务具有配对场景

### 2.1 输入契约

| 数据来源 | 实际提供的量 | 统一处理 |
|---|---|---|
| 单色/RGB 四方向图 | 线性分析器观测 | 标定响应 + WLS 得到 Stokes，保留原始观测用于重投影 |
| 已标定 Stokes | S0/S1/S2 和可选协方差 | 直接接入，并记录各分量是否测得 |
| 只有强度 | S0/2 | 视觉分支工作，偏振注入严格为零 |
| 只有真实虚拟极值 Imin/Imax | S0 和 DoLP | 使用幅度线索，Q/U 与方向保持缺失 |
| 缺失某 Stokes 分量 | 已知分量及 mask | 不把补零当作真实的零偏振观测 |

固定平行/正交的两张图通常不是虚拟极值，不能由它们直接宣称恢复完整 DoLP/AoLP。任意少状态观测也不能伪造完整 Stokes；若已有可识别的部分 Stokes，可通过 `from_stokes(..., stokes_mask=...)` 接入。四状态中的无效像素由 WLS 的可识别性决定保留哪些分量。

张量约定：

```text
analyzers     [B, A, C, H, W]       C = 1 or 3
Stokes        [B, 3, C, H, W]       S0, S1, S2
covariance    [B, C, 3, 3, H, W]
appearance    [B, 3, H, W]
appearance mask [B, 1 or 3, H, W]   显示图是否有观测，与偏振 mask 分开
polar input   [B, 21, H, W]
view rays     [B, 3, H, W]          可选，真实标定
capture       [B, D] + [B, D] mask 可选，真实采集条件
```

单色观测重复到三个通道只为复用 RGB 主干；不产生颜色信息，也不把三个重复通道当作独立测量。RGB 偏振保留逐波段 Stokes；若需要灰度物理量，应先按固定线性光谱权重合成 Stokes，再计算 Q/U，不能直接平均各波段 AoLP。

### 2.2 辐射与坐标统一

分析器观测满足：

\[
\mathbf i=\mathbf A\mathbf s+\mathbf b+\epsilon,\qquad
A_k=\tfrac12 g_k[1,\cos2\theta_k,\sin2\theta_k].
\]

\[
\hat{\mathbf s}=(A^TWA)^\dagger A^TW(\mathbf i-\mathbf b).
\]

理想四方向中 `S0 = (I0+I45+I90+I135)/2`，所以主干强度是 `S0/2`，与既有 analyzer-mean 基线一致。偏振计算必须使用黑电平、增益、曝光和分析器响应一致的**线性**观测。预训练视觉分支可以接显式显示图或线性到 sRGB 映射；显示图不参与物理损失。未知处理曲线的 PNG 不能直接视为已校准 RAW。

相机快换后用分析器参考旋转统一 Q/U：

\[
q'=q\cos2\alpha+u\sin2\alpha,\qquad
u'=-q\sin2\alpha+u\cos2\alpha.
\]

`reference_rotation_deg` 同时变换前向响应，保证旋转后的 Stokes 仍能重建原观测。空间裁剪/缩放同步更新 K；近距透视使用真实视线，水下窗口/非中心成像可直接提供标定射线。缺少 K 时，接口保留未知标记。

### 2.3 固定容量的偏振流

21 通道包含七组 RGB 量：

```text
[q, u, DoLP, log(1 + Var(q) + Var(u)), q_mask, u_mask, DoLP_mask]
```

方向使用 Q/U 连续表示，避免 AoLP 周期跳变。网络输入做联合单位圆限幅，原始噪声 Stokes、超出物理域的量及残差仍保留。mask 表示“是否观测到”，不使用固定低 DoLP、低 S0 或饱和阈值宣称可信度；已知坏点/饱和状态可由采集端显式提供。

协方差通过 Stokes 到 Q/U 的 Jacobian 传播，缺失协方差用“未知”状态表示。多尺度先聚合 Stokes，再归一化 Q/U。空间噪声统计采用保守聚合，不假设去马赛克后的像素相互独立。

### 2.4 变长的是拍摄帧集合，不是灯列表

`PolarimetricFrameSet` 保存 K 个逐帧 `PolarimetricBatch`，每个 slot 仍包含 B 个样本；`frame_mask[B,K]` 支持同一 batch 中不同的有效帧数。逐帧保留原始分析器、响应矩阵、协方差与射线，不把不同照明的 Stokes 提前平均。

| 采集方式 | K：拍摄帧数 | L：每帧灯数 |
|---|---:|---:|
| 5 个灯态分别拍摄 | 5 | 每帧实际参与的灯数 |
| 5 盏灯同时亮，只拍一次 | 1 | 5 |
| 去散射的一次 DoFP 曝光 | 1 | 实测灯列表或未知条件 |

同一 DoFP 曝光中的 0/45/90/135 度分析器属于 A 轴，不是 4 个照明帧。输入集合的张量和元数据约定为：

```text
analyzer set    [B, K, A, C, H, W]   adapter.from_analyzer_set(...)
Stokes set     [B, K, 3, C, H, W]   实际保存为 K 个 canonical batch
frame_mask     [B, K]                boolean / 0 or 1，拍摄是否存在
light_mask     [B, K, L]             一帧内参与照明的灯列表，支持补齐
directions     [B, K, L, 3]          相机系名义 point-to-light 单位方向
intensities    [B, K, L]             已标定非负源强度，统一参考尺度
positions      [B, K, L, 3]          可选，相机系 LED 光学中心，单位米
*_known        [B, K, L]             各字段独立的显式已知 mask
```

提供方向、强度或位置时必须同时提供对应 `*_known`。未知值可以是 NaN，进入归一化/Fourier 编码前先置零；缺少方向加入可学习的 `[UNKNOWN_LIGHT]` 向量。整个元数据缺失时使用未知条件占位，不据此宣称实际只有一盏灯。

方向用三维向量及其 Fourier 特征，避免球坐标的方位角接缝。`light_directions_from_angles_deg` 接受相机系、从 +Z 量起的 `theta_deg` 和 `phi_deg`；世界坐标灯位须先按 `hardware/coordinate_convention.md` 转到相机系。名义 point-to-light 方向不是灯头的发射轴，也不是未知表面每像素的近场入射方向；近场另保留光学中心位置。位置缩放和强度参考尺度由 fit/development 标定冻结。

同帧多灯的元数据通过共享 MLP 后做置换不变集合归约；只有所有参与灯的强度都已知时才编码已知总功率，未知强度不当作零功率。

集合前提是同一相机视点、场景静止或已完成空间配准。移动场景/视点需先同步处理图像、mask、射线与偏振参考系；本模块不自动估计配准。逐帧曝光/传感器增益要归一到共同辐射标尺，同时保留由不同照明产生的真实强度差，不能逐图归一成同一亮度。采集状态仍按硬件清单绑定每个 frame ID。

`frame_mask` 只描述存在性，不是质量门。每个样本至少需要一帧；整条为空在输入处报错。某个 patch 的所有观测都缺失时，注意力权重和集合潜变量为零且保持有限。显式显示图具有独立的 appearance mask，即使偏振/线性测量缺失，仍可走视觉路径。

## 3. 网络结构

```text
K 帧 linear observations ─ 逐帧 WLS ─┬─ appearance ─ 共享视觉 patch stem ─┐
                                     └─ 偏振/mask ─ 共享偏振 patch stem ─┤
方向 Fourier + 强度 + 位置 + known / UNKNOWN_LIGHT ──────────────────────┤
                                                                        ↓
                      每个空间 patch：固定 queries 沿 K 做 Cross-Attention
                              ├─ 固定二维 latent Z
                              ├─ 视觉 patch 混合 ─ MiT blocks ─ V1..V4 ─┐
                              └─ 偏振 latent 读出 ─ adapter ─ P1..P4 ───┤
                                                                        ↓ 每尺度
                        双向特征交互 → joint bottleneck
                      逐帧 latent ────┼─ 逐帧合法 Stokes probe
                                      │    └─ 对各自原始观测的物理闭环损失
                                      └─ correction
              逐帧残差 + 协方差 + 可用性 + 视线 → 集合归约 → learned gate
              共享采集条件 + mask → 可选条件调制
                                      ↓
                            F1,F2,F3,F4
                     ┌───────────────┼─────────────────┐
                  几何头           去雾头             水下头
```

### 3.1 空间保留、置换不变的集合前端

MiT 的第一层 overlap patch embedding 直接复用预训练权重，偏振流复用 adapter 的第一层 stride-4 embedding。所有帧共享这两套权重，不为每个灯创建编码器。先得到逐帧视觉 patch、偏振 patch 和池化后的物理上下文，再注入灯条件；其 key/value 写为：

\[
K_k(x)=W_K[v_k(x),p_k(x),c_k(x)]+e_k,\qquad
V_k(x)=W_V[v_k(x),p_k(x),c_k(x)]+e_k.
\]

对每个二维 patch 位置 x，固定 Q 个 query、每个 attention head 独立沿 K 查询：

\[
\alpha_{qhk}(x)=\operatorname{masked\ softmax}_k
\left(Q_{qh}^T K_{kh}(x)/\sqrt{d_h}\right),\qquad
Z_q(x)=\operatorname{concat}_h\sum_k\alpha_{qhk}(x)V_{kh}(x).
\]

默认 `Q=4, D=32, heads=4`，得到 `Z[B,128,H',W']`，与 K 无关。没有帧序号位置编码，也不把 H'×W' 压成少量全局 token；后续主干仍处理完整二维空间。

平均各 query/head 的权重得到 `w_k(x)`。通常视觉读出是 `sum_k w_k v_k`，偏振读出是 `sum_k w_k p_k + m_p R(Z)`；二者维度保持原 stem 契约。若某帧只有物理观测、显示图缺失，仍保留其集合 key/value，视觉读出只在有显示观测的帧上重新归一权重。视觉保留原 patch 的凸组合，以便复用冻结的 MiT blocks；当 K=1 且显示图可用时视觉读出就是该帧原 patch。偏振潜变量读出仍能在 K=1 时使用已知/未知灯条件。随后只运行一次视觉主干和一次偏振金字塔，接原有双流融合。

传入普通 `PolarimetricBatch` 时 MiT 自动走相同的未知灯 singleton 前端，返回接口仍为原四尺度 tuple。只有强度、没有偏振时融合门严格为零，单帧输出与视觉主干精确一致；多帧强度-only 仍可进行视觉集合混合，但不注入伪偏振。

一般自定义主干若只有 `forward(image)`，仍可用原单帧路径；多帧需实现 `embed_patches(image)` 和 `forward_from_patches(patches)`，第一层 patch 通道须匹配 `feature_channels[0]`。MiT-B0 factory 已提供这两个接口。

注意力工作量约为 `O(B H' W' Q K D)`。固定的是主干输入/头容量，不是总显存或耗时：逐帧 stem、测量与物理 probe 的成本仍随 K 增长。

### 3.2 双向交互与残差注入

每层先将视觉和偏振投影到紧凑宽度，再分别以另一流的特征调制：

\[
v'_i=v_i+\sigma(G_{p\to v}(p_i))p_i,\quad
p'_i=p_i+\sigma(G_{v\to p}(v_i))v_i.
\]

联合瓶颈产生 correction 和物理 probe。最终：

\[
F_i=V_i+\sigma(a_i)\,m_i\,g_i\odot\Delta_i.
\]

`sigma(a_i)` 初始为 0.1；`m_i` 是观测支持，`g_i` 是空间/通道可学习门。没有偏振观测时得到精确视觉退化路径；真实零偏振仍是完整观测，可以参与融合。

### 3.3 逐帧物理瓶颈参与前向传播

每尺度从共享 joint 与逐帧 latent 的小型投影共同预测 9 通道潜变量，并分别参数化为每帧的 RGB 线性 Stokes：

\[
S_0=\operatorname{softplus}(a),\qquad
(q,u)=\frac{(b,c)}{\sqrt{1+b^2+c^2}},\qquad
(S_1,S_2)=S_0(q,u).
\]

因此 `S0 >= 0` 且 `sqrt(S1²+S2²) <= S0`。先分别计算每帧 probe 相对各自观测的 Q/U、DoLP 和强度闭环误差，再用集合权重和观测支持归约上下文送入融合门。不同照明可以产生不同 Stokes；从不拿一个融合 Stokes 去拟合所有原始帧。

`PolarEncoderOutput.physics_loss(batch)` 对每尺度、每帧进行分析器重投影；有传感器方差时按方差标准化，无方差时做稳健强度归一化。Stokes-only 输入仅监督已观测分量；极值-only 输入监督强度与幅度。采用 Huber/Smooth-L1，物理计算保持 FP32。集合损失先在每个样本内平均有效拍摄帧，再平均样本；补齐的帧既没有损失/梯度，也不稀释损失，长序列不自动获得更大的样本权重。

`physical_stokes[i]` 对集合返回 `[B,K,3,3,H_i,W_i]`，对普通单帧 batch 保持 `[B,3,3,H_i,W_i]`。输出另提供 `set_latent`、`frame_weights[B,K,1,H',W']` 和 `frame_mask` 供审计；它们不进入任务头的特征 tuple。

### 3.4 采集条件与任务条件

FiLM 的 `capture_context[B,D]` 与 mask 只接受部署可获得、已规范化、在集合内共享的采集量，例如共同曝光/增益参考和共同源偏振。逐帧灯方向/强度/位置由 `IlluminationMetadata` 接入，不能只把第一帧的灯态作为整个集合的条件。条件缩放和参考平面必须在 development 冻结。

默认 `num_tasks=1`，所有头使用同一共享编码器，适合几何源训练后完整冻结迁移。`num_tasks>1` 可作为额外联合训练对照，为实际参与训练的任务学习小型条件嵌入；不能将未训练嵌入当成完成的迁移。其效果要与默认共享路径分别验证。

## 4. 通用物理与任务物理的接法

### 4.1 通用层：分析器闭环与合法域

这层适用于表面反射和介质散射，因为约束的是到达传感器的光。它不需要预先把 Q/U 解释成法向或背景散射，可以作为共享编码器的物理基础。

### 4.2 三维：视线相关、歧义保留的 Fresnel 约束

`normal_polarization_candidates` 在真实射线的横向基底计算法向投影，得到漫反射/镜面反射的候选 Q/U；`normal_polarization_loss` 可指定反射类型，或保留两类候选的最小误差。直接比较 Q/U，避免 AoLP 的角度周期和零偏振奇点。

经典介质 Fresnel 关系适用于相应的**非偏振入射**模型；主动源已偏振时，应接入已标定的入射 Stokes/pBRDF 前向模型，不能直接启用该经典项。训练协议须确认这一适用条件后才调用该 helper，并继续使用既有法向—深度、边界和尺度锚链路。

集合输入下几何头仍输出一个共同法向场；任务物理项分别对符合模型适用条件的有效帧计算，不把多灯融合 Stokes 当作一条 Fresnel 观测。当前通用集合 loss 已封装，任务 Fresnel helper 仍逐帧调用，由训练协议明确适用帧与权重。

### 4.3 去雾/水下：线性 Stokes 分解闭环

`scattering_forward` 使用：

\[
\mathbf S_{obs}=t_D\mathbf S_{clean}+\mathbf S_{back}.
\]

其中 `S_back` 已是路径积累的背散射。均匀雾中可进一步设为 `(1-t_B)S_infinity`；水下/主动照明不强制 `t_D=t_B`。清晰目标的偏振保留在 `S_clean`，避免把观测中的全部偏振错误归给散射。

`scattering_consistency_loss` 把任务头输出的清晰 Stokes、透射率和积累背散射投影回实际传感器观测，并约束两种光分量的合法域。单帧闭环不能唯一识别所有分量，需要原有恢复监督、独立参考或标定约束。该项接在现有头的物理量输出之后。

单帧去散射直接使用普通 batch/singleton 接口。若以后采集多灯态散射序列，各帧的清晰入射、透射/背散射需使用自己的前向条件，不能把一个未经条件化的分解广播到整个集合。

## 5. 输出头和训练接口

MiT-B0 输出保持 `(32,64,160,256)` 通道与约 `(4,8,16,32)` 下采样倍率；奇数分辨率按实际主干尺度对齐。返回的是特征金字塔，各头保持自己的解码逻辑。

单帧接口保持：

```python
from polrep.polar_input import PolarInputAdapter
from polrep.polar_encoder import PhysicsGuidedPolarEncoder

adapter = PolarInputAdapter(appearance_encoding="linear")
encoder = PhysicsGuidedPolarEncoder.from_mit_b0(
    pretrained=True, capture_context_dim=8, num_tasks=1,
)
batch = adapter.from_analyzers(
    linear_angles, response=calibrated_response,
    offsets=black_offsets, variance=sensor_variance,
    valid=observed_states, view_rays=calibrated_rays,
)
encoded = encoder.forward_with_physics(
    batch, capture_context=capture_values, capture_mask=capture_known,
)
prediction = existing_head(encoded.features, tuple(batch.appearance.shape[-2:]))
loss = supervised_task_loss(prediction, target) + 0.01 * encoded.physics_loss(batch)
loss.backward()
```

变长多灯态接口（以下变量来自已标定的采集清单）：

```python
from polrep.polar_set import IlluminationMetadata, PolarimetricFrameSet

lights = IlluminationMetadata(
    light_mask=present_lights,             # [B,K,L]
    directions=nominal_directions_camera,  # [B,K,L,3]
    direction_known=direction_known,
    intensities=calibrated_source_strength, # [B,K,L]
    intensity_known=strength_known,
    positions=optical_centres_camera_m,    # [B,K,L,3]，没有标定可省略
    position_known=position_known,
)
frames = adapter.from_analyzer_set(
    linear_set,                           # [B,K,A,C,H,W]
    response=calibrated_response,          # 共享 [A,3] / [C,A,3]
    offsets=black_offsets, variance=sensor_variance,
    valid=observed_states, frame_mask=captured_frames,
    illumination=lights, view_rays=calibrated_ray_set,
)
encoded = encoder.forward_with_physics(frames)
prediction = existing_head(encoded.features, frames.image_size)
loss = supervised_task_loss(prediction, target) + 0.01 * encoded.physics_loss(frames)
loss.backward()

# 每帧响应/参考轴不同，或已有逐帧 Stokes 时，可直接保留单帧适配结果：
frames = PolarimetricFrameSet(tuple(calibrated_batches), captured_frames, lights)
```

省略 `illumination` 表示元数据未知；一帧内多灯照明仍只有一份 analyzer observation。`from_analyzer_set` 的 offset/variance/valid 支持 `[A]`、`[A,C]` 或可广播到完整六维测量的张量；显式 appearance/rays 需带 K 轴。

冻结视觉 patch stem 和完整视觉主干，训练偏振 patch stem/adapter、集合注意力、灯编码、交互融合、逐帧物理 probe 和原任务头。上述代码展示通用接口；已执行仿真使用 `physics_regularization.measurement_loss` 区分均匀/局部方差，测量系数冻结为0.001，任务物理系数为几何0.0002/散射0.001，见第9节。后续源训练计划使用真实采集子集/混合 K，覆盖目标任务的 K=1 路径；没有采集的帧不能用补零当成观测。

完整冻结迁移时冻结整个 encoder，包括集合前端、灯编码、两套 patch stem、probe、条件调制、融合和归一化；只训练同容量目标头。保持默认共享条件，继续用 SHA-256 与梯度为空检查冻结契约。

## 6. 优先实验：分别归因输入与融合

| 实验 | 输入与结构 | 回答的问题 |
|---|---|---|
| A0 | 既有 pilot / scalar addition | 历史结构基线 |
| A1 | 统一观测 + `fusion_mode="additive"`，物理损失 0 | 输入规范化本身是否有效 |
| A2 | 相同输入 + `learned_gate`，物理损失 0 | 双向交互/学习融合收益 |
| A3 | 相同输入 + `physics_gate`，物理损失 0 | 物理证据参与前向门控的收益 |
| A4 | A3 + 多尺度测量闭环 | 物理瓶颈训练的增量 |
| A5 | A4 + 实测采集条件 | 光照/曝光条件的增量 |
| A6 | A5 + 合适的任务物理项 | 成像机理约束的增量 |

所有版本用同一主干、头、分辨率、数据预算和配对 seed。A1—A4 保留相同模块容量，消融会让部分参数/输入失活，因此同时报告常驻参数与实际参与训练的参数；A0 的 12 通道与新 21 通道 adapter 也要明确报告首层容量差，不能把额外容量收益直接归为物理收益。

集合前端另计划固定同一 K/拍摄预算比较：有效帧均值基线、空间固定-query attention、加入方向、加入实测强度/近场位置、逐帧测量闭环。当前实现提供 attention 和缺失元数据路径；容量匹配的均值控制由正式消融入口接入。另报告 K=1/3/5 的参数、显存、延迟和逐任务质量，区分增加观测预算与聚合结构的收益，源训练后完整冻结到单帧去散射也需单独验收。

先比较各任务单独训练和几何源完整冻结迁移，再考虑共享联合训练。P19 说明参数节省不能代替质量；是否解决负迁移必须由逐任务质量与配对统计证明。已查看公开 test 不用于结构选择。

## 7. 运行结构验证

在仓库根目录：

```bash
PYTHONPATH=polar_representation/src \
  /mnt/ssd/polycamera_offline/envs/polrep/bin/python \
  -m unittest discover -s polar_representation/tests -p 'test_*.py'

PYTHONPATH=polar_representation/src \
  /mnt/ssd/polycamera_offline/envs/polrep/bin/python \
  polar_representation/scripts/run_shared_encoder_smoke.py --device cpu --size 128 --frames 5

PYTHONPATH=polar_representation/src \
  /mnt/ssd/polycamera_offline/envs/polrep/bin/python \
  polar_representation/scripts/run_shared_encoder_smoke.py --device cuda --size 512 --frames 5
```

Smoke 不下载权重，不读取真实/test 数据，检查单色/RGB、单帧与五帧集合、同帧两灯元数据、固定二维潜空间、帧置换/补齐、两个既有头、逐帧 Stokes 合法域、训练梯度、视觉主干冻结、完整 encoder 冻结及强度-only 精确退化路径。`--frames` 可选 1/3/5。置换审计使用 strict FP32（关闭 TF32 卷积），CUDA 源更新仍验证 BF16 backward；这不是最快内核的速度排名。

**2026-12-14 结构验收：** 本阶段82项测试通过；新增仿真/loss/审计测试后完整套件为99项且全部通过。CPU 128×128 与 CUDA 512×512 的完整 MiT、五帧 smoke 已通过，均覆盖单色/RGB和两个既有头。CUDA strict-FP32 下帧置换的最大特征误差约 `4.3e-6`，补齐比较误差为零；CUDA BF16 源训练梯度有限，集合前端实际得到更新，视觉主干哈希保持一致；head-only 更新后整个 encoder（含集合前端）哈希保持一致。完整无方差、全有效观测只按 spectral band 分解一次 normal matrix，解和梯度与逐像素 WLS 一致；缺失/异方差观测和协方差校验继续使用分块矩阵分解。

本 smoke 配置的 encoder 共 `4,898,952` 参数，其中集合前端 `13,024`；四个逐帧投影合计 `4,224`，相比此前单帧原型增加 `17,248`。64 宽法向头仍为 `402,051`、恢复头仍为 `403,587`。这些是未训练配置的容量/执行验收，不是精度、迁移收益或 SOTA 结论。

## 8. 已完成的 K=1 基础对照

`shared_encoder_k1_development_v1.json` 在冻结 fit/development 上比较原 12 通道 adapter/scalar addition 与新 singleton/physics-gate 编码器；每任务三个配对 seed、原头相同，附加物理损失为 0。

| 任务 | legacy | shared | 结论 |
|---|---:|---:|---|
| SfPUEL group-macro MAE ↓ | 19.518° | 19.819° | 平均 +0.301°，仅 1/3 seed 改善 |
| UMPD degraded scene-macro PSNR ↑ | 19.480 dB | 20.168 dB | +0.688 dB，3/3 seed；SSIM 下降，clean 保真退化 |
| Cityscapes city-macro PSNR ↑ | 22.790 dB | 22.823 dB | +0.033 dB，3/3 seed；SSIM 下降 |

新 encoder 总参数约 +4.55%，当前同步 batch-1 延迟与训练/验证峰值显存约三倍。该实验分别训练三个任务的权重，只验证现存数据的 K=1 路径；多帧、联合训练和完整冻结迁移仍需单独验收。逐 seed、SSIM/clean 指标、显存/时长、执行命令和紧凑证据见 [`SHARED_ENCODER_K1_RESULTS.md`](SHARED_ENCODER_K1_RESULTS.md)。

## 9. 已完成的受控物理损失消融

针对旧公开图像缺少完整辐射/射线标定，新冻结协议增加两类已知前向仿真：透视型面上的漫反射介质偏振，以及逆sRGB Cityscapes假想线性清晰辐射上的Stokes散射。传感器为已配准四方向观测、已知响应和oracle expected-radiance Poisson/read/量化方差；裁剪/量化端点mask，空间方差只聚合有效观测。

两任务×四模式×三个配对seed完成24run，每run 800步、batch 4、128输入，视觉主干冻结、原64宽头保留。四模式共享相同前端和硬Stokes合法域，分别为task-only、均匀方差测量重投影、局部噪声加权、再加任务物理项；完整模型初始化与实际训练/development观测哈希一致。

几何任务项直接约束最终法向的透视log-depth梯度curl；散射形成项由最终清晰RGB与loss-only合成分量重投影，不扩展现有恢复头或推理输入。真实主动偏振入射与近场LED仍需对应标定模型。

| 质量选择结果 | task-only | 全部损失 | 全部损失−task-only |
|---|---:|---:|---:|
| 几何 instance-macro MAE ↓ | 20.623° | 26.953° | +6.330°；0/3改善 |
| 几何 probe RMS / curl_abs ↓ | 95.284 / 1.396084 | 10.940 / 0.333826 | 残差均3/3降低 |
| 散射 city-macro PSNR / SSIM ↑ | 21.414 dB / 0.41278 | 20.986 dB / 0.38062 | −0.428 dB / −0.03216；PSNR 0/3改善 |
| 散射 clear PSNR ↑ | 31.612 dB | 37.065 dB | +5.453 dB |
| 散射 probe RMS / formation RMS ↓ | 81.883 / 6.029432 | 12.418 / 6.455356 | probe降低，最终形成残差3/3升高 |

固定800步仍为法向MAE +6.432940°、散射PSNR −0.426369 dB。软件闭环与梯度更新审计通过，附加物理损失质量Gate未通过。该结果约束的是当前冻结分布、系数和预算，尚未定位唯一退化原因；实拍先标定响应/噪声/射线和GT，再用同encoder/原头作质量与物理共同验收。详细选中时刻、逐层增量、固定预算、成本及证据见 [`SIMULATION_PHYSICS_ABLATION_RESULTS.md`](SIMULATION_PHYSICS_ABLATION_RESULTS.md)。
