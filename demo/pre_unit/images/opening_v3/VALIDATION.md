# v3 完整版最终验收记录

验收日期：2026-12-15。产物位于 `demo/pre_unit/开题报告_v3_完整版.docx` 与 `demo/pre_unit/开题报告_v3_完整版.pdf`。

## 文档与排版

| 检查项 | 最终结果 |
|---|---|
| PDF 实际总页数 | 44 页，A4 |
| 正文起始与页码 | PDF 第 4 页开始，正文 41 页；封面、目录和正文分别使用十进制、罗马、十进制页码 |
| 图表数量 | 33 图＋34 表＝67；复合图按一个图号计数 |
| 图表数／PDF 总页数 | 67／44＝1.5227，满足不高于 1.75 的密度上限 |
| 原封面 | 文字与表格内容逐块核验通过 |
| 第一章 | 由 `opening_report_v3_chapter1.md` 维护；5 组源引用映射及三个研究方向顺序核验通过 |
| 参考文献 | 53 条，首次引用顺序与编号核验通过 |
| 自动目录 | 49 个条目及实际目标页核验通过 |
| PDF 图表标题 | 67 个完整标题核验通过；每个标题完整位于单页 |
| Word 公式 | 63 个原生公式，其中 9 个独立显示公式；4 式仅含 Word 后端规范化字形 |
| Word 表格 | 34 表均为三线表、重复表头且所有行设置为不跨页拆分 |
| 视觉检查 | 全 44 页、4 张联系图检查完成；论文原图、公式、结果图、硬件图和章末内容均无截断或孤页 |

三线表使用顶线／底线 `w:sz=12`、表头底线 `w:sz=6`，无左右边线、内部横线或内部竖线。Word 往返后省略的默认十进制页码格式按 OOXML 语义规范化核验；目录罗马页码保持显式设置。

## 证据核验

12 个论文原图来源、3 个补充证据文件、18 个硬件来源文件、生成输入及支持文件的 SHA-256 均与 `manifest.json` 一致。历史实现和证据按提交 `ee664daf088ec3efd173bc2a40661e63f96d3aa5` 的 Git blob 独立核验，整合后汇总的历史结果内容不变；13 个保存数值表核验通过。本机没有离线冻结权重根目录，因此 19 个历史定性 checkpoint 的实体哈希均标记为延期，而不是声称已在本机验证或重新推理。

原 v3、reference 及既有 v2 工作文件与整合前提交 `1aa6895e861a30096cfb92c9b04bd4a8c5171279` 一致。24-run 相对任务监督的差值继续核验为：质量选择 checkpoint 的几何 MAE `+6.329645°`、散射 PSNR `−0.428178 dB`；固定最终预算为 `+6.432940°`、`−0.426369 dB`。报告保留负结果，并区分软件结果、合成诊断、机械概念和拟执行实机／冻结迁移／Speos 验证。

本轮执行 `make_opening_report_v3.py --assemble-only --refresh-hardware`、`build_opening_report.py` 和 `verify_opening_report_v3.py --artifacts --render --record`。未训练或重放推理，`current_code_revalidated=false` 继续保留。机器结果和4张联系图位于 `C:\Users\Jru06\AppData\Local\Temp\opencode`，最终产物验收和保护输入哈希同时记录于 `manifest.json`。

## 构建环境

- Windows，Python 3.13.13；
- Pandoc 3.14；
- Microsoft Word 16.0.17932.21216；
- Poppler 26.09.0；
- 生成图使用本机 Microsoft YaHei CJK 字体回退。

Poppler 在查询字体时报告未找到系统 `Symbol` 显示字体，但 PDF 内嵌 Cambria Math；实际44页栅格联系图中的公式和符号均已视觉核对。硬件图是 CAD／视频帧概念图，不是实物照片或性能结果；本轮未运行 SolidWorks、Speos 或实机验收。

## 最终产物 SHA-256

- DOCX（11,071,468 bytes）：`b0b933f6dd860afb6a9924bad418ecfcc2696f51b707d2cec067ab5f7d5ad84f`
- PDF（3,700,751 bytes）：`ac8f791f002fe91077922500403093a530bf72546fbf93645016197d7816f949`
