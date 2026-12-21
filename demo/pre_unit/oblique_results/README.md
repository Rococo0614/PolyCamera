# 斜视重建版：实验数据与复现

[报告正文](../开题报告_v3_斜视重建版.md) · [Word](../开题报告_v3_斜视重建版.docx) · [PDF](../开题报告_v3_斜视重建版.pdf) · [导出记录](validation.json)

## 对应关系

| 第三章提出的问题 | 第四章证据 | 本次运行与计数 |
|---|---|---|
| 斜视工位能否容纳目标 | 图4-2、表4-2、[输入清单](optical_inputs.json) | 在两个中心视场各作57次射线检查；共生成723个原生光场，684个基础场、24个额外偏振场和15次独立复算 |
| 固定照明下，改变采样、特征或损失有何作用 | 表4-5、4-10、4-11、4-14、[统计](fixed.json)、[逐件结果](fixed.csv) | 33配置×3种子＝99次。全部重载，开发、留出和展示件逐项复核；强度、门控、角度、几何、联合损失逐个比较 |
| 普通光与偏振光、普通相机与DoFP | 表4-7、4-8、[每步16帧](matrix16.json)、[逐件结果](matrix16.csv) | 14个单帧和3个静态四帧模型各3种子，51次。16帧组与原低分辨率试验按种子、按帧数匹配抽样计划 |
| 帧数比较是否受样本数影响 | [每步4帧](matrix.json)、[逐件结果](matrix.csv)、[等工件数](equal_objects.json) | 另51次及12次。后者每步抽相同4件，单帧各取一幅，四帧各取四幅，额外读帧成本单计 |
| 所加条件是否独立 | 图4-6、表4-9、[线偏振传输](mueller.json)、[光度立体](photometric.json) | 3个展示件×4灯位；另对12件用4个普通灯位作单色近似的光度立体诊断 |
| 单帧法向与主干规模 | 图4-9、表4-12、[公开数据](public_full.json)、[公开数据时延](public_timing.json)、[斜视时延](timing.json) | 6个配置×3种子＝18次，全部重载并逐图复核2,007幅开发图。SfPUEL和本地工件分别训练、评价和计时 |
| 高度与法向能否互相修正 | 图4-12、4-13、表4-15、[积分结果](integration.json) | 12件×3种子×3种方法。相同初始深度，积分不使用测试深度锚 |
| 可插拔输出与特征迁移 | 图4-14、表4-16、[场景分数](transfer.json) | 2任务×3特征×3种子＝18次。三个对照均有相同的低层强度跳连，比较冻结几何特征、方向输入置零和几何适配层未经训练 |

正文合计 **249次训练**，计数为99＋51＋51＋12＋18＋18。早期[小子集试跑](public_sub.json)另外18次，仅用于管线验证；[域外三件诊断](cross_domain_probe.json)没有重新训练，不属于公开开发集精度。此前报告中的顶视预测、低采样点云及外部论文误差未并入此次均值。

## 可复现边界

- Windows端按[配置](../../../polar_representation/configs/oblique_lucid.json)进行Mitsuba光谱偏振追迹。沿用先导版的57件几何划分；原生2448×2048为模拟传感器，612×512为重建网格。面积降采样在生成马赛克前完成。主工位极角和方位角均为45°，光心到中心350 mm，视场宽180 mm。23 mm镜头是机械选型参考，未把扩展视场视为其实际镜头标定。等效面光源距中心290 mm，未使用实测灯具、镜头响应、噪声或完整框架遮挡。Speos既有装配初筛仅提供改动依据，本次视场、光场、点云与法向结果由新斜视模型计算。工位B未做实机采集。
- 仅法向的 `N` 与联合的 `J` 表示不同训练目标。`normal_deg` 是法向平均夹角，`height_mm` 是工位高度MAE，`mae_drop4_mm` 为3×3邻域参考高度极差超过4 mm的区域误差；`axial_mm` 是轴向深度MAE，`point_mm` 是同名射线上的平均点间距离。`rim_mm` 仅杯口，`rise_mm` 仅踏面高差。辅助法向关闭后不报告相应角误差。`oracle_outline` 只作为特权输入上界诊断，不能当作可部署模型。`qu_shuffled` 循环平移方向输入。`null` 在量化与交错采样前置零S1、S2。`bayer_J` 为该反事实阵列强度，**不是**旧通用阵列的逐像元Bayer重排。新阵列改变了同色位置，因此旧重排对照由采样前置零与独立Bayer梯度组替代。
- 模型用种子601、602、603。仿真对象每类4件，复用旧工件集合；基础矩阵按灯位和功率平均、两个偏振轴等权、普通与偏振各半。四帧组每帧一个不同灯位，均为普通光或两种交替轴顺序。配对区间以工件为单位分层自助10,000次，不把训练种子或灯态视为新工件。多个比较属探索性分析。表4-6中未加总公开集，表4-12为独立数据源。注意力指逐位置、逐通道的sigmoid残差门控，无多头自注意力。几何损失的连续域选择只在训练时使用真值；所有模型均未用参考深度拟合测试尺度。
- [SfPUEL](https://huggingface.co/datasets/Youwei2768/SfPUEL-training)采用固定ZIP（41,099,532,434字节，SHA-256 `938c16c962cb581ec67ab904e7dd8ee9149f49428be9645d54ff4de2f453141d`，见[发布记录](../../../polar_representation/evidence/sfpuel_training_release_metadata_v1.json)）。训练池17,970幅，开发集2,007幅，来源组互斥。以3,000步×每步4次有放回裁剪训练，不表示每轮遍历所有图像。鞋02278、茶壶01882、海星00877沿用预选样例，数字按发布掩膜，未用公开real1/sync测试集调参。跨域检查未统一两个来源的内参、辐射编码与法向参考系，仅为直接使用的失败诊断。不同任务与不同配置间的精度、参数和时延不能拼成同一条性能记录。
- [UMPD V1](https://doi.org/10.57760/sciencedb.019z3)，赵宇博、占杰、于涛，Science Data Bank，2026，CC BY 4.0。按原有划分从发布方重新取得94幅单色RAW（训练74、验证20），核对尺寸、位深、极值及均值；不读测试图。按原标称检偏顺序解码并以等权四向均值作为亮度，显示时水下图像统一转180°。验证集为4个场景的16幅退化图和4幅清晰图。表内退化图按场景平均，清晰保真另列JSON。SSIM使用11×11均匀滑窗，PSNR峰值1。
- Cityscapes原始RGB与透射率包来自未挂载的离线数据盘，当前没有相应授权数据文件。图4-14上行为新斜视工件的受控合成雾实验：普通光DoFP取清晰参照，针孔射线距离以米计，消光系数0、1、2、3 /m，空气光总强度0.30、水平线偏振度0.08。公开水下与合成雾分别训练，不是同一组权重直接零样本复原。旧Cityscapes的去雾评测、Speos完整工程再求解、旧架构蒸馏与物理消融的逐版本复刻不在上述249次内。

## 复现顺序

从仓库根目录运行。先准备先导版 `cache/dofp_geometry/index.json`、`cache/dofp_mit_b0` 和 `cache/dofp_capacity_b2`，WSL虚拟环境与第一版一致。光场、特征和数据集占用较大；建议新缓存盘留出至少200 GB。已有同名实验时，请先保护快照并使用独立工作目录。模型一律使用记录的预训练权重，不信任未核验文件。

```powershell
& { $env:PYTHONPATH='C:\Users\Jru06\AppData\Local\Temp\opencode\dofp-optics'; python -B -X utf8 hardware/simulation/export_oblique_lucid.py }
python -B -X utf8 polar_representation/scripts/fetch_umpd_pairs.py
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/fetch_sfpuel_verified.py
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/run_oblique.py
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/verify_oblique_inference.py
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/verify_oblique_inference.py --timing
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/oblique_matrix.py --pack
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/oblique_matrix.py
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/oblique_budget16.py
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/oblique_equal_objects.py
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/oblique_restore.py
python -B -X utf8 polar_representation/scripts/sfpuel_replay_subset.py
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/oblique_public.py
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/sfpuel_same_models.py --full
wsl.exe --exec cache/wsl_dofp/bin/python -B polar_representation/scripts/time_sfpuel_pair.py
python -B -X utf8 demo/pre_unit/oblique_evidence.py archive fixed lights budget16 equal transfer timing
python -B -X utf8 demo/pre_unit/oblique_optics.py ps mueller geometry
python -B -X utf8 demo/pre_unit/oblique_figures.py design inputs optical effects field_analysis losses full speed points profiles restore
python -B -X utf8 demo/pre_unit/oblique_evidence.py public_audit
python -B -X utf8 demo/pre_unit/oblique_report.py --build --render
```

原始训练包、原生阵列、权重及缓存特征仅保存在忽略的 `cache/`。本文的图4-1、图4-2为机械与器件图，来源见[原图说明](../images/opening_v3/SOURCES.md)与[正放重绘程序](../brief_figures.py)。图4-3至图4-14均取自本轮实验。`oblique_report.py` 无参数时只检查已导出的文件及证据；`--build` 用可编辑正文重建Word和PDF，不自动修改文字中的数值。
