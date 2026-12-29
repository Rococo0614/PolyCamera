"""Reuse the project point viewer and its controls, packaging only the 12+2 groups."""
from above import *
import base64,json
g=np.load(HERE/'comparison.npz');m=np.load(HERE/'combined.npz');mask=np.load(D/'masks.npz')
def encode(a):
    assert a.min()>-32768 and a.max()<32768
    return base64.b64encode(a.astype('<i2').tobytes()).decode()
nn=np.rint((g['n']+1)*15).astype(int)
normal=nn[:,0]+32*nn[:,1]+1024*nn[:,2]
flag=np.digitize(g['gap'][:3],[1,3]);flag[:,~mask['gt']]=3
key=np.sum(flag*np.array([1,4,16])[:,None],axis=0)
gtcode=encode(np.c_[np.rint(100*g['p']),key,normal])
take=m['pview']<14
err=np.digitize(g['vertex'][take],[1,3]);err[~mask['vertex']]=3
pcode=encode(np.c_[np.rint(m['patch'][take]*100),np.maximum(0,m['pview'][take]-11),err])
rows=list(csv.DictReader((D/'metrics.csv').open(encoding='utf-8-sig')))
def fmt(stage,key):
    r=next(r for r in rows if r['stage']==str(stage) and r['region']==key)
    return [format(float(r['mean']),'.3f'),format(float(r['p95']),'.3f'),format(float(r['within1'])*100,'.1f')]
metrics=[[fmt(i,r) for r in ['gt_to_output','output_to_gt','equal_directions','up_only']] for i in range(12,15)]
text=(HERE/'viewer.template.html').read_text(encoding='utf8')
def block(start,end,value):
    global text
    a=text.index(start);b=text.index(end,a)
    text=text[:a]+value+text[b:]
block('<title>','</title>','<title>顶部与周身 · 透明兔子')
block('<header>','<div class="sheet">','''<header><div><h1>透明兔子 · 顶部与周身</h1><p class="muted">不计脚底接触区，保留下巴、手臂下缘和脚侧。仅使用平视与上方机位。</p></div>
<nav class="nav"><a href="../surface14.ply">14 视角 PLY</a><a href="upper.png">面片对照图</a><a href="metrics.csv">分区统计</a></nav></header>
''')
block('<option value="2"', '</select>', '<option value="2" selected>14 机位 · 再加正上</option>')
block('<footer>', '</footer>','''<footer><span class="em" id="total"></span><br>按三角面面积统计，单位为 mm。浅灰色对应不参与统计的脚底区域。画面保留全部原始面片，未加平面或补洞。</footer>''')
block('let mode=','function stats','''let mode=0,az=-12,el=38,stage=2;
const gap=['#53dac3','#ffb450','#fc675e','#bdc9d1'],src=['#7eacc1','#f1aa3b','#76e2b0'];
''')
block(' const keys=',' draw();', ''' const keys=mode===2?src.slice(0,stage+1):gap;
 $('key').innerHTML=keys.map((c,i)=>'<span><i style="background:'+c+'"></i>'+(mode===2?['水平一圈','斜上 45°','正上']:['≤ 1 mm','1 至 3 mm','> 3 mm','脚底不计'])[i]+'</span>').join('');
 $('note').textContent=['GT 到重建面。用相同的仿真原型标出未被面片充分覆盖的区域，上方为剔除脚底后的整体统计。','重建面到 GT。画面按真实面片顶点的误差着色。统计按三角形面积加权。','上方为重建面到 GT 的误差，颜色区分每个顶点的采集机位。'][mode];
 $('total').textContent='左 → 右　双向平均距离 '+metrics[0][2][0]+' → '+metrics[stage][2][0]+' mm　·　双向 P95 '+metrics[0][2][1]+' → '+metrics[stage][2][1]+' mm　·　朝上表面 1 mm 内覆盖率 '+metrics[0][3][2]+'% → '+metrics[stage][3][2]+'%';
''')
text=text.replace('value="-28"','value="-12"').replace('min="-90" max="90" value="-55"','min="0" max="90" value="38"').replace('data-e="-55">从下看','data-e="90">正上方').replace('Math.max(-90,','Math.max(0,').replace(",'斜上、正上、斜下'",'')
text=text.replace('%%GT%%',gtcode).replace('%%OUT%%',pcode).replace('%%METRICS%%',json.dumps(metrics))
assert '%%' not in text and '斜下' not in text
(D/'viewer.html').write_text(text,encoding='utf8')
