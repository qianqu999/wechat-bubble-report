"""Only the rasterized finished pages may enter the shareable document."""
import base64
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path
from posters import THEMES

ROOT=Path(__file__).resolve().parent.parent
STYLE=(ROOT/'assets/layout.css').read_text(encoding='utf-8')
TOP="""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>微信聊天回顾</title>
<style>
*{box-sizing:border-box}html,body{margin:0;padding:0;background:#0a1222}
html{scroll-snap-type:y mandatory;scrollbar-width:none}html::-webkit-scrollbar{display:none}
img{display:block;width:100%;height:100vh;height:100dvh;object-fit:contain;scroll-snap-align:start;scroll-snap-stop:always}
@media print{@page{size:135mm 240mm;margin:0}html,body{background:white;scroll-snap-type:none}img{width:135mm;height:240mm;break-after:page}img:last-child{break-after:auto}}
</style></head><body>
"""
def make_html(pictures):
    return TOP+''.join('<img width="1080" height="1920" alt="第'+str(i)+'页" src="data:image/jpeg;base64,'+base64.b64encode(pic).decode('ascii')+'">\n' for i,pic in enumerate(pictures,1))+'</body></html>\n'

def verify(text):
    text=text.replace('\r\n','\n')
    imgs=[base64.b64decode(b,validate=True) for b in re.findall('data:image/jpeg;base64,([A-Za-z0-9+/=]+)',text)]
    if not imgs or make_html(imgs)!=text:
        raise ValueError('分享文件结构不一致或含额外内容')
    for data in imgs:
        if not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9') or b'Exif\x00\x00' in data or b'http://ns.adobe.com/xap' in data:
            raise ValueError('输出图像异常')
        if not any(code+b'\x00\x11\x08\x07\x80\x04\x38' in data for code in (b'\xff\xc0',b'\xff\xc2',b'\xff\xc1')):
            raise ValueError('输出尺寸应为 1080 × 1920')
    return len(imgs)

def browser_path(custom):
    if custom:
        p=Path(custom).expanduser()
        if not p.is_file():
            raise ValueError('找不到指定的浏览器，请检查 --browser 路径')
        return str(p)
    if os.environ.get('WBR_BROWSER')=='private':
        return None
    for name in ('chromium','chromium-browser','google-chrome','google-chrome-stable','microsoft-edge','chrome','msedge'):
        hit=shutil.which(name)
        if hit and Path(hit).resolve().parent!=Path.cwd().resolve():
            return hit
    locations=[]
    if sys.platform=='win32':
        for d in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'):
            if os.getenv(d):
                locations += [Path(os.environ[d])/item for item in ('Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe')]
    if sys.platform=='darwin':
        locations+=[base/(n+'.app')/'Contents/MacOS'/n for base in (Path('/Applications'), Path.home()/'Applications')
                    for n in ['Google Chrome','Microsoft Edge','Chromium']]
    return next((str(p) for p in locations if p.is_file()),None)

CHECK="""async () => {
 const s=document.querySelector('section'), c=s.querySelector('.copy');
 await document.fonts.ready;
 for(const im of document.images){
  await im.decode();
  if(im.dataset.box){
   const [x,y,w,h]=im.dataset.box.split(',').map(Number);
   if(x+w>im.naturalWidth || y+h>im.naturalHeight)throw Error('头像裁取超出原图范围');
   const u=Math.min(w,h);
   Object.assign(im.style,{inset:'auto',width:(100*im.naturalWidth/u)+'%',height:(100*im.naturalHeight/u)+'%',left:(-100*(x+(w-u)/2)/u)+'%',top:(-100*(y+(h-u)/2)/u)+'%',maxWidth:'none',objectFit:'fill'});
  }
 }
 const tooLong=()=>c.getBoundingClientRect().bottom>925||[...c.querySelectorAll('h1,h2,h3,.balloon,header,.tag,.note,.final,.n')].some(e=>e.scrollWidth>e.offsetWidth+(e.classList.contains('balloon')?10:1)||e.getBoundingClientRect().right>535);
 const art=s.querySelector('.art');
 const crowd=()=>art&&s.classList.contains('story')&&c.getBoundingClientRect().bottom>702;
 if(tooLong()||crowd())s.classList.add('compact');
 if(tooLong()||crowd())s.classList.add('tight');
 if(art && !s.classList.contains('cover')){
  const available=948-c.getBoundingClientRect().bottom;
  art.style.height=(available<95?0:Math.min(390,available))+'px';
  const svg=art.querySelector('svg');
  if(svg && (art.classList.contains('flight') || art.classList.contains('disc'))){
    svg.setAttribute('viewBox','0 118 540 422');
    svg.setAttribute('preserveAspectRatio','xMidYMax meet');
  }
 }
 if(s.classList.contains('cover') && c.getBoundingClientRect().bottom>454)return '封面内容太长，请缩短标题或年份标记';
 if(tooLong())return '内容超出画布，请拆分片段或缩短自写文案';
 return '';
}"""
def start_browser(pw,browser=None):
    return pw.chromium.launch(headless=True,executable_path=browser_path(browser),
        args=['--disable-background-networking','--disable-extensions','--disable-gpu','--no-first-run'])

def render(panels,theme,path,pack=None,browser=None):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise ValueError('缺少 Playwright。请在可用的 Python 环境安装 playwright，并使用本机 Chrome、Edge 或 Chromium') from None
    if theme not in THEMES:
        raise ValueError('未知 theme，可选 '+', '.join(THEMES))
    palette=':root{'+''.join('--'+k+':'+v+';' for k,v in THEMES[theme].items())+'}'
    with sync_playwright() as pw:
        b=start_browser(pw,browser)
        try:
            tab=b.new_page(viewport={'width':540,'height':960},offline=True,device_scale_factor=2)
            pics=[]
            for i,body in enumerate(panels,1):
                tab.set_content('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'+
                    """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'">"""+
                    '<style>'+palette+STYLE+'</style><body>'+body+'</body></html>')
                fault=tab.evaluate(CHECK)
                if fault:
                    raise ValueError(f'第 {i} 页{fault}')
                pics.append(tab.screenshot(type='jpeg',quality=94,animations='disabled'))
            tab.close()
            doc=make_html(pics)
            if verify(doc)!=len(panels):
                raise ValueError('成品页数不符')
            check=b.new_page(viewport={'width':390,'height':844},offline=True,java_script_enabled=False)
            check.set_content(doc)
            if not check.evaluate("Array.from(document.images).every(im=>im.complete && im.naturalWidth===1080 && im.naturalHeight===1920) && document.body.innerText.trim()===''"):
                raise ValueError('离线加载校验失败')
            check.close()
        finally:
            b.close()
    path.parent.mkdir(parents=True,exist_ok=True)
    if pack:
        pack.parent.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(pack,'w') as z:
            for n,pic in enumerate(pics,1):
                z.writestr(f'{n:02}.jpg',pic)
    path.write_text(doc,encoding='utf-8')
    return len(pics)
