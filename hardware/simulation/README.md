# Speos首轮光学输入

本目录保存可版本化的Speos输入规范、参数敏感性证据和环境检查，不保存大型求解缓存。当前已有解析敏感性扫描、独立求解器冒烟、模式B缩减光路构建证明、v7模式A八姿态输入矩阵、v7总装TT00归一化导入/CPU追迹证明，以及无夹具程序目标的80例L0视场/遮挡/相对照明结果；仍没有带正式夹具/线缆的八姿态验收、绝对辐射、定量偏振或A/B完整相机性能结果。

v7后续按[`v7_simulation_first_plan.md`](v7_simulation_first_plan.md)执行：先冻结算法评价与抽象采集契约，再做八姿态/机械敏感性、光学采集协同和结构动态仿真，最后由时序和安全门槛决定PC、PLC或MCU架构。不得先用未确定的灯控协议反推算法输入。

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

## v7模式A输入覆盖层

[`speos/optical_baseline_v2.json`](speos/optical_baseline_v2.json)不改写v1证据，而是显式引用v1已核验的相机、镜头、光源身份、程序目标和材料，并替换为v7权威STEP、固定相机光学基准和八个转台姿态。[`speos/v7_mode_a_scene_matrix_v1.json`](speos/v7_mode_a_scene_matrix_v1.json)冻结案例身份，[`speos/v7_mode_a_scene_matrix_v2.json`](speos/v7_mode_a_scene_matrix_v2.json)继承这些轴并预注册无夹具L0的几何分区、指标、数值门槛和声明边界：

- `V7_L0_FOV_OCCLUSION`：8姿态×2程序目标×1相机配置，共16例；
- `V7_L0_RELATIVE_LIGHTING`：8姿态×2目标×2材料×2具体灯态×1相机配置，共64例。

两个矩阵共80例，只允许检查FOV、遮挡、传感器填充和归一化相对覆盖。它们不能产生绝对照度、曝光、CNR、MTF、DoLP/AoLP或部署灯数结论。354实体v7权威STEP已通过机械回读；其412722个三角形已严格拆为399394个固定三角形和13328个旋转三角形，分区完整且不重叠。夹具和线缆仍未发布，因此当前结果是程序目标无夹具L0筛选，不是八姿态机械/光学验收。L1绝对辐射继续等待真实SPD、配光、功率、镜头透过率和相机响应；L2定量偏振继续等待源Stokes、逐机仪器矩阵和Speos偏振传播单元测试。

从仓库根目录校验v7覆盖层、依赖哈希、八个齐次变换和场景笛卡尔积：

```powershell
python hardware\simulation\validate_v7_speos_baseline.py
```

`optical_baseline_v2.json`和两个场景矩阵是运行前冻结的输入快照，内部`not_run`状态必须保持不变；运行后状态只写入独立结果包和工程摘要，不能回写预注册输入。

### v7 80例L0矩阵结果

[`v7_mode_a_l0_matrix_results_v1`](speos/results/v7_mode_a_l0_matrix_results_v1/)沿用2026-12-16预注册清单日期，80例求解日志实际归档于2026-12-17。80例全部完成且通过数值质量门，32组玻璃/塑料参考配对完整。独立验证器复核输入哈希、案例顺序、80份审计、320个求解产物、HTML场景绑定、XM3/RAWXM3/TXT文件集合、闭合流形拓扑、数值门槛、材料配对和事务发布目录，并直接从80份HTML和80份TXT重新计算求解统计与目标指标；最终清单SHA-256为`77efe5395919cbf6b22721a201821a48cd381b6c8e4df7e90eeb00918aaa46c3`。

发布结果的工程结论见[`speos/v7_mode_a_l0_matrix_engineering_summary_v1.json`](speos/v7_mode_a_l0_matrix_engineering_summary_v1.json)：

结果包v1没有内嵌`hash_convention`字段；本版必须按运行器、验证器和工程摘要共同声明的约定复核：`.csv/.html/.json/.md/.ps1/.py/.svg/.txt`先把CRLF/CR规范化为LF再计算SHA-256，XM3和RAWXM3按原始字节计算。标准工具直接对CRLF TXT计算的原始字节哈希不会等于审计中的规范化文本哈希。

- 5%逐边视场余量门槛通过10/16例。直径80 mm球体八姿态均通过；90×50×40 mm阶梯只有`TT03`和`TT07`通过，`TT00/TT01/TT02/TT04/TT05/TT06`失败，因此整体视场筛选为`failed`。
- 唯一非零投影遮挡是`TT01`阶梯的`0.24577016957814254`。该指标包含目标自遮挡和当前v7上下文遮挡，但不含未发布夹具/线缆；因为没有发布遮挡上限，只能记录为`not_evaluated`。
- 每个灯态均归一化为`1 W / 555 nm`。同姿态、目标和材料下，双聚光灯的目标总反射功率是环灯的`15.2689--38.3696`倍；球体玻璃/塑料比为`0.8387--1.1496`，阶梯为`2.7484--6.2517`。这些是目标积分相对量，不是相机回波，且没有覆盖、均匀性或材料响应门槛，不能选择部署灯数。
- 每例发射100000条光线、记录独立Speos seed并使用单线程。80例中最大传播错误数和`Volume body not closed`数均为14，低于单独上限25；最大错误功率`0.00014 W`，最大交互停止10条，最大停止功率`0.00001 W`，全部通过预注册数值门。所有目标网格的边界边、非流形边和方向错误均为0。
- 80例仍不包含正式样件夹具、线缆包络、真实镜头模型、实测光源辐射数据或相机响应。聚合验收保持`blocked_missing_fixture_cable_and_released_thresholds`，L1/L2保持`blocked`。

从仓库根目录在完整证据生成工作区中独立验证已发布包。该命令同时重哈希被Git忽略的分区STL/GLB和许可厂商源件，因此不是只依赖结果目录的干净克隆验证：

```powershell
.\.venv-speos261\Scripts\python.exe hardware\simulation\validate_v7_l0_matrix_results.py
```

只有在需要生成新证据包时才重跑求解；命令会原子替换当前版本目录：

```powershell
.\.venv-speos261\Scripts\python.exe hardware\simulation\prepare_v7_l0_matrix_partition.py --reuse-exports
.\.venv-speos261\Scripts\python.exe hardware\simulation\run_pyspeos_v7_l0_matrix.py --reuse-partition
```

### v7 TT00总装导入证明

`V7_TT00_L0_RING_COVERAGE_IMPORT_SMOKE`使用SolidWorks把权威STEP重新导入为354个可见实体，再以固定Fine、毫米、保留原点设置导出二进制STL。运行器要求STL含412722个三角形、零退化面和STEP一致包络，然后确定性转换成带显式索引和内嵌BIN的单网格GLB；PySpeos再次核对一个上下文体、412722个三角形和毫米包络。该上下文绑定100%吸收表面；场景在环灯机械基准前建立归一化`1 W / 555 nm`环形Lambertian发射面，并在测量中心建立`128 x 107`虚拟辐照度平面。Direct CPU追迹使用100000条光线和单线程；归档HTML必须满足`FINISHED`作业状态、上下文材料绑定、至少`0.1 W`吸收功率、至少`0.01 W`传感器通量、最大交互停止门槛，以及网格错误不超过`0.1% / 0.001 W`的数值质量门槛。PySpeos 0.10.0不暴露Direct随机种子设置，审计从HTML记录每次Speos生成的seed，并按预注册门槛而不是精确通量重放验收。当前归档运行的传播错误、停止光线和停止功率均为0。

在已配置环境中从仓库根目录重建：

```powershell
.\.venv-speos261\Scripts\python.exe hardware\simulation\run_pyspeos_v7_tt00_l0.py
```

配置见[`speos/v7_tt00_l0_import_config_v1.json`](speos/v7_tt00_l0_import_config_v1.json)；审计、XMP、HTML和吸收材料作为一个事务证据包保存在[`speos/results/v7_tt00_l0_import_v1/`](speos/results/v7_tt00_l0_import_v1/)，其中审计为[`v7_tt00_l0_import_v1.json`](speos/results/v7_tt00_l0_import_v1/v7_tt00_l0_import_v1.json)。STL、GLB和导出的`.speos`工程只存于被Git忽略的`cache/`，审计记录它们的大小和SHA-256。SolidWorks桥接必须满足STEP零导入错误、354个总/可见实体、原生暂存零保存/重开警告和STL零保存警告；运行器再独立检查STL、GLB和PySpeos三层的三角形数及包络。

该证明只说明完整v7上下文可被导入、材料可绑定、归一化源到虚拟平面的光线可追迹和结果可生成。虚拟平面不是PHX050S-QC，归一化环源不是LDR2-90SW2实测辐射模型；没有镜头、目标回波、噪声、偏振、MTF、曝光或CNR结论。它仍是独立于80例矩阵的构建证明；后续矩阵结果不会扩大该TT00证据自身的声明范围。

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
python --version  # require 3.13.x
python -m venv .venv-analytic
.\.venv-analytic\Scripts\python.exe -m pip install -r hardware\simulation\requirements-analytic.txt
.\.venv-analytic\Scripts\python.exe hardware\simulation\run_tspot4_sensitivity.py
```

本机已验证Ansys Speos 2026 R1 RPC和`ansys-speos-core==0.10.0`，并完成归一化1 lm、9 deg二进制ray源的20000光线CPU冒烟、模式B缩减光路的100000光线CPU构建证明、v7 TT00完整上下文导入的100000光线CPU构建证明，以及v7无夹具80例、每例100000光线的L0矩阵；这些都不是TSPOT4绝对功率、偏振、去散射或相机性能结果。独立冒烟XMP和HTML小型证据保存在`hardware/simulation/speos/results/pyspeos_tspot4_smoke_v1/`。环境证据见[`speos/pyspeos_environment_v1.json`](speos/pyspeos_environment_v1.json)，求解审计见[`speos/pyspeos_tspot4_smoke_v1.json`](speos/pyspeos_tspot4_smoke_v1.json)。本地虚拟环境不是项目依赖；重建环境时使用官方发布资产`ansys_speos_core-v0.10.0-wheelhouse-windows-latest-3.13.zip`，下载后先核对SHA-256为`5152c0f658ad579d0e6fb382122f203ffde63650793c38df968eba1a4ab9570b`，再离线安装：

```powershell
python --version  # require 3.13.x
python -m venv .venv-speos261
.\.venv-speos261\Scripts\python.exe -m pip install --no-index --find-links <extracted-wheelhouse> -r hardware\simulation\requirements-pyspeos-261.txt
.\.venv-speos261\Scripts\python.exe hardware\simulation\verify_pyspeos_environment.py --launch-rpc
.\.venv-speos261\Scripts\python.exe hardware\simulation\run_pyspeos_tspot4_smoke.py
.\.venv-speos261\Scripts\python.exe hardware\simulation\run_pyspeos_mode_b_construction.py
.\.venv-speos261\Scripts\python.exe hardware\simulation\run_pyspeos_v7_tt00_l0.py
.\.venv-speos261\Scripts\python.exe hardware\simulation\validate_v7_l0_matrix_results.py
```

`Preview unsupported`警告只表示未安装可视化额外依赖。完成CPU计算已证明本机可签出求解许可证，但该独立单元测试不等同于A/B场景求解。PySpeos可离线生成带偏振字段的文本ray文件，但本机Speos 2026 R1的`SourceRayFile`在提交时以`OPTInvalidFileInput`拒绝；其二进制`.ray`又不携带偏振。取得可读的TM-25偏振ray、使用经验证的物理偏振材料路径或升级接口前，解析理想检偏器结果只能作为上界。

## 验证

从仓库根目录运行：

```powershell
python hardware\simulation\validate_optical_baseline.py
python hardware\simulation\validate_v7_speos_baseline.py
.\.venv-speos261\Scripts\python.exe hardware\simulation\validate_v7_l0_matrix_results.py
```

v1验证器检查JSON、传感器尺寸、STEP哈希、A模式平面FOV、B模式空气/平窗水下FOV、目标余量、四档介质、空偏振片载具、9504行参数笛卡尔积的唯一性/完整性、关键不变量和由CSV重算的二灯门槛、独立Speos冒烟结果，以及模式B构建证明的输入和全部工程/XMP/HTML/材料/SVG哈希。对模式B构建证明还会解析HTML，要求传播错误为0、停止光线/功率不超过预注册门槛，并核对导出重载后的拓扑绑定。它同时强制构建证明不得声明体背散射或去散射结果，并确保A/B完整Speos场景仍标为未运行。v2输入验证器另行检查v7机械依赖哈希、354实体STEP证据、光学基准、转台变换、采集轴绑定、80例矩阵完整性，以及TT00配置/脚本输入哈希、STEP导入实体数、STL/GLB/PySpeos三层网格与包络、单一合并上下文的吸收材料绑定、HTML原始求解统计与审计逐项一致性、XMP/HTML/材料哈希和L0/L1/L2声明边界。矩阵结果验证器独立检查冻结输入和分区哈希、80例证据文件集合、文本规范化/二进制原始字节哈希，直接重解析HTML并从TXT重算采样、百分位、CV和积分功率，再逐列核对CSV、数值/拓扑门、32组材料配对、未发布门槛状态、聚合状态和原子发布事务目录。前两个基线验证器允许受许可的厂家原始资料缺失并可用于干净克隆；矩阵结果验证器属于完整生成工作区审计，要求被Git忽略的分区缓存和许可厂商源件仍在本机。

## 执行顺序

1. 先运行已版本化的TSPOT4范围扫描；把二灯作为表征/原型试点，并保留四灯机械位和控制通道，不把试点数量写成部署通过。
2. 解决偏振源输入路径，并在Speos中完成理想检偏器、Fresnel和体散射能力单元测试。
3. v7完整静态上下文TT00导入证明和无夹具80例L0矩阵已完成；下一步先处理六个阶梯姿态的视场余量失败，定位`TT01`阶梯遮挡，再补齐样件夹具、线缆包络和发布阈值；模式B继续使用冻结v1入口。
4. 取得实际光源SPD、配光/ray文件和辐射输出后，才进入绝对照度、曝光和CNR计算。
5. 导入真实镜头STEP/光学模型、窗口和逐机相机标定后，才检查MTF及定量偏振指标。
