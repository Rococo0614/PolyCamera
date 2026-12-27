# 08 复现记录

本目录依赖相邻的 [07 实验](../07_reconstruction/README.md)，包括实现、固定网络和原六件数据。原生环境使用项目根目录的 .venv-speos261，主 Python 运行求交、冻结推理和表面计算。未安装新网络或更换权重。

## 核验当前快照

以下操作读取已有 XMP、推理清单、姿态与分组、已存测点及三维结果。核验脚本会重写派生的汇总和逐点对照 CSV，不更改测量、预测或模型。完整核验后，[记录](scores/verified.json)中模型状态只有一个摘要，渲染器按实际来源分列。三维页可在本机浏览器直接打开。

```powershell
python verify08.py
python paired08.py
node test_viewer.js
```

- 开发六件继承 07 的 raw 与 raw_speos。新增八件的推理清单在 [raw](raw/da.json) 与 [raw_speos](raw_speos/da.json)。后六件的清单在 [confirmation/raw](confirmation/raw/da.json) 与 [confirmation/raw_speos](confirmation/raw_speos/da.json)。专项目录只有 [edge_test/raw_speos](edge_test/raw_speos/da.json)。主计算读取的副本逐项对过哈希。
- 第一轮代码和配置在 [pre_holdout.json](pre_holdout.json) 锁定。第二轮在 [pre_confirmation.json](pre_confirmation.json) 锁定。各组 scores 下的 provenance.json 记录预先保存的第一轮预测、原始候选、网络输出与评分文件摘要。第二轮同条件重算逐图检查保留点、支持区与切平面一致。专项见 [edge_test/before.json](edge_test/before.json) 和 [edge_test/extra_locked.json](edge_test/extra_locked.json)。
- 直接光学作业中，LED001 至 LED010 代表曝光编号，每个曝光有 30 个发光区。原始 selected.csv 的 frame0 和 lamp0 从 0 开始，导出的 decisions.csv 中 frame 和 lamp 从 1 开始。列 cross 是排除当前曝光后的 RGB 轴向预测，z 是原候选轴向深度，range_mm 是原斜距，kept 和 rescued 是最终判定。最后一列仅供评分，符号为预测减真值。
- 第二轮主结果在 [scores/confirmation](scores/confirmation)。sparse 按原测点统计，second_depth 逐图逐区域，second_means 按图等权。matched 中 median_verify 与 rgb_verify 的复核和插值相同。paired 按物体平均两种背景。pair_med 和 pair_p95 是局部深度差的误差，在整幅有效像素上统计，不用于分区结论。

## 从已保存的观测重算

新运行建议在独立实验副本执行，保留本轮锁定的输入。下面列的是运行依赖顺序。已有文件通过一致性检查后可直接从所需阶段继续。运行目录为本文件所在目录。

```powershell
$env:OPENBLAS_NUM_THREADS='1'
$env:OMP_NUM_THREADS='2'
python predict08.py all all
python second_pass.py predict
python score08.py development holdout
python report_tables.py development holdout
python extension_rules.py development holdout confirmation
python extension_score.py development holdout
python confirm_score.py
python matched08.py
python spatial_control.py
python stress08.py development holdout confirmation
python audit_path.py
python -c "from second_pass import setup,MORE; setup(); from audit_path import label_set; [label_set(s) for s in MORE]"
python audit_summary.py development holdout confirmation
python edge_rules.py plate step tiltstep tiltplate jump2
python edge_rules.py
python edge_score.py seen extra
python edge_audit.py
python early_plane.py
python early_score.py
python cloud08.py
python figures08.py
python support_view.py
python edge_display.py
python verify08.py
python paired08.py
node test_viewer.js
```

confirm_score.py 先加载 07 的评价函数，避免同名旧模块引入 02 的评分入口。新的四件平行面专项仅由 edge 系列脚本评价，未添加到主组第二轮。early_plane 为看过数据后追加的探索分支。所有用于规则的输入来自图像、标定和探测器反演值。audit_path、edge_audit、各评分和制图脚本可以访问参考值。

## 从正向仿真重新采集

以下是本机调用顺序，供**新建空白实验副本**复现。需保留相邻的 07 和项目依赖。已有数据下不需要执行。首次八件需先完成推理清单，再生成后六件和专项四件的工作副本，以保持三个批次独立。新增台阶用共边闭合的实体网格。所有新样件在采样时检查三角形朝向、边的双重关联和网格闭合。

```powershell
python new_scenes.py emit
python new_scenes.py passive
../../.venv-speos261/Scripts/python.exe solve08.py direct
../../.venv-speos261/Scripts/python.exe solve08.py spectral
python prepare08.py receive spectral passive
python second_pass.py emit
python second_pass.py passive
../../.venv-speos261/Scripts/python.exe second_pass.py speos
python second_pass.py decode
python edge_scenes.py emit
../../.venv-speos261/Scripts/python.exe solve08.py direct lowrise highrise rotated flatcheck
../../.venv-speos261/Scripts/python.exe solve08.py spectral lowrise highrise rotated flatcheck
python edge_scenes.py decode
```

在原生求解环境内，PySpeos 0.10.0 以独立本地服务运行。保留了直接仿真发射文件、接收光线、Entrance.xmp、FrontCheck.html，以及光谱求解目录、Radiance.xmp、求解报告与运行日志。求解重跑可能存在采样差异，旧哈希只用于核验当前快照。
