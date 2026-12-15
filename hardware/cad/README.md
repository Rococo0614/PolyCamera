# PolyCamera 概念机械模型

`polycamera_concept_v1/v2/v3/v4/v5/v6/v7` 是用于结构与包络评审的概念模型，不是可直接加工的发布版工程图。

## v1 当前假设

- Optical reference sphere radius: 300 mm.
- Measurement center: 40 mm above the sample stage.
- Camera: fixed at the top vertex and aimed at the measurement center.
- Oblique lights: four modules at 50 deg polar angle and 0/90/180/270 deg azimuth.
- Pilot stations: 25/50/70 deg; only indexed locations are shown.
- Frame: base ring, two orthogonal full arches, and one 50 deg latitude brace.
- Camera and oblique lights use the same placeholder body envelope, but separate parameters are retained.
- Ring light is fixed around the camera lens.

## v2 主要变化

- 主弧截面由16 mm加粗到24 mm，加强环由12 mm加粗到18 mm。
- 增加25 deg上加强环，保留50 deg灯位加强环。
- 相机替换为LUCID PHX050S-PC的24 x 24 x 27.35 mm机身包络。
- 可拆镜头暂按直径26 mm、轴向长度36 mm建模，焦距方案暂取12 mm。
- 样件台改为方形固定底座、底板和三点定位销，不表示转动机构。

## v3 多功能方案

- 单台相机安装在方位角45 deg的双弧轨上；两根直径20 mm弧轨中心距70 mm，镜头光轴位于两轨之间。
- 相机设置极角0/45/60 deg三个离散锁定工位，当前模型显示45 deg工位；工位采用硬限位、定位销和夹紧后的重复定位思路。
- 两根主弧在顶部留出14 deg开口，并由顶端加强环连接；净开口约121 mm，可覆盖直径90 mm环灯的顶部视场需求。
- 工位锁定板外径100 mm、中心孔42 mm；环灯沿光轴向测量区错开18 mm，避免与相机轨及纬向加强环相交。
- 双轨间净宽50 mm，对直径26 mm镜头保留12 mm单侧概念间隙；环灯与24 mm主框架保留约2 mm最小轴向概念间隙。
- 样件台改为直径150 mm的电动分度转台，占位模型包含直径120 mm、厚24 mm的轴承座。
- 转台按45 deg步进表示，共8个方位；相机或转台都只在两次曝光之间移动，曝光时锁止。
- 首期采购基线为镜头环灯加两个相机侧相邻的50 deg斜照试点头；CAD继续保留并装配四个50 deg灯位，用于遮挡/扫掠检查及最多两个扩展头。25/70 deg灯位仅作为更远期升级预留。
- 概念目标为相机位置重复性0.10 mm、角度重复性0.05 deg，转台端面跳动0.05 mm、分度重复性0.05 deg。

## v4 OEM装配方案

### v4结构审查状态

v4只完成了光学包络和厂家设备布局，不能作为承力结构或加工依据。2026-12-06复核确认以下问题必须在下一结构版本中重做：

- 外径600 mm框架的赤道环中心位于`z=0`，中央样件台底板底面位于约`z=-144 mm`；两者没有共同底架、立柱或斜撑，当前模型中的外框实际上是悬空的。
- 四个斜照灯位置切断了主弧和50 deg加强环，再由64 x 64 x 4 mm安装板及四根直径8 mm杆连接。该几何只是设备定位占位，没有可接受的接头、紧固、抗扭或挠度路径。
- 控制器背板及设备质量挂在光学框架上，增加了非对称载荷和振动源；下一版应移至统一底座或独立电气背板。
- SolidWorks的零干涉和基准误差为0只证明几何装配成功，不证明刚度、稳定性、强度或可制造性。

该版本评审要求下一版采用统一底座：外围框架和中央固定样件台分别落到同一静止底架上；主承力弧保持连续；灯具使用独立、带三角加劲和定位基准的可拆支架，不再让四根小杆同时承担框架续接和灯具定位。当时的范围排除了转台主线；该历史决策已由v7模式A正式自动分度范围取代。

- 结构件与设备件分离：Python网格只保留框架、转台、适配支架、控制器安装板和未定型镜头包络；相机与照明使用厂家原生CAD装入SolidWorks装配体。
- 相机采用LUCID官方 `613-563-B PHX24 C-MOUNT CUBE` 机械模型，安装在极角45 deg、方位角45 deg的当前锁定工位。该CAD表示24 mm C-mount机身系列，具体PHX050S-PC传感器配置仍需在采购时核对。
- CCS LDR2-90SW2按真实直径90 mm、深度20 mm建模；出光面位于光学半径266 mm，后端位于286 mm，与半径300 mm框架内表面保留约2 mm径向间隙。电缆短颈朝下。
- 四个TPL Vision TSPOT4灯头使用厂家15实体灯头和不锈钢支架模型，发光面中心位于半径300 mm、极角50 deg和方位角0/90/180/270 deg。
- 主弧和50 deg纬向加强环在每个TSPOT4位置预留正负7 deg开口；每个灯位增加64 x 64 x 4 mm后安装板及四根直径8 mm斜撑。
- TSPOT4控制盒从完整厂家模型中提取为7实体零件，四个控制盒固定在半球外侧控制板上。厂家STEP中的缩短展示线缆不装入装配体。
- 相机工位板沿径向内移2 mm，使其内表面与两根直径20 mm相机轨相接；相机载板由四根直径5 mm支柱连接，环灯由两根直径5 mm支柱连接。
- 实际镜头型号和CAD尚未冻结，装配体中仍保留直径26 mm、长度36 mm的12 mm焦距候选镜头包络。
- 当前SLDASM使用经验证的固定变换，不包含生产级装配配合。适配板孔型、紧固件、线缆夹、应力释放和加工公差仍需在设计冻结后完善。

所有尺寸均为毫米。v4及更早版本中的600 mm是历史光学参考球直径，不是整机外包络；v5已将该约束改为框架实体外径600 mm，24 mm主弧中心线半径为288 mm，斜照灯发光中心半径为280 mm，相机候选镜头前端名义工作半径为350 mm。

## v5统一底架固定装置

v5按冻结实验范围回到顶部固定相机和固定样件台，并替代v4中悬空、断弧和由小支柱续接灯位的结构。主要概念如下：

- 680 x 680 mm统一底架使用40 x 40 mm铝型材包围框和中央十字梁。150 mm样件台的180 x 180 x 10 mm底板直接落在十字梁顶面，台面仍位于测量中心下方40 mm。
- 两组主弧平面相对X/Y轴旋转45 deg，使四个50 deg灯位位于主弧之间。主弧在灯位处不切断；顶部相机开口通过顶环闭合承力路径，当前净开口约115 mm。
- 顶部固定相机站采用120 mm方板和四根14 mm支杆，支杆锚点位于R55；该布置在R350相机位置下避开直径90 mm环灯厂家实体。
- 四个主弧/赤道环交点分别通过一根40 mm主支杆、两根25 mm斜撑和节点板连接到底架四角；外围框架与中央样件台因此具有共同静止支承。
- 每个TSPOT4使用独立的底架安装桁架：两根20 x 40 mm立柱、两根25 mm上撑、两根20 mm膝撑和64 x 64 x 4 mm适配板。灯架不再承担主弧续接功能。
- 50 deg纬向环被取消，保留25 deg连续加强环，避免灯头与加强环占据同一空间。相机固定于顶部，v4双弧相机轨不进入v5。
- 每个灯控盒分别安装在对应灯位下方的80 x 80 x 4 mm底架侧板上。概念布线路径按灯头至立柱顶部再至本地控制盒估算，最长约350.25 mm，小于厂家600 mm灯头线缆；真实柔性线缆、弯曲半径和应力释放仍须验证。
- 四个调平脚只表示载荷落点。型材系列、连接件、台面固定方式、夹具3-2-1基准、紧固件、材料壁厚和加工公差尚未发布。

`polycamera_concept_v5_generation_report.json`记录可机器检查的概念结果：样件台堆叠与底架顶面间隙为0 mm；框架实体外径为600 mm；相机候选工作半径为350 mm；灯发光中心半径为280 mm；主弧至灯包络裕量为151.669 mm对36.45 mm要求；25 deg加强环至灯包络裕量为123.186 mm对33.45 mm要求；灯架立柱至赤道环净距为15 mm；120 mm样件包络至定位销内缘净距为8 mm。上述值是包络和名义路径检查，不替代镜头光学选型、完整OEM几何干涉、柔性布线、刚度、强度、模态和加载稳定性验证。

## v6双模式机械概念

v6不改写v5，并使用两个互斥静态装配表示同一公共结构和同一物理相机卡匣。完整需求与未完成光学门见`../dual_mode_v6_design_plan.md`。

- 模式A冻结为`theta=45 deg, phi=45 deg`单固定接收座，光轴朝测量中心；模式B冻结为球顶接收座，光轴朝外`+Z`。
- 主弧平面为22.5/112.5 deg；旧连续相机轨被排除。两个120 mm接收板使用52 mm通孔、R48三点定位和R58不对称键位，单个108 x 6 mm快换板在两座间换位。
- 四个R280灯位使用概念两轴灯架和50 mm偏振片载具。近距到3 m目标的最大名义瞄准变化为125.65 deg，低于135 deg概念限位。
- 公共结构为13,824个三角面、129个SolidWorks实体，包络为`[-344,-344,-188]..[344,344,378] mm`；A/B公共结构SHA-256签名均为`a72a2f705286f5ff16c5af2c0262f10583b7efa11a67ed54829583fc5c4517a7`。
- 模式A边缘光线至主弧中心线最小距离为61.842 mm，对17 mm要求通过。相机支撑至快换板的保守径向裕量为顶座8.101 mm、斜座7.655 mm，对2 mm要求通过。
- 彩色偏振相机已选为LUCID `PHX050S-QC`（Sony `IMX250MYR`）。模式A首轮光学参考改为Schneider `CITRINE 1.4/23 C`，但现有26×36 mm附件实体仍是过小的历史占位，必须导入官方STEP后重做干涉；模式B Kowa `LM50JC10M`的38×77 mm目录包络位于当前40×80 mm占位内。窗口/介质、光源功率、完整体积FOV/MTF和真实镜头装配仍未冻结，输入边界见`../simulation/speos/optical_baseline_v1.json`。

## 重新生成

From the repository root:

```powershell
python hardware/cad/generate_polycamera_concept_v1.py
```

生成v2：

```powershell
python hardware/cad/generate_polycamera_concept_v1.py --config hardware/cad/polycamera_concept_v2.json
```

生成v3：

```powershell
python hardware/cad/generate_polycamera_concept_v1.py --config hardware/cad/polycamera_concept_v3.json
```

生成v4结构件：

```powershell
python hardware/cad/generate_polycamera_concept_v1.py --config hardware/cad/polycamera_concept_v4.json
```

生成v5统一底架结构件：

```powershell
python hardware/cad/generate_polycamera_concept_v1.py --config hardware/cad/polycamera_concept_v5.json
```

各版本参数位于对应的 `polycamera_concept_v1.json`、`polycamera_concept_v2.json`、`polycamera_concept_v3.json`、`polycamera_concept_v4.json` 和 `polycamera_concept_v5.json`。

生成文件：

- `polycamera_concept_v1.stl`: millimetre-scale concept mesh for SolidWorks import.
- `polycamera_concept_v1.obj/.mtl`: coloured concept mesh for general 3D viewers.
- `../drawings/polycamera_concept_v1_isometric.png`: review render.
- `../drawings/polycamera_concept_v1_views.svg/.png`: front and top layout.
- `../drawings/polycamera_concept_v1_layout.dxf`: 2D CAD layout in millimetres.

根据仓库的数据策略，STL/OBJ被Git忽略，但文件会生成在本地工作区中，可以直接打开。

## SolidWorks

直接打开 `polycamera_concept_v1.SLDPRT` 即可查看已导入的22实体概念零件。也可以打开 `polycamera_concept_v1.step`，或将 `polycamera_concept_v1.stl` 以毫米为单位导入。

当前SLDPRT用于外形评审，不包含原生拉伸、扫描、装配配合等生产特征。相机、镜头、LED模块、散热和安装接口冻结后，再按批准的概念重建正式参数化零件与装配体。

On a workstation with SolidWorks installed, the local import helper can create a review part and attempt a STEP export:

```powershell
powershell -ExecutionPolicy Bypass -File hardware/cad/import_polycamera_concept_v1_to_solidworks.ps1
```

导入v2：

```powershell
powershell -ExecutionPolicy Bypass -File hardware/cad/import_polycamera_concept_v1_to_solidworks.ps1 -DesignId polycamera_concept_v2
```

导入v3：

```powershell
powershell -ExecutionPolicy Bypass -File hardware/cad/import_polycamera_concept_v1_to_solidworks.ps1 -DesignId polycamera_concept_v3
```

v3已在SolidWorks 2026中以实体模式验证：36个实体，包络为 `[-318.5,-318.5,-144.0]..[318.5,318.5,316.0] mm`，SLDPRT和STEP导出均无错误或警告。

生成的 `SLDPRT` 是导入实体概念模型，不是包含完整特征树的生产模型。

## v4 SolidWorks工作流

厂家资料应位于以下本地目录；这些文件受厂家/CADENAS许可约束，已被Git忽略，不应直接提交到公开仓库：

- `../drawings/FactoryData/Extracted/Camera/PHX24_C_RJ45/PHX24_C_RJ45_CUBE_613-563-B.STEP`
- `../drawings/FactoryData/Extracted/RingLight/LDR2-90SW2.stp`
- `../drawings/FactoryData/Extracted/SpotLight/TSPOT4.STEP`

将厂家STEP转换为本地原生零件，并分离TSPOT4灯头和控制盒：

```powershell
powershell -ExecutionPolicy Bypass -File hardware/cad/prepare_polycamera_v4_vendor_parts.ps1
```

生成并导入v4结构件：

```powershell
python hardware/cad/generate_polycamera_concept_v1.py --config hardware/cad/polycamera_concept_v4.json
powershell -ExecutionPolicy Bypass -File hardware/cad/import_polycamera_concept_v1_to_solidworks.ps1 -DesignId polycamera_concept_v4
```

创建装配体、STEP、A3工程图、PDF、DXF和三张SolidWorks评审图：

```powershell
powershell -ExecutionPolicy Bypass -File hardware/cad/assemble_polycamera_concept_v4.ps1
```

独立重新导入装配STEP并核对实体数量：

```powershell
powershell -ExecutionPolicy Bypass -File hardware/cad/verify_polycamera_concept_v4_step.ps1
```

主要输出：

- `polycamera_concept_v4.SLDPRT/.step`: 仅结构件和镜头候选包络。
- `polycamera_concept_v4_assembly.SLDASM/.step`: 结构件、官方相机、官方环灯、四个官方TSPOT4灯头和四个控制盒。
- `../drawings/polycamera_concept_v4_assembly.SLDDRW/.pdf`: A3第三角装配评审图。
- `../drawings/polycamera_concept_v4_layout.dxf`: 从SolidWorks装配工程图导出的二维DXF。
- `../drawings/polycamera_concept_v4_assembly_isometric/front/top.png`: SolidWorks装配评审图。
- `polycamera_concept_v4_vendor_report.json`: 厂家零件实体和本地包络审计。
- `polycamera_concept_v4_assembly_report.json`: 装配变换、组件包络、干涉和导出状态。
- `polycamera_concept_v4_step_verification.json`: STEP独立回读结果。

最终验证结果：

- v4结构件：15,588个三角面、58个SolidWorks实体，包络 `[-312.0,-340.0,-144.0]..[312.0,312.0,314.0] mm`。
- v4装配体：11个组件、合计203个实体；所有光学/机械基准对齐误差为0 mm，SolidWorks组件间干涉数为0。
- v4装配STEP回读：203个实体、零加载错误，包络 `[-312.0,-354.25,-144.0]..[312.0,312.0,314.0] mm`。
- SLDASM、STEP、SLDDRW、PDF和DXF均以零保存错误、零警告导出。
- v1/v2/v3回归三角面数量保持为7,400、9,248和15,092。

TSPOT4客户图规定灯头至控制盒线缆600 mm、控制盒至M12接头线缆150 mm；当前装配只布置灯头和控制盒，未建模真实柔性线缆路径。最终布线必须补充最小弯曲半径、拖链/线夹和应力释放检查。

## v5 SolidWorks工作流

v5复用v4准备的本地厂家零件，但所有v5输出使用独立文件名，不覆盖v4：

```powershell
python hardware/cad/generate_polycamera_concept_v1.py --config hardware/cad/polycamera_concept_v5.json
powershell -ExecutionPolicy Bypass -File hardware/cad/import_polycamera_concept_v1_to_solidworks.ps1 -DesignId polycamera_concept_v5
powershell -ExecutionPolicy Bypass -File hardware/cad/assemble_polycamera_concept_v5.ps1
powershell -ExecutionPolicy Bypass -File hardware/cad/verify_polycamera_concept_v5_step.ps1
```

`assemble_polycamera_concept.ps1`和`verify_polycamera_concept_step.ps1`是通用实现；带`_v4`和`_v5`后缀的脚本只是保持固定默认参数的薄封装。

当前v5验证结果：

- 结构件：10,876个三角面、93个SolidWorks实体，包络 `[-344.0,-344.0,-188.0]..[344.0,344.0,390.0] mm`。
- OEM装配：11个组件；结构件93实体，相机55实体，环灯2实体，四个灯头共60实体，四个控制盒共28实体；所有基准对齐误差为0 mm，组件间干涉数为0。
- 装配STEP独立回读：242个实体、零加载错误，包络 `[-358.25,-358.25,-188.0]..[358.25,358.25,438.1] mm`。验证器同时比较实体数和六向包络；中性文件回读实体数是当前SolidWorks导入器的冻结回归值，不等同于源组件实体数之和。
- SLDPRT、STEP、SLDASM、SLDDRW、PDF、DXF和三张装配评审图均已生成；SolidWorks保存错误和警告均为0。PDF和DXF包含“CONCEPT ONLY - NOT FOR FABRICATION”状态标记。
- 草案集成BOM位于 `../bom/polycamera_v5_draft_bom.csv`，所有型材、接头、自制件、镜头和环灯控制器均保持未发布状态，不应据此直接采购或加工。

## v6 SolidWorks工作流

v6使用独立生成器和状态包装器，公共v1--v5脚本保持不变：

```powershell
python hardware/cad/generate_polycamera_concept_v6.py --config hardware/cad/polycamera_concept_v6_mode_a.json
python hardware/cad/generate_polycamera_concept_v6.py --config hardware/cad/polycamera_concept_v6_mode_b.json
powershell -ExecutionPolicy Bypass -File hardware/cad/import_polycamera_concept_v6_to_solidworks.ps1 -State all
powershell -ExecutionPolicy Bypass -File hardware/cad/assemble_polycamera_concept_v6.ps1 -State all
powershell -ExecutionPolicy Bypass -File hardware/cad/verify_polycamera_concept_v6_step.ps1 -State all
```

主要输出：

- `polycamera_concept_v6_manifest.json`及两份状态JSON：冻结拓扑、单相机库存和状态参数。
- `polycamera_concept_v6_mode_a/b.SLDPRT/.step`：相同公共结构的两个状态文件。
- `polycamera_concept_v6_mode_a/b_accessories.SLDPRT/.step`：互斥的相机卡匣、镜头包络和四个偏振片载具；A为9实体，B为13实体。
- `polycamera_concept_v6_mode_a/b_assembly.SLDASM/.step`：每态12组件的权威OEM装配。
- `polycamera_concept_v6_mode_a/b_generation_report.json`、`_assembly_report.json`和`_step_verification.json`：生成、基准/干涉和中性文件回读证据。
- `../drawings/polycamera_concept_v6_mode_a/b_assembly.SLDDRW/.pdf`、DXF和三张装配评审图。
- `../bom/polycamera_v6_draft_bom.csv`：仅供冻结和询价的草案BOM，不可直接采购或加工。

当前验证结果：

- A/B生成检查全部通过；公共结构签名一致，结构网格无非有限顶点、退化三角形或重复三角形。
- 两态装配均为12组件、恰好一台相机和一个状态附件；所有已记录机械基准误差及相机/环灯/灯头光轴误差为0，SolidWorks组件间干涉为0。
- 模式A STEP回读287实体、加载错误0，包络`[-358.25,-358.25,-188]..[358.25,358.25,378] mm`，最大包络误差0.000009 mm。
- 模式B STEP回读291实体、加载错误0，包络`[-358.25,-358.25,-188]..[358.25,358.25,434] mm`，最大包络误差0.000006 mm。
- STEP实体数是当前SolidWorks中性文件回读的冻结回归值，不等于装配报告中源组件可见实体数之和。

## v7模式A自动分度工作流

v7不改写任何v6文件。它复制冻结的v6模式A总装，保留10个OEM组件，移除2个v6概念件，并加入12个模块化自制概念件和1个官方Zaber零件。模式B继续使用冻结v6参考。

```powershell
powershell -ExecutionPolicy Bypass -File hardware/cad/import_zaber_xrst120_to_solidworks.ps1
python hardware/cad/generate_polycamera_concept_v7.py
powershell -ExecutionPolicy Bypass -File hardware/cad/import_polycamera_concept_v7_to_solidworks.ps1
powershell -ExecutionPolicy Bypass -File hardware/cad/assemble_polycamera_concept_v7.ps1
powershell -ExecutionPolicy Bypass -File hardware/cad/verify_polycamera_concept_v7_step.ps1
```

`import_zaber_xrst120_to_solidworks.ps1`会在官方STEP缺失时按manifest中的URL下载，并在导入前核对SHA-256。v7还复用四个受许可约束、被Git忽略的v6 OEM零件；新工作站必须先按“v4 SolidWorks工作流”准备这些零件。v7 manifest冻结其本地SHA-256，任一文件缺失或变化都会使生成、装配或STEP验证失败。

权威输入与输出：

- `polycamera_concept_v7_manifest.json`：v6冻结哈希、官方Zaber来源、组件ID和制造边界；
- `polycamera_concept_v7_mode_a.json`：八工位、绝对误差要求和转台堆叠；
- `polycamera_concept_v7_mode_a_assembly.SLDASM/.step`：23组件权威总装；
- `polycamera_concept_v7_mode_a_generation_report.json`、`_assembly_report.json`和`_step_verification.json`：网格、装配和中性文件回读证据；
- `../drawings/polycamera_concept_v7_mode_a_assembly_isometric/front/top.png`：SolidWorks评审图。

当前验证结果：

- 官方`X-RST120AK-DE50` STEP的SHA-256由manifest冻结，本地转换件包含45个实体；
- 总装23组件，源组件共350个实体；转台台面顶面定位误差为0 mm；
- 装配STEP独立回读354个实体、加载错误0，包络`[-358.25,-358.25,-188]..[358.25,358.25,378] mm`，最大包络误差约0.000009 mm；
- 装配报告记录48个概念连接相交且未发现未分类项。该结果不是“零干涉”证明：紧固件仍是穿过未切孔体积的可视代理；
- 自制件没有发布孔系、螺纹、配合、公差、材料、扭矩、布线或加工图，制造状态仍为`concept_not_for_fabrication`。
