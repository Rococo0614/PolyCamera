"""Typeset the reviewed oblique DOCX with its 2025 master's template.

Run --build with the oblique figure caches available on Windows. Run without
arguments to check the Word/PDF pair using the reviewed originals and Poppler.
"""
from __future__ import annotations

import argparse
from io import BytesIO
import json
import re
import tempfile
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image

import brief_report as brief
import build_opening_report as b
import verify_opening_report_v3 as v

W, M, WP = b.W, b.M, v.WP
prop, text = b.set_property, b.word_text
SOURCE = v.REPORT / '开题报告_v3_斜视重建版.docx'
OUTPUT = SOURCE.with_stem(SOURCE.stem + '_规范排版')
PDF = OUTPUT.with_suffix('.pdf')
ROMAN, SONG, HEI = 'Times New Roman', '宋体', '黑体'
CAPTION = re.compile(r'^([图表])(\d+)-(\d+)\s+(.+)$')
REFERENCE = re.compile(r'^\[(\d+)\]\s+(.+)$')
SPACE = '{http://www.w3.org/XML/1998/namespace}space'


def style_map(styles):
    return {s.find(W+'name').get(W+'val').lower(): s for s in styles.findall(W+'style')
            if s.find(W+'name') is not None}


def style_id(style):
    return style.get(W+'styleId')


def font(parent, chinese, points):
    """Use explicit font slots, not theme fonts or an eastAsia hint on Latin symbols."""
    rpr = parent.find(W+'rPr')
    if rpr is None:
        rpr = ET.Element(W+'rPr')
        parent.insert(0 if parent.tag == W+'r' else len(parent), rpr)
    fonts = prop(rpr, 'rFonts')
    fonts.attrib = {W+k: ROMAN for k in ('ascii', 'hAnsi', 'cs')}
    fonts.set(W+'eastAsia', chinese)
    for key in ('sz', 'szCs'):
        prop(rpr, key, val=str(2*points))
    prop(rpr, 'lang', val='en-US', eastAsia='zh-CN')


def indent(pp, **attrs):
    prop(pp, 'ind').attrib = {W+k: str(n) for k, n in attrs.items()}


def flush(pp, alignment):
    indent(pp, left=0, right=0, firstLine=0, firstLineChars=0)
    prop(pp, 'jc', val=alignment)


def format_styles(styles, numbering, sample):
    # The reviewed file still has the sample's linked list. A second, direct list
    # overrode it with empty level texts on levels 2 and 3 after a Word save.
    st, ref = style_map(styles), style_map(sample)
    heading = {}
    for i in range(3):
        key = f'heading {i+1}'
        style = st[key]
        size = int(ref[key].find(W+'rPr/'+W+'sz').get(W+'val')) // 2
        heading[style_id(style)] = (i, size)
        font(style, HEI, size)
        pp = style.find(W+'pPr')
        flush(pp, 'left' if i else 'center')
        prop(pp, 'spacing').attrib = dict(ref[key].find(W+'pPr/'+W+'spacing').attrib)
        num_id = pp.find(W+'numPr/'+W+'numId').get(W+'val')
        num = numbering.find(f'{W}num[@{W}numId="{num_id}"]')
        aid = num.find(W+'abstractNumId').get(W+'val')
        abstract = numbering.find(f'{W}abstractNum[@{W}abstractNumId="{aid}"]')
        lvl = abstract.find(f'{W}lvl[@{W}ilvl="{i}"]')
        assert lvl.find(W+'pStyle').get(W+'val') == style_id(style)
        assert lvl.find(W+'lvlText').get(W+'val') == '.'.join(f'%{k+1}' for k in range(i+1))
        font(lvl, HEI, size)
        toc = st[f'toc {i+1}']
        font(toc, SONG, 12)
        tp = b.paragraph_properties(toc)
        indent(tp, firstLine=0, firstLineChars=0, left=480*i)
        prop(tp, 'spacing', before='0', after='0', line='400', lineRule='exact')
    for style in styles.findall(W+'style'):
        name = style.find(W+'name')
        if name is not None and name.get(W+'val').lower() in ('normal', 'first paragraph', 'body text'):
            font(style, SONG, 12)
            pp = b.paragraph_properties(style)
            prop(pp, 'spacing', line='400', lineRule='exact', before='0', after='0')
            # A default firstLineChars overrides tabs and hanging indents in Word.
            indent(pp, firstLine=480)
    font(st['caption'], HEI, 10)
    flush(b.paragraph_properties(st['caption']), 'center')
    font(st['compact'], SONG, 10)
    flush(b.paragraph_properties(st['compact']), 'center')
    return heading, style_id(st['caption'])


def run(parent, value, face, size):
    r = ET.SubElement(parent, W+'r')
    font(r, face, size)
    if value == '\t':
        ET.SubElement(r, W+'tab')
    else:
        ET.SubElement(r, W+'t', {SPACE: 'preserve'}).text = value


def sequence(p, kind, chapter, index, face, size):
    """Match the template's STYLEREF + SEQ fields, with a cached result for other readers."""
    for code, value in [(r'STYLEREF 1 \s', chapter), (rf'SEQ {kind} \* ARABIC \s 1', index)]:
        if code.startswith('SEQ'):
            run(p, '-', face, size)
        field = ET.SubElement(p, W+'fldSimple', {W+'instr': f' {code} ', W+'dirty': 'true'})
        run(field, str(value), face, size)


def equation(p, chapter, index, width):
    # Two independent tab stops anchor the formula and the number to the text
    # area. The number never contributes to the width of the centered formula.
    pp = b.paragraph_properties(p)
    flush(pp, 'left')
    prop(pp, 'keepLines')
    prop(pp, 'spacing', before='100', after='100', line='240', lineRule='auto')
    tabs = prop(pp, 'tabs')
    tabs.clear()
    for align, position in [('center', width//2), ('right', width)]:
        ET.SubElement(tabs, W+'tab', {W+'val': align, W+'pos': str(position)})
    display = p.find(M+'oMathPara')
    math, = display.findall(M+'oMath')
    p.remove(display)
    run(p, '\t', SONG, 12)
    p.append(math)
    run(p, '\t', SONG, 12)
    run(p, '(', SONG, 12)
    sequence(p, 'Equation', chapter, index, SONG, 12)
    run(p, ')', SONG, 12)


def caption(p, match, sid):
    kind, chapter, index, label = match.groups()
    pp = b.paragraph_properties(p)
    prop(pp, 'pStyle', val=sid)
    flush(pp, 'center')
    prop(pp, 'keepLines')
    prop(pp, 'keepNext', val='1' if kind == '表' else '0')
    prop(pp, 'spacing', before='50', after='60', line='320', lineRule='exact')
    for child in p.findall(W+'r'):
        p.remove(child)
    run(p, kind, HEI, 10)
    sequence(p, kind, chapter, index, HEI, 10)
    run(p, '  '+label, HEI, 10)


# Relative widths for narrow identifiers, long descriptions and decimal columns.
COLUMNS = {
    '1-1': (14, 32, 54), '2-1': (31, 33, 14, 22), '2-2': (23, 26, 23, 28),
    '2-3': (16, 46, 38), '2-4': (14, 24, 28, 34),
    '3-1': (21, 25, 23, 31), '3-2': (35, 133, 122, 125), '3-3': (14, 21, 31, 34),
    '3-4': (16, 21, 29, 34), '3-5': (16.5, 41.5, 42),
    '4-1': (15, 42, 43), '4-2': (21, 24, 22, 33), '4-3': (13, 30, 30, 27),
    '4-4': (14, 44, 42), '4-5': (18, 21, 24, 37), '4-6': (19, 42, 39),
    '4-7': (10, 26, 15, 17, 17, 15), '4-9': (14, 24, 17, 20, 25),
    '4-13': (11, 17, 14, 16, 19, 23), '4-14': (18, 19, 19, 22, 22),
    '4-15': (37, 21, 21, 21), '5-1': (14, 43, 43),
}

# Natural clause boundaries for the longest cells. Word's default CJK wrapping
# can otherwise leave a single character on its own line in these columns.
CELL_BREAKS = {
    '1-1': ('需相机基线和公共视场；', '镜面回光缺失或多界面回波；', '同帧强度和'),
    '2-2': ('表面、材料或', '已知正面照明', '法向、深度与', '同步双视点', '视差、法向', '有尺度的表面',
            '需检查深度参考', '核对光源、视角', '偏振与粗深度', '多视图偏振', '区分重建时间与'),
    '2-4': ('单机斜视时，', '光强拟合、朝向与尺寸', '可换任务头不能证明', '同帧消融不能区分'),
    '3-1': ('换姿态后', '改变入射偏振', '带定位基准的', '两处可重复', '同一灯位的', '信噪比、饱和率、',
            '方向响应的独立性、', '相机位姿、', '同一传感器，', '可见面比例、', '复位误差、'),
    '3-3': ('局部方向歧义', '弱光和跨边缘', '朝向准确但', '屏蔽预训练特征；', '角误差、级差、', '冻结编码器，',
            '仅法向、联合监督、', '法向MAE、全模型参数、', '边界高度误差及', '直接相加、拼接、'),
    '3-4': ('普通光，', '工件不动，', '相同射线', '混合界面或低调制处'),
    '3-5': ('统一相机坐标与前景，', '同一硬件、分辨率和精度，', '从曝光到几何输出，',
            '高度MAE、边缘MAE、', '完整参数、网络时延、'),
    '4-1': ('近距参考Schneider 23 mm；', '全局快门，', 'LUCID PHX050S-QC，'),
    '4-3': ('外径76 mm、高80 mm、', '漫反射与GGX'),
    '4-4': ('36件训练、6件开发、', '光源与相机四组对照，'),
    '4-6': ('相同光场、三档采样、', '14种单帧、3种静态四帧，', '同批物体，普通RGB与偏振', '两项恢复任务、三种特征、',
            '区分主动偏振、灯态输入', '区分输入、容量、门控'),
    '4-9': ('正交平均与普通光', '四灯共同', '简化光度立体'),
    '5-1': ('按原方案复核关键结果，整理数据、', '交付复现材料、系统演示、',
            '在同一批实物上复核单帧法向网络、', '固定主模型、工作照明、'),
}


def body_fonts(p, face, points):
    for r in p.iter(W+'r'):
        for t in r.findall(W+'t'):
            # Fullwidth arithmetic signs do not exist in Times New Roman.
            t.text = (t.text or '').translate(str.maketrans('／＋＝', '/+='))
        font(r, face, points)


def table_layout(table, key, width):
    props = table.find(W+'tblPr')
    prop(props, 'jc', val='center')
    prop(props, 'tblW', w=str(width), type='dxa')
    margins = prop(props, 'tblCellMar')
    padding = '40' if key=='3-2' else '60'
    for side in ('left', 'right', 'top', 'bottom'):
        prop(margins, side, w=padding if side in ('left', 'right') else '0', type='dxa')
    borders = prop(props, 'tblBorders')
    borders.clear()
    for name in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        outer = name in ('top', 'bottom')
        b.set_border(borders, name, 'single' if outer else 'nil', size='12' if outer else None)
    grid = table.find(W+'tblGrid').findall(W+'gridCol')
    weights = COLUMNS.get(key, (28, 18, 18, 18, 18))
    widths = [round(width*n/sum(weights)) for n in weights]
    widths[-1] += width-sum(widths)
    for col, value in zip(grid, widths, strict=True):
        col.set(W+'w', str(value))
    rows = table.findall(W+'tr')
    for i, row in enumerate(rows):
        rp = prop(row, 'trPr')
        prop(rp, 'cantSplit')
        if i == 0:
            prop(rp, 'tblHeader')
        for j, cell in enumerate(row.findall(W+'tc')):
            cp = cell.find(W+'tcPr')
            prop(cp, 'tcW', w=str(widths[j]), type='dxa')
            prop(cp, 'vAlign', val='center')
            for old in cp.findall(W+'tcBorders'):
                cp.remove(old)
            if i == 0:
                b.set_border(prop(cp, 'tcBorders'), 'bottom', 'single', size='6')
            for p in cell.findall(W+'p'):
                pp = b.paragraph_properties(p)
                descriptive = i and j and (key in {'1-1', '2-2', '2-3', '2-4', '3-1', '3-2', '3-3',
                                        '3-4', '3-5', '4-1', '4-3', '4-4', '4-6', '5-1'} or (key == '2-1' and j == 1))
                flush(pp, 'left' if descriptive else 'center')
                space = '40' if key in CELL_BREAKS else '25'
                prop(pp, 'spacing', before=space, after=space, line='280', lineRule='exact')
                prop(pp, 'autoSpaceDE', val='0')
                prop(pp, 'autoSpaceDN', val='0')
                prop(pp, 'keepNext', val='1' if i+1 < len(rows) else '0')
                prop(pp, 'keepLines')
                value = text(p)
                for prefix in CELL_BREAKS.get(key, ()):
                    if value.startswith(prefix) and len(value) > len(prefix):
                        for r in p.findall(W+'r'):
                            p.remove(r)
                        run(p, prefix, SONG, 10)
                        ET.SubElement(ET.SubElement(p, W+'r'), W+'br')
                        run(p, value[len(prefix):], SONG, 10)
                        break
                body_fonts(p, HEI if i == 0 else SONG, 10)


def illustrated_parts(src, doc):
    import report_labels

    targets = {r.get('Id'): 'word/'+r.get('Target') for r in ET.fromstring(src.read('word/_rels/document.xml.rels'))}
    names = re.findall(r'!\[[^\]]*\]\(([^)]+\.png)\)', SOURCE.with_suffix('.md').read_text(encoding='utf8'))
    placements, widths, images = {}, {}, {}
    for file, obj in zip(names, doc.iter(WP+'inline'), strict=True):
        key = Path(file).stem
        part = targets[obj.find('.//'+b.A+'blip').get(b.R+'embed')]
        placements[key] = part, obj
        widths[key] = int(obj.find(WP+'extent').get('cx'))/12700
        images[key] = Image.open(BytesIO(src.read(part))).convert('RGB')
    parts = {}
    for key, img in report_labels.prepare(images, widths).items():
        part, obj = placements[key]
        buf = BytesIO()
        img.save(buf, format='PNG', dpi=(img.width*72/widths[key],)*2)
        parts[part] = buf.getvalue()
        for size in (obj.find(WP+'extent'), obj.find('.//'+b.A+'xfrm/'+b.A+'ext')):
            size.set('cy',str(round(int(size.get('cx'))*img.height/img.width)))
    return parts


def typeset(target):
    with ZipFile(SOURCE) as src, ZipFile(brief.REF) as template:
        doc, ns = b.xml_root(src.read('word/document.xml'))
        styles, sns = b.xml_root(src.read('word/styles.xml'))
        nums, nns = b.xml_root(src.read('word/numbering.xml'))
        levels, cap_id = format_styles(styles, nums, ET.fromstring(template.read('word/styles.xml')))
        body = doc.find(W+'body')
        section = body.find(W+'sectPr')
        sample = ET.fromstring(template.read('word/document.xml')).find(W+'body/'+W+'sectPr')
        for name in ('pgSz', 'pgMar', 'docGrid'):
            section.find(W+name).attrib = dict(sample.find(W+name).attrib)
        mar = section.find(W+'pgMar')
        width = int(section.find(W+'pgSz').get(W+'w')) - sum(int(mar.get(W+k)) for k in ('left','right','gutter'))
        flush(b.paragraph_properties(next(p for p in body if text(p) == '目录')), 'center')
        blocks = list(body)
        start = next(i for i, p in enumerate(blocks) if text(p) == v.CHAPTERS[0])
        chapter = index = 0
        for pos, p in enumerate(blocks[start:], start):
            prev = blocks[pos-1]
            if p.tag == W+'tbl':
                table_layout(p, text(prev).split()[0][1:], width)
                continue
            if p.tag != W+'p':
                continue
            pp = b.paragraph_properties(p)
            sid = pp.find(W+'pStyle')
            sid = sid.get(W+'val') if sid is not None else None
            content = text(p)
            if sid in levels:
                level, size = levels[sid]
                for override in pp.findall(W+'numPr'):
                    pp.remove(override)
                flush(pp, 'left' if level else 'center')
                prop(pp, 'keepNext')
                if content in ('单曝光偏振观测的价值', '几何与图像恢复之间的任务共享',
                               '单曝光观测与照明前置实验', '光源与接收端的交叉试验',
                               '轻量双分支网络与物理引导训练', 'Mueller矩阵与光度立体解释',
                               '偏振信息共享与任务头替换'):
                    prop(pp,'pageBreakBefore')
                body_fonts(p, HEI, size)
                if level == 0:
                    chapter, index = chapter+1, 0
            elif match := CAPTION.fullmatch(content):
                assert int(match[2]) == chapter
                caption(p, match, cap_id)
            elif p.find('.//'+WP+'inline') is not None:
                flush(pp, 'center')
                prop(pp, 'keepNext')
            elif p.find(M+'oMathPara') is not None:
                index += 1
                prop(b.paragraph_properties(prev), 'keepNext')
                prop(b.paragraph_properties(prev), 'keepLines')
                equation(p, chapter, index, width)
            elif ref := REFERENCE.fullmatch(content):
                indent(pp, left=480, hanging=480)
                prop(pp, 'jc', val='left')
                prop(pp, 'spacing', before='180', after='0', line='400', lineRule='exact')
                ET.SubElement(prop(pp, 'tabs'), W+'tab', {W+'val': 'left', W+'pos': '480'})
                for r in p.findall(W+'r'):
                    p.remove(r)
                run(p, f'[{ref[1]}]', SONG, 12)
                run(p, '\t', SONG, 12)
                run(p, ref[2], SONG, 12)
            else:
                indent(pp, left=0, right=0, firstLine=480, firstLineChars=200)
                prop(pp, 'spacing', line='400', lineRule='exact', before='0', after='0')
                prop(pp, 'jc', val='both')
                if chapter <= 3 or content.startswith(('在每步16帧的多灯态','在368个开发来源组中')):
                    prop(pp,'keepLines')
                body_fonts(p, SONG, 12)
        parts = illustrated_parts(src, doc)
        parts.update({'word/document.xml': b.xml_bytes(doc, ns), 'word/styles.xml': b.xml_bytes(styles, sns),
                      'word/numbering.xml': b.xml_bytes(nums, nns)})
        for name in src.namelist():
            if re.fullmatch(r'word/footer\d+\.xml', name):
                footer, fns = b.xml_root(src.read(name))
                for p in footer.findall(W+'p'):
                    if p.find('.//'+W+'instrText') is not None:
                        flush(b.paragraph_properties(p), 'center')
                        body_fonts(p, SONG, 10)
                parts[name] = b.xml_bytes(footer, fns)
        with ZipFile(target, 'w', ZIP_DEFLATED) as out:
            for item in src.infolist():
                out.writestr(item, parts[item.filename] if item.filename in parts else src.read(item))


def build():
    with tempfile.TemporaryDirectory(dir=v.REPORT, prefix='.type-') as tmp:
        docx, pdf = Path(tmp)/OUTPUT.name, Path(tmp)/PDF.name
        typeset(docx)
        b.update_toc_and_export_word(docx, pdf)
        b.sanitize_docx_metadata(docx)
        check_content(docx)
        b.publish_artifact_pair(docx, pdf, OUTPUT, PDF)


def check_content(docx):
    """Check the Word round-trip, including the cached results of the chapter fields."""
    b.verify_equation_roundtrip(docx, b.equation_signatures(SOURCE))

    def body(path):
        with ZipFile(path) as src:
            blocks = list(ET.fromstring(src.read('word/document.xml')).find(W+'body'))
        return blocks[next(i for i,p in enumerate(blocks) if text(p) == v.CHAPTERS[0]):]

    chapter = index = 0
    numbers = []
    for old, new in zip(body(SOURCE), body(docx), strict=True):
        assert old.tag == new.tag
        if text(old) in v.CHAPTERS:
            chapter, index = chapter+1, 0
        if old.find(M+'oMathPara') is not None:
            index += 1
            numbers.append(f'({chapter}-{index})')
            assert text(new) == numbers[-1]
            assert new.find(M+'oMath') is not None
            assert len(new.findall(W+'r/'+W+'tab')) == 2
        else:
            assert v.compact(text(old)) == v.compact(text(new)), text(old)[:48]
        if new.tag == W+'tbl':
            for cell in new.find(W+'tr').findall(W+'tc'):
                rule = cell.find(W+'tcPr/'+W+'tcBorders/'+W+'bottom')
                assert rule.get(W+'val') == 'single' and rule.get(W+'sz') == '6'
    return numbers


def check():
    numbers = check_content(OUTPUT)
    md = SOURCE.with_suffix('.md')
    with tempfile.TemporaryDirectory(dir=v.TEMP, prefix='type-check-') as tmp:
        record = Path(tmp)/'report.json'
        brief.check(md, OUTPUT, PDF, dict(references=71, paired={}, record=record, required=numbers,
                                        supporting=[SOURCE.name,brief.REF.name]))
        info = json.loads(record.read_text(encoding='utf8'))
    expected, levels = [], [0,0,0]
    for hashes in re.findall(r'^(#{1,3}) ', md.read_text(encoding='utf8'), re.M):
        depth = len(hashes)
        levels[depth-1] += 1
        levels[depth:] = [0]*(3-depth)
        expected.append('.'.join(map(str,levels[:depth])))
    assert [entry.split()[0] for entry in info['toc']] == expected
    print(f"{len(expected)} numbered headings, {len(numbers)} numbered display equations, "
          f"{info['equations']-len(numbers)} inline expressions")


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--build', action='store_true')
    if cli.parse_args().build:
        build()
    check()
