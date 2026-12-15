# 开题报告构建与发布记录

## 当前v3完整版

当前报告为`开题报告_v3_完整版.{md,docx,pdf}`。原始`开题报告_v3.docx`和
`硕士生选题报告样稿-202111修订(2025).docx`作为受保护输入保留；完整版复制原封面，第一章由
`opening_report_v3_chapter1.md`维护，并保留三个研究方向顺序。图像、数值、checkpoint与文献映射记录见
`images/opening_v3/manifest.json`和`SOURCES.md`，实际页数、图表比例、公式和最终产物哈希见
`images/opening_v3/VALIDATION.md`。

在仓库根目录复用已生成图表并重建正文、DOCX/PDF：

```bash
python demo/pre_unit/make_opening_report_v3.py --assemble-only --refresh-hardware
python demo/pre_unit/build_opening_report.py \
  --markdown demo/pre_unit/开题报告_v3_完整版.md \
  --reference "demo/pre_unit/硕士生选题报告样稿-202111修订(2025).docx" \
  --preserve-cover demo/pre_unit/开题报告_v3.docx \
  --docx demo/pre_unit/开题报告_v3_完整版.docx \
  --pdf demo/pre_unit/开题报告_v3_完整版.pdf
```

v3生成器使用polrep/PyTorch环境。保存的定性图来自原提交代码和固定checkpoint的CPU FP32推理，
定量结果沿用原CUDA BF16运行；整合后的源码修复不自动构成历史18/24-run的复验。
`--assemble-only`不重放模型推理，但会确定性重建论文复合图以及组件／装配图，因此仍需Matplotlib、
Pillow和OpenCV；`--refresh-hardware`另外更新采集拓扑和进度图。历史实现与证据哈希按
`ee664daf088ec3efd173bc2a40661e63f96d3aa5`的Git blob验证，当前源码哈希和证据文件另列；
两个汇总只允许历史／当前状态元数据与配置路径迁移，历史结果内容必须一致。
修改正文或图表后必须重新核验实际PDF页数、全部图表标题、原生公式、目录目标页和来源哈希。
当前发布版为33图＋34表。验收器将manifest中的历史绝对路径安全映射到
`POLYCAMERA_OFFLINE_ROOT`；19个checkpoint全部不可用时明确延期实体哈希检查，部分可用则失败。

在已存在的临时目录中运行独立验收并记录最终二进制哈希。PowerShell示例：

```powershell
$env:POLYCAMERA_REPORT_TEMP = "$env:LOCALAPPDATA\Temp\opencode"
python demo/pre_unit/verify_opening_report_v3.py --artifacts --render --record
```

验收器从整合前提交`1aa6895e861a30096cfb92c9b04bd4a8c5171279`核对原v3、reference和v2
工作文件的字节；同时检查历史／当前证据、checkpoint、引用、图表、目录实际目标页及Word／PDF
内容。机器核验结果输出为临时目录中的`pre_unit_v3_checks.json`，联系图用于最终视觉检查。
`--record`仅在全部检查通过后将实际页数、公式数、产物哈希和原始输入哈希写入manifest。

## 历史v2发布快照

v2报告源最初从提交`ee664daf088ec3efd173bc2a40661e63f96d3aa5`引入，并在以
`20fe183cca77a8297c834012df276df2adc47cc0`为主库基线的整合工作树中更新硬件与证据边界。
2026-12-14已在Windows上同步重建Markdown对应的DOCX/PDF；路线图保持引入快照的原始字节，参考
模板仅清除了本地作者和WPS设备属性。全部文件哈希见`opening_report_v2_build.json`。Markdown按
规范LF字节计算SHA-256；DOCX、PDF、PNG和参考模板按原始字节计算，避免`core.autocrlf`改变文本证据。

该Windows发布快照保存在提交`1efa51ab63abfe9b622a7de85e848336c275b13d`。
当前v2文件保留用户后续编辑；`opening_report_v2_build.json`的`artifact_revision`明确指定
历史发布提交。在仓库根目录核对该提交中的发布文件：

```bash
python demo/pre_unit/verify_opening_report_snapshot.py
```

本次构建使用Python 3.13.13、Pandoc 3.14和Microsoft Word 16.0
（`WINWORD.EXE`文件版本16.0.17932.21140）。DOCX为35页、包含109个原生Word公式；保存时有12个
公式包含Word对Unicode负号、script ell和prime三类字形的规范化，公式数量、结构、顺序及规范化
后的内容校验通过。
Word包和PDF可能包含非确定性元数据，因此现有二进制是可校验发布快照，不承诺未来逐字节重建。

更早报告可从Git历史查阅。`opening_report_reference_v2.docx`是从原分支中的构建参考文件单独
保存的样式/封面模板。

## 依赖

- Python 3.10或更高版本；
- Pandoc；
- LibreOffice及与当前Python可导入的UNO绑定，或Windows上的Microsoft Word；
- Pillow；
- Poppler的`pdfinfo`、`pdftotext`和`pdftoppm`；Windows版验收器会自动查找winget安装的
  `oschwartz10612.Poppler`；
- 路线图使用Noto Sans CJK SC，或通过`--font`传入可用的中文TrueType/OpenType字体。

构建前记录实际版本：

```bash
python --version
pandoc --version
libreoffice --version  # Windows安装也可使用 soffice --version
# Windows Word后端：在Word中查看“文件→帐户→关于Word”，或读取COM Version
```

## 路线图

在仓库根目录运行。显式传入字体可避免依赖Linux的`fc-match`和`/usr/share/fonts`：

```bash
python demo/pre_unit/make_opening_report_route.py \
  --font /absolute/path/to/NotoSansCJK-Regular.ttc \
  --output demo/pre_unit/images/opening_report_v2_route.png
```

若省略`--font`，脚本会使用`fc-match`查找`Noto Sans CJK SC`。

## 历史v2的DOCX和PDF命令

以下命令对应历史发布提交的检出副本；当前v3使用上面的完整版命令。

```bash
python demo/pre_unit/build_opening_report.py \
  --markdown demo/pre_unit/紧凑偏振三维开题报告-v2.md \
  --reference demo/pre_unit/opening_report_reference_v2.docx \
  --preserve-cover demo/pre_unit/opening_report_reference_v2.docx \
  --cover-title "面向单曝光可见表面重建的紧凑可控照明偏振成像与共享表征研究" \
  --docx demo/pre_unit/紧凑偏振三维开题报告-v2.docx \
  --pdf demo/pre_unit/紧凑偏振三维开题报告-v2.pdf
```

脚本在临时文件中完成Pandoc转换、封面处理、目录更新、公式往返核对、隐藏元数据清理和PDF导出；
发布任一文件失败时恢复原DOCX/PDF文件对。`--office-backend auto`在Windows上优先使用Word COM，
其他平台优先使用LibreOffice；也可显式传入`--office-backend libreoffice`或`--office-backend word`。
默认使用操作系统临时目录；如需固定位置，先将`POLYCAMERA_REPORT_TEMP`设为一个已存在的目录。

重新发布时必须同时更新Markdown、DOCX、PDF及`opening_report_v2_build.json`中的哈希，并记录实际
Pandoc、Office后端、Python和字体版本。仅修改Markdown而不重建二进制不构成新的发布版本。本次
Word文档使用的本机主要字体版本已写入manifest；路线PNG未重建，其哈希和原图字节保持不变。
