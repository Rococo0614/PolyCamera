# Speos Direct 单灯前表面复核

适合先看 55 号灯的前表面反射方向与偏振度是否符合解析解。100 个灯按 `arc100.csv` 逐灯切换。仿真脚本在相机入口放一块 2 × 2 mm 的接收面，记录带偏振的入射光线。XMP 的坐标对应入口面上的位置，光线方向投到虚拟针孔像面才得到图像坐标。

**验证状态**  已用 PySpeos 0.10.0 生成并回读全部 100 个二进制输入文件。已用离线客户端检查几何、材料、传感器与仿真属性赋值。当前机器没有 SpeosRPC，本机启动 55 号灯时在查找服务器阶段停止。尚无 Speos 原生求解结果，尚未实测 Windows 下的服务连接、导出、数值误差与批处理。

**连接方式**　运行或导出默认连接已启动的本机 SpeosRPC 服务，默认端口 50098。自定义端口用 `--attach --port 53123`。需要脚本新开一个独立服务才加 `--launch`，或传入 `--rpc` 或 `--version`。Windows 和 WSL 入口见根目录 README.md。

## 1　运行

在解压后的项目根目录执行，建议使用 Python 3.11 或 3.12 的独立环境。安装 PySpeos 客户端不包含 SpeosRPC 或求解器许可。运行和导出需要可用的本机 SpeosRPC，建议先试装有 Speos 2026 R1 SP1 或更新版的工作站。

```powershell
python -m pip install ansys-speos-core==0.10.0
python speos/targeted.py verify
python speos/targeted.py run --ids 55 --out check55
python speos/targeted.py run --ids 55 --levels 8 --out check55_fine
python speos/targeted.py run --all --out batch100
```

脚本默认读取项目中的 `arc100.csv` 与 `speos/rays`。每个灯会使用独立的 LEDxxx 结果子目录，重跑时请指定新的 `--out`。可以追加 `--version 261` 指定 2026 R1，或用 `--rpc` 加本机 SpeosRPC 程序的完整路径。仅导出原生求解文件可将 run 换成 export，当前版本的客户端会调用本机服务生成 `.speos` 文件。输出的 XMP、含偏振的光线文件和日志以实际版本返回内容为准。若只收到 XMP，请在 Speos 中确认接收面上的光线导出设置。

**偏振分层**  默认请求 Radiometric 传感器的 Polarization 分层和带偏振光线导出。官方说明中，偏振分层需要 Speos Premium 或更高许可。若工作站不支持，请在 run 或 export 后追加 `--no-layers` 并换一个输出目录，改用光线导出。若也无法导出带偏振光线，普通强度图无法算出 DoLP。

在 Virtual Photometric Lab 中核对 XMP 的 S0、S1、S2、S3 四个图层。对同一入口区域，按等面积像素分别求和得到 I、Q、U、V，再算 `DoLP = hypot(Q,U)/I`，不要先逐像素求偏振度再平均。S3 表征圆偏振，不能混入线偏振度。传感器坐标的 Y 轴与图像上方相反，比较 AoLP 前应核对软件的角度约定与坐标系。

## 2　用桌面界面复现

1. 导入根目录的 `sphere.step`，核对球心 (0,0,40) mm、半径 40 mm。整个实体体材料选 Optic，折射率 1.49，吸收为 0。外表面选 Optical Polished，外部介质为空气。关闭色散。
2. 新建一个 Ray File Source，加载 `speos/rays/LED055.ray`，保留文件光谱及通量。光线起点已写成世界坐标，坐标系使用世界原点、单位旋转。无需再按灯位平移。每次切换文件，只保留一个源。
3. 在 (175,175,287.4873734) mm 放置平面 Irradiance Sensor，辐射模式，X、Y 范围均为 ±1 mm，采样均为 32。局部 X、Y、Z 轴依次为 (−0.707107,0.707107,0)、(0.5,0.5,−0.707107)、(−0.5,−0.5,−0.707107)。接收从球体射向相机的光线。检查软件的接收侧，GUI 的积分方向箭头可能与 RPC 的约定相反。选择 Layer → Polarization（许可支持时）。在**传感器**上选择 Ray File → SPEOS with polarization。
4. 建立 CPU Direct Simulation，选中球、光源和传感器，设置 8,192 条光线，最大交互次数 12。对球面使用细网格与平滑法向，先比较两档网格。PySpeos 脚本用解析球面顶点法向，7 级细分含 131,072 个三角形，面平面最大弓高上界约 0.00245 mm。8 级为 524,288 个三角形。若收不到光，先检查网格法向插值、坐标系、单位和接收侧。
5. 用 Ray File Editor 打开接收面输出的带偏振光线，导出 14 列的 Speos 文本格式，首行为条数。不要误用 LED 的发射文件。假设导出为世界坐标，可执行下条命令。若导出为第 3 步的传感器坐标，改用 `--frame sensor`。

```powershell
python speos/polar.py detector55.txt --id 55 --frame world
```

程序检查起点是否在入口面内，根据逐光线偏振椭圆恢复归一化线性 Stokes 分量，按能量求和后算 DoLP、AoLP 与按方向投影的亮斑中心。X 向右，Y 向上，AoLP 从 X 向 Y 度量。图像 v 轴向下，左上像素中心为 (0,0)，虚拟焦距 4760 px。55 号灯前表面的**解析参考**为 (1424.184,805.499) px、DoLP 0.476902。对比不同网格和光线数的结果，注意有限口径和偏振蒙特卡洛方差，并记录实际接收的有效光线数。偏振转换已用合成数据测试，原生输出格式仍需在工作站确认。

## 3　怎样解释这批光线

- 输入是 100 个非偏振、550 nm 的点源，每个文件 8192 条等权光线。默认在已知球面前反射解周围按立体角均匀采样，半锥角为 0.04 mrad。锥内通量归一到 1 W，只比较传播方向和偏振比。这个锥束明确使用球面真值，无法验证盲测高光发现率、各条光路相对能量、绝对亮度或全场多径。
- `rays/input_checks.csv` 是独立几何校验。假设每条光线均在理想球外表面反射，全部 819200 条都能穿过接收面。真实介质只反射部分入射能量。这里的几何条数不能当成求解器接收条数或重建成功率。
- 增加单灯采样或改用新的灯位时，先生成匹配的新文件，再在 run 中指定相同的 `--folder` 和 `--lights`。若希望对球面全立体角均匀发射，可以在 make 和 run 中都加 `--mode wide`，同时选择新目录。完整球面模式不会瞄准前反射点，但小入口面命中概率极低，少量光线时极易产生空结果。
- 当前实现通过逐灯独立运行避免灯号混淆。若要检验前后高光在真实图像中的分离度，请使用全场成像或反向仿真另行验证。

```powershell
python speos/targeted.py make --ids 55 --count 131072 --folder denser --lights arc100.csv
python speos/targeted.py run --ids 55 --folder denser --lights arc100.csv --out check55_dense
```

## 官方接口说明

[偏振测量与许可](https://optics.synopsys.com/hc/en-us/articles/51203148914835-Getting-started-with-polarization) · [PySpeos 与 SpeosRPC](https://speos.docs.pyansys.com/version/stable/overview/index.html) · [光线文件生成](https://speos.docs.pyansys.com/version/stable/examples/core/file-formats.html) · [SensorIrradiance 及积分方向](https://speos.docs.pyansys.com/version/stable/api/ansys/speos/core/sensor/SensorIrradiance.html) · [偏振椭圆与 14 列光线格式](https://ansyshelp.ansys.com/public/Views/Secured/corp/v252/en/Optis_UG_LAB/Optis/UG_Lab/contents_of_ray_files.html)
