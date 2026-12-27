"""Display only points inverted from two archives, never the CAD or design masks."""
import csv, sys, json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

HERE=Path(__file__).resolve().parent
BASE=HERE.parents[1]/"PolyCamera100"
sys.path.insert(0,str(BASE))
from optics import invert,project
from layout import C,X,Y,ZC
A=BASE/"results/arc_20261225_232010/combined"
B=HERE/"runs/verified_20261226_0044/native"
OUT=HERE/"point_cloud"

def load(p):
    with p.open(encoding="utf-8-sig") as fp:
        return list(csv.DictReader(fp))

def reconstruct():
    old=load(A/"measurements.csv")
    new=load(B/"independent_solutions.csv")
    st=json.loads((B/"settings.json").read_text(encoding="utf8"))
    np.testing.assert_allclose(st["camera"],C,atol=1e-8)
    np.testing.assert_allclose(st["axes"][3:],np.r_[X,Y,ZC],atol=1e-8)
    lamps=np.loadtxt(BASE/"arc100.csv",delimiter=",",skiprows=1)[:,1:]
    rows=[]
    for experiment,data in enumerate([old,new],1):
        for r in data:
            i=int(r["id"])
            L=lamps[i-1] if experiment==1 else np.array(st["lamps_mm"][str(i)])
            u,v,rho=[float(r[k]) for k in ("u_px","v_px","rho")]
            solutions=[invert(L,np.array([u,v]),rho,high) for high in [False,True]]
            valid=[(float(d),p) for d,p in solutions if np.isfinite(d) and d>0]
            assert len(valid)==1
            d,p=valid[0]
            np.testing.assert_allclose(project(p-C),[u,v],atol=1e-6)
            if experiment==2:assert abs(d-float(r["unique_mm"]))<1e-8
            rows.append([experiment,i,*p,d,u,v,rho])
    xyz=np.asarray(rows)[:,2:5]
    assert len(old)==97 and len(new)==2 and len(set(r[1] for r in rows))==99
    np.testing.assert_allclose(xyz[:len(old)],np.loadtxt(A/"points.ply",skiprows=8),atol=1e-8,rtol=0)
    return rows,xyz

def save_ply(path,points):
    fields=["ply","format ascii 1.0","comment world coordinates in mm, Speos discrete lights only",
             "element vertex "+str(len(points)),"property double x","property double y","property double z",
             "property uchar red","property uchar green","property uchar blue","property int lamp_id",
             "property int experiment","end_header"]
    for group,i,x,y,z,*_ in points:
        rgb="0 121 137" if group==1 else "219 89 20"
        fields.append(f"{x:.9f} {y:.9f} {z:.9f} {rgb} {i} {group}")
    path.write_text("\n".join(fields)+"\n",encoding="ascii")
    np.testing.assert_allclose(np.loadtxt(path,skiprows=13)[:,:3],np.array(points)[:,2:5],atol=1e-8,rtol=0)

def plot(points):
    plt.rcParams.update({"font.family":["Microsoft YaHei","DejaVu Sans"],"axes.unicode_minus":False,
                       "font.size":11,"text.color":"#172F42","axes.labelcolor":"#405A6B",
                       "xtick.color":"#405A6B","ytick.color":"#405A6B","axes.edgecolor":"#BCCDD6"})
    rel=points-points.mean(0)
    fig=plt.figure(figsize=(12.4,6.1))
    fig.text(.048,.926,"透明球上的稀疏反演点",weight="bold",fontsize=19)
    fig.text(.048,.864,"Speos 逐灯仿真   /   每个符号对应一次有效反演，未拟合球面或补点",color="#526A7D")
    c1,c2="#007989","#DB5914"
    fig.legend(handles=[Line2D([],[],ls='',marker='o',color=c1,label="实验 01  ·  97 点",markersize=7),
        Line2D([],[],ls='',marker='D',color=c2,label="实验 02  ·  2 点",markersize=7)],ncol=2,
        frameon=False,bbox_to_anchor=(.98,.955),loc="upper right",columnspacing=1.3,handletextpad=.35)
    views=[(X,Y,'沿相机方向正视','相机右向','相机上向'),(np.array([1.,0,0]),np.array([0.,0,1.]),'从侧面看高度变化','世界 X','世界 Z')]
    for j,(x,y,t,h,v) in enumerate(views):
        ax=fig.add_axes([.076+j*.484,.18,.398,.57])
        d=rel if j==0 else points
        a,b=d@x,d@y
        ax.set_aspect("equal");ax.set_axisbelow(True)
        ax.spines[["right","top"]].set_visible(False)
        ax.grid(color="#E0E9ED",lw=.8)
        ax.scatter(a[:-2],b[:-2],s=24,facecolor=c1,linewidths=0)
        ax.scatter(a[-2:],b[-2:],s=54,marker='D',facecolor=c2,linewidths=0)
        for i,label in [(-2,"104"),(-1,"106")]:
            ax.annotate(label,(a[i],b[i]),xytext=(0,-17),textcoords="offset points",ha="center",color=c2,fontsize=10)
        ax.set_title(t,pad=12,weight="bold")
        ax.set_xlabel(h+"  /  mm");ax.set_ylabel(v+"  /  mm")
        ax.set_xlim((-28,28) if j==0 else (-6,35));ax.set_ylim((-15,14) if j==0 else (59,81))
    fig.text(.5,.035,"两图为同一组点的等比例正交投影。左图原点取点集均值，右图保留世界坐标。",ha="center",color="#526A7D",fontsize=10)
    fig.savefig(OUT/"speos_points.png",dpi=155)
    plt.close(fig)

if __name__=="__main__":
    rows,xyz=reconstruct()
    OUT.mkdir(exist_ok=True)
    with (OUT/"observations.csv").open("w",encoding="utf-8-sig",newline="") as fp:
        wr=csv.writer(fp)
        wr.writerow(["experiment","id","x_mm","y_mm","z_mm","slant_mm","u_px","v_px","rho"])
        wr.writerows(rows)
    save_ply(OUT/"experiment02_2.ply",rows[-2:])
    save_ply(OUT/"discrete_97_plus_2.ply",rows)
    plot(xyz)
    print("Verified",len(rows),"points. New rows:",rows[-2:])
    print("World min/max",xyz.min(0),xyz.max(0))
