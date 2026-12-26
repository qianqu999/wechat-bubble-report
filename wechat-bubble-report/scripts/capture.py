"""Shared capture pipeline. Platform adapters only handle the authorized history window."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import html
import sys
import time
from datetime import date,datetime
from history_common import Stop
if sys.platform=='darwin':
    from mac_history import available, HistoryWindow, OCR, permission_status
else:
    from win_history import available, client_paths, HistoryWindow, OCR

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def save(p,item):
    temp=p.with_suffix('.writing')
    temp.write_text(json.dumps(item,ensure_ascii=False,indent=2),encoding='utf-8')
    temp.replace(p)

def dates(a):
    if a.year:
        if a.start or a.end:raise ValueError('请仅指定 --year 或一组日期')
        start,end=date(a.year,1,1),date(a.year,12,31)
    else:
        if not (a.start and a.end):raise ValueError('需指定 --year 或 --start 和 --end')
        start,end=date.fromisoformat(a.start),date.fromisoformat(a.end)
    if not start<=end or start>date.today():raise ValueError('请核对日期范围')
    return start,end

def doctor(a):
    print('解释器',sys.version.split()[0],sys.platform)
    if sys.platform=='darwin':
        available()
        screen,scroll=permission_status()
        print('屏幕录制', '已允许' if screen else '待授权', '辅助功能', '已允许' if scroll else '待授权')
    else:
        print('中文 OCR 可用，最长边',available())
        found=any(f.is_file() for f in client_paths(a.exe))
        print('检测到常用微信程序路径' if found else '未找到常用微信路径，如需采集请用 --exe 指明')
    from importlib.util import find_spec
    print('排版支持',bool(find_spec('playwright')),'。未连接窗口。')

def options(a):
    start,end=dates(a)
    if not a.contact.strip():raise ValueError('联系人名称不能为空')
    if not (1<=a.step<=5 and 5<=a.wait<=600 and 1<=a.max_pages<=60000 and (a.zoom is None or 80<=a.zoom<=350)):
        raise ValueError('请检查 step、wait、max-pages 或 zoom 的范围')
    return dict(start=str(start),end=str(end),mode=a.mode,proof=a.proof,
                target=hashlib.sha256(json.dumps([a.contact,a.self_name],ensure_ascii=False).encode()).hexdigest())

def check_dest(root,opt,resume):
    if resume:
        if not (root/'capture.json').is_file():raise ValueError('没有可续采的记录')
        state=read(root/'capture.json')
        if state['options']!=opt:raise ValueError('联系人、姓名、日期或采集选项与上一次不一致')
        if state['status'] in ('boundary','list_stop'):
            raise ValueError('本段已结束，不能续写。新范围请用新的私有目录')
        if (root/'STOP').exists():raise ValueError('当前仍有 STOP 标记，请确认续采后移走这个标记')
        return state
    if root.exists() and any(root.iterdir()):
        raise ValueError('请指定新的私有工作目录。续采原位置请加 --resume')
    return None

def scan(a,window,ocr):
    from history_scan import calibrate,norm_image,offset,Stream,People,read_stamp,body,signature,markers,clear_search,extra_header
    opt=options(a);root=Path(a.work).resolve()
    st=check_dest(root,opt,a.resume) if not a.probe else None
    up=a.mode=='date'
    layout=getattr(window,'layout',None)
    if layout:
        profile=st.get('layout') if st else None
        zoom,frame,n=layout.calibrate(window.frame(),ocr,window.zoom,a.mode,window.today,a.zoom,profile)
    else:
        zoom,frame,n=calibrate(window.frame(),ocr,window.zoom,a.mode,window.today,a.zoom)
    window.guard()
    print('识别到缩放',zoom,'%，屏内完整头像',len(markers(frame)),'个，已核验时间标签',n,'个',flush=True)
    if a.probe:
        print('预检结束。未翻页，未保存画面。')
        return
    def get():
        f=window.frame()
        if layout:return layout.view(f)
        clear_search(f,zoom)
        return norm_image(f,zoom,a.mode)
    if not st and not up and not a.here:
        # Establish the recent edge, without relying on the cursor position.
        still=0
        for _ in range(42):
            window.move(-4)
            now=get()
            if signature(now)==signature(frame):still+=1
            else:still=0
            frame=now
            if still>=2:break
        if still<2:raise Stop('未回到最新一条，请重新打开记录窗口，或用 --here 从当前位置采集')
    start,end=dates(a)
    stream=Stream(a.mode)
    people=People(root,a.contact,a.self_name)
    checkpoint=root/'capture.json'
    if st:
        if st.get('signature')!=signature(frame) and st['zoom']==zoom:
            # A pause may have occurred between one wheel step and its commit.
            window.move(a.step if up else -a.step)
            frame=get()
        if st.get('signature')!=signature(frame) or st['zoom']!=zoom or st['tail']>frame.height:
            raise Stop('当前位置无法与上次安全对齐，未续写。请恢复原窗口位置或按日期另起一段')
        people.restore(st['people'])
        h=st['tail']
        stream.tail=frame.crop((0,0,frame.width,h) if up else (0,frame.height-h,frame.width,frame.height))
    else:
        root.mkdir(parents=True,exist_ok=True)
        (root/'pages').mkdir()
        if a.proof:(root/'proof').mkdir()
        st=dict(version=1,options=opt,status='new',zoom=zoom,people={},pages=0,count=0,
                skipped_newer=0,unknown_time=0,nontext=0,prior=0,latest=None,oldest=None,last_time=None,
                today=str(window.today),here=bool(a.here or up),gaps=[],direction='desc')
        if layout:st['layout']=layout.profile()
    if st['today']!=str(window.today):raise Stop('相对日期已变化，不能直接续采')
    def commit(items,view,tail,status):
        if items is not None:
            k=st['pages']+1
            save(root/'pages'/f'{k:06}.json',items)
            st['pages']=k
        st['status']=status
        st['signature']=signature(view)
        st['tail']=tail
        st['people']=people.votes
        save(checkpoint,st)
        if st['pages']%20==0 or status!='scanning':
            print('状态',status,'已扫描',st['pages'],'屏，范围内',st['count'],'条，最早',st['oldest'],'时间待核',st['unknown_time'],flush=True)
    def process(images):
        written=[]
        for row in images:
            window.guard()
            if extra_header(row):
                st['unknown_time']+=1
                st['gaps'].append(st['count'])
                continue
            prev=datetime.fromisoformat(st['last_time']) if st['last_time'] else None
            when=read_stamp(ocr,row,window.today,prev)
            if not when:
                st['unknown_time']+=1
                st['gaps'].append(st['count'])
                continue
            if when.date()<start:
                st['prior']+=1
                if st['prior']>=2:break
                continue
            if st['prior']:
                st['unknown_time']+=st['prior']
                st['gaps'].append(st['count'])
                st['prior']=0
            st['last_time']=when.isoformat(' ')
            if when.date()>end:
                st['skipped_newer']+=1
                continue
            key=people.identify(row,ocr)
            kind,text=body(ocr,row)
            st['count']+=1
            num=st['count']
            if kind!='text':st['nontext']+=1
            st['oldest']=st['last_time']
            if not st['latest']:st['latest']=st['last_time']
            if a.proof and kind in ('text','unreadable'):
                row.save(root/'proof'/f'{num:06}.png',compress_level=2)
            written.append(dict(id=num,time=st['last_time'],face=key,type=kind,text=text))
        return written
    def update(nextframe,d):
        items=process(stream.feed(nextframe,d))
        status='boundary' if st['prior']>=2 else 'scanning'
        commit(items,nextframe,stream.tail.height,status)
        if st['unknown_time']>=8 and st['unknown_time']>max(12,st['count']+st['skipped_newer'])*.18:
            raise Stop('无法辨认的日期过多，请核实微信显示状态和语言')
        return status
    if not st['pages']:
        if update(frame,None)=='boundary':return
    stalls=0
    for _ in range(a.max_pages):
        if (root/'STOP').exists():raise Stop('已按 STOP 标记停止')
        window.move(-a.step if up else a.step)
        for retry in range(3):
            if retry:time.sleep(.32*retry)
            newer=get()
            try:
                distance=offset(newer,frame) if up else offset(frame,newer)
            except Stop:
                if retry==2:raise
                continue
            if distance or retry==2:break
        if not distance:
            stalls+=1
            if stalls>=4:
                extra=process(stream.remainder())
                commit(extra or None,frame,stream.tail.height,'list_stop')
                return
            continue
        stalls=0
        if update(newer,distance)=='boundary':return
        frame=newer
    commit(None,frame,stream.tail.height,'page_limit')

def resolve_roles(votes,me=None,peer=None):
    roles={}
    if len(votes)==1 and not (me or peer):
        raise ValueError('仅检测到一个头像。请先核对是否只有单方发言或两人同头像，确认单方后用 prepare 明确编号')
    if any(v['peer'] and v['me'] for v in votes.values()):
        raise ValueError('同一头像出现了双方姓名，无法自动区分，不能按头像生成报告')
    for side,values in [('me',me),('peer',peer)]:
        for k in values or []:
            if k not in votes or k in roles:raise ValueError('头像编号不存在或重复')
            roles[k]=side
    for k,v in votes.items():
        if k in roles:continue
        if v['peer'] and not v['me']:roles[k]='peer'
        if v['me'] and not v['peer']:roles[k]='me'
    if len(votes)==2 and len(roles)==1:
        known=next(iter(roles))
        roles[next(k for k in votes if k!=known)]='peer' if roles[known]=='me' else 'me'
    if set(votes)!=set(roles) or (len(roles)>1 and len(set(roles.values()))!=2):
        raise ValueError('无法确认两位发送者。请在本地核对 person-编号.png，再运行 prepare --peer-id 对方编号 --me-id 本人编号')
    return roles

def prepare(a):
    from report import planning
    root=Path(a.work).resolve()
    st=read(root/'capture.json')
    if not st['count']:raise ValueError('尚无可整理的范围内记录')
    roles=resolve_roles(st['people'],a.me_id,a.peer_id)
    rows=[]
    for k in range(1,st['pages']+1):
        for r in read(root/'pages'/f'{k:06}.json'):
            if r['id']!=len(rows)+1:raise ValueError('导出分段序号不连续')
            if rows and r['time']>rows[-1]['time']:raise ValueError('时间次序异常')
            rows.append(dict(id=r['id'],time=r['time'],sender=roles[r['face']],type=r['type'],text=r['text']))
    if len(rows)!=st['count']:raise ValueError('记录数与进度不符，停止生成')
    if getattr(a,'fix',None):
        edits=read(Path(a.fix))
        for key,value in edits.items():
            j=int(key)
            if not (1<=j<=len(rows) and isinstance(value,str) and value.strip() and (root/'proof'/f'{j:06}.png').is_file()):
                raise ValueError('仅可对照现有行截图订正文字')
            rows[j-1]['text']=value
            rows[j-1]['type']='text'
    src=root/'messages.jsonl'
    plan=root/'plan.json'
    if not a.replace and any((root/f).exists() for f in ['messages.jsonl','plan.json','plan.review.json']):
        raise ValueError('已保留旧导出及方案。需要重做时先保留已编辑内容，指定 --replace 才写入')
    tmp=root/'messages.writing'
    tmp.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
    tmp.replace(src)
    y=st['options']['start'][:4]
    full=st['options']['start']==y+'-01-01' and st['options']['end']==y+'-12-31'
    uncertain=st['status']!='boundary' or st['unknown_time']>0 or st['here']
    excerpt=bool(uncertain and not a.observed)
    planning(argparse.Namespace(input=str(src),out=str(plan),year=int(y) if full else None,start=None,end=None,
        me='me',peer='peer',thread=None,zone='+08:00',order='desc',excerpts=excerpt,replace=a.replace,
        label_me='我',label_peer=a.label_peer,tone=a.tone,theme=a.theme,count=8))
    p=read(plan)
    p['capture_info']=dict(status=st['status'],date_errors=st['unknown_time'],nontext=st['nontext'],
        roles=roles,proof=st['options']['proof'],gaps=st['gaps'],range=[st['oldest'],st['latest']])
    if uncertain:
        p['cover']['kicker']='微信聊天节选' if excerpt else '微信聊天回顾 · 已识别记录'
        if not excerpt:p['charts']=[k for k in p['charts'] if k not in ('calendar','opening')]
    if a.avatars:
        for n,side in enumerate(('me','peer')):
            keys=[k for k in roles if roles[k]==side]
            if keys:p['avatars'][n]='avatar-'+keys[0]+'.png'
    if st['gaps']:
        p['stories']=[g for g in p['stories'] if not any(min(g['ids'])<=i<max(g['ids']) for i in st['gaps'])]
    save(plan,p)
    if st['options']['proof']:review(root)
    print('已生成私有 messages.jsonl 和 plan.json。核对头像、覆盖区间和 OCR 选段后再制作成品。')
    if uncertain:print('未确认完整覆盖。', '已关闭统计。' if excerpt else '统计仅涵盖成功识别的记录。')
    return rows

def review(root):
    """Only references the selected local rows. No remote images, posting, or inline capture data."""
    root=Path(root).resolve()
    p=read(root/'plan.json')
    src=root/'messages.jsonl'
    from transcript import digest
    if p['source']['digest']!=digest(src):raise ValueError('工作记录已变动，请重新核对行号')
    rows=[json.loads(line) for line in src.read_text(encoding='utf-8').splitlines()]
    chunks=['''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'">
    <title>私有核对页</title><style>body{font:17px/1.6 system-ui;background:#f1f2f5;max-width:850px;margin:auto;padding:18px}
    h2{font-size:20px}article{margin:16px 0;background:white;padding:14px}img{max-width:100%}div{white-space:pre-wrap;overflow-wrap:anywhere}
    </style><h2>私有核对页 · 仅供核对原行，勿转发</h2>''']
    count=0
    for group in p.get('stories',[]):
        for n in group['ids']:
            if type(n)!=int or n<1 or n>len(rows):raise ValueError('无效原始行号')
            r=rows[n-1]
            file=f'proof/{n:06}.png'
            ref=f'<img src="{file}" alt="原行 {n}">' if (root/file).is_file() else '<p>没有原行截图</p>'
            label='本人' if r['sender']=='me' else '对方'
            chunks.append(f'<article><b>#{n}　{label}　{html.escape(r["time"])}</b><div>{html.escape(r["text"])}</div>{ref}</article>')
            count+=1
    (root/'private-review.html').write_text(''.join(chunks),encoding='utf-8')
    print('已更新本地 private-review.html，待核对',count,'条')

def overlap(a,b):
    """Never join on a single repeated sentence or timestamp."""
    def key(row):return row['sender'],row['time']
    matches=[]
    for i,r in enumerate(a):
        if key(r)!=key(b[0]):continue
        n=len(a)-i
        if n<4 or n>len(b):continue
        pairs=list(zip(a[i:],b[:n]))
        if any(key(x)!=key(y) for x,y in pairs):continue
        if len({x['time'] for x,y in pairs})<2:continue
        good=[x for x,y in pairs if x['type']==y['type']=='text' and x['text'] and x['text']==y['text']]
        if len(good)>=2 and len({x['text'] for x in good})>=2:matches.append(n)
    if len(matches)!=1:raise ValueError('两段缺少唯一可靠的交叠，请让较早一段从断点稍晚的日期开始，至少重合 4 条及两个时分')
    return matches[0]

def join(a):
    from transcript import digest
    left,right,out=[Path(s).resolve() for s in (a.newer,a.older,a.work)]
    if left==right or out in (left,right) or out.exists() and any(out.iterdir()):
        raise ValueError('请用两个不同的采集目录和新的输出目录')
    def load(folder):
        state=read(folder/'capture.json')
        plan=read(folder/'plan.json')
        src=folder/'messages.jsonl'
        if plan['source']['digest']!=digest(src):raise ValueError('原始记录有改动，请先在对应目录重新整理')
        rows=[json.loads(line) for line in src.read_text(encoding='utf8').splitlines()]
        if not rows or len(rows)!=state['count']:raise ValueError('原始分段尚未整理完毕')
        return state,plan,rows
    ls,lp,first=load(left)
    rs,rp,second=load(right)
    if any(ls['options'][k]!=rs['options'][k] for k in ('target','start','end')):
        raise ValueError('联系人、本人名或请求日期范围不同，不能自动拼接')
    n=overlap(first,second)
    if n>=len(second):raise ValueError('较早一段没有新增记录')
    out.mkdir(parents=True,exist_ok=True)
    (out/'proof').mkdir()
    (out/'pages').mkdir()
    merged=[]
    found=set()
    votes={}
    proof=False
    for f,plan,segment in [(left,lp,first),(right,rp,second[n:])]:
        for item in segment:
            j=len(merged)+1
            role=item['sender']
            k='1' if role=='me' else '2'
            if role not in found:
                old=next(key for key,s in plan['capture_info']['roles'].items() if s==role)
                for prefix in ('avatar-','person-'):
                    shutil.copyfile(f/f'{prefix}{old}.png',out/f'{prefix}{k}.png')
                votes[k]={'me':int(role=='me'),'peer':int(role=='peer'),'tried':1}
                found.add(role)
            proof_file=f/'proof'/f'{item["id"]:06}.png'
            if proof_file.is_file():
                shutil.copyfile(proof_file,out/'proof'/f'{j:06}.png')
                proof=True
            merged.append(dict(id=j,time=item['time'],face=k,type=item['type'],text=item['text']))
    opts=dict(ls['options'],proof=proof,mode='merged')
    gaps=ls['gaps']+[len(first)+i-n for i in rs['gaps'] if i>=n]
    status='boundary' if rs['status']=='boundary' else 'merged_partial'
    save(out/'pages/000001.json',merged)
    save(out/'capture.json',dict(options=opts,count=len(merged),people=votes,pages=1,status=status,here=ls['here'],
        oldest=merged[-1]['time'],latest=merged[0]['time'],nontext=sum(r['type']!='text' for r in merged),
        unknown_time=len(gaps),gaps=gaps,overlap=n))
    print('已核对并去除交叠',n,'条，合并后',len(merged),'条')
    prepare(a)

def run_capture(a):
    opt=options(a)
    root=Path(a.work).resolve()
    if not a.probe:check_dest(root,opt,a.resume)
    available()
    ocr=OCR()
    try:
        if sys.platform=='darwin':
            w=HistoryWindow(a.contact,root,a.exe,a.wait,probe=a.probe)
        else:
            w=HistoryWindow(a.contact,root,a.exe,a.wait)
        scan(a,w,ocr)
    except (Stop,KeyboardInterrupt) as e:
        f=root/'capture.json'
        if not a.probe and f.is_file():
            status=read(f)
            if status['status']=='scanning':
                status['status']='paused'
                save(f,status)
        raise ValueError('采集已停止，未发布。'+(str(e) or '用户中断')) from None
    finally:
        ocr.close()
    if not a.probe:
        if read(root/'capture.json')['status']=='page_limit':
            print('达到本次页数上限，使用 --resume 继续。也可以用 prepare 只整理当前片段。')
        else:prepare(a)

def add_commands(subs):
    p=subs.add_parser('doctor',help='自动配齐依赖并诊断中文识别与平台环境，不访问聊天窗口')
    p.add_argument('--exe')
    p.set_defaults(handler=doctor)
    p=subs.add_parser('review',help='刷新所选原话的私有核对页，勿转发')
    p.add_argument('--work',required=True)
    p.set_defaults(handler=lambda a:review(a.work))
    p=subs.add_parser('join',help='核对并拼接同一单聊的两个采集区段')
    p.add_argument('--newer',required=True);p.add_argument('--older',required=True)
    p.add_argument('--work',required=True)
    p.add_argument('--label-peer',default='对方')
    p.add_argument('--avatars',action='store_true')
    p.add_argument('--observed',action='store_true')
    p.add_argument('--theme',default='midnight',choices=['midnight','citrus','lagoon','plum','graphite'])
    p.add_argument('--tone',default='随原话')
    p.set_defaults(handler=join,replace=False,me_id=None,peer_id=None,fix=None)
    for live in [True,False]:
        p=subs.add_parser('capture' if live else 'prepare',help='按指定联系人自动翻页并整理' if live else '离线整理已保存的翻页结果')
        p.set_defaults(handler=run_capture if live else prepare)
        p.add_argument('--work',required=True,help='本次私有工作目录')
        p.add_argument('--label-peer',default='对方')
        p.add_argument('--tone',default='随原话')
        p.add_argument('--theme',default='midnight',choices=['midnight','citrus','lagoon','plum','graphite'])
        p.add_argument('--avatars',action='store_true',help='将本地识别的头像用于草案')
        p.add_argument('--observed',action='store_true',help='覆盖未确认时，仅统计成功识别的记录')
        p.add_argument('--replace',action='store_true',help='重新整理，替换本任务的私有草案')
        if live:
            p.add_argument('--contact',required=True,help='当前记录窗口标题里的精确联系人')
            p.add_argument('--self-name',default='')
            p.add_argument('--year',type=int);p.add_argument('--start');p.add_argument('--end')
            p.add_argument('--mode',choices=['history','date'],default='history')
            p.add_argument('--zoom',type=int,help='显示缩放百分数，例如 125 或 150')
            p.add_argument('--step',type=int,default=2,help='每次发送 1 至 5 个滚轮刻度')
            p.add_argument('--wait',type=int,default=75)
            p.add_argument('--max-pages',type=int,default=15000)
            p.add_argument('--exe')
            p.add_argument('--probe',action='store_true',help='仅读取当前窗口布局，不落盘，不滚动')
            p.add_argument('--resume',action='store_true')
            p.add_argument('--here',action='store_true',help='跳过返回最新位置，仅从当前页开始')
            p.add_argument('--proof',action='store_true',help='在私有目录保留范围内文字行截图，供校核')
            p.set_defaults(me_id=None,peer_id=None,fix=None)
        else:
            p.add_argument('--me-id',nargs='+')
            p.add_argument('--peer-id',nargs='+')
            p.add_argument('--fix',help='依照 proof 行截图订正文案的本地 JSON')
