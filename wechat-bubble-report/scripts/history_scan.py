"""Scale normalization, visual alignment and local row parsing. All positions are in 150% layout units."""
from datetime import datetime,timedelta,date
import hashlib
import re
import unicodedata
import numpy as np
from PIL import Image,ImageOps
from history_common import Stop

def normalize(s):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',s)).casefold()

def stamp(s,today,previous=None):
    s=unicodedata.normalize('NFKC',s.replace('℃',':0')).replace('︰',':').replace('。',':').strip()
    # Do not turn day 1 at 12:30 into day 11 at 2:30.
    if re.search(r'[-./]',s):
        numeric=re.fullmatch(r'(?:(\d{4})\s*[-./]\s*)?(\d{1,2})\s*[-./]\s*(\d{1,2})\s+(.*)',s)
        if not numeric:return None
        s=(numeric[1]+'年' if numeric[1] else '')+numeric[2]+'月'+numeric[3]+'日'+numeric[4]
    s=normalize(s)
    s=re.sub(r'(?<=[\d:])o|o(?=\d)','0',s)
    m=re.fullmatch(r'(?:(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日|(今天|昨天|前天|(?:星期|周)[一二三四五六日天]))?(上午|下午|中午|晚上|凌晨)?(\d{1,2}):(\d\d)(?::(\d\d))?',s)
    if not m:return None
    try:
        if m[2]:
            year=int(m[1]) if m[1] else (previous.year if previous else today.year)
            if not m[1] and (int(m[2]),int(m[3]))>((previous or today).month,(previous or today).day):
                if previous and not (previous.month<=3 and int(m[2])>=10):return None
                year-=1
            d=date(year,int(m[2]),int(m[3]))
        elif m[4] and m[4].startswith(('周','星期')):
            n='一二三四五六日'.index(m[4][-1].replace('天','日'))
            d=today-timedelta(days=(today.weekday()-n)%7 or 7)
        else:
            d=today-timedelta(days={None:0,'今天':0,'昨天':1,'前天':2}[m[4]])
        hour=int(m[6])
        if m[5] in ('上午','凌晨') and hour==12:hour=0
        if hour<12 and (m[5] in ('下午','晚上') or (m[5]=='中午' and hour<6)):hour+=12
        dt=datetime(d.year,d.month,d.day,hour,int(m[7]),int(m[8] or 0))
        if dt.date()>today or (previous and dt>previous):return None
        return dt
    except ValueError:return None

def runs(mask):
    return np.flatnonzero(np.diff(np.pad(mask.astype('int8'),(1,1)))).reshape(-1,2)

def markers(im,clipped=False):
    # Do not infer senders from the vertical order. The two profile pictures are in one column.
    if im.height<15:return []
    strip=np.asarray(im.crop((42,0,84,im.height)),dtype='int16')
    bg=np.median(np.asarray(im.crop((14,0,23,im.height))),axis=1)
    active=(np.abs(strip-bg[:,None,:]).max(axis=2)>8).sum(axis=1)>=5
    # Bridge short white gaps in faces.
    for a,b in runs(~active):
        if a>0 and b<len(active) and b-a<4:active[a:b]=True
    return [int(a) for a,b in runs(active) if (a>0 and (46<=b-a<=60 or clipped and b==im.height and 16<=b-a<=60)) or (a==0 and 53<=b-a<=55)]

def extra_header(row):
    # The right-aligned gray clock has a different density than a text line.
    # Never store a combined row if it might contain a second message.
    if row.height<133:return False
    v=np.asarray(row.convert('L'))[62:,-185:-13]
    grey=((v>=128)&(v<210)).sum(1)
    dark=(v<106).sum(1)
    hit=(grey>=7)&(dark<6)
    for a,b in runs(~hit):
        if 0<a<b<len(hit) and b-a<=2:hit[a:b]=True
    return any(10<=b-a<=26 and (v[a:b,-65:]<203).sum()>28 for a,b in runs(hit))

def norm_image(im,zoom,mode):
    if zoom!=150:
        im=im.resize((round(im.width*150/zoom),round(im.height*150/zoom)),Image.Resampling.LANCZOS)
    top=274 if mode=='date' else 210
    if im.width<615 or im.height<top+275:
        raise Stop('窗口过窄或过矮，请放大聊天记录窗口')
    view=im.crop((0,top,im.width-16,im.height-3))
    pad=np.asarray(view.crop((12,1,26,view.height-1)))
    if np.median(pad)<128:
        if np.ptp(np.asarray(view.convert('L')))<25:raise Stop('窗口内容为空，请确认微信可见')
        view=ImageOps.invert(view.convert('RGB'))
    return view

def stronger(im):
    return ImageOps.autocontrast(im.convert('L'),cutoff=0).convert('RGB')

def ocr_text(ocr,im,scale=2):
    return ''.join(t[-1] for t in sorted(ocr.lines(im,scale),key=lambda b:(b[1]//10,b[0])))

def short_text(ocr,im):
    # Windows sometimes returns no line for a single CJK glyph. Accept only three identical decodings.
    img=stronger(im)
    bounds=ImageOps.invert(img.convert('L')).point(lambda x:255 if x>70 else 0).getbbox()
    if not bounds:return ''
    left,top,right,bottom=bounds
    if bottom-top>29 or right-left>160:return ''
    unit=img.crop(bounds)
    stride=unit.width+6
    three=Image.new('RGB',(max(175,3*stride+24),unit.height+22),'white')
    for i in range(3):three.paste(unit,(12+i*stride,11))
    for scale in [2,1]:
        seq=re.sub(r'\s+','',ocr_text(ocr,three,scale))
        if re.fullmatch(r'[\u3400-\u9fff，。？！、]+',seq) and len(seq)%3==0 and seq[:len(seq)//3]*3==seq:
            return seq[:len(seq)//3]
    return ''

def time_box(row):
    w=row.width
    return row.crop((max(180,w-303),0,w-3,min(31,row.height)))

def read_stamp(ocr,row,today,previous):
    part=time_box(row)
    for attempt,zoom in [(stronger(part),2),(part,2),(stronger(part),3),(part,1)]:
        t=stamp(ocr_text(ocr,attempt,zoom),today,previous)
        if t:return t
    return None

def calibrate(im,ocr,zoom,mode,asof,explicit=None):
    for size in dict.fromkeys([explicit] if explicit else [zoom,150,125,100,175,200,225,250,300]):
        try:
            page=norm_image(im,size,mode)
        except Stop:
            continue
        points=markers(page)
        if not points:continue
        tests=[page.crop((0,y,page.width,y+56)) for y in points[:4]]
        valid=sum(bool(read_stamp(ocr,p,asof,None)) for p in tests)
        if valid>=min(2,len(tests)):
            clear_search(im,size)
            return size,page,valid
    raise Stop('未识别到头像及右侧时间列。请清空搜索和分类、切回指定模式、采用标准字体和浅色界面，或指定 --zoom')

def clear_search(im,zoom):
    s=zoom/150
    box=(round(85*s),round(87*s),im.width-round(52*s),round(122*s))
    a=np.asarray(im.crop(box).convert('L'))
    if np.median(a)<120:a=255-a
    if (a<100).sum()>max(6,round(15*s*s)) or (a[:,round(75*s):]<185).sum()>max(10,round(22*s*s)):
        raise Stop('搜索栏疑似有内容或布局变化，请清空搜索和筛选后重试')

def columns(im):
    v=np.asarray(im.convert('L'))[:,30:-6:5].astype(np.float32)
    return np.maximum(224-v,0)

def offset(before,after):
    """Return movement into older material. Require matching ink in the common strip."""
    if before.size!=after.size:raise Stop('列表尺寸发生变化')
    a,b=columns(before),columns(after)
    height=len(a)
    limit=min(int(height*.82),height-118)
    def score(n):
        x=a[n:];y=b[:height-n]
        count=(x+y).sum()
        return float(np.abs(x-y).sum()/(1+count)) if count>3000 else 1.
    zero=score(0)
    if zero<.018:return 0
    # Downsampled vertical projection is robust to partial images and an incomplete first row.
    x=a.sum(1);y=b.sum(1)
    candidates={0}
    for n in sorted(range(1,limit+1),key=lambda n:float(np.abs(x[n:]-y[:-n]).mean()))[:8]:
        candidates.add(n)
    candidates.update(i-j for i in markers(before,True) for j in markers(after,True) if 0<i-j<=limit)
    rated=sorted((score(n),n) for n in candidates)
    err,d=rated[0]
    if err>.30:raise Stop('两屏内容无法可靠对齐。请减小 --step 或增大窗口后重试')
    if d>4 and any(n>4 and abs(n-d)>4 and e<=err+.008 for e,n in rated[1:]):
        raise Stop('存在多种近似翻页位置，停止以免重复统计')
    return d if d>=5 else 0

def signature(page):
    # No full-screen checkpoint image. Ignore the scroll bar.
    return hashlib.sha256(np.asarray(page.convert('L'))[:,27:-7:3].tobytes()).hexdigest()

def concat(a,b):
    img=Image.new('RGB',(a.width,a.height+b.height),'white')
    img.paste(a);img.paste(b,(0,a.height))
    return img

class Stream:
    def __init__(self,mode):
        self.up=mode=='date'
        self.tail=None
    def feed(self,frame,d=None):
        first=self.tail is None
        if first:
            buf=frame
        elif self.up:
            buf=concat(frame.crop((0,0,frame.width,d)),self.tail)
        else:
            buf=concat(self.tail,frame.crop((0,frame.height-d,frame.width,frame.height)))
        mm=markers(buf)
        if not mm:
            if buf.height>max(frame.height*4,4400):
                raise Stop('连续多屏没有识别到消息边界')
            self.tail=buf
            return []
        pairs=list(zip(mm,mm[1:]))
        if self.up:
            # The initial bottom item may be fully visible with no following avatar.
            if first and buf.height-mm[-1]>=93:
                last=np.asarray(buf.convert('L'))[-9:,103:-20]
                if (last<165).mean()<.001:
                    pairs.append((mm[-1],buf.height))
            pairs.reverse()
            self.tail=buf.crop((0,0,buf.width,min(buf.height,mm[0]+64)))
        else:
            self.tail=buf.crop((0,max(0,mm[-1]-4),buf.width,buf.height))
        if any(b-a<67 for a,b in pairs):raise Stop('消息边界异常，请核对缩放比例')
        return [buf.crop((0,a,buf.width,b)) for a,b in pairs]
    def remainder(self):
        if self.tail is None or self.up:return []
        m=markers(self.tail)
        if m and self.tail.height-m[-1]>=66:
            return [self.tail.crop((0,m[-1],self.tail.width,min(self.tail.height,m[-1]+520)))]
        return []

def tile(row):
    return row.crop((36,0,90,54))

def signature_face(image):
    return np.asarray(image.crop((6,5,48,49)).resize((20,20),Image.Resampling.BILINEAR),dtype='int16')

class People:
    def __init__(self,folder,contact,owner):
        self.root=folder
        self.contact=normalize(contact)
        self.owner=normalize(owner) if owner else ''
        if self.owner==self.contact:raise ValueError('双方名称相同，请先设置可区分的备注名')
        self.faces={}
        self.votes={}
    def restore(self,stats):
        self.votes=stats
        for no in stats:
            with Image.open(self.root/f'avatar-{no}.png') as im:self.faces[no]=signature_face(im.convert('RGB'))
    def identify(self,row,ocr):
        avatar=tile(row)
        v=signature_face(avatar)
        distances=sorted((float(np.abs(v-face).mean()),n) for n,face in self.faces.items())
        if distances and distances[0][0]<15:
            key=distances[0][1]
        else:
            if len(self.faces)>=6:
                raise Stop('识别到过多不同头像，请核对是否为单聊或缩放异常')
            key=str(len(self.faces)+1)
            self.faces[key]=v
            self.votes[key]={'me':0,'peer':0,'tried':0}
            avatar.save(self.root/f'avatar-{key}.png')
            row.crop((29,0,max(160,min(480,row.width-235)),min(57,row.height))).save(self.root/f'person-{key}.png')
        vote=self.votes[key]
        if vote['tried']<6:
            part=row.crop((100,0,max(183,row.width-235),30))
            labels=(self.contact,self.owner)
            guesses=(lambda:short_text(ocr,part),lambda:ocr_text(ocr,part,3),
                     lambda:ocr_text(ocr,ImageOps.expand(stronger(part),border=10,fill='white'),1),
                     lambda:ocr_text(ocr,stronger(part),2))
            for attempt in guesses:
                name=normalize(attempt())
                if name and name in labels:break
            vote['tried']+=1
            if name==self.contact:vote['peer']+=1
            if self.owner and name==self.owner:vote['me']+=1
        return key

def body(ocr,row):
    if not 68<=row.height<=370:return 'media',''
    img=row.crop((101,30,row.width-16,row.height-11))
    arr=np.asarray(img)
    ink=(arr[:,:,0]<160).mean()
    gray=((arr[:,:,0]>229)&(arr[:,:,0]<244)).mean()
    if ink<.00014 or ink>.24 or (np.ptp(arr,axis=2)>32).mean()>.035 or gray>.19:
        return 'media',''
    quick=short_text(ocr,img)
    if quick:return 'text',quick
    pad=ImageOps.expand(img,border=10,fill='white')
    lines=sorted(ocr.lines(pad,2),key=lambda a:(a[1]//10,a[0]))
    if not lines:lines=sorted(ocr.lines(img,1),key=lambda a:(a[1]//10,a[0]))
    # Undo spaces the Chinese Windows recognizer inserts between CJK glyphs only.
    s=''.join(x[4].strip() for x in lines)
    s=re.sub(r'(?<=[\u3400-\u9fff，。！？；、：])\s+(?=[\u3400-\u9fff，。！？；、：])','',s)
    return ('text',s) if s else ('unreadable','')
