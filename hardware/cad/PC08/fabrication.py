"""Dimensioned review sheets from DXF outlines. Requires reportlab, Windows Chinese fonts."""
from pathlib import Path
from model import *
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A3,landscape
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
import math
pdfmetrics.registerFont(TTFont('cn','C:/Windows/Fonts/msyh.ttc',subfontIndex=0))
pdfmetrics.registerFont(TTFont('hb','C:/Windows/Fonts/msyhbd.ttc',subfontIndex=0))
W,H=landscape(A3)
c=canvas.Canvas('PC08_review.pdf',pagesize=(W,H))
c.setTitle('PC08 透明制品测量装置 · 结构与加工评审图')
ink='#132743';accent='#126c6f';thin='#96aebc';redd='#A84924';muted='#485F75'
def tx(x,y,text,size=12,col=ink,b=False,mid=False):
    face='hb' if b else 'cn';c.setFont(face,size);c.setFillColor(HexColor(col))
    fun=c.drawCentredString if mid else c.drawString
    fun(x*mm,y*mm,text)
def ln(x,y,u,v,col=thin,lw=.65):
    c.setStrokeColor(HexColor(col));c.setLineWidth(lw);c.line(x*mm,y*mm,u*mm,v*mm)
def page(n,title,subtitle):
    tx(15,276,title,22,ink,True);tx(15,265,subtitle,12,muted)
    tx(349,277,'PC08   /   初样评审',14,accent,True);ln(15,259,405,259,accent,1.7)
    ln(15,21,405,21);tx(15,12,'基于稀疏编码照明的透明物体表面三维重建     ·     PC08     /     R1',10,muted)
    tx(193,12,'单位  mm     ·     设计评审稿，待实物接口和公差复核',10,redd);tx(381,12,'%02d   /   06'%n,11,ink,True)
def arr(x,y,items,gap=10,fs=12):
    for t in items:
        if t.startswith('*'):tx(x,y,t[1:],fs+1,accent,True)
        else:tx(x,y,t,fs)
        y-=gap
def img(id,x,y,w,h):
    path=views/(id+'.png');reader=ImageReader(str(path));a,b=reader.getSize();k=min(w/a,h/b)
    c.drawImage(reader,(x+(w-a*k)/2)*mm,(y+(h-b*k)/2)*mm,a*k*mm,b*k*mm)
def dim(x1,y1,x2,y2,txt):
    ln(x1,y1,x2,y2,accent,.65)
    for a,b in [(x1,y1),(x2,y2)]:ln(a-1.6,b-1.6,a+1.6,b+1.6,accent,.9)
    c.saveState();c.translate(.5*(x1+x2)*mm,.5*(y1+y2)*mm)
    if x1==x2:c.rotate(90)
    tx(0,1.8,txt,10,accent,True,True);c.restoreState()
def face(id,x,y,ratio):
    doc=ezdxf.readfile(draw/(id+'.dxf'));m=doc.modelspace();lines=list(m.query('LWPOLYLINE'))
    pts=list(lines[0].get_points('xy')) if lines else [(-80,-80),(80,80)]
    u=min(p[0]for p in pts);v=min(p[1]for p in pts);w=max(p[0]for p in pts)-u;h=max(p[1]for p in pts)-v
    ox=x-u/ratio;oy=y-v/ratio
    if lines:
        c.setStrokeColor(HexColor(ink));c.setLineWidth(1.25);c.rect(x*mm,y*mm,w*mm/ratio,h*mm/ratio)
    for e in m.query('CIRCLE'):
        layer=e.dxf.layer;col={'CUT':ink,'CBORE':redd,'REAM':'#267486','TAP_DRILL':'#046748','LED':'#1d535a'}[layer]
        r=e.dxf.radius/ratio;cx=ox+e.dxf.center.x/ratio;cy=oy+e.dxf.center.y/ratio
        c.setLineWidth(.8 if layer!='LED' else .43);c.setStrokeColor(HexColor(col))
        c.circle(cx*mm,cy*mm,r*mm)
        if layer not in ['LED','CBORE']:
            ln(cx-1.7,cy,cx+1.7,cy,thin,.36);ln(cx,cy-1.7,cx,cy+1.7,thin,.36)
    for px in [x,x+w/ratio]:ln(px,y-10,px,y-1)
    dim(x,y-8,x+w/ratio,y-8,('Ø' if not lines else '')+str(int(w)))
    if lines:
        for py in [y,y+h/ratio]:ln(x-10,py,x-1,py)
        dim(x-8,y,x-8,y+h/ratio,str(int(h)))
def grid(x,y,widths,rows,gap=11,size=11.2):
    for j,row in enumerate(rows):
        if j==0:ln(x,y+gap*.63,x+sum(widths),y+gap*.63,ink,1.1)
        for i,t in enumerate(row):
            wi=pdfmetrics.stringWidth(str(t),'hb' if j==0 else 'cn',size)/mm
            if wi>widths[i]-2:print('cell too long',t,wi,widths[i])
            tx(x+sum(widths[:i])+1,y,str(t),size,accent if j==0 else ink,j==0)
        if j==0 or j==len(rows)-1:ln(x,y-gap*.36,x+sum(widths),y-gap*.36,ink,.65 if j==0 else 1.1)
        y-=gap
page(1,'总装与三组拍摄位置','相机和照明面板装在同一组件上。换位时保持样件固定，拆装测量组件并复核外参。')
img('frame',11,117,136,139);img('head',143,125,115,117)
tx(78,115,'斜上 45° 总装',12,ink,True,True);tx(201,115,'相机与面板组件',12,ink,True,True)
arr(267,244,['*结构组成','底板 390 × 660 × 15，侧板两件 595 × 550 × 12。','相机和面板由两根平直侧条连接，组件宽 320。','侧板净距 322，夹紧处两侧各配 1 mm 可拆垫片。','*安装基准','转台轴线和底板上表面交点为原点，Z 轴向上。','样件中心 O 为 (0, 0, 102)，承载面高度为 62。','相机光心至 O 为 350，发光面至 O 为 100。','*验证状态','已检查三个固定工位的名义实体及孔系。','相机、镜头、发光层按包络预留。渲染省去紧固件。','未计入线束、接插件、载荷变形与实际镜头入瞳。'],10.35,11.4)
ln(15,108,405,108)
for i,(a,t) in enumerate([(0,'水平环扫 12 个方位'),(45,'斜上 45° 补拍'),(90,'正上方补拍')]):
    img('open'+str(a),23+i*132,36,111,69);tx(79+i*132,28,t+'（隐去近侧板）',10.5,muted,False,True)
c.showPage()
page(2,'底板、转台与样件承载盘','A01 底板俯视图和 A04 承载盘俯视图。坐标原点在转台轴线上，水平视角位于负 Y 侧。')
face('A01',40,62,4);tx(40,240,'A01   底板     1 : 4',13,ink,True)
face('A04',169,153,2);tx(169,240,'A04   承载盘     1 : 2',13,ink,True)
arr(160,127,['*A04  6061-T6，厚 12','4 × Ø6.6 通孔，上表面沉孔 Ø11 深 6.5。','孔心 X、Y 分别取 ±25，四种组合。','轴心对齐转台台面，复核螺钉伸出量。','*装配次序','先把转台定位在 A01，再装 A04。','本版 A04 为实心承载面，封住转台中心。','台面与样件之间按实际外形另配定位件。'],10.8,11.2)
arr(269,241,['*A01  6061-T6，厚 15','X 范围 −195 至 195，Y 范围 −465 至 195。','中心开孔 Ø62。支架安装孔分布在 X = ±167。','每排 6 个 Ø6.6 通孔，从底面沉孔 Ø11 深 6.5。','Y 依次为 −425、−310、−185、−65、65、125。','*转台基座安装','样机选用项目已有的 X-RST120AK-DE50 模型。','底板对应 5 个 M6 通螺纹，图中为 Ø5 底孔。'],10.7,11)
grid(269,143,[42,42,44],[['孔号','X','Y'],['1','−25','−62.5'],['2','25','−62.5'],['3','75','−62.5'],['4','−25','62.5'],['5','25','62.5']],11)
arr(269,66,['*接口核查','厂家 STEP 对应孔径为 7，基座法兰局部厚 6。','转台主体朝正 Y，电缆从该侧引出。','按厂家孔图校对螺纹深度、扳手和接线空间。'],10,11)
c.showPage()
page(3,'侧板与换位孔组','A02 两件共用一张正视图，图中横坐标为 Y，纵坐标为 Z。支架换位后按所在孔组重新标定。')
face('A02',31,83,3.75);tx(30,243,'A02   左右侧板     1 : 3.75',13,ink,True)
arr(27,63,['*侧板端面与后横撑','底边在厚度中面钻 6 个 M6 底孔，孔深 23，Y 坐标同 A01。','后横撑 A03 为 322 × 48 × 20，横撑中心 Y = 123，Z = 518。','侧板上两个 Ø6.6 通孔的 Z 坐标为 505 和 531，横撑两端攻 M6。'],10,11)
def num(t):
    a=round(float(t),3);return ('%.3f'%(a if a else 0)).rstrip('0').rstrip('.').replace('-','−')
rr=[['工位','孔型','Y','Z','孔径']]
for it in csv.DictReader(open('stations.csv',encoding='utf-8-sig')):
    rr.append([it['tilt_deg']+'°','夹紧' if it['feature']=='clamp' else '定位',num(it['Y']),num(it['Z']),it['D']])
grid(217,244,[31,36,43,41,33],rr,9.15,10.8)
arr(217,64,['*孔组使用','同一工位每侧 4 个夹紧孔。主定位侧预留圆销和削边销，另一侧随动夹紧。','定位孔按 Ø6 H7 预留，配作后复测。窗口为 Ø179、Ø150 及 Ø140。','侧板范围 Y = −450 至 145，Z = 0 至 550。各孔坐标见 holes.csv。'],10,11)
c.showPage()
page(4,'相机座、连接侧条及定位垫片','B01L、B01R 为镜像沉孔零件。B02 的镜头侧朝向样件。相机安装后以实测光心重新定位。')
tx(30,244,'B01L / B01R   侧条     1 : 2',13,ink,True);face('B01L',32,200,2)
tx(30,169,'B02   相机座板     1 : 2',13,ink,True);face('B02',32,100,2)
tx(31,74,'B03   压板     1 : 1',11,ink,True);face('B03',32,43,1)
tx(133,74,'B06   垫片     1 : 2',11,ink,True);face('B06',135,40,2)
arr(207,244,['*B01L / B01R   321 × 60 × 12','侧条沿光轴的坐标 s 从 104 至 425，图中横坐标为 −s。','4 个 M6 夹紧螺纹，s = 160、390，高度取 ±18。定位孔 s = 222、336。','连接座板的孔位为 s = 321、408，高度 −19.5，通孔 Ø5.5，外侧沉孔 Ø10 深 5.5。','前端面厚度中线加工 2 个 M4，底孔深 17，高度 ±20，用于安装照明面板。','*B02   296 × 108 × 13','两端面在厚度中线攻 M5，底孔深 20，孔距 87。板面 2 个 M4 通螺纹。','压板孔中心 X = ±22，s = 372。相机机身暂取 24 × 24 × 27.35。','*B03 与 B06','压板 62 × 16 × 8，2 个 Ø4.5 通孔，中心距 44。上下各放置 1 mm 软垫。','垫片 26 × 60 × 1 共 4 件，每件 2 个 Ø6.6 通孔，中心距 36。'],10.7,11)
img('headTop',210,25,85,92)
arr(303,100,['*相机固定方式待最终确定','压板用于样机试装。核对机身允许夹持区、','散热与接口后，再定相机座。正上方拍摄','需增加独立止挡及防坠措施。','镜头包络按 Ø24 × 36 预留。若外径增大，','需复核镜头和下方座板的间隙。'],10.8,10.8)
c.showPage()
page(5,'两套通光孔与灯位布局','B04 薄遮光片拟贴合发光层，B05 为发光及支承层预留空间。小孔图沿用仿真灯位，大孔图只保留孔缘外的灯位。')
for x,k in [(33,'64'),(238,'120')]:
    tx(x,241,'B04_'+k+'     1 : 2',13,ink,True);face('B04_'+k,x,139,2)
grid(20,113,[66]+[26]*10+[46],[['曝光编号']+list(range(1,11))+['合计'],['Ø64 版']+[30]*10+[300],['Ø120 版']+[0,0,0,14,18,23,30,30,30,30,175]],10.5,11)
arr(20,74,['*面板装配','遮光片厚 0.10，发光层包络厚 3.90。面板外形 318 × 180，有效照明区域 240 × 160。','安装孔为 4 个 Ø4.5 通孔，中心在 (±154, ±20)。LED 图层为 Ø1 出光孔。','金属薄片贴合支承层，先以短条试片核查亮度、串光和边缘出射角。'],11,10.6)
arr(223,74,['*大孔工况','灯心距面板中心至少 62。前 3 帧原灯位全部落在通光区内，需重编时序。','保留 175 个灯位仅表示几何筛选结果。覆盖率和精度须重新仿真。','B05 的电路、接插件、扩散层、支承与热设计待样片验证。'],11,10.6)
c.showPage()
page(6,'装配与校核记录','读取生成的 STEP，检查实体、机械间隙与视场包络。下表为当前图纸名义尺寸下的几何计算结果。')
res=json.loads(Path('check.json').read_text(encoding='utf-8'))
rows=[['工位','光心 (Y, Z)','面板中心 (Y, Z)','面板至样件','面板至承载盘','针孔所需孔径','干涉对数']]
for a,d in res['views'].items():
    coord=lambda k:'('+', '.join(num(q)for q in d[k])+')'
    rows.append([a+'°',coord('axis_YZ_mm'),coord('panel_YZ_mm'),d['panel_sample_min_mm'],d['panel_table_min_mm'],d['aperture_required_diam_pin_mm'],len(d['interferences'])])
grid(16,244,[32,70,73,58,58,57,36],rows,12,11.6)
arr(16,188,['*01   结构装配顺序','先在底板上安装转台，再固定承载盘。两块直侧板与底板及后横撑连接。','组件在架外预装相机、座板、侧条和灯板，移入工位后再塞入夹紧垫片。','由外部托架承重，插入主定位销后夹紧两侧。换位时托住组件后再松开。','*02   几何复核','转台采用厂家 STEP，其余结构件由截面拉伸、通孔及端面切除生成。','侧板最内侧 X = ±161。拆下两边垫片后，相机组件每侧名义间隙 1。','后横撑最前缘 Y = 113，正上方插入的面板后缘 Y = 90，相差 23。','*03   复测与对齐','每次换位复拍标定板，检查光轴偏移、面板位置及标定误差。','用标准球和平板分别测量重复装夹误差、斜距偏差及平面间距。'],12.5,11.2)
arr(216,188,['*04   视场核算','样件按直径 120、高 80 的圆柱包络。光心至面板、样件中心的距离','分别为 250 和 350。将圆柱端面边缘投影到面板，取最大半径的两倍。','以 4760 像素等效焦距计算，全包络的最大像高约为 1002 像素。','1184 × 1184 的中心裁区需扩大，并结合实物入瞳和畸变留出余量。','*05   加工前的核对事项','检查侧板平行度、薄板变形、分度误差、换位刚度及安装平台承载能力。','复核螺钉有效啮合、定位销配合、镜头外形、线束和防坠结构。','*06   文件使用','DXF 按 1 : 1 导出。详见 STEP、孔位表、端面孔表与 BOM。','两套 B04、B05 为替换件。图中尺寸以毫米计，禁止按屏幕比例量取。'],12.5,11.2)
c.showPage();c.save()
