"""Measure a Mac history list once, then use the shared message and overlap logic."""
import re
import numpy as np
from PIL import Image
from history_common import Stop
from history_scan import markers, read_stamp, runs

def header_end(panel,ocr,mode):
    # The contact was verified by two native APIs before reading this window.
    h = min(panel.height//2, 340 if mode=='date' else 270)
    head = panel.crop((12,0,panel.width-12,h))
    lines = ocr.lines(head,2) + ocr.lines(head,1)
    search,labels = [],[]
    for x,y,right,bottom,text in lines:
        t = re.sub(r'[\s🔍⌕]','',text)
        if y>=25 and y<150 and re.fullmatch(r'搜索(?:聊天记录|聊天内容|消息)?[.…。]*',t):
            search.append((y,bottom))
        if y>=65 and any(k in t for k in ('文件','链接','图片与视频','图片和视频','小程序','视频号','日期','音乐')):
            labels.append((y,bottom))
    if not search or not labels:
        raise Stop('未核实空白搜索栏和聊天记录分类，请清空搜索和筛选，使用简体中文的独立聊天记录窗口')
    sy,sb = min(search)
    menu = [(a,b) for a,b in labels if a>sb-4]
    if not menu:
        raise Stop('未识别到搜索栏下方的记录分类')
    y0 = min(a for a,b in menu)
    bottom = max(b for a,b in menu if abs(a-y0)<17)
    arr = np.asarray(head.convert('L'),dtype=np.int16)
    # Prefer the full-width line below the tabs. A date list may have a second toolbar.
    rules = []
    for y in range(bottom+1,min(h-4,bottom+(110 if mode=='date' else 42))):
        if (np.minimum(arr[y-3],arr[y+3])-arr[y]>4).mean()>.93:
            rules.append(y)
    if rules:
        cut = rules[0]+2
        if mode=='date':
            # Scroll toward earlier rows. Keep stationary toolbar pixels out of the joined strip.
            cut = (rules[-1]+2 if rules[-1]-rules[0]>35 else cut+64)+18
    elif mode=='date':
        raise Stop('日期工具栏的边界不清晰，请换用普通倒序列表')
    else:
        cut = bottom+14
    return cut, (35,max(0,sy-5),panel.width-35,min(sb+5,cut))

def avatar_geometry(panel,cut):
    # Estimate the common left edge and side of at least two square avatar tiles.
    block = np.asarray(panel.crop((0,cut,110,panel.height-4)),dtype=np.int16)
    background = np.median(block[:,4:12,:],axis=1,keepdims=True)
    ink = (np.abs(block-background).max(axis=2)>9)
    active = ink[:,28:76].sum(axis=1)>=16
    for a,b in runs(~active):
        if a>0 and b<len(active) and b-a<4:
            active[a:b]=True
    hits=[]
    for a,b in runs(active):
        if not 36<=b-a<=70 or a<=0 or b>=len(ink):
            continue
        cols = ink[a:b,12:104].mean(axis=0)>.40
        groups = [(12+int(x),int(y-x)) for x,y in runs(cols)
                  if abs((y-x)-(b-a))<=8 and 12+x<=54]
        if len(groups)==1:
            x,width=groups[0]
            hits.append((x,round((width+b-a)/2)))
    if len(hits)<2:
        raise Stop('未找到两条带方形头像的记录，请放大独立窗口并使用浅色和默认字体')
    left,side=np.rint(np.median(hits,axis=0)).astype(int)
    reliable=sum(abs(x-left)<=4 and abs(size-side)<=4 for x,size in hits)
    if reliable<max(2,len(hits)*.65):
        raise Stop('头像列不稳定，停止以免混合消息')
    return int(left),54 if abs(side-54)<=2 else int(side)

class MacLayout:
    def panel(self,image):
        if image.size!=self.size:
            raise Stop('窗口图像大小已变化')
        w,h=(round(v*150/self.zoom) for v in self.size)
        if w<615 or h<500:
            raise Stop('请把记录窗口调宽、调高后再试')
        return image.convert('RGB').resize((w,h),Image.Resampling.LANCZOS)

    def profile(self):
        return [*self.size,self.cut,self.left,self.side]

    def calibrate(self,image,ocr,zoom,mode,asof,explicit=None,previous=None):
        self.zoom=explicit or zoom
        self.bottom=3 if mode=='date' else 22
        self.size=image.size
        panel=self.panel(image)
        if np.asarray(panel.crop((20,45,panel.width-20,160)).convert('L')).mean()<175:
            raise Stop('请使用微信浅色外观，并确保记录列表清晰可见')
        self.cut,self.search=header_end(panel,ocr,mode)
        self.reference=np.asarray(panel.crop(self.search).convert('L'),dtype=np.int16)
        self.left,self.side=avatar_geometry(panel,self.cut)
        if previous is not None:
            # Allow subpixel rounding, then reuse the old crop. The stream also checks its hash.
            if (not isinstance(previous,list) or len(previous)!=5 or not all(type(x) is int for x in previous)
                    or any(abs(a-b)>tol for a,b,tol in zip(self.profile(),previous,(0,0,4,3,3)))):
                raise Stop('记录列表布局变化，无法安全续采。请恢复原来的窗口')
            self.cut,self.left,self.side=previous[2:]
        page=self._crop(panel)
        mm=markers(page)
        if len(mm)<2:
            raise Stop('未能定位两条完整的头像和时间行')
        checks=[page.crop((0,y,page.width,y+56)) for y in mm[:4]]
        valid=sum(bool(read_stamp(ocr,row,asof,None)) for row in checks)
        if valid<2:
            raise Stop('未找到右侧时间戳，请检查字体、列表模式和语言')
        return self.zoom,page,valid

    def _crop(self,panel):
        scale=54/self.side
        x=round(self.left-36/scale)
        view=panel.crop((max(0,x),self.cut,panel.width-16,panel.height-self.bottom))
        if x<0:
            pad=Image.new('RGB',(view.width-x,view.height),view.getpixel((3,5)))
            pad.paste(view,(-x,0))
            view=pad
        if scale!=1:
            view=view.resize(tuple(round(v*scale) for v in view.size),Image.Resampling.LANCZOS)
        if view.width<580 or view.height<275:
            raise Stop('聊天记录可见区域太小')
        return view

    def view(self,image):
        panel=self.panel(image)
        now=np.asarray(panel.crop(self.search).convert('L'),dtype=np.int16)
        if (np.abs(now-self.reference)>26).sum()>35:
            raise Stop('搜索栏或窗口布局发生变化，停止翻页')
        return self._crop(panel)
