#!/usr/bin/env python3
"""Plan, compose and verify a private two-person WeChat album."""
import argparse
import json
import os
import re
import sys
from pathlib import Path

if __name__=='__main__' and sys.flags.isolated:
    sys.path.insert(0,str(Path(__file__).resolve().parent))

from transcript import SENSITIVE, candidates, digest, load_messages, read_text, statistics
from posters import THEMES, pages
from render import ROOT, render, verify

if sys.platform=='win32' and not os.environ.get('PYTHONIOENCODING'):
    for stream in (sys.stdout,sys.stderr):
        if stream is not None and not stream.isatty() and hasattr(stream,'reconfigure'):
            stream.reconfigure(encoding='utf-8')

def write_json(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def view(row):
    return dict(ref=row.ref, time=str(row.time) if row.time else '', side=('me','peer')[row.side],
                text=row.text if row.istext and not SENSITIVE.search(row.text) else '〔非文本或隐私内容已略去〕')

def planning(a):
    src=Path(a.input).resolve()
    p=Path(a.out).resolve()
    q=p.with_name(p.stem+'.review.json')
    if p.suffix.lower()!='.json' or src in [p,q]:
        raise ValueError('请为新方案指定独立的 .json 路径')
    if (p.exists() or q.exists()) and not a.replace:
        raise ValueError('工作方案或选段表已存在，请改名或确认后加 --replace')
    if a.year and (a.start or a.end):
        raise ValueError('请在 --year 和 --start/--end 之间选一种')
    if not src.is_file():
        raise ValueError('找不到指定输入')
    try:
        f=os.path.relpath(src,p.parent)
    except ValueError:
        f=str(src)
    spec=dict(file=f,digest=digest(src),people=[a.me,a.peer],thread=a.thread,
              start=f'{a.year:04}-01-01' if a.year else a.start,end=f'{a.year:04}-12-31' if a.year else a.end,
              zone=a.zone,order=a.order,excerpts=a.excerpts)
    rows,warnings=load_messages(src,spec)
    stat=None if a.excerpts else statistics(rows)
    mark=str(a.year) if a.year else '片段集' if a.excerpts else stat['start'][:4] if stat['start'][:4]==stat['end'][:4] else '聊天回顾'
    choices=candidates(rows)
    pos={r.ref:k for k,r in enumerate(rows)}
    best=sorted(choices[:a.count],key=lambda g:pos[g[0].ref])
    yearly=bool(stat and a.year and len(stat['months'])>=10)
    desc='微信聊天节选' if a.excerpts else '微信年度聊天报告' if yearly else '微信聊天回顾'
    chosen=['summary'] if stat else []
    if yearly:chosen.append('calendar')
    if stat and stat['days']>=8:
        chosen.extend(['hours','opening'])
    party=a.label_peer
    plan=dict(source=spec,labels=[a.label_me,party],avatars=[None,None],tone=a.tone,theme=a.theme,
              cover=dict(kicker=desc,mark=mark,title=(a.label_me+'和'+party) if party!='对方' else '我们的微信聊天',scene='flight'),
              charts=chosen,stories=[dict(ids=[r.ref for r in g],title='',scene=['ridge','flight','disc','city'][i%4]) for i,g in enumerate(best)],ending=None)
    if any(count for k,count in warnings.items() if k=='原序需核对'):
        print('注意：时间顺序不明确。核实同一时分的消息先后，再使用首尾统计。',file=sys.stderr)
    write_json(q,dict(filtered=warnings,statistics=stat,possible_scenes=[[view(r) for r in group] for group in choices]))
    write_json(p,plan)
    print('纳入记录',len(rows),'条，候选',len(choices),'组，统计',bool(stat),'，过滤与提醒',warnings)
    print('仅供本地编辑',p.name,q.name)

def material(plan_path):
    p=Path(plan_path).resolve()
    plan=json.loads(read_text(p))
    sp=plan['source']
    src=(p.parent/sp['file']).resolve()
    if digest(src)!=sp['digest']:
        raise ValueError('原始文件已变化。为避免行号错位，请重新生成选段方案')
    rows,warn=load_messages(src,sp)
    return p,plan,src,rows,warn

def build(path,options):
    p,plan,src,rows,warn=material(path)
    st=None if plan['source']['excerpts'] else statistics(rows)
    seq=plan.get('charts',True)
    if st and (seq is True or (seq and 'opening' in seq)) and '原序需核对' in warn:
        raise ValueError('请先核实同一时刻的输入顺序，将 source.order 设为 asc 或 desc，或关闭 charts')
    gaps=plan.get('capture_info',{}).get('gaps',[])
    for scene in plan.get('stories',[]):
        ids=scene['ids']
        if ids and any(min(ids)<=g<max(ids) for g in gaps):
            raise ValueError('选段跨越了无法识别的消息，请分开成页并核对原画面')
    for s in [plan['labels'],plan['cover'],plan.get('ending'),[(r.get('title'),r.get('tag')) for r in plan.get('stories',[])]]:
        if SENSITIVE.search(json.dumps(s,ensure_ascii=False)):
            raise ValueError('自写文案含疑似敏感信息，请核对或改用匿名标签')
    result=pages(plan,rows,st,p.parent)
    out=Path(options.out).resolve()
    pack=Path(options.zip).resolve() if options.zip else None
    if out.suffix.lower()!='.html' or (pack and pack.suffix.lower()!='.zip') or src in (out,pack):
        raise ValueError('输出请分别使用 .html 和可选的 .zip 文件名')
    if not options.replace and (out.exists() or (pack and pack.exists())):
        raise ValueError('成品已存在，请用新文件名，或确认要更新成品后加 --replace')
    n=render(result,plan['theme'],out,pack,options.browser)
    print('已验证',n,'页海报，1080 × 1920，离线 HTML',out)
    if pack:print('海报图包',pack)

def find(a):
    _,plan,src,rows,warn=material(a.plan)
    hit=set()
    for k,r in enumerate(rows):
        if (a.ref and r.ref in a.ref) or (a.contains and r.istext and a.contains in r.text):
            hit.update(range(max(0,k-a.around),min(len(rows),k+a.around+1)))
        if len(hit)>=60:break
    print(json.dumps([view(rows[i]) for i in sorted(hit)[:60]],ensure_ascii=False,indent=2))

def output_options(p):
    p.add_argument('--out',required=True)
    p.add_argument('--zip',help='可选。只打包每页 JPG')
    p.add_argument('--browser',help='本地可信 Chrome、Edge 或 Chromium 路径')
    p.add_argument('--replace',action='store_true')

def main():
    cli=argparse.ArgumentParser(description='微信气泡年报 · 离线排版')
    subs=cli.add_subparsers(dest='cmd',required=True)
    from capture import add_commands
    add_commands(subs)
    p=subs.add_parser('setup',help='自动配好 Windows 或 macOS 专用环境，不访问微信窗口')
    p.add_argument('--render-only',action='store_true',help='只检查排版，不安装采集组件')
    p=subs.add_parser('plan',help='生成私有方案及候选原句，需人工审阅')
    p.add_argument('input')
    p.add_argument('--out',required=True)
    p.add_argument('--me',default='me')
    p.add_argument('--peer',default='peer')
    p.add_argument('--thread')
    p.add_argument('--start');p.add_argument('--end')
    p.add_argument('--year',type=int)
    p.add_argument('--order',choices=['auto','asc','desc'],default='auto')
    p.add_argument('--zone',default='+08:00')
    p.add_argument('--label-me',default='我')
    p.add_argument('--label-peer',default='对方')
    p.add_argument('--tone',default='随原话')
    p.add_argument('--theme',choices=list(THEMES),default='midnight')
    p.add_argument('--count',type=int,choices=range(0,37),default=8)
    p.add_argument('--excerpts',action='store_true')
    p.add_argument('--replace',action='store_true')
    p=subs.add_parser('look',help='仅本地查看指定消息附近的原话')
    p.add_argument('plan')
    q=p.add_mutually_exclusive_group(required=True)
    q.add_argument('--ref',type=int,nargs='+')
    q.add_argument('--contains')
    p.add_argument('--around',type=int,choices=range(0,11),default=2)
    p=subs.add_parser('render',help='排版已审阅方案，只输出海报')
    p.add_argument('plan')
    output_options(p)
    p=subs.add_parser('demo',help='用虚构的朋友或同事聊天试做')
    p.add_argument('--example',choices=['friends','team'],default='friends')
    output_options(p)
    p=subs.add_parser('check',help='复核本工具生成的离线纯海报文件')
    p.add_argument('html')
    a=cli.parse_args()
    if a.cmd=='setup' or (sys.platform in ('win32','darwin') and a.cmd in ('capture','demo','render','doctor')):
        if a.cmd=='capture':
            from capture import options
            options(a)
        from bootstrap import launch
        launch(a)
    if hasattr(a,'handler'):
        a.handler(a)
        return
    if a.cmd=='plan':planning(a)
    if a.cmd=='render':build(a.plan,a)
    if a.cmd=='look':find(a)
    if a.cmd=='demo':build(ROOT/'assets'/('example.json' if a.example=='friends' else 'team.json'),a)
    if a.cmd=='check':
        print('已检验纯海报结构，页数',verify(read_text(a.html)))
if __name__=='__main__':
    try:
        main()
    except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
        raise SystemExit('未生成或校验未通过。'+str(exc))
