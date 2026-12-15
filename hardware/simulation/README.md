# Speos首轮光学输入

本目录保存可版本化的Speos输入规范、参数敏感性证据和环境检查，不保存大型求解缓存。当前已有解析敏感性扫描、独立求解器冒烟和模式B缩减光路构建证明，但仍没有A/B完整Speos场景结果。

首轮光学输入仍引用冻结v6几何；当前机械主线为v7模式A与冻结v6模式B，v7转台及新增板件需要进入后续完整视场／遮挡验证，当前输入一致性通过不表示v7光学性能通过。

## 已固定的首轮组合

| 项目 | 首轮值 | 证据边界 |
|---|---|---|
| 相机 | LUCID `PHX050S-QC`，Sony `IMX250MYR`，2448×2048，3.45 µm，彩色DoFP，C口 | 用户PDF和LUCID资料已确认；连接器、逐机响应矩阵和光谱标定未确认 |
| 模式A镜头 | Schneider-Kreuznach `CITRINE 1.4/23 C`，标准号`1001917` | 350 mm镜头前端工作距离下，厂家计算器/畸变图推导视场约139.28×116.52 mm；官方STEP尚未装入机械卡匣 |
| 模式B镜头 | Kowa `LM50JC10M`，50 mm，F/2.8–16 | 38×77 mm厂家包络位于当前40×80 mm机械占位内；真实STEP和对焦位置仍须检查 |
| 环灯 | CCS `LDR2-90SW2` | 标准型号本身不带偏振片；`PL-LDR-90`是独立附件，首轮载具为空 |
| 斜灯 | TPL Vision `TSPOT4-WHI-9-POL`候选 | 订货号有效；2个头只作为光源表征和场景原型试点，不能视为部署数量已通过；另保留2个可选扩展头、四灯位和四通道；真实配光、SPD、POL通量和Stokes仍未确认 |
| 目标 | 球体和四阶阶梯，各自复制为20% Lambertian塑料与光滑N-BK7 | 几何/材料是首轮假设，材料替换时保持几何和变换不变 |
| 介质 | 1 m水程与3 m雾程，各含清晰参考及低/中/高三档 | 文献筛选参数，不是本地水样或雾滴实测值 |

完整字段、来源、假设及阻断项见[`speos/optical_baseline_v1.json`](speos/optical_baseline_v1.json)。TSPOT4扫描输入和结果分别见[`speos/tspot4_sensitivity_config_v1.json`](speos/tspot4_sensitivity_config_v1.json)与[`speos/tspot4_sensitivity_results_v1.json`](speos/tspot4_sensitivity_results_v1.json)。模式B构建配置、审计和光路图分别见[`speos/mode_b_descattering_construction_config_v1.json`](speos/mode_b_descattering_construction_config_v1.json)、[`speos/mode_b_descattering_construction_v1.json`](speos/mode_b_descattering_construction_v1.json)和[`speos/mode_b_descattering_optical_path_v1.svg`](speos/mode_b_descattering_optical_path_v1.svg)。

## 为什么不能只填焦距

几何/FOV筛选可先使用传感器尺寸、焦距、工作距离、窗口和介质折射率。绝对照度和曝光还需要光源SPD、辐射输出、配光文件、镜头光圈及透过率；MTF和定量DoLP/AoLP还需要真实镜头模型、窗口、逐机分析器响应、光谱响应和仪器矩阵。23 mm镜头的公开MTF图只到80 lp/mm，而3.45 µm像素Nyquist约144.93 lp/mm，因此不能由目录图直接宣布传感器极限分辨率通过。缺失字段在清单中保持`null`或`blocked`，不以任意数值代替。

模式A还存在一个已证明的需求冲突：45°观察整个`直径120 mm × 高80 mm`包络时，垂直投影和5%余量要求的视场，与“120 mm横向至少2000个RAW像素”无法在当前2448×2048传感器上同时满足。23 mm镜头只作为120 mm平面标定场和本清单较小程序目标的基线；G0/G3不能因此标为通过。

## 灯源偏振边界

- `LDR2-90SW2`按标准产品建成未偏振硬件基线；除非实物包含可追溯的`PL-LDR-90`或等效部件，否则不得写成偏振环灯。
- `TSPOT4-WHI-9-POL`已确认是有效候选订货号；到货标签、逐灯透过率、透振轴和Stokes仍须归档和测量。
- 首轮同时保留“未偏振硬件保守基线”和“理想100%线偏振敏感性上界”。后者只用于判断偏振是否值得采购/标定，不代表安装状态。
- CAD中的四个偏振片载具保留，但首轮光学元件插入数为0。

## TSPOT4参数敏感性

从仓库根目录运行：

```powershell
python hardware\simulation\run_tspot4_sensitivity.py
```

脚本使用确定性的`cos^n`点源模型，扫描半峰值半角`9/21 deg`、光通量缩放`0.5/1.0/1.5`、偏振片透过率`0.35/0.50/0.65`、源DoLP`0/0.95/0.99/1.0`及1/2/3/4灯态。灯位、相机位和120×80 mm允许包络直接读取A/B CAD JSON；近场采样的是允许包络代理，不是球体/阶梯实物，也不包含CAD遮挡。完整9504行矩阵写入`speos/tspot4_sensitivity_results_v1.csv`，JSON保存输入哈希、运行时版本、摘要和CSV哈希。

首轮结果边界：

- 单灯偏振后通量代理范围为`63.875--355.875 lm`，跨度5.57倍；这是由公开WHI-9-DS照度面积代理和假设范围推导，不是POL版厂家额定通量。
- 候选`TSPOT4-WHI-9-POL`对应的9 deg代理在A模式近场未通过；通过的约21 deg情况来自独立`WHI-9-DS`扩散选项代理，不能当成候选SKU通过。二灯在1 m水程和3 m雾程两种远距视场的两个角度边界均通过几何筛选。
- 9 deg近场失败不是简单增加灯数即可消除：当前四灯圆柱代理也略低于预设覆盖/均匀性筛选线，因此首要不确定量是实际扩散配光和目标/遮挡模型。
- 最高雾档3 m往返直达透射为`0.009146`；最高浑水档的1 m往返直达透射约为`6.6e-11--1.5e-8`。解析Beer-Lambert结果不包含多次散射回收或偏振Mueller传播。
- DoLP和透振轴仍作为输入维度留在表中，但当前标量模型不输出检偏响应、合成DoLP或正交灯结论。非共线灯束必须先建立同参考系Stokes/Mueller传播和目标散射模型。
- 尚无发布的最低目标照度、相机返回或CNR门槛，而且候选9 deg近场代理失败；因此解析结果不能决定部署灯数。2头仅用于光源表征和场景原型，另保留2头扩展能力，不能据此冻结绝对曝光或取消扩展。

## 模式B光路构建证明

![模式B Speos缩减光路构建证明](speos/mode_b_descattering_optical_path_v1.svg)

2026-12-14已在Speos 2026 R1中建立并运行缩减场景`REMOTE_POLAR_DESCATTERING_WATER_CONSTRUCTION_PROOF`。光路为`归一化SourceSurface -> 10 mm N-BK7平窗 -> 1 m水体占位 -> Lambertian目标`，并布置前向与反向辐照度传感器，整体沿模式B的`+Z`方向。直接CPU求解使用单色550 nm、1 W、`+/-9 deg`、100000条停止光线和单线程；归档HTML记录100000条已发射光线和0个传播错误，最大交互停止计数及功率低于预注册门槛。导出的工程还在新RPC工程对象中重载，并重新核对四个几何体、三项光学属性及源/传感器/仿真绑定，因此可证明该场景及传感器拓扑已在Speos中建模、导出并追迹。

在已配置的PySpeos 2026 R1环境中可重建：

```powershell
.\.venv-speos261\Scripts\python.exe hardware\simulation\run_pyspeos_mode_b_construction.py
```

主要证据包括[`Speos工程`](speos/results/mode_b_descattering_construction_v1/ModeB_Descattering_Construction_Proof_export.speos)、[`前向XMP`](speos/results/mode_b_descattering_construction_v1/SENSOR_FORWARD_PATH.xmp)、[`反向XMP`](speos/results/mode_b_descattering_construction_v1/SENSOR_BACKWARD_IRRADIANCE.xmp)和[`求解器HTML`](speos/results/mode_b_descattering_construction_v1/ModeB_Descattering_Construction_Proof.html)。审计JSON记录每个产物的大小和SHA-256，并由基线验证器复查。

该证明的边界必须保留：

- 运行时介质是折射率`1.333`、总消光`1.0637 m^-1`的均匀体光学占位。标量HG `g=0.9`材料只离线归档；本机RPC在提交该HG体材料时断开，因此它没有参与求解。
- 图中的虚线散射路径是预期拓扑，不是求解得到的体背散射。当前结果不能用于Mueller传播、源偏振、DoLP/AoLP、相机DN、CNR或图像恢复结论。
- 反向传感器汇总所有反向传播路径，包括界面反射；当前场景没有路径序列过滤，因此该XMP不能当作已隔离的目标回波。
- 1 W源、白色Lambertian目标和两个接收平面都是构建证明设置，不代表TSPOT4、真实目标、Kowa镜头或PHX050S-QC性能。
- 该证据状态是`construction_proof_cpu_compute_passed`，不是`validated_descattering_result`；A/B三个完整场景和`solver_baseline`继续保持`not_run`。

## 环境

解析证据记录了实际Python/NumPy版本。重建解析环境时使用Python 3.13和锁定依赖：

```powershell
py -3.13 -m venv .venv-analytic
.\.venv-analytic\Scripts\python.exe -m pip install -r hardware\simulation\requirements-analytic.txt
.\.venv-analytic\Scripts\python.exe hardware\simulation\run_tspot4_sensitivity.py
```

本机已验证Ansys Speos 2026 R1 RPC和`ansys-speos-core==0.10.0`，并完成归一化1 lm、9 deg二进制ray源到64×64辐射度偏振分层传感器的20000光线CPU冒烟，以及上述模式B缩减光路的100000光线CPU构建证明；二者都不是TSPOT4功率、偏振或去散射性能结果。冒烟XMP和HTML小型证据保存在`hardware/simulation/speos/results/pyspeos_tspot4_smoke_v1/`。环境证据见[`speos/pyspeos_environment_v1.json`](speos/pyspeos_environment_v1.json)，求解审计见[`speos/pyspeos_tspot4_smoke_v1.json`](speos/pyspeos_tspot4_smoke_v1.json)。临时验证虚拟环境不是项目依赖；重建环境时应从官方Python 3.13 Windows wheelhouse安装：

```powershell
py -3.13 -m venv .venv-speos261
.\.venv-speos261\Scripts\python.exe -m pip install --no-index --find-links <extracted-wheelhouse> -r hardware\simulation\requirements-pyspeos-261.txt
.\.venv-speos261\Scripts\python.exe hardware\simulation\verify_pyspeos_environment.py --launch-rpc
.\.venv-speos261\Scripts\python.exe hardware\simulation\run_pyspeos_tspot4_smoke.py
.\.venv-speos261\Scripts\python.exe hardware\simulation\run_pyspeos_mode_b_construction.py
```

`Preview unsupported`警告只表示未安装可视化额外依赖。完成CPU计算已证明本机可签出求解许可证，但该独立单元测试不等同于A/B场景求解。PySpeos可离线生成带偏振字段的文本ray文件，但本机Speos 2026 R1的`SourceRayFile`在提交时以`OPTInvalidFileInput`拒绝；其二进制`.ray`又不携带偏振。取得可读的TM-25偏振ray、使用经验证的物理偏振材料路径或升级接口前，解析理想检偏器结果只能作为上界。

## 验证

从仓库根目录运行：

```powershell
python hardware\simulation\validate_optical_baseline.py
```

验证器检查JSON、传感器尺寸、STEP哈希、A模式平面FOV、B模式空气/平窗水下FOV、目标余量、四档介质、空偏振片载具、9504行参数笛卡尔积的唯一性/完整性、关键不变量和由CSV重算的二灯门槛、独立Speos冒烟结果，以及模式B构建证明的输入和全部工程/XMP/HTML/材料/SVG哈希。对构建证明还会解析HTML，要求传播错误为0、停止光线/功率不超过预注册门槛，并核对导出重载后的拓扑绑定。它同时强制构建证明不得声明体背散射或去散射结果，并确保A/B完整Speos场景仍标为未运行。受许可约束且被Git忽略的厂家原始资料缺失只会记录提示，不会使干净克隆失败。

两个旧v6 STEP的清单哈希按Windows CRLF导出字节记录；Linux检出为LF时，验证器只重建该换行约定进行核验，保留原清单和几何文件。CSV／JSON归档哈希仍严格核验；跨Python／NumPy平台的解析重算仅对连续浮点量采用相对`1e-12`、绝对`1e-15`容差，行键、计数、结构和布尔门槛保持精确比较。本次Linux重算的最大差值为`3.3306690738754696e-16`，全部筛选结论不变。

## 执行顺序

1. 先运行已版本化的TSPOT4范围扫描；把二灯作为表征/原型试点，并保留四灯机械位和控制通道，不把试点数量写成部署通过。
2. 解决偏振源输入路径，并在Speos中完成理想检偏器、Fresnel和体散射能力单元测试。
3. 导入A/B权威STEP，建立相对归一化光源，只做视场、遮挡和材料/介质敏感性筛选。
4. 取得实际光源SPD、配光/ray文件和辐射输出后，才进入绝对照度、曝光和CNR计算。
5. 导入真实镜头STEP/光学模型、窗口和逐机相机标定后，才检查MTF及定量偏振指标。
