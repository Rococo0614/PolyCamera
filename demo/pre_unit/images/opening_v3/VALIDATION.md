# v3 完整版最终验收记录

验收日期：2026-12-17。报告工作树为 `/tmp/bluecode/PolyCamera-report-v3`，分支为
`report/v3-literature-visuals-20261215`。最终产物位于
`demo/pre_unit/开题报告_v3_完整版.{md,docx,pdf}`。

## 文档与排版

| 检查项 | 最终结果 |
|---|---|
| PDF 实际总页数 | 51 页，A4 |
| 正文起始与页码 | PDF 第 4 页开始，正文 48 页；封面、目录和正文分别使用十进制、罗马、十进制页码 |
| 图表数量 | 37 图＋42 表＝79；复合图按一个图号计数 |
| 图表数／PDF 总页数 | 79／51＝1.549020，满足 1.5 至 1.75 的密度要求 |
| 原封面 | 文字、表格结构及空段落边界逐块核验通过 |
| 第一章 | 由 `opening_report_v3_chapter1.md` 维护；5 组源引用映射及三个研究方向顺序核验通过 |
| 参考文献 | 53 条，首次引用顺序与编号核验通过 |
| 自动目录 | 53 个条目及实际目标页核验通过 |
| PDF 图表标题 | 79 个完整标题核验通过；每个标题完整位于单页 |
| Word 公式 | 67 个原生 OMML 公式，其中 10 个独立显示公式；构建时核验结构、顺序及后端等价字形 |
| Word 表格 | 42 表均为三线表、重复表头且所有行设置为不跨页拆分 |
| 嵌入图片 | 37 个图片关系均指向实际存在的包内图片；无重复关系 ID 或空图片对象 |
| 视觉检查 | 全 51 页对应的 5 张联系图检查完成；两处章末短尾页调整后复查，未见关键图表丢失、截断或异常孤页 |

三线表使用顶线／底线 `w:sz=12`、表头底线 `w:sz=6`，无左右边线、内部横线或内部竖线。
LibreOffice 保存后先核验等价单元格边框，再规范回表级三线表；封面空段落仅在精确匹配的保存边界下恢复。
目录经实际 DOCX 保存／重载收敛，最后从稳定重载文档导出 PDF。本轮在第 2 次重载时稳定。
默认十进制页码格式按 OOXML 语义核验，目录罗马页码保持显式设置。

Pandoc 与模板 footer 曾共用首图的关系 ID，导致 Writer 保存后图片对象变空。
构建器现于 Pandoc 转换后定向修复图片／模板关系冲突，并在发布验收中逐一核验全部 37 个嵌入图片关系。
封面、三线表、公式、目录和图片断言均保留。

## 证据核验

12 个论文原图来源、3 个补充证据文件、18 个硬件来源文件、生成输入及支持文件的 SHA-256
均与 `manifest.json` 一致。19 个保存数值表核验通过。
本轮可访问 `/mnt/ssd/polycamera_offline`，19 个历史定性 checkpoint 的实体 SHA-256 全部通过，延期数为 0。
实体哈希核验不构成重新推理或对整合后训练源码的复验。

历史实现和证据按提交 `ee664daf088ec3efd173bc2a40661e63f96d3aa5` 的 Git blob 独立核验，
整合后汇总的历史结果内容不变，`current_code_revalidated=false` 继续保留。
24-run 相对任务监督的差值为：质量选择 checkpoint 的几何 MAE `+6.329645°`、散射 PSNR
`−0.428178 dB`；固定最终预算为 `+6.432940°`、`−0.426369 dB`。报告保留这些负结果。

### 最新紧凑法向证据

- 三份报告专用冻结 JSON 的 SHA-256、6 模式×3 seeds 的 18 个正式 run 数值及配对差值核验通过；
  seeds 为 `20261206, 20261207, 20261208`，各 3000 步。
- 当前路径为 **legacy C5_qu MiT-B0＋原 64 宽法向头＋不门控局部 Q/U 细化**。
  `19.431524°`、`5,089,819` 参数与 `3.8713 ms` 对应同一路径。
- 基线 MAE 为 `19.518040°`；Q/U 细化配对改善 `0.086516° ± 0.004445°`，
  相对同容量 RGB 细化改善 `0.084213° ± 0.004577°`。± 为三个配对 seed 差值的 sample SD；
  3/3 改善仅描述重复性。
- 质量来自完整 synthetic development：512² 逐图计算、numeric-source 组内平均、组等权聚合，
  且该集已用于 checkpoint 选择。公开 real1／sync 已被历史查看，只作能力诊断。
- 参数包含冻结 backbone；共同校准 sidecar 另计，含 sidecar 为 `5,091,740`。
  adapter 的可训练容量不等于完整部署容量。
- 54 个交错测速 block 与质量 checkpoint 绑定核验通过。RTX5090 D v2、batch 1、BF16／FP32
  单位法向同步 host-wall：基线 `3.6180 ms`，Q/U 细化 `3.8713 ms`，增加
  `0.2533 ms／7.0018%`；不包含 I/O、教师及投影器。
- DeepSfP 官方结构容量 `10,932,171`、DSINE v02 官方 checkpoint 容量 `72,564,759`
  的 CPU 审计证据已纳入，分别为当前法向路径的 `2.15×／14.26×`。具体 revision 和哈希见
  `external_normal_baselines_v1.json`；DeepSfP 官方权重尚未取得。
  外部论文 MAE 属于各自数据／mask／聚合协议，统一 development 质量和同硬件时延仍待执行。
- L0 被动环境光、L1 受控非偏振入射、L2 同源几何受控偏振入射为拟执行配对方案；
  L1／L2 匹配光谱、辐射预算、曝光及观测次数，并标定入射 Stokes 和透过率。
  K=1 是一次照明状态捕获，四分析器不是四照明状态。10° 为研究目标，尚差
  `9.431524°／48.54%`；法向改善仍需新独立 test 和真实尺度三维评价。

## 构建、环境与工作区保护

本轮执行 `make_opening_report_v3.py --assemble-only --refresh-hardware`、配对
`build_opening_report.py` 及 `verify_opening_report_v3.py --artifacts --render --record`。
报告构建未训练或重放模型推理。软件结果、合成诊断、CAD／视频帧概念与拟执行实机、冻结迁移、
Speos 验证按各自证据边界标注。

- Linux；Python 3.10.22，解释器 `/mnt/ssd/polycamera_offline/envs/polrep/bin/python`；
- Pandoc 2.9.2.1；LibreOffice 7.3.7.2；Poppler 22.02.0；
- `PYTHONDONTWRITEBYTECODE=1`、`CUDA_VISIBLE_DEVICES=""`、`HF_HUB_OFFLINE=1`、
  `TRANSFORMERS_OFFLINE=1`、`OMP_NUM_THREADS=1`；
- 临时目录为 `/tmp/bluecode`；Microsoft YaHei 在本机回退到 Noto Sans CJK SC。

机器结果为 `/tmp/bluecode/pre_unit_v3_checks.json`，联系图为
`/tmp/bluecode/pre-unit-v3-contact-{1..5}.png`。临时目录残留旧版页图，实际页数以最终 PDF 核验为准。
最终二进制验收及受保护报告输入哈希记录于 `manifest.json`。
原 v3、reference 和既有 v2 输入与提交 `1aa6895e861a30096cfb92c9b04bd4a8c5171279` 一致；
独立工作区审计核验 46 个 main 用户文件、7 个受保护报告输入，main status 保持一致。

## 最终产物 SHA-256

- DOCX（11,467,953 bytes）：`53c4173a96285d5470bcc01250511197d5adf5d37afb5f997493e48049b11fa9`
- PDF（5,187,294 bytes）：`b395dadc38873a598a3c8c5c799592b9d3aeedcbdbba170023958ec5362feda1`
