"""macOS 14+. Bind one visible WeChat history window. No desktop image or global input."""
from datetime import date
from io import BytesIO
from pathlib import Path
import re
import sys
import threading
import time
import unicodedata

from history_common import Stop, check_title

BUNDLE = 'com.tencent.xinWeChat'

def title_matches(raw, contact):
    title = unicodedata.normalize('NFC', raw or '').strip()
    name = unicodedata.normalize('NFC', contact)
    if not name.strip() or any(x in name for x in '\n\r\0'):
        return False
    if check_title(title, name):
        return True
    return bool(re.fullmatch(r'聊天记录\s*[-—·]\s*'+re.escape(name), title)
                or re.fullmatch(re.escape(name)+r'\s*[-—·]\s*聊天记录', title))

def available():
    if sys.platform != 'darwin':
        raise ValueError('Mac 采集需要在 macOS 本机运行')
    import AppKit, Quartz, Vision, ScreenCaptureKit, objc, numpy
    from PIL import Image
    for api,names in [(Quartz, ('CGWindowListCopyWindowInfo','CGEventPostToPid',
                       'CGEventCreateScrollWheelEvent2','CGPreflightPostEventAccess',
                       'CGPreflightScreenCaptureAccess','CGRequestScreenCaptureAccess','CGRequestPostEventAccess')),
                      (ScreenCaptureKit, ('SCScreenshotManager','SCShareableContent','SCContentFilter','SCStreamConfiguration')),
                      (Vision, ('VNRecognizeTextRequest','VNImageRequestHandler'))]:
        if any(not hasattr(api,k) for k in names):
            raise ValueError('当前系统未提供需要的窗口或文字识别接口，请用 macOS 14 或更高版本')
    return 4096

def self_test():
    # No permission requests, window metadata checks, capture or events during setup.
    from PIL import Image, ImageDraw
    available()
    sample = Image.new('RGB',(256,80),'white')
    ImageDraw.Draw(sample).text((10,12),'2025 10:26',fill='black',font_size=30)
    engine = OCR()
    try:
        rows = engine.lines(sample)
        if '2025' not in ''.join(row[-1] for row in rows).replace(' ',''):
            raise ValueError('Apple Vision 未识别出离线测试图上的年份')
    finally:
        engine.close()

def permission_status():
    import Quartz as Q
    return bool(Q.CGPreflightScreenCaptureAccess()), bool(Q.CGPreflightPostEventAccess())

def require_permissions(probe):
    import Quartz as Q
    screen, scroll = permission_status()
    if not screen:
        Q.CGRequestScreenCaptureAccess()
        if not Q.CGPreflightScreenCaptureAccess():
            raise Stop('需要在系统设置的隐私与安全中允许弹窗所示应用录屏。按提示重新启动该应用后重试')
    if not probe and not scroll:
        Q.CGRequestPostEventAccess()
        if not Q.CGPreflightPostEventAccess():
            raise Stop('自动翻页需要在系统设置的隐私与安全中允许弹窗所示应用使用辅助功能。授权后重试')

def line_box(rect,w,h,pad,scale):
    # Vision uses normalized coordinates from bottom left. The shared reader uses top left.
    x,y = rect.origin.x,rect.origin.y
    return (round((x*w-pad)/scale),round(((1-y-rect.size.height)*h-pad)/scale),
            round(((x+rect.size.width)*w-pad)/scale),round(((1-y)*h-pad)/scale))

class OCR:
    def __init__(self):
        import Vision, objc, Foundation
        self.V,self.objc,self.F = Vision,objc,Foundation

    def close(self):
        pass

    def lines(self,image,scale=1):
        from PIL import Image,ImageOps
        if max(image.size)*scale > 4064:
            scale = 1
        im = image.convert('RGB')
        if scale != 1:
            im = im.resize((im.width*scale,im.height*scale),Image.Resampling.BICUBIC)
        pad = 12
        im = ImageOps.expand(im,border=pad,fill='white')
        buf = BytesIO()
        im.save(buf,format='PNG',compress_level=1)
        data = buf.getvalue()
        V = self.V
        result = []
        with self.objc.autorelease_pool():
            raw = self.F.NSData.dataWithBytes_length_(data,len(data))
            handler = V.VNImageRequestHandler.alloc().initWithData_options_(raw,{})
            request = V.VNRecognizeTextRequest.alloc().init()
            request.setRecognitionLevel_(V.VNRequestTextRecognitionLevelAccurate)
            request.setRecognitionLanguages_(['zh-Hans','en-US'])
            request.setUsesLanguageCorrection_(False)
            request.setMinimumTextHeight_(0.008)
            ok, error = handler.performRequests_error_([request],None)
            if not ok or error is not None:
                raise Stop('本地中文识别失败，已停止')
            for item in request.results() or []:
                words = item.topCandidates_(1)
                if words:
                    value = str(words[0].string()).strip()
                    if value:
                        result.append((*line_box(item.boundingBox(),im.width,im.height,pad,scale),value))
        return result

def await_result(begin):
    """Wait for the ScreenCaptureKit completion handler, including on a CLI main thread."""
    from Foundation import NSRunLoop, NSDate
    ready = threading.Event()
    result = []
    def done(value,error):
        result.append((value,error))
        ready.set()
    begin(done)
    until = time.monotonic()+12
    loop = NSRunLoop.currentRunLoop()
    while not ready.wait(.02):
        if time.monotonic() > until:
            raise Stop('读取独立窗口超时，请确认微信可见并检查录屏权限')
        loop.runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(.005))
    value,error = result[0]
    if value is None or error is not None:
        raise Stop('系统未返回指定窗口图像或窗口已关闭，请核对屏幕录制权限')
    return value

def foreground(contact,exe):
    # Read title and bounds only after verifying the front application and owner PID.
    import AppKit as A, Quartz as Q
    app = A.NSWorkspace.sharedWorkspace().frontmostApplication()
    if not app or str(app.bundleIdentifier()) != BUNDLE:
        return None
    bundle = app.bundleURL()
    if not bundle or not app.executableURL():
        return None
    path = Path(str(bundle.path())).resolve()
    binary = Path(str(app.executableURL().path())).resolve()
    if binary.parent != path/'Contents/MacOS' or binary.name not in ('WeChat','Weixin'):
        return None
    if exe and Path(exe).expanduser().resolve() not in (binary,path):
        return None
    pid = int(app.processIdentifier())
    opts = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    for item in Q.CGWindowListCopyWindowInfo(opts,Q.kCGNullWindowID) or ():
        if int(item.get(Q.kCGWindowLayer,-1)) != 0 or float(item.get(Q.kCGWindowAlpha,1)) <= 0:
            continue
        if int(item.get(Q.kCGWindowOwnerPID,-1)) != pid:
            return None
        title = str(item.get(Q.kCGWindowName,''))
        if not title_matches(title,contact):
            return None
        rect = item[Q.kCGWindowBounds]
        bounds = tuple(round(float(rect[k])) for k in ('X','Y','Width','Height'))
        w,h = bounds[2:]
        if min(w,h)<360 or w*h>4000000 or max(w,h)>3200:
            raise Stop('请把记录窗口调整到常规大小，建议宽 560、高 720 点左右')
        return pid,int(item[Q.kCGWindowNumber]),bounds,title,str(binary)
    return None

def select_window(content,identity,contact):
    pid,wid,_,title,_ = identity
    matches=[]
    for window in content.windows():
        owner = window.owningApplication()
        if not owner or int(owner.processID()) != pid or str(owner.bundleIdentifier()) != BUNDLE:
            continue
        if title_matches(str(window.title() or ''),contact):
            matches.append(window)
    if len(matches)>1:
        raise Stop('有多个同名微信记录窗口，请确认唯一备注并只保留指定记录窗口')
    if (len(matches)==1 and int(matches[0].windowID())==wid
            and str(matches[0].title())==title):
        return matches[0]
    raise Stop('屏幕录制服务无法唯一确认指定微信记录窗口，未截图')

class HistoryWindow:
    zoom = 200  # fixed two pixels per logical point for both Retina and external displays
    def __init__(self,contact,root,exe=None,wait=75,probe=False):
        import objc, Quartz as Q, ScreenCaptureKit as S
        from mac_layout import MacLayout
        self.objc,self.Q,self.S = objc,Q,S
        self.contact,self.exe,self.probe = contact,exe,probe
        self.today = date.today()
        self.stopsignal = root/'STOP'
        self.layout = MacLayout()
        require_permissions(probe)
        print('请保持指定单聊的独立记录窗口在前台。切走、关闭或在任务目录创建 STOP 可停止。',flush=True)
        deadline = time.monotonic()+wait
        while True:
            self.cancel()
            self.identity = self.current()
            if self.identity:
                break
            if time.monotonic() >= deadline:
                raise Stop('没有匹配指定联系人标题的微信独立记录窗口。请检查备注，不能在主聊天框或无标题窗口采集')
            time.sleep(.25)
        self.guard()
        with objc.autorelease_pool():
            content = await_result(lambda cb:S.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(True,True,cb))
            window = select_window(content,self.identity,self.contact)
            self.filter = S.SCContentFilter.alloc().initWithDesktopIndependentWindow_(window)
            w,h = self.identity[2][2:]
            self.size = (2*w,2*h)
            cfg = S.SCStreamConfiguration.alloc().init()
            cfg.setWidth_(2*w)
            cfg.setHeight_(2*h)
            cfg.setShowsCursor_(False)
            if hasattr(cfg,'setIgnoreShadowsSingleWindow_'):
                cfg.setIgnoreShadowsSingleWindow_(True)
            if hasattr(cfg,'setIncludeChildWindows_'):
                cfg.setIncludeChildWindows_(False)
            self.config = cfg
        self.guard()

    def current(self):
        with self.objc.autorelease_pool():
            return foreground(self.contact,self.exe)

    def cancel(self):
        if self.stopsignal.exists():
            raise Stop('停止信号已收到')
        if date.today() != self.today:
            raise Stop('已跨日，请重新核对日期')

    def guard(self):
        self.cancel()
        if self.current() != self.identity:
            raise Stop('前台窗口、微信进程、标题、位置或大小已变化')

    def frame(self):
        import AppKit as A
        from PIL import Image
        self.guard()
        with self.objc.autorelease_pool():
            take = self.S.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_
            shot = await_result(lambda cb:take(self.filter,self.config,cb))
            self.guard()
            bitmap = A.NSBitmapImageRep.alloc().initWithCGImage_(shot)
            data = bitmap.representationUsingType_properties_(A.NSBitmapImageFileTypePNG,{})
            if not data:
                raise Stop('无法读取指定窗口画面，未尝试全屏截图')
            im = Image.open(BytesIO(bytes(data))).convert('RGB')
        if im.size != self.size:
            raise Stop('记录窗口图像尺寸变化，请恢复窗口后重试')
        self.guard()
        return im

    def move(self,steps):
        if self.probe or not 1 <= abs(steps) <= 5:
            raise Stop('预检或滚动参数不允许翻页')
        self.guard()
        pid,_,(x,y,w,h),_,_ = self.identity
        Q = self.Q
        delta = -int(steps)*min(60,max(20,(h-190)//8))
        event = Q.CGEventCreateScrollWheelEvent2(None,Q.kCGScrollEventUnitPixel,1,delta,0,0)
        if not event:
            raise Stop('未能创建滚动事件')
        Q.CGEventSetLocation(event,(x+w//2,y+round(h*.70)))
        self.guard()
        Q.CGEventPostToPid(pid,event)
        time.sleep(.35)
        self.guard()
