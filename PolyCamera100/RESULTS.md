# 透明球 100 灯原生运行记录

[完整实验报告](../RESULTS.md) · [逐灯状态及误差](results/arc_20261225_232010/per_lamp.csv) · [首次单峰点云](results/arc_20261225_232010/blind/points.ply) · [含补测点云](results/arc_20261225_232010/combined/points.ply)

首次成像 95 灯有信号，其中 93 灯单峰。互易偏振验证得到 93 点，另外 4 灯通过补测新增。首次或复查出现多峰的 49、50、56 灯均未入云。原始定向偏振组的测距 P95 为 21.576 mm，配对互易仿真首次 P95 为 0.0347 mm。后一个数值依赖额外的理想偏振求解。

## 检查存档

在本目录执行以下 PowerShell 命令。默认 Python 含 NumPy、SciPy 和 Matplotlib，求解用项目原有虚拟环境。离线复核不需要启动 Speos。先把原始图重新寻峰到新目录，再用原版恢复脚本生成独立点云。

```powershell
$r = 'results/arc_20261225_232010'
$py = '..\.venv-speos261\Scripts\python.exe'
$v = 'results/check_' + (Get-Date -Format yyyyMMdd_HHmmss)
python native.py inverse/results/20261225_232603_354043 "$v/scan"
python native.py inverse/results/20261225_233439_485035 "$v/retry"
& $py recover.py --csv "$r/combined/measurements.csv" --out "$v/recovered"
```

[native.py](native.py) 按本地 XMP v10.3 块目录提取观测，只适配本轮三波段或四 Stokes 图层布局。[score_native.py](score_native.py) 按原生输出目录对齐，先生成各组观测和点云，再读参考表评分。[figures_native.py](figures_native.py) 重绘两张图。[audit_run.py](audit_run.py) 针对本次固定时间戳，校验网格、场景、文件及两份点云。以下命令会更新存档内的派生文件，不重跑原生作业。

```powershell
python score_native.py $r --retry
python figures_native.py $r
python audit_run.py
```

## 重跑原生实验

使用新目录，先用第 55 灯复核，再运行批次。在 Windows 主机上执行。每次 `--launch` 单独启停本次实例。下列命令覆盖主组，额外控制条件见 [settings.json](results/arc_20261225_232010/settings.json)。成像脚本会打印新生成的路径，下面从本次命令输出中捕获该路径。光线抽样会有随机波动。

```powershell
$py = '..\.venv-speos261\Scripts\python.exe'
$out = 'results/new_' + (Get-Date -Format yyyyMMdd_HHmmss)
New-Item -ItemType Directory -Path $out
Copy-Item arc100.csv $out
& $py speos/targeted.py verify --all
& $py inverse/image_scan.py --check
& $py speos/targeted.py run --ids 55 --launch --version 261 --out "$out/direct55"
& $py inverse/image_scan.py --first 55 --passes 16 --launch --version 261
& $py speos/targeted.py run --all --launch --version 261 --out "$out/direct100"
& $py speos/paired.py --levels 8 --launch --version 261 --out "$out/paired100"
& $py -u inverse/image_scan.py --first 1 --last 100 --crop --gpu --passes 128 --launch --version 261 | Tee-Object "$out/gpu100.log"
$images = ((Select-String -Path "$out/gpu100.log" -Pattern '^Writing to ').Line -replace '^Writing to ', '')
python native.py $images "$out/scan"
& $py speos/reciprocal.py --scan "$out/scan" --launch --version 261 --out "$out/reverse"
```

重测应根据新扫描中缺失或歧义的灯号，加上 1、55、100 三盏对照灯生成新的列表。本次实际使用 `--ids 1 6 11 25 49 50 55 56 92 100 --levels 8 --passes 1024 --crop --gpu`。互易复查同样使用 8 级。配对定向额外对照使用 `speos/paired.py --ids 1 55 100 --levels 7` 和 `--ids 1 55 100 --levels 8 --random-state`，空气对照使用 [check_beam.py](speos/check_beam.py)。每次为 `--out` 选用不同子目录。保留各次原始 XMP 和接收光线。

## 目录含义

| 相对运行目录 | 用途 |
|---|---|
| `scan`、`retry` | 首轮及复查的全帧统计、全部候选 |
| `direct100`、`paired100` | 定向原始和配对原生数据，含各灯 HTML、XMP、RAY 和组内 Stokes 表 |
| `reverse`、`reverse_retry` | 从观测像素反向发射的原生数据，含输入、质心与积分 Stokes |
| `blind`、`combined` | 首轮及含补测的互易结果，均含 measurements.csv、points.csv、points.ply |
| `original`、`paired` | 同一批首轮单峰像素与定向偏振组合 |
| `original_rays`、`paired_rays` | 仅使用定向 Direct 的方向与偏振，已知路径对照 |
| `rpc`、`*.log` | 服务日志和执行记录，含初次错误、主动切换 CPU 到 GPU 的记录 |

每灯的 `status` 始终是首轮状态。`retry_status` 记录重测，`final_status` 为合并判定。`source` 记录采用的曝光，`valid` 只标记是否有合并互易点。定向对照列可以有值而最终坐标为空。参考计算始终留在 [reference](reference/)。
