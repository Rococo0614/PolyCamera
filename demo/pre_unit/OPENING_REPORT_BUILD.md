# 开题报告构建与发布记录

## 当前对照实验版（2026-12-20）

编辑 `开题报告_v3_对照实验版.md`。按 E1—E6 组织实验设计与实施结果。光学数据、WSL网络实验和离线展示的生成步骤见 `dofp_geometry/README.md`。以下命令在仓库根目录执行。

```powershell
$template = 'demo/pre_unit/硕士生选题报告样稿-202111修订(2025).docx'
python demo/pre_unit/build_opening_report.py --markdown 'demo/pre_unit/开题报告_v3_对照实验版.md' --reference $template --preserve-cover $template --docx 'demo/pre_unit/开题报告_v3_对照实验版.docx' --pdf 'demo/pre_unit/开题报告_v3_对照实验版.pdf' --office-backend word
python demo/pre_unit/verify_opening_report_v3.py --artifacts
python demo/pre_unit/make_pilot_deck.py
```

`--artifacts` 核对当前发布快照。重新导出Word后须更新相关源文件哈希、移除过期的 `artifacts`，再以 `--artifacts --record` 登记新的二进制对。

## 历史照明与融合版（2026-12-20）

当前源文件为 `开题报告_v3_照明与融合版.md`。图3-2来自 `make_upright_views.py`。图3-3、图3-4和图3-7使用 `python demo/pre_unit/make_illumination_bridge.py` 生成，需要本地 `cache/dofp_topview/*_raw12.npz`，详见 `dofp_topview/README.md`。报告和PPT可直接使用现成图，不依赖本机GPU重跑。

```powershell
$template = 'demo/pre_unit/硕士生选题报告样稿-202111修订(2025).docx'
python demo/pre_unit/build_opening_report.py --markdown 'demo/pre_unit/开题报告_v3_照明与融合版.md' --reference $template --preserve-cover $template --docx 'demo/pre_unit/开题报告_v3_照明与融合版.docx' --pdf 'demo/pre_unit/开题报告_v3_照明与融合版.pdf' --office-backend word
python demo/pre_unit/verify_opening_report_v3.py --artifacts
python demo/pre_unit/make_opening_presentation_v3.py
```

## 历史统稿审阅版（2026-12-19）

源文件与两份输出均以 `开题报告_v3_统稿审阅版` 为文件名。图1-1使用 `python demo/pre_unit/make_background_figure.py` 重绘。图2-1、2-2、2-4、3-1、3-5和3-8使用 `python demo/pre_unit/make_research_figures.py` 生成（Pillow，默认微软雅黑，可用 `--font` 和 `--bold` 指定字体）。图5-1与 `开题汇报_15页.pptx` 第14页共用 `python demo/pre_unit/make_opening_schedule.py` 输出的进度图。清单 `integrated_review` 记录上一版源文件哈希。更新正文时同步更新清单中的源哈希，发布步骤见下。

```powershell
$template = 'demo/pre_unit/硕士生选题报告样稿-202111修订(2025).docx'
python demo/pre_unit/build_opening_report.py --markdown 'demo/pre_unit/开题报告_v3_统稿审阅版.md' --reference $template --preserve-cover $template --docx 'demo/pre_unit/开题报告_v3_统稿审阅版.docx' --pdf 'demo/pre_unit/开题报告_v3_统稿审阅版.pdf' --office-backend word
python demo/pre_unit/verify_opening_report_v3.py --artifacts
python demo/pre_unit/make_opening_presentation_v3.py
```

## 历史 v3＋v7 合并审阅（2026-12-19）

以 literature 分支的`开题报告_v3_完整版.md`为当前可编辑源。审阅文件加`_v7审阅`后缀，见`images/opening_v3/manifest.json`的`artifact_stem`。历史分章稿已在原分支清理，验收器从`49b8acd`读取缺失的归档输入。下方旧版分章重组命令仅供历史环境使用。

在仓库根目录运行以下命令。现存样稿与原v3封面输入的Git blob均为`e3296137aeb4a813d07564df8becf2842753c269`，可直接用同一文件作为样式和封面输入。

```powershell
$template = 'demo/pre_unit/硕士生选题报告样稿-202111修订(2025).docx'
python demo/pre_unit/build_opening_report.py --markdown 'demo/pre_unit/开题报告_v3_完整版.md' --reference $template --preserve-cover $template --docx 'demo/pre_unit/开题报告_v3_完整版_v7审阅.docx' --pdf 'demo/pre_unit/开题报告_v3_完整版_v7审阅.pdf' --office-backend word
python demo/pre_unit/verify_opening_report_v3.py --artifacts
python demo/pre_unit/make_opening_presentation_v3.py --output 'demo/pre_unit/单曝光紧凑可控照明偏振成像与共享技术研究_开题汇报_细化版_v7审阅.pptx'
```

报告验收需完整Git历史。重绘图4-22时另需本地冻结NPZ，运行`python demo/pre_unit/make_speos_polarization_matrix_figure.py`。重新发布前核对源哈希、移除过期`artifacts`并执行`verify_opening_report_v3.py --artifacts --record`，记录新一对制品。

## 历史v3完整版（2026-12-17）

当前报告为`开题报告_v3_完整版.{md,docx,pdf}`。原始`开题报告_v3.docx`和
`硕士生选题报告样稿-202111修订(2025).docx`作为受保护输入保留；完整版复制原封面，第一章由
`opening_report_v3_chapter1.md`维护，并保留三个研究方向顺序。图像、数值、checkpoint与文献映射记录见
`images/opening_v3/manifest.json`和`SOURCES.md`，实际页数、图表比例、公式和最终产物哈希见
`images/opening_v3/VALIDATION.md`。

本轮发布版为51页A4、37图＋42表、67个原生公式和53个目录条目。
新增紧凑法向实际部署路径、配对收益、DeepSfP／DSINE容量参照及L0／L1／L2受控照明方案。
对应的15页可编辑PPT与静态PDF验收见`开题汇报_VALIDATION.md`。
来源表生成器同时保留PPT使用的相机与TSPOT4两张厂商产品图来源。

本轮在Linux报告工作树`/tmp/bluecode/PolyCamera-report-v3`构建，分支为
`report/v3-literature-visuals-20261215`。在该工作树根目录复用已生成图表并重建正文、DOCX/PDF：

```bash
export PYTHONDONTWRITEBYTECODE=1 CUDA_VISIBLE_DEVICES=""
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=1
export POLYCAMERA_REPORT_TEMP=/tmp/bluecode
export POLYCAMERA_OFFLINE_ROOT=/mnt/ssd/polycamera_offline
PYTHON=/mnt/ssd/polycamera_offline/envs/polrep/bin/python

"$PYTHON" demo/pre_unit/make_opening_report_v3.py --assemble-only --refresh-hardware
"$PYTHON" demo/pre_unit/build_opening_report.py \
  --markdown demo/pre_unit/开题报告_v3_完整版.md \
  --reference "demo/pre_unit/硕士生选题报告样稿-202111修订(2025).docx" \
  --preserve-cover demo/pre_unit/开题报告_v3.docx \
  --docx demo/pre_unit/开题报告_v3_完整版.docx \
  --pdf demo/pre_unit/开题报告_v3_完整版.pdf \
  --office-backend libreoffice
```

v3生成器使用polrep/PyTorch环境。保存的定性图来自原提交代码和固定checkpoint的CPU FP32推理，
定量结果沿用原CUDA BF16运行；整合后的源码修复不自动构成历史18/24-run的复验。
`--assemble-only`不重放模型推理，但会确定性重建论文复合图以及组件／装配图，因此仍需Matplotlib、
Pillow和OpenCV；`--refresh-hardware`另外更新采集拓扑和进度图。历史实现与证据哈希按
`ee664daf088ec3efd173bc2a40661e63f96d3aa5`的Git blob验证，当前源码哈希和证据文件另列；
两个汇总只允许历史／当前状态元数据与配置路径迁移，历史结果内容必须一致。
修改正文或图表后必须重新核验实际PDF页数、全部图表标题、原生公式、目录目标页和来源哈希。
验收器将manifest中的历史绝对路径安全映射到`POLYCAMERA_OFFLINE_ROOT`；19个checkpoint
全部不可用时明确延期实体哈希检查，部分可用则失败。本轮19个实体SHA-256全部通过，延期数为0。
新增`opening_normal_evidence.py`对三份报告专用冻结JSON独立复算18个法向run、配对差值与
54个交错测速block，并核对质量、容量和时延均对应legacy Q/U＋不门控局部细化。

构建器在Pandoc转换后修复图片与模板footer的关系ID冲突；LibreOffice保存后核验等价单元格
边框并恢复规范三线表，精确处理封面末尾空段落。目录最多进行4轮实际DOCX保存／重载，
本轮第2次重载即稳定，再从稳定文档导出PDF。验收保持封面、公式、目录、三线表和嵌入图片关系的
严格断言，图表数／PDF总页数须在1.5至1.75之间。

在上述已存在的临时目录中运行独立验收并记录最终二进制哈希：

```bash
"$PYTHON" demo/pre_unit/verify_opening_report_v3.py --artifacts --render --record
```

验收器从整合前提交`1aa6895e861a30096cfb92c9b04bd4a8c5171279`核对原v3、reference和v2
工作文件的字节；同时检查历史／当前证据、checkpoint、引用、图表、目录实际目标页及Word／PDF
内容。机器核验结果输出为`/tmp/bluecode/pre_unit_v3_checks.json`；本轮51页对应的5张联系图
均已检查。实际页数以PDF为准，渲染时按最终页数过滤临时目录中的旧页图。
`--record`仅在全部检查通过后将实际页数、公式数、产物哈希和原始输入哈希写入manifest。

当前构建环境为Python 3.10.22、Pandoc 2.9.2.1、LibreOffice 7.3.7.2及Poppler 22.02.0；
Microsoft YaHei回退到Noto Sans CJK SC。DOCX／PDF含Office导出元数据，最终二进制的可校验
SHA-256见`images/opening_v3/VALIDATION.md`，不承诺以后重建逐字节一致。
主工作区保护结果为46个main用户文件、7个受保护报告输入及main status核验一致；独立审计脚本
为`/tmp/bluecode/check_normal_report_workspace.py`，起始记录不覆盖。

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

该历史v2构建使用Python 3.13.13、Pandoc 3.14和Microsoft Word 16.0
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
- Pillow；v3生成器还需要Matplotlib、OpenCV及polrep/PyTorch环境；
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
Pandoc、Office后端、Python和字体版本。仅修改Markdown而不重建二进制不构成新的发布版本。
历史v2 Windows文档使用的主要字体版本已写入其manifest；路线PNG未重建，其哈希和原图字节保持不变。
