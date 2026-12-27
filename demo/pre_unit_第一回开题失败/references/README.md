# 开题汇报参考文献库

本目录为`demo/pre_unit/index.html`及开题报告使用的论文、补充材料、厂商资料和课题组报告建立下载审计。

- `pdfs/`：指向SSD中的大文件目录`/mnt/ssd/polycamera_offline/references/polarization_opening/`；避免将大量PDF写入Git仓库。
- `download_references.py`：只从出版方、作者主页、会议官网、arXiv或本地已提供材料获取文件。
- `manifest.json`：记录下载/复制状态、原始URL、字节数、页数和SHA-256。

当前共登记96项：73个PDF/ZIP已从官方、作者、会议、arXiv或本地材料取得并通过哈希复核；其余23项因标准付费、仅摘要、开放数据入口、浏览器可读但PDF自动下载受限或未找到稳定官方直链而保留元数据。实体文件存放在SSD。

## 边界

1. 不使用非官方论文镜像绕过付费墙。
2. 付费、仅摘要或未找到稳定官方PDF的文献保留元数据和入口，不伪装成已下载全文。
3. 预印本、正式发表版本和补充材料分开记录。
4. 论文结果只能在其各自数据、模型和评测协议内引用，不能直接跨论文排榜。
5. 厂商文档用于确认名义接口和方向布局，不等于逐机标定证书。

## 重新执行

```bash
cd /path/to/PolyCamera/demo/pre_unit
python references/download_references.py
```

脚本支持断点复用：已存在且通过PDF/ZIP文件头检查的文件不会重复下载。
