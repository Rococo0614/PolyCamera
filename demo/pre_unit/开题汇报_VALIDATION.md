# 开题汇报验收记录

## 2026-12-20｜15页对照实验版

`make_pilot_deck.py` 生成 `开题汇报_15页_对照实验版.pptx`，15份备注、99个XML和关系部件、第4页视频字节检查通过。WPS导出PDF共15页，逐页非空可编辑文字核验通过。第6—7页为普通光/偏振光与接收方式，第8页为条件网络，第9—11页为四格对照与消融，第12—13页为固定样件点云和剖面及多帧比较。

- PPTX SHA-256：`f8c4257f1f60e28e034faba1bb79bc533790f2ad63b2bb6a50d0cea0eaa25d9b`
- PDF SHA-256：`524ceaf22bf8a6330555e2583545e96a483e3537247ceacd7fd56dcada2d9b6b`

## 2026-12-20｜15页照明与融合版

`开题汇报_15页_照明与融合版.{pptx,pdf}`：两份文件均为15页。WPS逐页导出并核对可编辑文字，15份演讲备注、实际页码、字号与第4页内嵌视频字节通过核验。第5页是Speos双灯仿真，第6、7页展示Mitsuba顶视单灯预览，第8页是拟研究的RGB与偏振融合方案。第12页配对训练仍为待执行设计。

- PPTX SHA-256：`8b64ae05285acc2afab8410928146b3caccfb649aa6d45b598394462278499e2`
- PDF SHA-256：`7ce941b561a9f72a410be10a9874b8b96aa2d00c28631a19064203a8bc9981b9`

## 2026-12-20｜15页版：装置正放与光学仿真图解

`开题汇报_15页.pptx` 和同名 PDF 均为15页，WPS导出后逐页核对可编辑文字，复查第4、6、7页。第4页嵌入新24秒演示（H.264，1600×900，10 fps），已核对包内视频字节并抽帧。第6页的八个台阶投影与原始最小视场余量逐项比对，误差小于0.01个百分点。第7页由冻结的TT03源层和可见性掩膜生成，保留各灯和检偏通道顺序。

- PPTX SHA-256：`4119f2773feacae1922da0149b71364d02d4646452383d855d611d5aaf63069c`
- PDF SHA-256：`42839d4f6818572631b67d3ceb57820bfd47a47e4d977882937f477d3568d60d`
- 内嵌演示 SHA-256：`307eea8582613c0afb0735d91cfadca1597989085f56eb18b49f1bd7c40ad862`

## 2026-12-19｜开题汇报_15页

当前 `make_opening_presentation_v3.py` 默认生成 `开题汇报_15页.pptx`，配套文件为 `开题汇报_15页.pdf` 和 `开题汇报_15页_预览.png`。封面1页、正文13页、致谢1页，15页均含演讲备注。正文页码与实际页序一致，261个非空可编辑文本框，最小字号18 pt。PPTX包完整，99个XML和关系部件解析通过。第4页内嵌视频哈希与原素材一致，未实测播放。WPS演示打开并导出15页PDF，逐页比对全部可编辑文本，检查全稿缩略图及关键页面。

第2—3页：应用需求与研究路线；第4—7页：装置、照明配对、视场和偏振仿真；第8—11页：单帧双分支、输入与细化对照、外部参照；第12—13页：拟执行的跨灯态训练、历史物理损失消融和台阶评价；第14页：进度安排。

- PPTX SHA-256：`db5a7c9d2fe318fc7f32c9c165a2ba8974da7ba8cea74b072c45e8a0910ce8da`
- PDF SHA-256：`465d3aa3f57f67325f8b932fd8ab1bde485ee8d83d00a28e1363d17ff9a99c8a`

## 2026-12-19｜统稿审阅版

`单曝光紧凑可控照明偏振成像与共享技术研究_开题汇报_统稿审阅版.{pptx,pdf}`。17页均有演讲备注；286个非空可编辑文本框，最小字号18 pt，107个XML及关系部件解析通过。第5页视频哈希与历史版本相同，未实测播放。PowerPoint自动化打开返回0x80048240，使用WPS演示只读打开并导出17页PDF，逐页比对可编辑文字，通过静态预览核查。

页序：1—4背景与路线，5—8紧凑装置、照明对照与光学仿真，9—12轻量融合与法向证据，13—15配对训练、历史物理消融和台阶评价，16—17计划及致谢。

- PPTX SHA-256：`2b350f781a4e18f95eab31587ba6e4956092bb88c6c25ccbda2d10382643a925`
- PDF SHA-256：`b3f577992935dfe0e086d88b21e5841b77e68139cac723f6b70fbca26479e713`

## 2026-12-19｜v7 合并审阅

`单曝光紧凑可控照明偏振成像与共享技术研究_开题汇报_细化版_v7审阅.pptx`由`make_opening_presentation_v3.py`生成。PowerPoint原生打开17页；341个非空可编辑文本框，最小字号18 pt，形状边界及87个XML／关系部件通过检查。第5页嵌入视频的SHA-256与原版一致，未做播放测试。

第11页照明对照之后新增第12页八姿态视场和第13页TT03检偏响应，原后四页顺延。第5、9、10、11、12、13、16页含讲者备注。第5、12、13、16页静态渲染已抽查。

审阅PPTX SHA-256：`cc71d3ccd9223df9bda2ba15d56ddc88d9721cd216e24dcad0a8974958f8c9d6`。

## 原15页版历史记录

验收日期：2026-12-17。工作树为`/tmp/bluecode/PolyCamera-report-v3`，分支为
`report/v3-literature-visuals-20261215`。

## 产物

- PPT：`单曝光紧凑可控照明偏振成像与共享技术研究_开题汇报_细化版.pptx`
- 静态PDF：`单曝光紧凑可控照明偏振成像与共享技术研究_开题汇报_细化版.pdf`
- 生成器：`make_opening_presentation_v3.py`
- 本轮渲染：LibreOffice静态PDF及Poppler逐页PNG
- 参考模板：`PPT模板.pptx`，原文件未覆盖

## 检查结果

| 检查项 | 结果 |
|---|---|
| 页面数量 | 15页：封面、13页正文、感谢页；静态PDF同为15页 |
| 页面比例 | 16:9，12,192,000 × 6,858,000 EMU（960 × 540 pt） |
| 可编辑文字 | 301个非空文本run均显式设置字号，最小18 pt |
| 静态PDF文字 | 301个非空可编辑文本框均在PDF中核验；3个数学文本框以实际字形坐标重建验证 |
| 内容形式 | 每页以流程图、结果图、CAD或进度图为主，文字用于结论和边界说明 |
| 元素边界 | 生成时检查全部shape，未发现超出幻灯片边界的元素 |
| 青色填充 | 可编辑shape中青色填充数量为0；青色文字与视频画面内颜色不计入填充 |
| 嵌入视频 | 第5张幻灯片包含1个嵌入MP4，包内`ppt/media/media1.mp4`为8,858,451 bytes |
| 文件完整性 | ZIP完整性通过，75个XML／关系部件均可解析，python-pptx可重新打开全部15页 |
| 静态渲染 | LibreOffice导出15页PDF，Poppler导出15张逐页PNG |
| 视觉检查 | 最新v4静态渲染15页逐页检查完成；未见空白页、关键图表裁切或卡片文字重叠 |
| 最新法向证据 | 实际模型身份、参数、质量和时延及备注中的证据来源核验通过 |
| 外部与照明边界 | DeepSfP／DSINE官方revision、容量口径及L0／L1／L2拟执行条件核验通过 |
| PowerPoint原生渲染／视频播放 | 本轮未执行；静态PDF与视频包内哈希分别核验 |
| 证据边界 | 论文图标为非项目结果；CAD标为非实物照片；历史结果与拟执行实机工作明确区分 |

PDF字体回退使上下标及重音字符的抽取顺序发生变化，机器核验对第2页两个公式和第7页WLS公式
按实际字形位置重建文本，未直接忽略缺失字符。机器结果为
`/tmp/bluecode/normal_report_presentation_checks.json`，最新视觉检查图为
`/tmp/bluecode/normal-ppt-native-v4-page-{01..15}.png`；文件名中的native指Office后端静态导出，
不代表Microsoft PowerPoint验收。

视频实体与源MP4的SHA-256一致：
`0b24d2f2f1a29e16fd93a8f76878f80fdc5b048c0247815ec3892b896a5ae066`。
静态导出设置`GST_INSTALL_PLUGINS_HELPER=/usr/bin/false`，未安装额外codec。
历史Windows尝试曾因PowerPoint“产品激活失败”及COM `HRESULT 0x80048240`未能完成；
本轮Linux使用LibreOffice，静态渲染和包内视频完整性不构成视频播放验收。

## 内容与证据口径

- 最新部署路径为legacy C5_qu MiT-B0＋原64宽法向头＋不门控局部Q/U细化；
  `19.431524°`、`5,089,819`参数和`3.8713 ms`均对应这一完整法向路径，包含冻结backbone。
  共同校准sidecar另计；历史共享物理gate结构在网络页明确标注。
- 18/18正式法向run为6模式×3质量seeds，各3000步；Q/U配对改善
  `0.086516° ± 0.004445°`，相对同容量RGB细化改善`0.084213° ± 0.004577°`。
  development已用于checkpoint选择，3/3改善不是显著性或独立test证明。
- 法向时延来自RTX5090 D v2、batch 1、BF16／FP32、512²同步host-wall交错测速，
  不含I/O、教师和投影器；54个block不是54个质量seed。
- DeepSfP官方结构为`10,932,171`参数，官方权重未取得；DSINE v02官方checkpoint为
  `72,564,759`参数，键与形状已核验。外部论文MAE按各自数据／mask／聚合口径展示，
  统一development质量与同硬件时延待补。
- L0／L1／L2为拟执行受控照明方案。L1／L2匹配光谱、几何、辐射预算、曝光及观测次数，
  标定入射Stokes与透过率；K=1为一次照明状态捕获。10°为研究目标，当前仍差
  `9.431524°／48.54%`；法向改善须经新独立test和真实尺度三维参考判断。
- 历史共享结构18-run与附加物理项24-run未由当前整合代码重跑，负结果继续保留；
  定性图为固定development样本，CAD／视频为机械概念，实机与完整迁移工作按拟执行状态标注。

## 本轮环境与生成

Linux；Python 3.10.22；python-pptx 1.0.2；PyMuPDF 1.24.14；LibreOffice 7.3.7.2；
Poppler 22.02.0。python-pptx与PyMuPDF依赖隔离在
`/tmp/bluecode/PolyCamera-report-pptx-deps`；Microsoft YaHei回退到Noto Sans CJK SC。
在报告工作树根目录生成可编辑PPT：

```bash
PYTHONDONTWRITEBYTECODE=1 CUDA_VISIBLE_DEVICES="" \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1 \
POLYCAMERA_REPORT_TEMP=/tmp/bluecode \
PYTHONPATH=/tmp/bluecode/PolyCamera-report-pptx-deps \
/mnt/ssd/polycamera_offline/envs/polrep/bin/python \
  demo/pre_unit/make_opening_presentation_v3.py
```

独立PPT／PDF审计脚本为`/tmp/bluecode/verify_normal_report_presentation.py`。
工作区审计核验46个main用户文件、7个受保护报告输入及main status一致，
包括用户正在编辑的`_重构版.pptx`与原PPT模板。

## 页序

1. 封面
2. 偏振输入、物理先验与共享表征的意义
3. 两篇2026年arXiv前人工作
4. 整体架构
5. 装置选材、偏振光源与组件视频
6. 网络结构
7. 物理约束
8. 输入表示结果
9. 最新法向：局部Q/U细化、配对增益与紧凑部署
10. 外部参照：DeepSfP／DSINE容量与论文协议
11. 照明方案：L0／L1／L2与10°目标
12. 共享结构结果
13. 物理约束结果
14. 研究规划
15. 感谢聆听

## SHA-256

- PPT（13,315,621 bytes）：`1c95d473f07f8e8c70cef8005a2b6b329ac44d3e612ae41b4e8d3b0b7626f6b5`
- 静态PDF（10,869,221 bytes）：`93aed6ff5379f68c78fcb23faf8dfbb188bdd3da33a0d733bbe11b6d0867f026`
