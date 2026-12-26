"""Bound, read-only Windows client adapter. Never uses keyboard injection or desktop capture."""
import asyncio
import ctypes
from ctypes import wintypes
from datetime import date
import os
from pathlib import Path
from history_common import Stop, check_title
import sys
import time

def client_paths(option=None):
    if option:
        path=Path(option).resolve()
        if path.name.lower() not in {'weixin.exe','wechat.exe'} or not path.is_file():
            raise ValueError('--exe 应指向本机微信的可执行文件')
        return {path}
    return {(Path(os.environ[k])/p).resolve() for k in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA') if os.environ.get(k)
        for p in ('Tencent/Weixin/Weixin.exe','Tencent/WeChat/WeChat.exe','Programs/Tencent/Weixin/Weixin.exe')}

def capture_modules():
    if sys.platform!='win32':
        raise ValueError('窗口采集仅支持 Windows。导入文件和制作海报仍可使用')
    try:
        import win32gui,win32ui,win32con,win32api,win32process,psutil,numpy,PIL
    except ImportError as exc:
        raise ValueError('缺少采集依赖 '+str(exc.name)+'，请重新运行自动配置') from None

def native_ocr():
    try:
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language
        from winrt.windows.storage.streams import DataWriter
        from winrt.windows.graphics.imaging import SoftwareBitmap
        if OcrEngine.try_create_from_language(Language('zh-Hans-CN')):
            return OcrEngine.max_image_dimension
    except (ImportError, OSError, RuntimeError, ValueError):
        pass
    return 0

def available():
    capture_modules()
    if os.environ.get('WBR_OCR')=='rapidocr':
        return 2000
    maximum=native_ocr()
    if not maximum:raise ValueError('未检测到中文 OCR，请用自动配置启用本地备用识别')
    return maximum

class LocalOCR:
    """Use the ONNX models bundled in the pinned wheel, with no service or model fetch."""
    def __init__(self):
        import rapidocr
        models=Path(rapidocr.__file__).resolve().parent/'models'
        settings={'Global.use_cls':False,'Global.log_level':'error',
                  'Det.limit_type':'max','Det.limit_side_len':960,
                  'EngineConfig.onnxruntime.intra_op_num_threads':2,
                  'EngineConfig.onnxruntime.inter_op_num_threads':1}
        for key,name in [('Det','PP-OCRv6_det_small'),('Rec','PP-OCRv6_rec_small'),
                         ('Cls','ch_ppocr_mobile_v2.0_cls_mobile')]:
            path=models/(name+'.onnx')
            if not path.is_file():raise ValueError('缺少内置识别模型，请重新运行自动配置')
            settings[key+'.model_path']=str(path)
        self.engine=rapidocr.RapidOCR(params=settings)

    def lines(self,image,scale=1):
        from PIL import Image
        if max(image.size)*scale>2000:scale=1
        if scale!=1:
            image=image.resize((image.width*scale,image.height*scale),Image.Resampling.BICUBIC)
        out=self.engine(image.convert('RGB'),use_cls=False)
        result=[]
        if out.boxes is not None and out.txts:
            for box,text in zip(out.boxes,out.txts):
                x,y=zip(*box)
                result.append((int(min(x)/scale),int(min(y)/scale),int(max(x)/scale),int(max(y)/scale),text))
        return result

    def close(self):
        self.engine=None

def OCR():
    return LocalOCR() if os.environ.get('WBR_OCR')=='rapidocr' else WindowsOCR()

class WindowsOCR:
    def __init__(self):
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language
        self.engine=OcrEngine.try_create_from_language(Language('zh-Hans-CN'))
        if self.engine is None:raise ValueError('缺少中文 OCR')
        self.maximum=OcrEngine.max_image_dimension
        self.loop=asyncio.new_event_loop()

    def close(self):
        self.loop.close()

    def lines(self,image,scale=1):
        from PIL import Image
        if max(image.size)*scale>self.maximum:scale=1
        if scale!=1:
            image=image.resize((image.width*scale,image.height*scale),Image.Resampling.BICUBIC)
        return self.loop.run_until_complete(self._lines(image.convert('RGB'),scale))

    async def _lines(self,im,scale):
        from winrt.windows.graphics.imaging import SoftwareBitmap,BitmapPixelFormat,BitmapAlphaMode
        from winrt.windows.storage.streams import DataWriter
        w=DataWriter()
        bmp=None
        try:
            w.write_bytes(im.tobytes('raw','BGRX'))
            bmp=SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(),BitmapPixelFormat.BGRA8,im.width,im.height,BitmapAlphaMode.IGNORE)
            result=await self.engine.recognize_async(bmp)
            items=[]
            for line in result.lines:
                b=[x.bounding_rect for x in line.words]
                if b:
                    items.append((int(min(a.x for a in b)/scale),int(min(a.y for a in b)/scale),
                                  int(max(a.x+a.width for a in b)/scale),int(max(a.y+a.height for a in b)/scale),line.text))
            return items
        finally:
            if bmp:bmp.close()
            w.close()

class HistoryWindow:
    def __init__(self,contact,root,exe=None,wait=75):
        import win32gui as g,win32ui,win32process,win32api,win32con,psutil
        from PIL import Image
        self.g,self.ui,self.proc,self.api,self.con,self.ps,self.Image=g,win32ui,win32process,win32api,win32con,psutil,Image
        self.client_paths=client_paths(exe)
        self.contact=contact
        self.stopsignal=root/'STOP'
        self.u=ctypes.WinDLL('user32',use_last_error=True)
        try:self.u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:pass
        self.printwindow=self.u.PrintWindow
        self.printwindow.argtypes=[wintypes.HWND,wintypes.HDC,ctypes.c_uint]
        self.printwindow.restype=wintypes.BOOL
        self.today=date.today()
        print('等待指定的单聊记录窗口置于前台。切换窗口、按 Esc 或在采集目录放入 STOP 可停止。',flush=True)
        deadline=time.monotonic()+wait
        while time.monotonic()<deadline:
            self.cancel()
            h=g.GetForegroundWindow()
            try:
                if h and self.visible(h) and g.GetClassName(h).startswith('Qt'):
                    pid=win32process.GetWindowThreadProcessId(h)[1]
                    app=psutil.Process(pid)
                    if app.name().lower() not in ('weixin.exe','wechat.exe') or not check_title(g.GetWindowText(h),contact):
                        time.sleep(.18)
                        continue
                    if Path(app.exe()).resolve() not in self.client_paths:
                        raise Stop('窗口标题匹配，但程序路径未通过核对。自定义安装请用 --exe 指明真实微信路径')
                    self.handle,self.pid,self.app=h,pid,app
                    self.size=self.dims(h)
                    self.zoom=self.dpi(h)
                    time.sleep(.32)
                    self.guard()
                    return
            except (g.error,psutil.Error,OSError):
                pass
            time.sleep(.18)
        raise Stop('未等到指定联系人的独立记录窗口。核对标题、备注名及前台状态')

    def visible(self,h):
        return self.g.IsWindow(h) and self.g.IsWindowVisible(h) and not self.g.IsIconic(h)

    def dims(self,h):
        _,_,w,ht=self.g.GetClientRect(h)
        if not (360<=w<=6000 and 360<=ht<=6000 and w*ht<15000000):
            raise Stop('窗口尺寸无法处理，请用正常大小的记录窗口')
        return w,ht

    def dpi(self,h):
        try:
            f=self.u.GetDpiForWindow
            f.argtypes=[wintypes.HWND]
            f.restype=ctypes.c_uint
            return round((f(h) or 144)*100/96)
        except AttributeError:return 150

    def cancel(self):
        if self.stopsignal.exists() or self.api.GetAsyncKeyState(self.con.VK_ESCAPE)&0x8000:
            raise Stop('停止信号已收到')
        if date.today()!=self.today:raise Stop('已跨日，停止以避免日期误判')

    def guard(self):
        self.cancel()
        h=self.handle
        try:
            ok=(self.g.GetForegroundWindow()==h and self.visible(h)
                and self.proc.GetWindowThreadProcessId(h)[1]==self.pid and self.app.is_running()
                and Path(self.app.exe()).resolve() in self.client_paths
                and self.g.GetClassName(h).startswith('Qt') and check_title(self.g.GetWindowText(h),self.contact)
                and self.dims(h)==self.size and self.dpi(h)==self.zoom)
        except (self.g.error,self.ps.Error,OSError):
            ok=False
        if not ok:raise Stop('前台窗口、联系人、进程、窗口大小或缩放发生变化')

    def frame(self):
        self.guard()
        h=self.handle
        w,ht=self.size
        dc=self.g.GetDC(h)
        src=dest=bmp=old=None
        try:
            src=self.ui.CreateDCFromHandle(dc)
            dest=src.CreateCompatibleDC()
            bmp=self.ui.CreateBitmap()
            bmp.CreateCompatibleBitmap(src,w,ht)
            old=dest.SelectObject(bmp)
            self.guard()
            if not self.printwindow(h,dest.GetSafeHdc(),3):
                raise Stop('此窗口不允许读取内容')
            self.guard()
            return self.Image.frombytes('RGB',(w,ht),bmp.GetBitmapBits(True),'raw','BGRX')
        finally:
            if old is not None:dest.SelectObject(old)
            if dest is not None:dest.DeleteDC()
            if src is not None and hasattr(src,'Detach'):src.Detach()
            self.g.ReleaseDC(h,dc)
            if bmp is not None:self.g.DeleteObject(bmp.GetHandle())

    def move(self,steps):
        # Positive steps go down the list. HWND is always the original approved child-free history window.
        if not 1<=abs(steps)<=5:raise ValueError('不支持的滚动幅度')
        for _ in range(abs(steps)):
            self.guard()
            w,ht=self.size
            x,y=self.g.ClientToScreen(self.handle,(w//2,ht*2//3))
            delta=-120 if steps>0 else 120
            self.g.SendMessageTimeout(self.handle,self.con.WM_MOUSEWHEEL,(delta&65535)<<16,
                                      (x&65535)|((y&65535)<<16),2,1400)
            time.sleep(.012)
        time.sleep(.20)
        self.guard()
