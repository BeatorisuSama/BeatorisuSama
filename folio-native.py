"""Export the public Pages profile design as images that GitHub README can display."""
import argparse, base64, json, os, re, tempfile, unicodedata, xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

NS='http://www.w3.org/2000/svg'
ET.register_namespace('',NS)
Q='{'+NS+'}'
PREFIX='data:image/svg+xml;base64,'
STAT_FIELDS=('publicContributions','moduleCommits','moduleStars','moduleForks')
REPOS={'BeatorisuSama/BeatorisuSama':'个人主页','BeatorisuSama/Beatrice-Surge-Modules':'模块库'}

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.items={}; self.sources=[]
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=='source' and a.get('srcset','').startswith(PREFIX):
            self.sources.append((a.get('media',''),a['srcset']))
        if tag=='img':
            k=a.get('class')
            if k in ('hero-art','calendar','end-art'):
                self.items[k]=(a.get('src',''),self.sources.copy())
            self.sources.clear()

def svg(data):
    if not data.startswith(PREFIX):raise ValueError('Unexpected template source')
    e=ET.fromstring(base64.b64decode(data[len(PREFIX):],validate=True))
    if e.tag!=Q+'svg':raise ValueError('Unexpected template format')
    for node in e.iter():
        if node.tag.split('}')[-1] in ('script','foreignObject'):raise ValueError('Active content in art')
        for an,val in node.attrib.items():
            name=an.split('}')[-1]
            if name.lower().startswith('on') or (name=='href' and not val.startswith('#')):
                raise ValueError('External content in art')
    return e

def add(e,tag,attributes=None,text=None):
    n=ET.SubElement(e,Q+tag,{k:str(v) for k,v in (attributes or {}).items()});n.text=text;return n

def dates_input(d):
    if not isinstance(d,list) or len(d)!=365:raise ValueError('Expected exactly 365 days')
    start=date.fromisoformat(d[0]['date'])
    out=[]
    for i,r in enumerate(d):
        day=start+timedelta(days=i)
        if r['date']!=day.isoformat() or type(r['level']) is not int or not 0<=r['level']<=4 or type(r['count']) is not int or r['count']<0 or ((r['level']==0)!=(r['count']==0)):
            raise ValueError('Invalid public calendar record')
        out.append((day,r['level'],r['count']))
    return out

def calendar(e,days):
    small=e.get('viewBox')=='0 0 328 305'
    layer_idx=None
    for i,n in enumerate(list(e)):
        tag=n.tag.split('}')[-1]; c=n.get('class',''); y=n.get('y','')
        is_label=tag=='text' and ((small and c=='ml' and y in ('62','79','169','186')) or (not small and c=='day' and y in ('95','213')))
        is_old_cell=tag=='rect' and ('data-count' in n.attrib or n.get('filter')=='url(#bloom)')
        if layer_idx is None and is_old_cell and 'data-count' in n.attrib:layer_idx=list(e).index(n)
        if is_label or is_old_cell or (not small and tag=='g' and c=='numeric'):e.remove(n)
    if layer_idx is None:raise ValueError('Missing original day layer')
    layer=ET.Element(Q+'g',{'data-generated-calendar':'true'});e.insert(layer_idx,layer)
    base=days[0][0]-timedelta(days=(days[0][0].weekday()+1)%7)
    pos=[(d,l,c,(d-base).days//7,(d.weekday()+1)%7) for d,l,c in days]
    end=pos[-1][3]+1;split=end//2
    metrics=[(25,87,10.35,10.2,8.25,1.64,62,79,285,305),(25,194,10.35,10.2,8.25,1.64,169,186,285,305)] if small else [(125,106,17.10,10.6,8.4,1.6,75,95,564,580),(42,224,19.60,14.6,12.7,2.4,193,213,550,580)]
    for index,((left,right),(x,y,dx,dy,size,r,dy1,dy2,maxx,endx)) in enumerate(zip(((0,split),(split,end)),metrics)):
        rows=[row for row in pos if left<=row[3]<right]
        fmt=lambda d:d.strftime('%m.%d')
        cl='ml' if small else 'day'
        add(layer,'text',{'x':endx,'y':dy1,'class':cl,'text-anchor':'end'},fmt(rows[0][0])+' – '+fmt(rows[-1][0]))
        previous=-100
        shapes=[]
        for d,l,c,column,weekday in rows:
            xx=round(x+(column-left)*dx,2);yy=round(y+weekday*dy,2)
            if d.day==1 and xx<=maxx and xx-previous>=(36 if small else 53):
                add(layer,'text',{'x':xx,'y':dy2,'class':cl},str(d.month)+'月');previous=xx
            a={'x':xx,'y':yy,'width':size,'height':size,'rx':r,'class':'l'+str(l)}
            if not small and index and l:add(layer,'rect',dict(a,opacity='.20',filter='url(#bloom)'))
            if not small and not index:a['opacity']='.67'
            shapes.append((d,c,a))
        for d,c,a in shapes:
            n=add(layer,'rect',dict(a,**{'data-count':c}));add(n,'title',text=d.isoformat())
    return e

def rows(e,stats,latest,fonts):
    add(e,'title',text='GitHub 公开日历与模块库数据')
    add(e,'style',text=fonts+'''text{font-family:KalamInk,WenInk,RecentInk,UpdateInk,sans-serif}.panel{fill:#fff9fc;stroke:#d9c9da}.head{fill:#68476e;font-size:23px;font-weight:bold}.body{fill:#382c3d;font-size:17px}.value{fill:#86471c;font-size:19px;font-weight:bold}.minor{fill:#614d64;font-size:15px}.divider{stroke:#d9c9da}@media(prefers-color-scheme:dark){.panel{fill:#171725;stroke:#463851}.head{fill:#f8bbd0}.body{fill:#f2e3f0}.value{fill:#ffe29a}.minor{fill:#ceb8d0}.divider{stroke:#463851}}''')
    add(e,'rect',{'x':1,'y':1,'width':558,'height':int(e.get('height'))-2,'rx':17,'class':'panel'})
    return e

def card(height):
    return ET.Element(Q+'svg',{'width':'560','height':str(height),'viewBox':'0 0 560 '+str(height),'role':'img'})

def cn_date(s):
    return datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(timezone(timedelta(hours=8))).date().isoformat()

def write(e):
    return ET.tostring(e,encoding='utf-8',xml_declaration=True)+b'\n'

def export(html_path,json_path,out):
    raw=html_path.read_text();p=Page();p.feed(raw)
    original=json.loads(json_path.read_bytes());days=dates_input(original['days']);stats=original['stats'];latest=original['latest']
    if any(type(stats[k]) is not int or stats[k]<0 for k in STAT_FIELDS) or sum(c for _,_,c in days)!=stats['publicContributions']:
        raise ValueError('Invalid stats')
    if latest['repo'] not in REPOS or not re.fullmatch(r'[a-f0-9]{40}',latest['sha']) or not isinstance(latest['title'],str):
        raise ValueError('Invalid public commit')
    for k,v in [('updatedAt',original['updatedAt']),('statsUpdatedAt',original.get('statsUpdatedAt',original['updatedAt'])),('latest.when',latest['when'])]:
        if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z',v):raise ValueError('Invalid '+k)
        datetime.fromisoformat(v.replace('Z','+00:00'))
    assets={}
    for cl,f in [('hero-art','header'),('end-art','footer')]:
        value,src=p.items[cl]
        assets[f+'.svg']=svg(value)
        stable=[u for media,u in src if 'prefers-reduced-motion' in media]
        if stable:assets[f+'-still.svg']=svg(stable[-1])
    value,src=p.items['calendar']
    mobile=next((u for med,u in src if 'max-width' in med and 'reduced-motion' not in med),None)
    mobile_still=next((u for med,u in src if 'max-width' in med and 'reduced-motion' in med),None)
    assets['calendar.svg']=calendar(svg(mobile),days)
    assets['calendar-still.svg']=calendar(svg(mobile_still),days)
    fonts=''.join(dict.fromkeys(re.findall(r'@font-face\{font-family:(?:WenInk|KalamInk|RecentInk|UpdateInk);[^}]*\}',raw)))
    if not fonts:raise ValueError('Missing profile fonts')
    e=rows(card(225),stats,latest,fonts)
    add(e,'text',{'x':22,'y':32,'class':'head'},'GitHub 公开数据')
    for i,l in enumerate(('近一年日历贡献','模块库主分支提交','模块库获星','模块库分叉')):
        y=62+37*i
        add(e,'text',{'x':22,'y':y,'class':'body'},l)
        add(e,'text',{'x':538,'y':y,'class':'value','text-anchor':'end'},str(stats[STAT_FIELDS[i]]))
        if i!=3:add(e,'line',{'x1':22,'x2':538,'y1':y+12,'y2':y+12,'class':'divider'})
    add(e,'text',{'x':22,'y':205,'class':'minor'},'核对日期 · '+cn_date(original.get('statsUpdatedAt',original['updatedAt'])))
    assets['stats.svg']=e
    title=' '.join(latest['title'].split())
    title=''.join(c for c in title if unicodedata.category(c) not in ('Cc','Cf','Cs'))
    def span(s):return sum(2 if unicodedata.east_asian_width(c) in ('F','W','A') else 1 for c in s)
    lines=['']
    for c in title:
        if span(lines[-1]+c)>49:
            if len(lines)==2:
                lines[-1]=lines[-1][:-1]+'…';break
            lines.append('')
        lines[-1]+=c
    e=rows(card(132),stats,latest,fonts)
    e.find(Q+'title').text='最新公开更新'
    add(e,'text',{'x':22,'y':31,'class':'head'},'最近更新')
    add(e,'text',{'x':22,'y':55,'class':'minor'},REPOS[latest['repo']]+' · '+cn_date(latest['when']))
    for i,l in enumerate(lines):add(e,'text',{'x':22,'y':84+25*i,'class':'body'},l)
    assets['recent.svg']=e
    result={name:write(e) for name,e in assets.items()}
    for value in result.values():ET.fromstring(value)
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as td:
        for name,value in result.items(): (Path(td)/name).write_bytes(value)
        for name in result:os.replace(Path(td)/name,out/name)
    return sorted(result)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('html',type=Path)
    parser.add_argument('json',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    print('Verified '+', '.join(export(args.html,args.json,args.out)))
