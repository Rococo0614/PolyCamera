"""Build/check the short single-frame report in Windows Word. Keeps its own release record."""
import argparse
import json
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

import numpy as np

import build_opening_report as b
import verify_opening_report_v3 as v

STEM = '开题报告_v3_精简版'
REF = v.REPORT/'硕士生选题报告样稿-202111修订(2025).docx'
MD, DOCX, PDF = [v.REPORT/(STEM+suffix) for suffix in ('.md','.docx','.pdf')]
RESULTS = v.REPORT/'dofp_resolution'
W = v.W


def layout(docx, breaks=None):
    """Keep short experimental tables intact and avoid orphaned final references."""
    tmp = docx.with_suffix('.temp')
    with ZipFile(docx) as z, ZipFile(tmp,'w') as out:
        doc,ns = b.xml_root(z.read('word/document.xml'))
        body = doc.find(W+'body')
        active = False
        for block in body:
            text = b.word_text(block)
            if text == v.CHAPTERS[0]: active = True
            if not active: continue
            if block.tag==W+'tbl':
                for tr in block.findall(W+'tr')[:-1]:
                    for p in tr.iter(W+'p'):
                        b.set_property(b.paragraph_properties(p),'keepNext')
            elif block.tag==W+'p':
                props=b.paragraph_properties(block)
                b.set_property(props,'widowControl',val='1')
                if re.match(r'^\[\d+\]\s',text):
                    b.set_property(props,'spacing',before='110' if breaks is not None else '65')
                if text in (breaks if breaks is not None else ('光学仿真与模拟采图','双分支法向恢复网络','单帧表面法向恢复结果',
                            '与大主干网络的同条件测试','从表面法向到三维重建','积分与尺度约束')):
                    b.set_property(props,'pageBreakBefore')
        for item in z.infolist():
            out.writestr(item,b.xml_bytes(doc,ns) if item.filename=='word/document.xml' else z.read(item))
    tmp.replace(docx)


def build(md=MD, output=DOCX, pdf_output=PDF, breaks=None):
    with tempfile.TemporaryDirectory(dir=v.REPORT,prefix='.brief-') as folder:
        docx,pdf = Path(folder)/output.name,Path(folder)/pdf_output.name
        cmd = [v.find_pandoc(),str(md),'--from=markdown+raw_attribute-implicit_figures','--to=docx',
               f'--reference-doc={REF}',f'--resource-path={v.REPORT}','--metadata=lang:zh-CN',f'--output={docx}']
        subprocess.run(cmd,check=True)
        b.repair_pandoc_image_relationships(docx)
        b.prepare_docx(docx)
        b.preserve_cover_and_number_headings(docx,REF,None)
        b.finalize_report_layout(docx,number_front_matter=True)
        layout(docx,breaks)
        b.sanitize_docx_metadata(docx)
        b.update_toc_and_export_word(docx,pdf)
        b.sanitize_docx_metadata(docx)
        b.publish_artifact_pair(docx,pdf,output,pdf_output)


def verify_data(text):
    paired = v.load(RESULTS/'backbone_pair.json')
    assert paired['scripts_sha256']==v.digest(v.ROOT/'polar_representation/scripts/compare_lucid_backbones.py')
    pilot = v.load(RESULTS/'summary.json')
    assert paired['test']==pilot['test'] and len(paired['test'])==12
    metrics = {}
    for key in ('B0','B2'):
        rows = [r for r in paired['runs'] if r['key']==key]
        assert [r['seed'] for r in rows]==[601,602,603]
        for r in rows:
            assert r['schedule']==pilot['schedule_sha256'][str(r['seed'])]
            if key=='B0':
                record = next(x for x in pilot['models'] if x['name']=='normal_2448_polar' and x['seed']==r['seed'])
                assert record['weights_sha256']==r['weights']
        values=np.array([r['test_metrics'] for r in rows])
        assert values.shape==(3,12,3)
        metrics[key]=values[:,:,0]
        for x in [values[:,:,0].mean(),*values[:,:,0].mean(0).reshape(3,4).mean(1)]:
            assert f'{x:.3f}°' in text
        count=sum(paired['counts'][key])
        assert f'{count/1e6:.3f} M' in text
        for scope in ('model','raw'):
            blocks=np.array([row['ms'] for row in paired['timing'] if row['key']==key and row['scope']==scope])
            assert blocks.shape==(9,60)
            for t in [np.median(blocks,axis=1).mean(),np.percentile(blocks,95)]:
                assert f'{t:.3f}' in text
    diff=(metrics['B0']-metrics['B2']).mean(0).reshape(3,4)
    draws=np.random.default_rng(1902).integers(0,4,(10000,3,4))
    boot=diff[np.arange(3)[None,:,None],draws].mean((1,2))
    for x in (diff.mean(),*np.percentile(boot,[2.5,97.5])):
        assert f'{x:.3f}°' in text
    frozen=v.load(v.ASSETS/'qualitative_metrics.json')['rows']
    for name in ('02278_1Sho_004','01882_1Tea_001','00877_1Sta_002'):
        r=[x for x in frozen if x.get('sample_id')==name and x['family']=='k1']
        assert {x['mode'] for x in r}=={'legacy_polar','shared_k1'}
        assert all(x['seed']==20261206 for x in r)
    return paired['summary']


def check(source=MD,word_file=DOCX,pdf_file=PDF,edition=None):
    md=source.read_text(encoding='utf8')
    body,refs=md.split('# 参考文献',1)
    if edition is None:
        assert refs==(v.REPORT/'开题报告_v3_单帧重建版.md').read_text(encoding='utf8').split('# 参考文献',1)[1]
    nrefs=60 if edition is None else edition['references']
    assert [int(n) for n in re.findall(r'^\[(\d+)\] ',refs,re.M)]==list(range(1,nrefs+1))
    assert list(dict.fromkeys(i for g in re.findall(r'\[([\d,-]+)\]',body) for i in v.expand(g)))==list(range(1,nrefs+1))
    assert not re.search('TT0[0-7]|v7_field_comparison|speos_polarization_matrix_evidence|hardware_cad|hardware_selection',md)
    images=re.findall(r'!\[[^\]]*\]\(([^)]+\.png)\)',md)
    assert len(images)==len(set(images))==len(v.captions(md,'图'))
    headings=re.findall(r'^#{1,3} (.+?)(?: \{[^}]*\})?$',md,re.M)
    for kind in ('图','表'):
        caps=v.captions(body,kind)
        assert all((int(a),int(c)) in caps for a,c in re.findall(kind+r'(\d+)-(\d+)',body))
    pair=verify_data(md) if edition is None else edition['paired']
    pages=subprocess.check_output([v.find_pdf_tool('pdftotext'),'-layout',str(pdf_file),'-']).decode('utf8').strip().split('\f')
    norm=[v.compact(p) for p in pages]
    print('PDF',len(pages),'pages')
    assert all(p for p in norm) and 43<=len(pages)<=47
    start=next(i for i,page in enumerate(norm) if page.startswith('1选题背景、意义'))
    toc=[]
    for i,page in enumerate(pages[1:start],1):
        assert page.strip().endswith(v.roman(i))
        for line in page.splitlines():
            match=re.fullmatch(r'\s*(.*?)\.{3,}\s*(\d+)\s*',line)
            if match:toc.append((match[1].strip(),int(match[2])))
    assert [v.compact(re.sub(r'^\d+(?:\.\d+)*\s+','',k)) for k,n in toc]==list(map(v.compact,headings))
    for k,n in toc:
        assert v.compact(k) in norm[start+n-1],k
    for n,page in enumerate(pages[start:],1):
        assert page.strip().splitlines()[-1].strip()==str(n)
    with ZipFile(word_file) as z, ZipFile(REF) as template:
        assert z.testzip() is None
        for f in z.namelist():
            if f.endswith(('.xml','.rels')):ET.fromstring(z.read(f))
        word=ET.fromstring(z.read('word/document.xml')).find(W+'body')
        original=ET.fromstring(template.read('word/document.xml')).find(W+'body')
        def cover(content):
            signature=[]
            for item in content:
                if v.word_text(item) in ('目录','填写说明'):break
                signature.append((item.tag,v.compact(v.word_text(item))))
            return signature
        assert cover(word)==cover(original)
        assert len(word.findall('.//'+v.WP+'inline'))==len(images)
        first=next(i for i,p in enumerate(word) if v.word_text(p)==v.CHAPTERS[0])
        tables=[x for x in list(word)[first:] if x.tag==W+'tbl']
        assert len(tables)==len(v.captions(md,'表'))
        for table in tables:
            assert table.find(W+'tr/'+W+'trPr/'+W+'tblHeader') is not None
            assert all(r.find(W+'trPr/'+W+'cantSplit') is not None for r in table.findall(W+'tr'))
            borders=table.find(W+'tblPr/'+W+'tblBorders')
            for edge in ('top','bottom','insideH','insideV','left','right'):
                assert borders.find(W+edge).get(W+'val')==('single' if edge in ('top','bottom') else 'nil')
        caps=[v.visible_text(x) for x in list(word)[first:] if x.tag==W+'p' and re.match(r'^[图表]\d+-\d+\s',v.word_text(x))]
        assert len(caps)==len(tables)+len(images)
        for cap in caps:assert any(v.compact(cap) in s for s in norm[start:]),cap
        required=('3.536°','3.134°','4.712','8.091','6.92倍','0.402°','12.141','15.478','Plug-and-Play') if edition is None else edition['required']
        for k in required:
            assert k in v.compact(v.word_text(word)) and k in ''.join(norm),k
    assert [int(i) for i in re.findall(r'^\s*\[(\d+)\]\s','\n'.join(pages[start:]),re.M)]==list(range(1,nrefs+1))
    supporting=['dofp_resolution/backbone_pair.json','images/opening_v3/qualitative_metrics.json'] if edition is None else edition['supporting']
    report=dict(pages=len(pages),toc={s:n+start for s,n in toc},figures=len(images),tables=len(tables),
                references=nrefs,equations=len(word.findall('.//'+v.M+'oMath')),paired=pair,
                sha256={s:v.digest(v.REPORT/s) for s in [source.name,word_file.name,pdf_file.name,*images,*supporting]})
    print('Validated',len(toc),'headings;',len(caps),'captions;',report['equations'],'native equations')
    print('Chapter 4:',[(k,n+start) for k,n in toc if k.startswith(('4 ','5 ','单帧表面','与大主干','从表面法向','可插拔'))])
    record=RESULTS/'brief_validation.json' if edition is None else edition['record']
    record.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--build',action='store_true')
    if cli.parse_args().build:build()
    check()
