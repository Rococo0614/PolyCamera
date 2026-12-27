# 在 Speos 里逐灯检查成像

此实验验证高光出现的位置、大小、可见性及是否有邻近光斑。逆向追迹中，数学点源与完美镜面组成的路径很难被相机随机射线击中。脚本把每个灯位替换为一个朝向球心、直径 1 mm 的均匀朗伯发光圆片，每次只保留一盏灯，扫描中球和相机保持固定。光源为非偏振单色光，550 nm、每灯 1 W。功率为归一化设定。

**这里的 Spectral Radiance 图是辐亮度结果。** PySpeos 0.10.0 的 Radiance 图层未提供 Stokes 分层，不能根据一张图求 DoLP 或深度。偏振回归请用包内的 Direct 路线。两种计算的发射立体角和探测方式不同，不能直接比绝对亮度。

**连接方式**　运行或导出默认连接已启动的本机 SpeosRPC 服务，默认端口 50098。自定义端口用 `--attach --port 53123`。需要脚本新开一个独立服务才加 `--launch`，或传入 `--rpc` 或 `--version`。Windows 和 WSL 入口见根目录 README.md。

## Windows 运行

本机需要有许可证的 Speos 和 SpeosRPC。安装桌面程序后可在 Ansys 安装目录下检查 `Optical Products\SPEOS_RPC\SpeosRPC_Server.exe`。本地启动器对 2025 R1、R2 分别需要至少 SP4，2026 R1 起支持相应连接方式。脚本默认连接已有的本机服务，创建单独场景。请保留 `speos/targeted.py` 和根目录的灯位表。

从解压根目录执行，先看 55 号灯，再做收敛检查。

```powershell
python -m pip install ansys-speos-core==0.10.0
python inverse/image_scan.py --check
python inverse/image_scan.py --first 55 --passes 16
python inverse/image_scan.py --first 55 --passes 128 --levels 8 --crop
```

- 默认读取 `arc100.csv`。对照组用 `--lights panel14.csv`、`--lights lights.csv` 或 `--lights panel45.csv`。可用 `--version 261` 选 2026 R1，或用 `--rpc-path` 指定本机可信的 SpeosRPC 可执行文件。
- `--check` 仅用 NumPy 验证灯位、圆片朝向、视场。加 `--export` 可借助实际服务只导出每灯的 .speos 求解文件。旧版重新打开时需核对停止条件。
- `--crop` 截取中心 1184 × 1184，像元间距不变，仍含球的完整轮廓。换回原图坐标时横向加 632、纵向加 432。球网格默认 7 级，使用解析顶点法线。用 8 级检查三角化误差。
- 全部 100 帧可用 `python inverse/image_scan.py --first 1 --last 100 --passes 128 --crop`。先确认单灯出现稳定高光再批量计算。结果按时间和灯号保存在 `inverse/results`，每组保留灯表和参数。XMP 文件大小取决于版本和设置，全组需预留数 GB。
- 在 Virtual Photometric Lab 中检查 550 nm 层。默认弧形布局第 55 灯，按左上角像素中心为 (0,0)、向右向下计，理想点源前反射的独立几何预测约 (1424.18, 805.50) px。第 45 灯约 (989.67, 841.50) px。先检查显示方向与原点。测量时在全图检测所有局部峰，保留未判定结果，避免只在预测位置找峰。
- 若全黑，核对光源面发射方向、坐标、波长和结果显示范围。可改用 `--diameter 2` 并增加 passes 作诊断。对 0.5、1、2 mm 分别检查质心变化，缩小光源时提高采样。无第二个峰也可能因为采样不足。

## 无 RPC 时在桌面版复现单灯

1. 以 mm 导入包内 `sphere.step`。检查球心 (0,0,40)，半径 40。给实体指定 Optic 体材料，折射率 1.49，吸收 0，表面 Optical Polished。环境为空气，无桌面、其他灯或背景。
2. 依照灯位表建立发光圆片。第 55 灯中心为 (−131.411773,104.148874,276.609294)，发光面单位法线为 (0.453144,−0.359134,−0.815894)。建 Surface Source，用上面的圆片、波长和通量，均匀出射度、Lambertian 配光。圆片本身设为吸收体。
3. 建立 Radiance Sensor，选 Frame 和 Spectral。观察点为 (175,175,287.487374)，虚拟像框中心为 (87.5,87.5,163.743687)，框与观察点距离 175。框 X 轴为 (−0.70710678,0.70710678,0)，Y 轴为 (−0.5,−0.5,0.70710678)，Z 指向观察点。X 范围 ±45，Y 范围 ±37.64705882，采样 2448 × 2048，波长 540–560 nm，采样 3。像框放在空气中，避免与球相交。它在球心平面覆盖宽度 180 mm。
4. 新建 Inverse Simulation，使用 Monte Carlo，勾选 Splitting，关闭色散和 Fast Transmission Gathering。选择球、发光圆片、该光源和传感器，最大相交次数 12，几何距离容差 0.0001 mm。先用 CPU 跑 16 passes。分裂仅作用于第一次交互，后续弱光路仍需增加采样检查收敛。

## 核对范围与依据

已对四组灯位做几何检查，利用 PySpeos 0.10.0 的本地对象及消息模板检查源、传感器和反向仿真设置。当前工作区没有 Speos 求解服务，因此未测试连接、导出、求解或 XMP 输出。上述位置属于解析预测。

- [Ansys 本地启动器与版本条件](https://speos.docs.pyansys.com/version/stable/api/ansys/speos/core/launcher/index.html)
- [PySpeos 面光源示例](https://speos.docs.pyansys.com/version/stable/examples/core/source.html)
- [PySpeos 辐亮度传感器及逆向仿真示例](https://speos.docs.pyansys.com/version/stable/examples/core/texture.html)
- [Speos 辐亮度传感器 Frame 设置](https://ansyshelp.ansys.com/public/Views/Secured/corp/v242/en/Optis_UG_ASP/Optis/UG_ASP/T_UG_ASP_sensor_radiance_creating_frame.html)
- [Speos Monte Carlo 与首次交互分裂](https://ansyshelp.ansys.com/public/Views/Secured/corp/v2612/en/Optis_UG_SPE/Optis/UG_SPE/R_UG_SPE_simulation_inverse_mc_options_section_simulation_inverse.html)
