"""Single flat panel at B. The old arc IDs are also shown as a row-major control.
Forward model only: ideal front reflection, not measured multi-source AoLP.
"""
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle
from geometry import C, O, unit, length, forward, savecsv
from screens import Screen
from aolp_geometry import gate, read

HERE=Path(__file__).resolve().parent
OUT=HERE/"panel_10x10"
OUT.mkdir(exist_ok=True)
panel=Screen(40,90,200)
idx=np.arange(100)
rows,cols=idx//10,idx%10
# Face-on diagram. Coordinates from upper left, positive right and down.
u,v=12+24*cols,8+16*rows
L=panel.c+(u-120)[:,None]*panel.axes[0]+(80-v)[:,None]*panel.axes[1]
points,image=forward(L)
ray=unit(points-C)
pol=unit(np.cross(ray,unit(points-O)))
angles=gate(ray,pol,C,L)
dist=length(L[:,None]-L[None,:])
assert np.allclose((L-panel.c)@panel.axes[2],0)
assert np.allclose(angles.diagonal(),0,atol=1e-7)
old=read(HERE/'coverage_notes/arc100_aolp_groups.csv')
assert [int(x['led_id']) for x in old]==list(range(1,101))
oldframe=np.array([int(x['proposed_frame']) for x in old])

def candidates():
    # Generate a row-permutation of columns with pairwise separation.
    ok=(np.minimum(angles,angles.T)>=4.)&(dist>=50.5)&(cols[:,None]!=cols)
    def extend(chosen,allowed):
        n=len(chosen)
        if n==10:
            yield chosen
            return
        for i in np.flatnonzero(allowed[10*n:10*n+10]):
            j=10*n+int(i)
            yield from extend(chosen+[j],allowed&ok[j])
    return list(extend([],np.full(100,True)))

def exact_cover(sets):
    # Algorithm X. A bit represents one position or one allowed ten-point set.
    contains=[0]*100
    occupied=[]
    for i,row in enumerate(sets):
        for j in row:contains[j]|=1<<i
        occupied.append(sum(1<<j for j in row))
    conflicts=[0]*len(sets)
    for i,row in enumerate(sets):
        for j in row:conflicts[i]|=contains[j]
    def search(left,available):
        if not left:return []
        todo=left
        best=available
        while todo:
            bit=todo&-todo
            todo-=bit
            opts=contains[bit.bit_length()-1]&available
            if not opts:return None
            if opts.bit_count()<best.bit_count():best=opts
        while best:
            bit=best&-best
            best-=bit
            i=bit.bit_length()-1
            rest=search(left^occupied[i],available&~conflicts[i])
            if rest is not None:return [sets[i]]+rest
        return None
    chosen=search((1<<100)-1,(1<<len(sets))-1)
    assert chosen is not None
    return np.array(sorted(chosen))

def plot(frames,file,title):
    plt.rcParams.update({'font.family':['Microsoft YaHei','DejaVu Sans'],'axes.unicode_minus':False})
    fig=plt.figure(figsize=(19,7.3),facecolor='#F1F5F7')
    ink='#102F42'
    fig.text(.028,.921,title,size=23,weight='bold',color=ink)
    fig.text(.028,.863,'同一块 240 × 160 mm 面板的正视图     /     10 行 × 10 列     /     从左上角逐行编号 1 至 100',
             size=13,color='#415F73')
    fig.text(.972,.914,'每帧 10 点     ×     10 帧',size=16,ha='right',weight='bold',color='#007365')
    for t,lit in enumerate(frames):
        x=.028+.192*(t%5)
        y=.500 if t<5 else .113
        h=.176*19/7.3*2/3
        ax=fig.add_axes([x,y,.176,h])
        ax.set_xlim(0,240);ax.set_ylim(160,0);ax.set_aspect('equal')
        ax.set_xticks([]);ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_color('#CCD8DF')
            spine.set_linewidth(.85)
        ax.set_facecolor('#FFFFFF')
        ax.scatter(u,v,s=12,color='#C9D5DC',edgecolor='none')
        for j in lit:
            ax.add_patch(Circle((u[j],v[j]),7.55,facecolor='#007A72',edgecolor='none',zorder=3))
            ax.text(u[j],v[j],str(j+1),va='center',ha='center',fontsize=7.8 if j==99 else 8.4,
                    fontweight='bold',color='white',zorder=4)
        fig.text(x,y+h+.014,f'T{t+1:02d}',color=ink,size=14,weight='bold')
    fig.text(.028,.042,'绿色数字为该帧亮点的灯号，灰点为未点亮位置。图中符号放大显示，不代表实际光斑尺寸。',size=12,color='#496477')
    fig.text(.972,.042,'横向间距 24 mm     /     纵向间距 16 mm',size=12,ha='right',color='#496477')
    fig.savefig(OUT/file,dpi=180)
    plt.close(fig)

if __name__=='__main__':
    frames=exact_cover(candidates())
    base=np.array([idx[oldframe==t] for t in range(1,11)])
    assert frames.shape==(10,10) and np.array_equal(np.sort(frames.ravel()),idx)
    assert all(len(set(rows[a]))==len(set(cols[a]))==10 for a in frames)
    newframe=np.zeros(100,int)
    for t,j in enumerate(frames,1):newframe[j]=t
    records=[]
    for k in idx:
        records.append(dict(id=k+1,row=rows[k]+1,column=cols[k]+1,x_from_left_mm=u[k],y_from_top_mm=v[k],
             panel_frame=newframe[k],old_index_frame=oldframe[k],
             world_x_B_mm=L[k,0],world_y_B_mm=L[k,1],world_z_B_mm=L[k,2]))
    savecsv(OUT/'positions.csv',records)
    summary=[]
    for kind,groups in [('panel',frames),('old_ids',base)]:
        for t,j in enumerate(groups,1):
            pair=np.ix_(j,j)
            off=~np.eye(10,dtype=bool)
            rec=dict(mode=kind,frame=t,ids=' '.join(str(i+1) for i in j),
                     min_center_mm=dist[pair][off].min(),ideal_min_AoLP_gap_deg=angles[pair][off].min())
            summary.append(rec)
            if kind=='panel':
                assert rec['min_center_mm']>=50.5 and rec['ideal_min_AoLP_gap_deg']>=4.
    savecsv(OUT/'frames.csv',summary)
    plot(frames,'frames.png','矩形面板上的十帧稀疏点阵')
    plot(base,'original_ids.png','对照图  /  原灯号分组按行放到矩形屏')
    print(frames+1)
    print('Min center distance (mm) and ideal incidence-plane gap (deg) at B',
          min(x['min_center_mm'] for x in summary[:10]),min(x['ideal_min_AoLP_gap_deg'] for x in summary[:10]))
