# v2开题报告构建与快照

## 当前发布快照

v2报告源最初从提交`ee664daf088ec3efd173bc2a40661e63f96d3aa5`引入，并在以
`20fe183cca77a8297c834012df276df2adc47cc0`为主库基线的整合工作树中更新为v7模式A、冻结v6模式B、
TT03等效DoFP偏振矩阵及当前证据边界。2026-12-18已在Windows上同步重建Markdown对应的DOCX/PDF、
v7研究路线图和TT03矩阵证据图；参考模板仅清除了本地作者和WPS设备属性。全部文件哈希见
`opening_report_v2_build.json`。Markdown按规范LF字节计算SHA-256；DOCX、PDF、PNG和参考模板按
原始字节计算，避免`core.autocrlf`改变文本证据。

在仓库根目录核对当前快照：

```bash
python demo/pre_unit/verify_opening_report_snapshot.py
```

本次构建使用Python 3.13.13、Pandoc 3.14和Microsoft Word 16.0
（`WINWORD.EXE`文件版本16.0.17932.21222）。DOCX为37页、包含119个原生Word公式；保存时有16个
公式包含Word对Unicode负号、script ell和prime三类字形的规范化，公式数量、结构、顺序及规范化
后的内容校验通过。
Word包和PDF可能包含非确定性元数据，因此现有二进制是可校验发布快照，不承诺未来逐字节重建。

历史v1报告保持不变。`opening_report_reference_v2.docx`是从原分支中的构建参考文件单独保存的
样式/封面模板，不是另一个报告版本。

## 依赖

- Python 3.10或更高版本；
- Pandoc；
- LibreOffice及与当前Python可导入的UNO绑定，或Windows上的Microsoft Word；
- Pillow；
- NumPy和Matplotlib，用于从冻结NPZ生成TT03矩阵证据图；
- 路线图使用Noto Sans CJK SC，或通过`--font`传入可用的中文TrueType/OpenType字体。

构建前记录实际版本：

```bash
python --version
pandoc --version
libreoffice --version  # Windows安装也可使用 soffice --version
# Windows Word后端：在Word中查看“文件→帐户→关于Word”，或读取COM Version
```

## TT03矩阵证据图

脚本直接读取冻结的raw/final NPZ和独立validation JSON，并在绘图前核对验证状态、数组形状及规范检偏映射：

```bash
python demo/pre_unit/make_speos_polarization_matrix_figure.py \
  --font C:/Windows/Fonts/msyh.ttc \
  --output demo/pre_unit/images/speos_polarization_matrix_evidence.png
```

Windows上省略`--font`时脚本依次尝试Microsoft YaHei和SimHei；其他平台应显式传入可用中文字体。

## 路线图

在仓库根目录运行。显式传入字体可避免依赖Linux的`fc-match`和`/usr/share/fonts`：

```bash
python demo/pre_unit/make_opening_report_route.py \
  --font /absolute/path/to/NotoSansCJK-Regular.ttc \
  --output demo/pre_unit/images/opening_report_v2_route.png
```

若省略`--font`，脚本会使用`fc-match`查找`Noto Sans CJK SC`。

## DOCX和PDF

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
Word文档使用的本机主要字体版本已写入manifest；路线PNG使用Microsoft YaHei 6.31（`msyh.ttc`）
重新生成，TT03矩阵图由冻结NPZ和独立validation JSON确定性生成；两张图均与Markdown、DOCX和PDF
一起纳入当前快照。
