"""Add the reference scanner and superscript citations to the reviewed Word edition."""
from __future__ import annotations

import argparse
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageDraw, ImageFont, ImageOps

import build_opening_report as b
import report_typography as fmt
import verify_opening_report_v3 as v

W, WP, M = b.W, v.WP, b.M
SOURCE = fmt.OUTPUT
OUTPUT = SOURCE.with_name('开题报告_v3_斜视重建版_GT对照版.docx')
PDF = OUTPUT.with_suffix('.pdf')
PHOTO = v.ROOT/'refmachine'/'装置实物图1.jpg'
HEADING = 'HyperScan Max 参考测量与同工件对比'
NEXT = '偏振信息共享与任务头替换'
PROTOCOL = [
    '实物评价拟从台阶的级差入手。用夹具基准将参考点云变换到相机坐标系，沿标定射线取首个可见交点，再换算为台面相对高度。配准只使用夹具上的基准特征，不用待测踏面拟合尺度或补偿高度偏差。',
    '对两组点云，在相同踏面区域拟合平面，沿台面法向求相邻踏面的高度差，分别报告级差误差、边缘误差和有效覆盖率。透明件若需喷粉，先采集未处理的偏振图像，再用见证片估计涂层厚度。参考面缺测或涂层误差不可控的区域单列，避免把插值结果当作实测真值。',
]
FIG = '图4-14 海克斯康 HyperScan Max 实验室实物及局部细节'
TAB = '表4-16 HyperScan 系列公开规格及其测量含义[70-71]'
INTRO = ('本课题选用海克斯康 HyperScan Max 作为实物几何参考（GT）和对比设备。'
         '如图4-14所示，H-Track 跟踪器通过扫描头上的靶标确定其位姿，将多次扫查获得的表面点统一到同一坐标系[70]。')
ROWS = [
    ('参数', '厂商公开值', '测量含义'),
    ('精度与分辨率', '最优均为 0.02 mm', '测量偏差与分辨细节的能力分别评定'),
    ('体积精度', '22 m³：0.05 mm；42 m³：0.07 mm', '对应跟踪空间，区别于工件体积'),
    ('标准模式速率', '830 万次测量/秒', '反映采样速率，整件用时另测'),
    ('单帧扫描范围', '最大 610 mm × 640 mm', '遮挡处仍需改变扫描方向'),
]
DISCUSSION = [
    '表4-16的系列标称精度达数十微米，而本方法的仿真高度MAE仍为毫米级（表4-15）。两项指标仅作量级参照，实测前将依据本机校准证书和标准件复测结果确定参考不确定度。',
    '跟踪器和三脚架增加了搬运负担，工位还须留出跟踪视线和扫查空间。转场后需重新架设并核查基准，温度变化较大或核查超差时需重新校准[72]。逐面扫查、遮挡补扫与点云融合会延长整件重建时间。',
    '拟用同一件 90 mm × 50 mm × 40 mm 四级台阶重复测量，比较共同可见区的高度和级差误差。两套系统均记录总质量、占地、校准次数及用时，分别统计首次架设和连续换件至输出点云的耗时。',
    '若要判定精度能否超过 HyperScan Max，须用不确定度更低的三坐标测量机独立复核两套设备，且级差误差的改善量应大于其扩展不确定度。',
]
GOAL = '在工件体积相同、有效覆盖率相当的条件下，力争以更紧凑的装置缩短重建时间，并获得更高的高度与级差测量精度。'
REFS = [
    '海克斯康制造智能. HyperScan智能光学追踪3D扫描仪[EB/OL]. [2026-12-21]. https://hexagonmi.com.cn/gyjgxzzjgsmxt/36603.html.',
    '武汉中观自动化科技有限公司. HyperScan智能光学追踪3D扫描仪：技术规格[EB/OL]. [2026-12-21]. https://www.zg-3d.com/HyperScan.html.',
    '海克斯康. 蓝光扫描仪客户现场交付与培训指南[Z]. 第79页：误差的分类.',
]
CITE = re.compile(r'\[\d+(?:[-,]\d+)*\]')
text, prop = b.word_text, b.set_property


def photo_panel():
    """Full laboratory photo on the left, two enlargements of that photo on the right."""
    with Image.open(PHOTO) as src:
        im = ImageOps.exif_transpose(src).convert('RGB')
    assert im.size == (1280,1707)
    panel = Image.new('RGB', (2040,1140), 'white')
    draw = ImageDraw.Draw(panel)
    cn, en = (ImageFont.truetype(f,50) for f in ('simhei.ttf','times.ttf'))
    for crop, x, y, width, label in [
            (im,0,0,800,'(a) 实验室布置'),
            (im.crop((350,206,1262,462)),900,0,1140,'(b) H-Track 光学跟踪器'),
            (im.crop((175,903,802,1240)),900,454,1140,'(c) 手持扫描头及定位靶标')]:
        size = width,round(width*crop.height/crop.width)
        panel.paste(crop.resize(size,Image.Resampling.LANCZOS),(x,y))
        runs = [(s,en if s.isascii() else cn) for s in re.findall(r'[\x20-\x7e]+|[^\x20-\x7e]+',label)]
        pos = x+(width-sum(f.getlength(s) for s,f in runs))/2
        for s,f in runs:
            draw.text((pos,y+size[1]+55),s,anchor='ls',font=f,fill='#182b40')
            pos += f.getlength(s)
    out = BytesIO()
    panel.save(out,'PNG',dpi=(360,360))
    return out.getvalue()


def picture(body, rels):
    # Reuse the reviewed inline drawing settings, with new part and drawing IDs.
    p = deepcopy(next(p for p in body if p.find('.//'+WP+'inline') is not None))
    obj = p.find('.//'+WP+'inline')
    for k in list(obj.attrib):
        if k.endswith(('anchorId','editId')):
            del obj.attrib[k]
    for r in p.iter(W+'r'):
        for br in r.findall(W+'lastRenderedPageBreak'):
            r.remove(br)
    rid = 'rIdHyperScanGT'
    assert not any(r.get('Id') == rid for r in rels)
    ET.SubElement(rels, rels[0].tag, Id=rid, Type=b.R[1:-1]+'/image', Target='media/hyperscan_gt.png')
    obj.find('.//'+b.A+'blip').set(b.R+'embed',rid)
    for ext in (obj.find(WP+'extent'),obj.find('.//'+b.A+'xfrm/'+b.A+'ext')):
        ext.set('cx',str(408*12700)); ext.set('cy',str(228*12700))
    ident = max(int(a.get('id')) for a in body.iter(WP+'docPr'))+10
    for a in obj.iter():
        if a.tag.endswith(('}docPr','}cNvPr')):
            a.attrib.update(id=str(ident), name='HyperScan Max', descr=FIG.split(' ',1)[1])
            ident += 1
    return p


def paragraph(value, style=None):
    p = ET.Element(W+'p')
    pp = ET.SubElement(p,W+'pPr')
    if style:
        prop(pp,'pStyle',val=style)
    else:
        fmt.indent(pp,firstLineChars=200,firstLine=480)
        prop(pp,'widowControl')
    ET.SubElement(ET.SubElement(p,W+'r'),W+'t').text = value
    return p


def specification(body):
    original = next(t for t in body.findall(W+'tbl') if text(t).startswith('部件型号与规格'))
    table = deepcopy(original)
    rows = table.findall(W+'tr')
    for r in rows[len(ROWS):]:
        table.remove(r)
    for row, values in zip(table.findall(W+'tr'),ROWS,strict=True):
        for cell, value in zip(row.findall(W+'tc'),values,strict=True):
            for p in cell.findall(W+'p'):
                cell.remove(p)
            cell.append(paragraph(value,'Compact'))
    # The three-line rules, header repetition and compact type match the other tables.
    fmt.table_layout(table,'4-1',8306)
    widths = (1510,3296,3500)
    for col,w in zip(table.find(W+'tblGrid'),widths,strict=True):
        col.set(W+'w',str(w))
    for row in table.findall(W+'tr'):
        for j,cell in enumerate(row.findall(W+'tc')):
            prop(cell.find(W+'tcPr'),'tcW',w=str(widths[j]),type='dxa')
            pp = cell.find(W+'p/'+W+'pPr')
            prop(pp,'spacing',before='25',after='25')
            if j == 1:
                fmt.flush(pp,'center')
    return table


def super_citations(block):
    """Split mixed text runs at citation boundaries; never raise equation indices or list labels."""
    for p in block.iter(W+'p'):
        for r in list(p.findall(W+'r')):
            if not CITE.search(text(r)):
                continue
            pos = list(p).index(r)
            p.remove(r)
            for child in r:
                if child.tag in (W+'rPr',W+'lastRenderedPageBreak'):
                    continue
                parts = re.split('('+CITE.pattern+')',child.text or '') if child.tag == W+'t' else [None]
                for part in parts:
                    if part == '':
                        continue
                    piece = ET.Element(W+'r')
                    if r.find(W+'rPr') is not None:
                        piece.append(deepcopy(r.find(W+'rPr')))
                    if part is None:
                        piece.append(deepcopy(child))
                    else:
                        if CITE.fullmatch(part):
                            pp = prop(piece,'rPr')
                            prop(pp,'rFonts',ascii=fmt.ROMAN,hAnsi=fmt.ROMAN)
                            prop(pp,'vertAlign',val='superscript')
                        ET.SubElement(piece,W+'t',{fmt.SPACE:'preserve'}).text = part
                    p.insert(pos,piece)
                    pos += 1


def revise(body, styles, rels):
    def find(label):
        return next(p for p in body if text(p)==label)
    for label in ('单曝光观测与照明前置实验','光源与接收端的交叉试验','轻量双分支网络与物理引导训练'):
        pp = find(label).find(W+'pPr')
        for br in pp.findall(W+'pageBreakBefore'):
            pp.remove(br)
    anchor = find(NEXT)
    # The existing restoration section follows the inserted section. Caption fields
    # renumber in Word; manually written cross-references need updating here.
    for t in next(p for p in body if text(p).startswith('合成去雾按本轮')).iter(W+'t'):
        t.text = (t.text or '').replace('4-14','4-15').replace('[70-71]','[73-74]')
    title = paragraph(HEADING,fmt.style_id(styles['heading 3']))
    prop(title.find(W+'pPr'),'pageBreakBefore')
    captions = []
    for description in (FIG,TAB):
        p = paragraph(description)
        fmt.caption(p,fmt.CAPTION.fullmatch(description),fmt.style_id(styles['caption']))
        captions.append(p)
    inserts = [*map(paragraph,PROTOCOL),title,paragraph(INTRO),picture(body,rels),captions[0],captions[1],specification(body),
               *map(paragraph,DISCUSSION)]
    for p in inserts:
        body.insert(list(body).index(anchor),p)
    refs = find('参考文献')
    body.insert(list(body).index(refs),paragraph(GOAL))
    prior = [p for p in body if re.match(r'^\[(70|71)\]',text(p))]
    assert len(prior)==2
    for i,p in enumerate(prior,73):
        p.find(W+'r/'+W+'t').text = f'[{i}]'
    for i,source in enumerate(REFS,70):
        p = ET.Element(W+'p')
        p.append(deepcopy(prior[0].find(W+'pPr')))
        for s in (f'[{i}]','\t',source):
            fmt.run(p,s,fmt.SONG,12)
        body.insert(list(body).index(prior[0]),p)
    for block in list(body)[list(body).index(find(v.CHAPTERS[0])):list(body).index(refs)]:
        super_citations(block)


def build():
    with tempfile.TemporaryDirectory(dir=v.REPORT,prefix='.gt-') as folder:
        word,pdf = Path(folder)/OUTPUT.name,Path(folder)/PDF.name
        with ZipFile(SOURCE) as src, ZipFile(word,'w',ZIP_DEFLATED) as dest:
            doc,ns = b.xml_root(src.read('word/document.xml'))
            rels,rns = b.xml_root(src.read('word/_rels/document.xml.rels'))
            styles = fmt.style_map(ET.fromstring(src.read('word/styles.xml')))
            revise(doc.find(W+'body'),styles,rels)
            parts = {'word/document.xml':b.xml_bytes(doc,ns), 'word/_rels/document.xml.rels':b.xml_bytes(rels,rns)}
            for item in src.infolist():
                dest.writestr(item,parts[item.filename] if item.filename in parts else src.read(item))
            dest.writestr('word/media/hyperscan_gt.png', photo_panel())
        b.update_toc_and_export_word(word,pdf)
        b.sanitize_docx_metadata(word)
        b.verify_equation_roundtrip(word,b.equation_signatures(SOURCE))
        b.publish_artifact_pair(word,pdf,OUTPUT,PDF)


def check():
    with ZipFile(OUTPUT) as src:
        assert src.testzip() is None
        blocks = list(ET.fromstring(src.read('word/document.xml')).find(W+'body'))
        styles = fmt.style_map(ET.fromstring(src.read('word/styles.xml')))
    start = next(i for i,p in enumerate(blocks) if text(p)==v.CHAPTERS[0])
    end = next(i for i,p in enumerate(blocks) if text(p)=='参考文献')
    refs = [p for p in blocks[end+1:] if text(p)]
    assert [re.match(r'^\[(\d+)\]',text(p))[1] for p in refs] == [str(i) for i in range(1,75)]
    assert not any(p.find('.//'+W+'vertAlign') is not None for p in refs)
    cites, labels = [], []
    for block in blocks[start:end]:
        if block.tag==W+'p' and (cap:=fmt.CAPTION.fullmatch(text(block))):
            labels.append(cap[1]+cap[2]+'-'+cap[3])
        for p in block.iter(W+'p'):
            expected = CITE.findall(text(p))
            raised = [text(r) for r in p.iter(W+'r') if r.find(f"{W}rPr/{W}vertAlign[@{W}val='superscript']") is not None]
            assert expected==raised,(text(p)[:35],expected,raised)
            cites.extend(raised)
    order = list(dict.fromkeys(i for group in cites for i in v.expand(group[1:-1])))
    assert order == list(range(1,len(refs)+1)),order
    assert [a for a in labels if a.startswith('图4-')]==[f'图4-{i}' for i in range(1,16)]
    assert [a for a in labels if a.startswith('表4-')]==[f'表4-{i}' for i in range(1,18)]
    pages = subprocess.check_output([v.find_pdf_tool('pdftotext'),'-layout',str(PDF),'-']).decode('utf8').strip().split('\f')
    norm = list(map(v.compact,pages))
    offset = next(i for i,q in enumerate(norm) if q.startswith('1选题背景、意义'))
    toc = re.findall(r'^\s*(.+?)\.{3,}\s*(\d+)\s*$', '\n'.join(pages[1:offset]),re.M)
    heading_ids = [fmt.style_id(styles[f'heading {n}']) for n in (1,2,3)]
    titles = [text(p) for p in blocks[start:] if (s:=p.find(W+'pPr/'+W+'pStyle')) is not None and s.get(W+'val') in heading_ids]
    assert len(toc)==len(titles)==61,(len(toc),len(titles))
    for (entry,n),title in zip(toc,titles):
        assert v.compact(entry).endswith(v.compact(title)) and v.compact(entry) in norm[offset+int(n)-1],entry
    for i,p in enumerate(pages[offset:],1):
        assert p.strip().splitlines()[-1].strip()==str(i)
    gt = next(i for i,p in enumerate(norm[offset:],offset) if '4.6.3'+v.compact(HEADING) in p)
    assert all(v.compact(t) in norm[gt] for t in [FIG,TAB,'0.02 mm','0.05 mm','0.07 mm','830 万次','三坐标测量机'])
    assert all(v.compact(t) in norm[gt+1] for t in ['图4-15同时展示','表4-17冻结特征','[73-74]'])
    print(f'{len(pages)} pages, {len(toc)} headings, {len(cites)} superscript citation groups, {len(refs)} sources, GT on PDF p. {gt+1}')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build',action='store_true')
    if parser.parse_args().build:
        build()
    check()
