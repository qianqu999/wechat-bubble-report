"""Read a single authorized thread. Parsing and statistics only, no device access."""
import calendar
import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

def read_text(path):
    raw = Path(path).read_bytes()
    for enc in ('utf-8-sig', 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'gb18030'):
        try:
            return raw.decode(enc)
        except UnicodeError:
            pass
    raise ValueError("请把输入另存为 UTF-8 编码")

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def field(row, keys, default=''):
    for key in keys.split('|'):
        if key in row and row[key] is not None and str(row[key]).strip():
            return str(row[key])
    return default

def rawrows(path):
    text = read_text(path)
    ext = Path(path).suffix.lower()
    if ext in ('.jsonl', '.ndjson'):
        data = [json.loads(s) for s in text.splitlines() if s.strip()]
    elif ext == '.json':
        data = json.loads(text)
        if isinstance(data, dict):
            data = next((data[k] for k in ('messages','list','data','rows') if isinstance(data.get(k),list)),None)
    elif ext in ('.csv','.tsv'):
        reader = csv.DictReader(io.StringIO(text,newline=''),delimiter='\t' if ext=='.tsv' else ',')
        data = list(reader)
        if any(None in r for r in data):
            raise ValueError("表格列数不一致，请核对引号或分隔符")
    elif ext == '.txt':
        data = []
        for line in text.splitlines():
            if not line.strip():
                continue
            m = re.fullmatch(r'\[?(\d{4}[-/.年]\d\d?[-/.月]\d\d?日?[ T]\d\d?:\d\d(?::\d\d)?)\]?\s+([^:：]+)[:：] ?(.*)',line)
            if not m:
                raise ValueError("TXT 需每行一条，格式为 [年-月-日 时:分] 发送者：正文。多行消息请用 CSV 或 JSON")
            data.append(dict(time=m[1],sender=m[2].strip(),text=m[3]))
    else:
        raise ValueError("支持 CSV、TSV、JSON、JSONL、TXT")
    if not isinstance(data,list) or not data or not all(isinstance(r,dict) for r in data):
        raise ValueError("没有读取到有效消息对象列表")
    return data

def zone(s):
    m=re.fullmatch(r'([+-])(\d\d):([0-5]\d)',s)
    if not m or int(m[2])>14:
        raise ValueError('时区偏移示例 +08:00')
    return timezone((1 if m[1]=='+' else -1)*timedelta(hours=int(m[2]),minutes=int(m[3])))

def parse_time(s, tz):
    s=s.strip().replace('：',':')
    if re.fullmatch(r'\d{10}(?:\.\d+)?|\d{13}',s):
        return datetime.fromtimestamp(float(s)/(1000 if len(s)==13 and s.isdigit() else 1),tz).replace(tzinfo=None)
    s=re.sub(r'^(\d{4})[-./年](\d{1,2})[-./月](\d{1,2})日?',lambda m:f'{int(m[1]):04}-{int(m[2]):02}-{int(m[3]):02}',s)
    s=re.sub(r'([ T])(\d):',r'\g<1>0\2:',s)
    if not re.search(r'[ T]\d\d:\d\d',s):
        raise ValueError('缺少具体时分')
    dt=datetime.fromisoformat(s.replace('Z','+00:00'))
    if dt.tzinfo:
        dt=dt.astimezone(tz).replace(tzinfo=None)
    return dt

@dataclass(frozen=True)
class Row:
    ref:int
    time:object
    side:int
    text:str
    istext:bool

TEXT={'1','text','txt','文字','文本','文本消息','文字消息','chattextitemview','消息'}
SYSTEM={'10000','10002','系统','系统消息','撤回','system','revoke','notice','时间分隔'}
SENSITIVE=re.compile(r'(?:https?://|www\.|[\w.+-]+@[\w.-]+\.\w+|(?<!\d)1[3-9]\d{9}(?!\d)|\d{15,}|(?:验证码|密码|银行卡|身份证号|开户行|收货地址|登录码|取件码|门禁码|私钥|口令)|(?:^|\s)(?:[a-z]:\\|/Users/|/home/)|wxid_)',re.I)

def load_messages(path, spec):
    people=[str(x).strip() for x in spec['people']]
    if len(people)!=2 or not all(people) or people[0]==people[1]:
        raise ValueError("请明确两位不同的发送者，或使用 me 和 peer 的方向标记")
    a,b=spec.get('start'),spec.get('end')
    a=date.fromisoformat(a) if a else None
    b=date.fromisoformat(b) if b else None
    if a and b and a>b:
        raise ValueError("起始日迟于结束日")
    tz=zone(spec.get('zone','+08:00'))
    excerpt=spec.get('excerpts',False)
    thread=spec.get('thread') or ''
    order=spec.get('order','auto')
    if order not in ['auto','asc','desc']:
        raise ValueError('order 仅支持 auto、asc、desc')
    skipped=Counter()
    found=set()
    directions=[set(),set()]
    seen={}
    data=[]
    for i,r in enumerate(rawrows(path),1):
        tid=field(r,'conversation_id|chat_id|thread_id|chatId|session_id|会话ID|会话|StrTalker').strip()
        if thread and tid!=thread:
            skipped['其他会话']+=1
            continue
        found.add(tid)
        if len(found)>1 or tid.lower().endswith('@chatroom'):
            raise ValueError('检测到多会话或群聊，请预先隔离指定单聊，或用 --thread 精确筛选')
        kind=field(r,'kind|type|Type|messageType|msg_type|类型|消息类型','text').lower().strip()
        if kind in SYSTEM:
            skipped['系统消息']+=1
            continue
        direction=field(r,'is_sender|isSender|IsSender|is_send|isSend|is_self|是否发送|是否发送者').lower().strip()
        name=field(r,'sender|who|senderName|sender_name|sender_id|senderId|from|发送者|发送人|发言人|界面发送人|昵称').strip()
        if name in ('系统消息','系统提示') and name not in people:
            skipped['系统消息']+=1
            continue
        side = 0 if direction in ('1','true','是','yes') else 1 if direction in ('0','false','否','no') else None
        if direction and side is None:
            raise ValueError(f'第 {i} 行方向字段无法识别')
        if name in people:
            if side is not None and side!=people.index(name):
                raise ValueError(f'第 {i} 行方向和发送者矛盾，请核查映射')
            side=people.index(name)
        elif name and (side is None or people!=['me','peer']):
            raise ValueError(f'第 {i} 行有未映射的发送者，请核对双方名称及会话范围')
        if side is None:
            raise ValueError(f'第 {i} 行缺少发送者，无法判断左右')
        if name:
            directions[side].add(name)
            if len(directions[side])>1 or name in directions[1-side]:
                raise ValueError(f'第 {i} 行有多位发送者或方向混淆，请先按会话隔离，核实别名')
        ts=field(r,'confirmed|time|timestamp|datetime|date_time|create_time|createTime|CreateTime|StrTime|ts|t|时间|发送时间|日期时间')
        try:
            dt=parse_time(ts,tz) if ts or not excerpt else None
        except (ValueError,OverflowError,OSError):
            raise ValueError(f'第 {i} 行时间无法确定。核查原始记录，节选可留空') from None
        if (a or b) and dt is None:
            raise ValueError(f'第 {i} 行时间未知，无法按日期筛选。纯节选请勿添加日期过滤')
        if (a and dt.date()<a) or (b and dt.date()>b):
            skipped['时间范围外']+=1
            continue
        txt=field(r,'text|body|content|msg|StrContent|message|内容|正文|消息内容|聊天内容').replace('\r\n','\n')
        identifier=field(r,'message_id|msg_id|platformMessageId|msgId|MsgSvrID|server_id|id|消息ID').strip()
        istext=bool(txt.strip()) and kind in TEXT and not re.fullmatch(r'\[(?:语音|表情|动画表情|图片|视频|文件|链接|转账|红包|位置|小程序)\]',txt.strip())
        if istext and txt.lstrip().lower().startswith(('<msg','<?xml','<appmsg')):
            istext=False
        if identifier and identifier not in ('0','-1'):
            sig=(dt,side,kind,txt)
            if identifier in seen:
                if seen[identifier]!=sig:
                    raise ValueError(f'第 {i} 行消息 ID 冲突，请换用唯一消息 ID，或移除无意义的重复编号列')
                skipped['重复 ID']+=1
                continue
            seen[identifier]=sig
        data.append(Row(i,dt,side,txt,istext))
    if not data:
        raise ValueError('筛选后没有消息，请核查日期、发送者和会话')
    ts=[r.time for r in data if r.time]
    up=any(x<y for x,y in zip(ts,ts[1:]))
    down=any(x>y for x,y in zip(ts,ts[1:]))
    if order=='auto':
        order='desc' if down and not up else 'asc'
        if (up and down) or not (up or down) and len(ts)>1:
            skipped['原序需核对']+=1
    if order=='desc':
        data.reverse()
    if len(ts)==len(data):
        data.sort(key=lambda r:r.time)
    elif any(x.time>y.time for x,y in zip([r for r in data if r.time],[r for r in data if r.time][1:])):
        raise ValueError('无时间的节选须按阅读顺序输入。请先核对有时间的消息次序')
    return data,dict(skipped)

def statistics(rows):
    if not rows or not all(r.time for r in rows):
        raise ValueError("缺少消息时间，只能制作节选")
    days=defaultdict(list)
    months=Counter()
    hours=[0]*24
    for r in rows:
        days[r.time.date()].append(r.side)
        hours[r.time.hour]+=1
        months[r.time.strftime('%Y-%m')]+=1
    dates=sorted(days)
    peak=max(dates,key=lambda d:len(days[d]))
    first=[sum(v[0]==n for v in days.values()) for n in (0,1)]
    last=[sum(v[-1]==n for v in days.values()) for n in (0,1)]
    run=best=0
    previous=None
    for d in dates:
        run=run+1 if previous and (d-previous).days==1 else 1
        if run>best:
            best=run
            stop=d
        previous=d
    pieces=[sum(r.side==n for r in rows) for n in (0,1)]
    assert sum(hours)==sum(months.values())==sum(pieces)==len(rows)
    assert sum(first)==sum(last)==len(days)
    return dict(total=len(rows), by_person=pieces, days=len(days), mutual=sum(len(set(v))==2 for v in days.values()),
                text_records=sum(r.istext for r in rows),other_records=sum(not r.istext for r in rows),
                start=str(dates[0]),end=str(dates[-1]),months=dict(months),hours=hours,first=first,last=last,
                streak=best,streak_start=str(stop-timedelta(days=best-1)),streak_end=str(stop),
                peak_day=str(peak),peak_count=len(days[peak]),peak_hour=hours.index(max(hours)),
                daily={str(d):len(v) for d,v in days.items()})

def usable(r):
    return r.istext and len(r.text)<=105 and r.text.count('\n')<=3 and not SENSITIVE.search(r.text)

def candidates(rows):
    # Keep uninterrupted short exchanges, never synthesize a reply over missing media.
    batches=[]; batch=[]
    def close():
        if not batch:return
        take=list(batch)
        mixed=len({r.side for r in take})==2
        change=sum(x.side!=y.side for x,y in zip(take,take[1:]))
        score=(20 if mixed else 0)+4*change+min(sum(len(r.text) for r in take)/9,8)
        batches.append((score,take))
        batch.clear()
    for r in rows:
        if not usable(r):
            close()
            continue
        if batch:
            p=batch[-1]
            if (p.time and r.time and (p.time.date()!=r.time.date() or (r.time-p.time).total_seconds()>7200)) or len(batch)>=5 or sum(len(x.text) for x in batch)+len(r.text)>150:
                close()
        batch.append(r)
    close()
    # Round robin between months, ranked inside each month.
    pools=defaultdict(list)
    for score,group in sorted(batches,key=lambda g:-g[0]):
        key=group[0].time.strftime('%Y-%m') if group[0].time else 'undated'
        pools[key].append((score,group))
    out=[]
    while pools and len(out)<36:
        for key in sorted(pools,key=lambda k:-pools[k][0][0]):
            out.append(pools[key].pop(0)[1])
            if not pools[key]: del pools[key]
            if len(out)>=36: break
    return out
