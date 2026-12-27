"""Print-size labels for the oblique report; the figure sources are shared with the slides."""
from functools import lru_cache
from io import BytesIO
import re

from PIL import Image, ImageDraw, ImageFont

import make_background_figure as background
import make_opening_schedule as timeline
import oblique_figures as plots


@lru_cache(None)
def face(latin, size):
    return ImageFont.truetype('times.ttf' if latin else 'simhei.ttf', size)


def painter(width_pt):
    """The required pixel size depends on the placed width in Word, not the PNG DPI."""
    def paint(im, x, y, label, color, anchor='mm', maxw=0):
        size = im.width * 10 / width_pt
        label = label.replace('｜', '|')
        # Keep CJK punctuation and the three glyphs missing from Times with SimHei.
        chunks = re.findall(r'[\x20-\x7e°×−·→—]+|[^\x20-\x7e°×−·→—]+', label)
        fonts = [face(token[0].isascii() or token[0] in '°×−·→—', size) for token in chunks]
        widths = [f.getlength(s) for f,s in zip(fonts, chunks)]
        width = sum(widths)
        limit = maxw or (im.width-x if anchor=='lm' else 2*min(x, im.width-x))
        layer = Image.new('L', (round(width)+6, round(size*1.6)))
        draw = ImageDraw.Draw(layer)
        cursor = 3
        for f, token, advance in zip(fonts, chunks, widths):
            draw.text((cursor, layer.height/2+size*.345), token, font=f, anchor='ls', fill=255)
            cursor += advance
        if width > limit:
            if limit/width < .80:
                raise ValueError(f'Label needs a wider panel: {label!r} ({width:.1f} > {limit:.1f})')
            layer = layer.resize((round(limit)+6, layer.height), Image.Resampling.LANCZOS)
        left = x-3 if anchor == 'lm' else x-layer.width/2
        im.paste(color, (round(left), round(y-layer.height/2), round(left)+layer.width,
                         round(y-layer.height/2)+layer.height), layer)
    return paint


def paper_panels(name, source, paint):
    im = source.copy()
    if name == 'review_physics':
        # Place the height maps and vector fields together, excluding the adjacent
        # column of article prose. The lower network diagram is the original panel.
        assert source.size == (1228,1052)
        im = Image.new('RGB', (1228,812), 'white')
        im.paste(source.crop((233,47,991,206)), (10,68))
        im.paste(source.crop((187,257,613,482)), (794,48))
        im.paste(source.crop((0,570,1228,1052)), (0,330))
        paint(im,614,23,'解析偏振形状：表面高度与局部法向场','black')
        paint(im,614,303,'DeepSfP：物理候选与学习式法向恢复','black')
    else:
        assert source.size == (1544,1095)
        for rect, label in [((0,0,1544,48),'PPFT：偏振提示与预训练深度模型融合'),
                            ((0,637,767,695),'ShareCMP：RGB-P共享特征与任务头'),
                            ((792,570,1544,618),'同场景四方向偏振观测')]:
            im.paste('white', rect)
            l,t,r,b = rect
            paint(im,(l+r)/2,(t+b)/2,label,'black',maxw=r-l-12)
    return im


def apparatus(name, source, paint):
    # Reuse the reviewed CAD render and the original device photographs.
    im = source.copy()
    ink,blue,teal,gold,violet = '#193149','#195B95','#047067','#9F5422','#643683'
    if name == 'component_selection':
        assert im.size == (2250,810)
        im.paste('white',(0,0,2250,110))
        im.paste('white',(0,667,2250,810))
        cards = [('彩色偏振相机','LUCID PHX050S-QC',blue), ('独立斜灯','TPL TSPOT4 系列',gold),
                 ('电动转台与负载板','Zaber X-RST120AK-DE50',teal)]
        for i,(title,model,color) in enumerate(cards):
            paint(im,375+750*i,61,title,color)
            paint(im,375+750*i,733,model,ink,maxw=714)
    else:
        assert im.size == (2740,1610)
        for x,y,color,title,note in [(221,158,ink,'顶部接口','远距工位预留'),(221,500,gold,'斜灯安装位','照向测量区'),
                                     (221,865,violet,'样件中心','台面上方 40 mm'),(221,1400,ink,'水平底架','铝型材支撑'),
                                     (2515,260,blue,'相机与环灯','斜向测量中心'),(2515,766,ink,'支撑框架','固定相对位置'),
                                     (2515,1150,teal,'工件台','负载板及定位销')]:
            im.paste('white',(x-190,y-85,x+190,y+101))
            paint(im,x,y-29,title,color,maxw=394)
            paint(im,x,y+55,note,ink,maxw=407)
    return im


def chart(name, fig, width):
    from matplotlib.font_manager import FontProperties
    from matplotlib.text import Text
    from matplotlib.ticker import FixedLocator, FuncFormatter
    heights = {'profiles':148,'field_analysis':168,'ablation':145}
    fig.set_size_inches(width/72, heights[name]/72)
    font = FontProperties(family=['Times New Roman','SimHei'],size=10)
    if name == 'profiles':
        fig.subplots_adjust(left=.112,right=.987,bottom=.375,top=.855,wspace=.40)
        fig.legends[0].remove()
        fig.legend(*fig.axes[0].get_legend_handles_labels(),loc='lower center',ncol=4,
                   handlelength=1.7,handletextpad=.5,columnspacing=1.3,borderaxespad=0,frameon=False,prop=font)
        for ax in fig.axes:
            ax.set_yticks(range(0, int(ax.get_ylim()[1]), 20))
            ax.set_xlabel('图像列号', labelpad=1)
            for line in ax.lines:
                line.set_linewidth(1.3 if line.get_label()=='参考高度' else 1.0)
    elif name == 'field_analysis':
        fig.subplots_adjust(left=.112,right=.99,bottom=.32,top=.84,wspace=.38)
        ax = fig.axes[0]
        ax.set_ylabel('响应能量占比 / %（对数轴）', labelpad=2)
        ax.yaxis.set_major_locator(FixedLocator([.01,.1,1,10,100]))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda y,_: f'{y:g}'))
        for line in ax.lines:
            line.set_markersize(4)
            line.set_linewidth(1.1)
        ax.get_legend().remove()
        fig.legend(*ax.get_legend_handles_labels(),loc='lower center',ncol=3,handlelength=1.5,
                   handletextpad=.5,columnspacing=2,borderaxespad=0,frameon=False,prop=font)
        for a in fig.axes:
            a.set_ylim(top=121)
    else:
        fig.subplots_adjust(left=.155,right=.988,bottom=.24,top=.85,wspace=.72)
        for ax in fig.axes:
            ax.set_xlabel('')
            ax.set_xticks([0,1,2])
            ax.set_xlim(-.30,2.92)
            for line in ax.lines:
                line.set_linewidth(1.15 if line.get_linestyle()=='-' else .65)
            for scatter in ax.collections:
                scatter.set_sizes([23])
        fig.text(.5,.045,'对照组减去 B0 门控偏振组的法向 MAE / °',ha='center')
    for ax in fig.axes:
        ax.tick_params(length=2.5,pad=2)
        if name == 'ablation':
            ax.tick_params(axis='y',length=0,pad=4)
        ax.spines[['left','bottom']].set_linewidth(.65)
    for item in fig.findobj(Text):
        item.set_fontproperties(font)
    out = BytesIO()
    fig.savefig(out,format='png',dpi=370)
    return Image.open(out).convert('RGB')


def prepare(sources, widths):
    """Return replacement images in memory. Do not publish evidence or overwrite slide assets."""
    result = {}

    class PrintArt(plots.Art):
        def __init__(self,w,h):
            super().__init__(w,h)
            self.labels = []

        def text(self,x,y,t,size=42,c=plots.INK,b=False,maxw=0):
            self.labels.append((x,y,t,c,maxw))

        def save(self,name):
            paint = painter(widths[name])
            # Make room beside the image data for full-size four-character row names.
            pad = 68 if name in {'capacity','objects','points','lighting'} else 0
            im = Image.new('RGB',(self.img.width+pad,self.img.height),'white')
            im.paste(self.img,(pad,0))
            for x,y,t,color,maxw in self.labels:
                if pad and x<110:
                    x += pad/2
                else:
                    x += pad
                if name=='mosaic' and re.fullmatch('[RGB]\\d+°',t):
                    maxw = 120
                if name=='heads' and y==65:
                    maxw = 545
                if name == 'stations':
                    if t == '工件转台':
                        x -= 18
                    if t.startswith(('沿外向光轴','同一场景采集')):
                        cut, top = (5,365) if t.startswith('沿') else (6,526)
                        paint(im,x,top,t[:cut],color)
                        paint(im,x,top+65,t[cut:],color)
                        continue
                if maxw and name in ('network','training'):
                    maxw -= 20
                paint(im,x,y,t,color,maxw=maxw)
            result[name] = im

    for draw in (plots.design,plots.inputs,plots.optical,plots.speed,plots.losses,plots.points,plots.restore):
        draw(PrintArt)
    plots.public_panels(plots.ROOT/'cache/oblique_sf_full',
                        ['02278_1Sho_004','01882_1Tea_001','00877_1Sta_002'], True, PrintArt)

    def save_chart(name, fig):
        result[name] = chart(name, fig, widths[name])

    for draw in (plots.field_analysis,plots.effects,plots.profiles):
        draw(save_chart)
    result['background_scale_grasp'] = background.draw_figure('simhei.ttf','simhei.ttf',
                                               painter=painter(widths['background_scale_grasp']))
    result['geometry_schedule'] = timeline.render('simhei.ttf',painter=painter(widths['geometry_schedule']))
    for name in ('review_physics','review_sharing','base_elevation','component_selection'):
        render = paper_panels if name.startswith('review_') else apparatus
        result[name] = render(name, sources[name], painter(widths[name]))
    assert set(result) == set(sources)-{'dino_polar_review'}
    return result
