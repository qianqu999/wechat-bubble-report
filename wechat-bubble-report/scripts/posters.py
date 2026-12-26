"""Offline 9:16 pages. Every bubble refers to an exact source row."""
import calendar
import base64
import math
import re
from datetime import date
from html import escape
from pathlib import Path
from transcript import SENSITIVE

THEMES={
 'midnight':'#091e40 #fff2d8 #ffcf80 #9d4627 #27548a #8dbfe6 #bccde2 #4c5d74',
 'citrus':'#21203e #fff0cc #ffca46 #af3a20 #473989 #8adecf #dbd7ee #5a4b5e',
 'lagoon':'#092f35 #f8f4dc #ffc477 #9d4329 #156a70 #8ee2cc #bce2de #415f64',
 'plum':'#301f39 #fff0ea #ffbd9d #943258 #773e68 #e1b6dc #e9d4e8 #6e5167',
 'graphite':'#162431 #f3f1e9 #d3e5a3 #325368 #305568 #99cfde #bcd0d9 #45596a'
}
THEMES={k:dict(zip('ink paper sun spice water cool mist quiet'.split(),v.split())) for k,v in THEMES.items()}
SCENES=['ridge','flight','disc','city','none']

def h(s):
    return escape(str(s),quote=True)

def local_photo(v,base):
    f=Path(v)
    if f.is_absolute() or '..' in f.parts or ':' in v or v.startswith(('//','\\')):
        raise ValueError('图片须使用方案目录内的相对路径')
    f=(base/f).resolve()
    if base.resolve() not in f.parents or not f.is_file() or f.stat().st_size>18*1024*1024:
        raise ValueError('请检查方案文件旁的本地图片，单张上限 18 MB')
    raw=f.read_bytes()
    mime='jpeg' if raw.startswith(b'\xff\xd8\xff') else 'png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'webp' if raw.startswith(b'RIFF') and raw[8:12]==b'WEBP' else ''
    if not mime:
        raise ValueError('图片只支持 PNG、JPEG 或 WebP')
    return 'data:image/'+mime+';base64,'+base64.b64encode(raw).decode()

def face(n,label,avatar,base):
    if avatar:
        box=''
        if isinstance(avatar,dict):
            crop=avatar['box']
            if len(crop)!=4 or not all(isinstance(v,int) and v>=0 for v in crop) or min(crop[2:])<8:
                raise ValueError('头像裁取范围须为 x、y、宽、高 四个非负整数，宽高至少 8 像素')
            box=' data-box="'+','.join(map(str,crop))+'"'
            avatar=avatar['file']
        body=f'<img src="{local_photo(avatar,base)}"{box}>'
    else:
        # A monogram never purports to be an original profile picture.
        body='<svg viewBox="0 0 60 60"><circle cx="15" cy="53" r="27" fill="white" opacity=".2"/><circle cx="42" cy="9" r="17" fill="white" opacity=".23"/><text x="30" y="40" text-anchor="middle" font-size="27" font-weight="600" fill="currentColor">'+h(label[0])+'</text></svg>'
    return '<span class="face '+('a' if n==0 else 'b')+'">'+body+'</span>'

def artwork(scene,base,img=None):
    if img:
        return f'<div class="art"><img src="{local_photo(img,base)}"></div>'
    if scene=='none':
        return ''
    if scene not in SCENES:
        raise ValueError('未知插画，请选 '+', '.join(SCENES))
    # All geometry is original; the same scenes use the active palette.
    stars=''.join(f'<circle cx="{(27+i*331)%540}" cy="{65+(i*89)%275}" r="{.55+(i%3)*.4}" fill="var(--accent)" opacity=".68"/>' for i in range(39))
    swoop=''.join(f'<path d="M-15 {444+i*9} Q142 {278+i*8} 295 {411+i*3} T561 {316+i*15}" fill="none" stroke="var(--accent)" opacity="{.58-i*.038}"/>' for i in range(14))
    sun='<circle cx="363" cy="307" r="112" fill="var(--sun)" opacity=".11"/><circle cx="363" cy="307" r="86" fill="var(--sun)" opacity=".25"/><circle cx="363" cy="307" r="68" fill="url(#orb)"/>'
    out=[stars]
    if scene=='ridge':
        out.extend([sun,'<path fill="var(--cool)" opacity=".56" d="M0 330L90 300L115 309L146 274L205 315L254 295L299 331L365 310L407 276L470 298L540 255V540H0Z"/>',
        '<path fill="var(--water)" opacity=".84" d="M0 263L53 300L125 321L170 357L227 342L283 362L324 354L367 380L453 332L540 316V540H0Z"/>',
        '<path fill="var(--ink)" d="M0 321C76 329 147 409 241 395S368 438 540 355V540H0Z"/>',
        '<path d="M0 321C76 329 147 409 241 395S368 438 540 355" stroke="var(--sun)" opacity=".7" fill="none"/>',
        '<path d="M356 394C244 414 457 427 307 440S163 492 307 540H91C16 475 173 441 271 437S234 409 356 394Z" fill="url(#stream)"/>'])
        for i in range(23):
            out.append(f'<path d="M{9+21*i} {445+(i*41)%58}h{4+(i%4)*5}" stroke="var(--cool)" opacity=".35"/>')
        out.append('<path d="M136 242q9 -3 18 4q4 -10 15 -13M191 219q7 -1 11 4q3 -7 9 -7" fill="none" stroke="var(--accent)" stroke-width="2"/>')
    elif scene=='disc':
        out.append('<circle cx="308" cy="486" r="280" fill="var(--sun)"/><circle cx="308" cy="486" r="265" fill="var(--ink)"/>')
        for i in range(38):
            out.append(f'<circle cx="308" cy="486" r="{106+i*4}" fill="none" stroke="var(--cool)" opacity="{.12+(i%5)*.068}" stroke-width="{1+(i%2)*.6}"/>')
        out.append('<path d="M308 486L62 391A265 265 0 0 1 164 264Z M308 486L500 310A260 260 0 0 1 566 480Z" fill="var(--paper)" opacity=".1"/><circle cx="308" cy="486" r="100" fill="var(--sun)"/><circle cx="308" cy="486" r="89" fill="none" stroke="var(--ink)"/><circle cx="308" cy="486" r="13" fill="var(--ink)"/><path d="M70 152v88l166 124" fill="none" stroke="var(--cool)" stroke-width="12"/><circle cx="70" cy="152" r="21" fill="var(--accent)"/><rect x="204" y="337" width="63" height="36" rx="6" transform="rotate(37 204 337)" fill="var(--paper)"/>')
    elif scene=='flight':
        out.extend([swoop,'<path d="M-10 360 C150 332 248 196 135 210 S85 470 335 265" fill="none" stroke="var(--accent)" stroke-width="2" stroke-dasharray="9 10"/>',
        '<g transform="translate(267 142) rotate(-8 100 90)"><path d="M0 90L230 0 120 169 71 106Z" fill="var(--sun)"/><path d="M71 106L230 0 81 121 62 156Z" fill="var(--spice)"/><path d="M62 156L81 121 96 142Z" fill="var(--cool)"/><path d="M0 90L230 0 71 106Z" fill="#fff8e6"/></g>'])
    else:
        out.append(sun)
        for i in range(17):
            x=i*33
            y=254+((i*77)%131)
            out.append(f'<rect x="{x}" y="{y}" width="35" height="340" fill="var(--water)"/>')
            for j in range(8):
                if (i+j)%3:
                    out.append(f'<path d="M{x+7} {y+10+j*12}h5m6 0h5" stroke="var(--cool)" stroke-width="5" opacity=".65"/>')
        out.append('<path d="M0 381H88V344H135V396H180V354H240V410H300V359H370V325H391V378H467V328H540V540H0Z" fill="var(--ink)"/>')
        out.append(swoop)
    return f'''<div class="art {scene}"><svg viewBox="0 0 540 540" preserveAspectRatio="xMidYMax slice" xmlns="http://www.w3.org/2000/svg"><defs>
    <linearGradient id="orb" x2="0" y2="1"><stop stop-color="#fff4ca"/><stop offset="1" stop-color="var(--sun)"/></linearGradient>
    <linearGradient id="stream" x2=".4" y2="1"><stop stop-color="var(--sun)"/><stop offset="1" stop-color="var(--water)"/></linearGradient>
    </defs>'''+''.join(out)+'</svg></div>'

def tape(label,right=''):
    return f'<header><span>{h(label)}</span><span>{h(right)}</span></header>'

def panel(cls,html,art=''):
    return f'<section class="{cls}">{art}<div class="copy">{html}</div></section>'

def split_bar(values,labels,faces):
    vals=sum(values)
    if not vals:return ''
    sides=[]
    for j in [1,0]:
        tag=[faces[j],f'<i>{h(labels[j])}</i>']
        parts=''.join(tag if j==1 else tag[::-1])
        sides.append(f'<div><div class="tag">{parts}</div><span class="n">{values[j]:,}</span></div>')
    return '<div class="row duo">'+''.join(sides)+'</div><div class="rail">'+''.join(f'<div style="flex:{i}"></div>' for i in values[::-1])+'</div>'

def calendar_grid(stat):
    start=date.fromisoformat(stat['start'])
    end=date.fromisoformat(stat['end'])
    y=start.year
    out=['<div class="heat">']
    peak=max(stat['daily'].values())
    thresholds=sorted(set([1,max(2,math.ceil(peak*.2)),max(3,math.ceil(peak*.55))]))
    for mo in range(1,13):
        month=f'{y}-{mo:02}'
        val=stat['months'].get(month,0)
        out.append(f'<div><label>{mo:02} 月<b>{val:,}</b></label><div class="month">')
        shift,total=calendar.monthrange(y,mo)
        for n in range(42):
            day=n-shift+1
            if not 1<=day<=total:
                out.append('<i style="visibility:hidden"></i>')
            else:
                dt=date(y,mo,day)
                k=stat['daily'].get(dt.isoformat(),0)
                opacity=[.11,.4,.7,1][sum(k>=t for t in thresholds)]
                out.append(f'<i style="opacity:{opacity}"></i>')
        out.append('</div></div>')
    out.append('</div><div class="legend"><span>每格一天</span><span>少　'+''.join(f'<i style="opacity:{v}"></i>' for v in [.11,.4,.7,1])+' 多</span></div>')
    return ''.join(out)

def radial(hist,pk):
    def xy(i,r):return 226+math.sin(i*math.pi/12)*r,209-math.cos(i*math.pi/12)*r
    v=['<svg class="clock" viewBox="0 0 452 418">']
    for rad in (93,127,169):
        v.append(f'<circle cx="226" cy="209" r="{rad}" stroke="var(--minor)" opacity=".5" fill="none" stroke-dasharray="1 6"/>')
    for i,count in enumerate(hist):
        a,b=xy(i,96);c,d=xy(i,96+73*count/max(hist));x,y=xy(i,195)
        if count:
            clr='var(--accent)' if count==max(hist) else 'var(--minor)'
            v.append(f'<path d="M{a} {b}L{c} {d}" stroke="{clr}" stroke-width="12" stroke-linecap="round"/>')
        if i%3==0:
            v.append(f'<text x="{x}" y="{y+6}" text-anchor="middle" fill="var(--sub)" font-size="16">{i:02}</text>')
    return ''.join(v)+f'<text x="226" y="217" font-family="Georgia,serif" font-size="52" text-anchor="middle" fill="var(--accent)">{pk:02}:00</text><text x="226" y="251" text-anchor="middle" font-size="16" fill="var(--sub)">至 {(pk+1)%24:02}:00</text></svg>'

def charts(stat,labels,faces):
    r=stat
    span=r['start'].replace('-','.')+' — '+r['end'].replace('-','.')
    sw=''.join(f'<path d="M-10 {70+9*k} C111 {230-k*5},183 {4+9*k},304 {98-k*5} S445 {160-11*k},559 {39+11*k}" fill="none" stroke="var(--accent)" opacity="{1-.1*k}" stroke-width="1.35"/>' for k in range(8))
    n=r['total']
    yield panel('intro',tape('来来回回',span)+f'<h2>聊天框里，<br>一共留下了</h2><div class="n total" style="font-size:{min(108,640//len(format(n,",")))}px">{n:,} <small>条消息</small></div><svg viewBox="0 0 540 180" class="spark">{sw}</svg>'+split_bar(r['by_person'],labels,faces)+f'<div class="note"><h3>有消息的日子，<strong>{r["days"]:,} 天</strong></h3><p>其中有 {r["mutual"]:,} 天，双方都发过消息。</p></div>')
    if r['start'][:4]==r['end'][:4]:
        peak=date.fromisoformat(r['peak_day'])
        yield panel('light grid',tape('消息日历',r['start'][:4])+f'<h2>{peak.month} 月 {peak.day} 日，<strong>{r["peak_count"]:,} 条</strong></h2><p>这一天的消息量排在第一。</p>'+calendar_grid(r)+f'<div class="note"><h3>最长连续 <strong>{r["streak"]} 天</strong> 都有消息</h3><p>{r["streak_start"].replace("-",".")} — {r["streak_end"].replace("-",".")}</p></div>')
    else:
        yield None
    pk=r['peak_hour']
    yield panel('hours',tape('一天里的我们')+'<h2>最热闹的一个小时</h2><p>把有记录的日子，叠在同一只钟上。</p>'+radial(r['hours'],pk)+f'<div class="center"><h3>这个时段共 <strong>{r["hours"][pk]:,} 条消息</strong></h3><p>占全部消息的 {100*r["hours"][pk]/r["total"]:.1f}%</p></div>')
    yield panel('light starts',tape('谁先开口')+'<h2>每天的第一句，<br>还有最后一句。</h2>'+''.join(f'<div class="group"><p>{title}</p>'+split_bar(r[k],labels,faces)+'</div>' for k,title in [('first','最先发消息的天数'),('last','最后发消息的天数')])+f'<div class="note"><p>按有记录的 {r["days"]:,} 个自然日统计。</p></div>')

def pages(plan,rows,stats,base):
    labels=plan['labels']
    if len(labels)!=2 or any(not isinstance(v,str) or not 1<=len(v)<=8 for v in labels):
        raise ValueError('labels 须为两个 1 至 8 字的展示名')
    av=plan.get('avatars',[None,None])
    if len(av)!=2:raise ValueError('需分别指定本人和对方的头像，允许 null')
    faces=[face(i,v,av[i],base) for i,v in enumerate(labels)]
    config=plan['cover']
    year=str(config['mark'])
    tt=str(config['title'])
    m='n' if re.fullmatch(r'[0-9]{4}',year) else 'n words'
    art=artwork(config.get('scene','ridge'),base,config.get('image'))
    page=panel('cover',tape(config['kicker'])+f'<div class="{m}">{h(year)}</div><h1 class="{"long" if len(tt)>13 else ""}">{h(tt)}</h1>',art)
    result=[page]
    if stats and plan.get('charts',True):
        kinds=['summary','calendar','hours','opening']
        seq=plan.get('charts',True)
        if seq is True:seq=kinds
        if not isinstance(seq,list) or len(set(seq))!=len(seq) or any(k not in kinds for k in seq):
            raise ValueError('charts 应为布尔值或 summary、calendar、hours、opening 组成的不重复列表')
        allpages=dict(zip(kinds,charts(stats,labels,faces)))
        result.extend(allpages[k] for k in seq if allpages[k])
    byid={r.ref:r for r in rows}
    order={r.ref:n for n,r in enumerate(rows)}
    used=set()
    for i,story in enumerate(plan.get('stories',[]),1):
        ids=story['ids']
        if not 1<=len(ids)<=6 or any(type(k)!=int or k not in byid for k in ids):
            raise ValueError(f'片段 {i} 请使用 1 到 6 个筛选范围内的原始行号')
        if any(order[x]>=order[y] for x,y in zip(ids,ids[1:])) or used.intersection(ids):
            raise ValueError(f'片段 {i} 消息重复或次序与来源不符')
        used.update(ids)
        selected=[byid[n] for n in ids]
        days={r.time.date() for r in selected if r.time}
        single=len(days)==1 and all(r.time for r in selected)
        show=next(iter(days)) if single else None
        date_tag=(f'{show.year} 年 ' if show and str(show.year)!=year else '')+(f'{show.month} 月 {show.day} 日' if show else '')
        name=story.get('tag','')
        content=tape(date_tag or name or '聊天片段',name if date_tag else '')
        if story.get('title'):content+=f'<h2>{h(story["title"])}</h2>'
        content+='<div class="dialogue">'
        prev=None
        for r in selected:
            if not r.istext or (SENSITIVE.search(r.text) and r.ref not in plan.get('reviewed_ids',[])):
                raise ValueError(f'第 {r.ref} 行非文字或有潜在敏感信息，请换句或按说明核实')
            if r.time:
                stamp=r.time.strftime('%H:%M') if single else r.time.strftime('%Y.%m.%d　%H:%M')
                if prev!=stamp:content+=f'<div class="stamp">{stamp}</div>'
                prev=stamp
            else:prev=None
            content+=f'<div class="msg {"mine" if r.side==0 else "other"}">{faces[r.side]}<div class="balloon">{h(r.text)}</div></div>'
        light=' light' if story.get('light',i%2==1) else ''
        art=artwork(story.get('scene',SCENES[(i-1)%4]),base,story.get('image'))
        result.append(panel('story'+light,content+'</div>',art))
    end=plan.get('ending')
    if end:
        body=tape(end.get('tag','尾声'))
        if end.get('title'):body+=f'<h2>{h(end["title"])}</h2>'
        if end.get('body'):body+='<p class="serif">'+h(end['body'])+'</p>'
        if end.get('line'):body+='<p class="final">'+h(end['line'])+'</p>'
        result.append(panel('end light',body,artwork(end.get('scene','none'),base,end.get('image'))))
    if not used and len(result)==1:
        raise ValueError('请选择至少一段已核实的文字消息')
    return result
