"""Collect only the public GitHub pages used by the profile. No tokens."""
import argparse
import json
import os
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

PROFILE = 'BeatorisuSama/BeatorisuSama'
MODULE = 'BeatorisuSama/Beatrice-Surge-Modules'
API = 'https://api.github.com/repos/'
CAL = 'https://github.com/users/BeatorisuSama/contributions'
MAX_BYTES = 2_000_000
ISO_DATE = re.compile(r'\d{4}-\d\d-\d\d\Z')
UTC_TIME = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z\Z')
SHA = re.compile(r'[0-9a-f]{40}\Z')
COUNT = re.compile(r'(No|[\d,]+) contributions? on .+', re.I)

class Invalid(ValueError):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def fetch(url, html=False):
    allow = url == CAL or url.startswith((API+PROFILE, API+MODULE))
    if not allow:
        raise Invalid('Unexpected upstream URL')
    headers = {'User-Agent': 'Beatorisu-public-profile-collector/1.0', 'Accept-Language':'en-US,en;q=0.9',
               'Accept':'text/html' if html else 'application/vnd.github+json'}
    with build_opener(NoRedirect).open(Request(url, headers=headers), timeout=12) as resp:
        blob = resp.read(MAX_BYTES + 1)
        if len(blob) > MAX_BYTES:
            raise Invalid('Upstream response too large')
        if html:
            if resp.headers.get_content_type() != 'text/html':
                raise Invalid('Unexpected contribution content type')
            return blob.decode('utf-8'), resp.headers
        return json.loads(blob), resp.headers

class CalendarHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.dates, self.tooltips, self.ids = {}, {}, set()
        self.tooltip = None
    def handle_starttag(self, tag, args):
        a = dict(args)
        if tag in ('td', 'rect') and 'data-date' in a and 'data-level' in a:
            d, grade = a['data-date'], a['data-level']
            if not ISO_DATE.fullmatch(d or '') or grade not in list('01234'):
                raise Invalid('Invalid contribution cell')
            d = date.fromisoformat(d)
            ident = a.get('id')
            if d in self.dates or (ident and ident in self.ids):
                raise Invalid('Duplicate contribution cell')
            if ident:
                self.ids.add(ident)
            direct = a.get('data-count')
            self.dates[d] = (int(grade), ident, direct)
        if tag == 'tool-tip' and a.get('for'):
            if self.tooltip is not None:
                raise Invalid('Unexpected nested calendar tooltip')
            self.tooltip = (a['for'], [])
    def handle_endtag(self, tag):
        if self.tooltip is not None and tag == 'tool-tip':
            ident, pieces = self.tooltip
            if ident in self.tooltips:
                raise Invalid('Duplicate calendar tooltip')
            self.tooltips[ident] = ' '.join(''.join(pieces).split())
            self.tooltip = None
    def handle_data(self, frag):
        if self.tooltip is not None:
            self.tooltip[1].append(frag)

def calendar(raw, today):
    p = CalendarHTML()
    p.feed(raw)
    p.close()
    if not 365 <= len(p.dates) <= 372:
        raise Invalid('Incomplete contribution calendar')
    end = max(p.dates)
    if not (today - timedelta(days=1) <= end <= today+timedelta(days=1)):
        raise Invalid('Stale contribution calendar')
    first = end - timedelta(days=364)
    result = []
    for i in range(365):
        d = first + timedelta(days=i)
        if d not in p.dates:
            raise Invalid('Missing contribution day')
        level, ident, direct = p.dates[d]
        tooltip = COUNT.fullmatch(p.tooltips.get(ident, ''))
        value = tooltip[1] if tooltip else None
        if value is not None:
            count = 0 if value.lower() == 'no' else int(value.replace(',',''))
            if direct is not None and (not direct.isdecimal() or int(direct) != count):
                raise Invalid('Contribution tooltip and metadata differ')
        elif direct is not None and direct.isdecimal():
            count = int(direct)
        else:
            raise Invalid('Missing exact contribution count')
        if (level == 0) != (count == 0):
            raise Invalid('Contribution level and count differ')
        result.append({'date':d.isoformat(),'level':level,'count':count})
    return result

def num(x):
    if type(x) is not int or x < 0:
        raise Invalid('Bad repository count')
    return x

def repo_info(get, name):
    d, _ = get(API+name)
    if (not isinstance(d, dict) or d.get('full_name') != name or
            d.get('private') is not False or d.get('visibility') != 'public' or d.get('default_branch') != 'main'):
        raise Invalid('Expected a public GitHub repository on main')
    return d

def commit(raw, name, now):
    if not isinstance(raw, list) or len(raw) != 1 or not isinstance(raw[0], dict):
        raise Invalid('Missing latest public commit')
    row = raw[0]
    sha = row.get('sha')
    info = row.get('commit')
    committer = info.get('committer') if isinstance(info,dict) else None
    when = committer.get('date') if isinstance(committer,dict) else None
    if not isinstance(sha,str) or not SHA.fullmatch(sha) or not isinstance(when,str) or not UTC_TIME.fullmatch(when):
        raise Invalid('Invalid public commit identity')
    if datetime.fromisoformat(when.replace('Z','+00:00')) > now + timedelta(minutes=5):
        raise Invalid('Commit timestamp is in the future')
    title = next((s.strip() for s in str(info.get('message') or '').splitlines() if s.strip()), '')
    title = re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', '', title)
    aliases = {'f353d72692c9c929ef47af384d9cf80aa87b8a23':'更新主页的来访印记和页脚寄语',
               '8caaf7014ccc09dc0611f7deb72128e827e4bb4f':'B 站扫码登录改为手动触发'}
    return dict(repo=name, sha=sha, when=when, title=aliases.get(sha, (title[:85]+'…' if len(title)>86 else title) or '公开内容更新'))

def commit_total(headers):
    links = headers.get('Link','')
    if not links:
        return 1 # the list has already been verified to contain exactly one record
    last = re.findall(r'<([^>]+)>\s*;\s*rel="last"',links)
    if len(last) != 1:
        raise Invalid('Missing official last-page commit count')
    u = urlsplit(last[0])
    q = parse_qs(u.query)
    p = q.get('page',[])
    if (u.scheme != 'https' or u.netloc != 'api.github.com' or
        not u.path.endswith('/commits') or len(p) != 1 or not p[0].isdecimal() or int(p[0]) < 1 or
        q.get('per_page') != ['1']):
        raise Invalid('Unexpected official commit pagination')
    return int(p[0])

def collect(get=fetch, now=None):
    now = now or datetime.now(timezone.utc)
    repo_info(get, PROFILE)
    mod = repo_info(get, MODULE)
    html, _ = get(CAL, html=True)
    days = calendar(html, now.date())
    a, _ = get(API+PROFILE+'/commits?sha=main&path=README.md&per_page=1')
    b, headers = get(API+MODULE+'/commits?sha=main&per_page=1')
    latest = max((commit(a,PROFILE,now), commit(b,MODULE,now)),
                 key=lambda r:(datetime.fromisoformat(r['when'].replace('Z','+00:00')),r['repo'],r['sha']))
    return {'updatedAt':now.isoformat(timespec='seconds').replace('+00:00','Z'),
            'stats':{'publicContributions':sum(r['count'] for r in days), 'moduleCommits':commit_total(headers),
                     'moduleStars':num(mod.get('stargazers_count')), 'moduleForks':num(mod.get('forks_count'))},
            'days':days, 'latest':latest}

def sync(path, get=fetch, now=None):
    data = collect(get, now)
    body = json.dumps(data, ensure_ascii=False, separators=(',',':')) + '\n'
    path.parent.mkdir(parents=True,exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as file:
            temp = Path(file.name)
            file.write(body)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temp,0o644)
        os.replace(temp,path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return data

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=Path('data/profile.json'))
    args = p.parse_args()
    try:
        out=sync(args.output)
        print('Verified {} date cells; GitHub public data refreshed.'.format(len(out['days'])))
    except (OSError,ValueError,TypeError) as exc:
        print('Public profile sync failed ('+type(exc).__name__+'); preserved previous snapshot.',file=sys.stderr)
        sys.exit(1)
