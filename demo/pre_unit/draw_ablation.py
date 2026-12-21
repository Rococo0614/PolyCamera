"""Draw pilot diagrams and paired height differences using the published measurements."""
import json
from PIL import Image, ImageDraw
from controlled_results import ASSETS, DEST, BLUE, GREEN, RED, INK, label

PLUM='#653368'


def panel(im,x,y,w,h,color,head,*body):
    draw=ImageDraw.Draw(im)
    draw.rounded_rectangle((x,y,x+w,y+h),radius=17,fill='#f7f9fc',outline=color,width=4)
    label(im,x+w/2,y+54,head,44,color)
    for j,note in enumerate(body):
        label(im,x+w/2,y+122+j*56,note,36,INK,False)


def architecture():
    im=Image.new('RGB',(2160,835),'white')
    draw=ImageDraw.Draw(im)
    for x,head,first,second,color in [
            (20,'彩色强度','三色带线性强度','保留 RGB 三通道入口',BLUE),
            (750,'偏振观测','各色带 q、u、偏振度','以及有效标记，共 12 通道',GREEN),
            (1480,'已知照明','方向三分量、对数功率','偏振标记与双角编码',PLUM)]:
        panel(im,x,15,660,232,color,head,first,second)
        draw.line((x+330,248,x+330,310),fill=color,width=5)
        draw.polygon([(x+330,320),(x+315,296),(x+345,296)],fill=color)
    panel(im,20,324,660,182,BLUE,'冻结 MiT-B0 ＋ 卷积支路','四尺度视觉特征与局部细节')
    panel(im,750,324,660,182,GREEN,'轻量卷积编码','两级下采样，保留空间位置')
    panel(im,1480,324,660,182,PLUM,'灯态 MLP：7 → 48 → 120','调制偏振分支，补充融合偏置')
    for x in (350,1080,1810):draw.line((x,507,x,535),fill=INK,width=5)
    draw.line((350,535,1810,535),fill=INK,width=5)
    draw.line((1080,535,1080,569),fill=INK,width=5)
    draw.polygon([(1080,585),(1065,561),(1095,561)],fill=INK)
    panel(im,120,591,1920,229,INK,'逐帧门控残差融合 → 空间解码 → 96 × 80 可见表面',
          '单帧直接解码；静态四帧对照先在同一像素位置平均融合特征，再解码一次。',
          '主输出：台面相对高度、前景概率　｜　辅助输出：法向、边界，物理组另设 Stokes 预测')
    im.save(ASSETS/'conditional_encoder.png',dpi=(380,380))


def contrasts():
    data=json.loads((DEST/'summary.json').read_text(encoding='utf8'))['paired']
    im=Image.new('RGB',(2150,1100),'white')
    draw=ImageDraw.Draw(im)
    label(im,1050,55,'高度误差的配对改善量（mm）　右侧表示加入该因素后误差减小',45,INK)
    def X(x):return 1220+690*x
    for tick in (-0.5,-0.25,0,.25,.5,.75,1):
        draw.line((X(tick),140,X(tick),937),fill=INK if tick==0 else '#d3dfe6',width=4 if tick==0 else 2)
        label(im,X(tick),974,f'{tick:g}',31,INK,False)
    rows=[('普通光下：RGB → DoFP','sensor_U'),('DoFP下：普通光 → 偏振光','illumination_qu_L'),
          ('换光源与相机的交互','interaction'),('同一 DoFP：强度 → 偏振特征','J_L - qu_L'),
          ('单帧：隐藏 → 提供灯态','qu_blind - qu_L'),('增加法向与边界监督','qu_nohead - qu_L'),
          ('联合加入物理与配对监督','qu_L - qu_full'),('同帧模型 → 独立四帧模型','qu_L - K4_qu_L')]
    for i,(title,key) in enumerate(rows):
        y=177+i*102; obs=data[key];lo,hi=obs['interval'];d=obs['mean']
        color=GREEN if lo>0 else RED if hi<0 else BLUE
        label(im,395,y,title,39,INK)
        draw.line((X(lo),y,X(hi),y),fill=color,width=8)
        for a in (lo,hi): draw.line((X(a),y-14,X(a),y+14),fill=color,width=5)
        draw.ellipse((X(d)-15,y-15,X(d)+15,y+15),fill=color)
        label(im,2020,y,f'{d:+.3f}',39,color)
    label(im,1075,1055,'点：三种子均值　线：按工件类别分层的对象自助区间（95%）　12个留出实例，探索性统计',35,INK,False)
    im.save(ASSETS/'paired_height_effects.png',dpi=(380,380))


if __name__=='__main__':
    architecture()
    contrasts()
