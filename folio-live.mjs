const repositories = new Map([
  ['BeatorisuSama/BeatorisuSama', '个人主页'],
  ['BeatorisuSama/Beatrice-Surge-Modules', '模块库'],
]);
const fields = ['publicContributions','moduleCommits','moduleStars','moduleForks'];
const sourceQueries = new Map([
  ['BeatorisuSama/BeatorisuSama','sha=main&path=README.md&per_page=1'],
  ['BeatorisuSama/Beatrice-Surge-Modules','sha=main&per_page=1'],
]);
const knownTitles = new Map([
  ['f353d72692c9c929ef47af384d9cf80aa87b8a23','更新主页的来访印记和页脚寄语'],
  ['8caaf7014ccc09dc0611f7deb72128e827e4bb4f','B 站扫码登录改为手动触发'],
]);
const LATEST_KEY = 'BeatorisuSama:public-profile-latest:v1';
const CACHE_KEY = 'BeatorisuSama:public-profile-pages:v1';
const DAY = 86400000;
const number = x => Number.isSafeInteger(x) && x >= 0;
const instant = x => {
  if (typeof x !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$/.test(x)) return NaN;
  const t = Date.parse(x);
  return Number.isFinite(t) && new Date(t).toISOString().slice(0,10) === x.slice(0,10) ? t : NaN;
};
function validLatest(d) {
  if (!d || !repositories.has(d.repo) || !/^[a-f0-9]{40}$/.test(d.sha) ||
      !Number.isFinite(instant(d.when)) || typeof d.title !== 'string') return null;
  const title = d.title.replace(/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g, ' ').trim();
  if (!title || title.length > 250) return null;
  return {repo:d.repo, sha:d.sha, when:d.when, title};
}
function validDays(d) {
  if (!Array.isArray(d) || ![365,366].includes(d.length)) return null;
  let previous;
  const days = [];
  for (const row of d) {
    if (!row || !number(row.count) || !Number.isInteger(row.level) || row.level < 0 || row.level > 4 ||
        (row.count === 0) !== (row.level === 0) || typeof row.date !== 'string') return null;
    const t = instant(row.date + 'T00:00:00Z');
    if (!Number.isFinite(t) || (previous != null && t - previous !== DAY)) return null;
    days.push({date:row.date,level:row.level,count:row.count});
    previous = t;
  }
  return days;
}
export function normalize(d,{seed=false}={}) {
  const t = instant(d?.updatedAt);
  const statsUpdatedAt = d?.statsUpdatedAt ?? d?.updatedAt;
  if (!Number.isFinite(instant(statsUpdatedAt)) || instant(statsUpdatedAt) > t) return null;
  if (!Number.isFinite(t) || !d?.stats || !fields.every(k => number(d.stats[k]))) return null;
  const stats = Object.fromEntries(fields.map(k=>[k,d.stats[k]]));
  const days = seed ? null : validDays(d.days);
  if (!seed && (!days || days.reduce((sum,x)=>sum+x.count,0)!==stats.publicContributions)) return null;
  const latest = validLatest(d.latest);
  if (!seed && instant(latest?.when) > t + 1000) return null;
  return {updatedAt:d.updatedAt,statsUpdatedAt,stats,days,latest};
}
export const newer = (a,b) => !!a && (!b || instant(a.updatedAt) > instant(b.updatedAt));
const formatTime = when => new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'})
  .formatToParts(new Date(when)).filter(p=>p.type!=='literal').map(p=>p.value).join('.');
function updateStats(d) {
  for (const element of document.querySelectorAll('[data-profile-stat]')) {
    const value = d.stats[element.dataset.profileStat];
    if (number(value)) element.textContent = String(value);
  }
  const badge = document.querySelector('[data-profile-star]');
  if (badge) badge.textContent = String(d.stats.moduleStars);
  const status = document.querySelector('[data-profile-date]');
  if (status) status.textContent = 'GitHub 公开数据 · ' + formatTime(d.statsUpdatedAt);
}
function updateLatest(d) {
  const root = document.querySelector('.recent-update');
  if (!root || !d) return;
  const time = root.querySelector('time');
  // Stats/cache freshness and activity chronology are separate clocks. Never show an older commit over a newer one.
  if (!time || instant(d.when) <= instant(time.dateTime)) return;
  time.dateTime=d.when;
  time.textContent=formatTime(d.when);
  root.querySelector('.recent-group').textContent=repositories.get(d.repo);
  root.querySelector('.recent-title').textContent=d.title;
  root.querySelector('.recent-source').href='https://github.com/'+d.repo+'/commit/'+d.sha;
}
function readCache() {
  try { return normalize(JSON.parse(localStorage.getItem(CACHE_KEY))); } catch (_) { return null; }
}
function writeCache(d) {
  try { localStorage.setItem(CACHE_KEY,JSON.stringify(d)); } catch (_) {}
}
async function officialLatest(repo,query,signal) {
  const response=await fetch('https://api.github.com/repos/'+repo+'/commits?'+query,{
    credentials:'omit',referrerPolicy:'no-referrer',cache:'no-store',redirect:'error',signal
  });
  if (!response.ok) throw Error('Official source unavailable');
  const rows=await response.json();
  const row=Array.isArray(rows)&&rows[0];
  const title=knownTitles.get(row?.sha)|| (typeof row?.commit?.message==='string'?
      row.commit.message.split(/\r?\n/).find(t=>t.trim()) : '');
  const chars=Array.from((title||'公开内容更新').trim());
  const d=validLatest({repo,sha:row?.sha,when:row?.commit?.committer?.date,
    title:chars.length>86?chars.slice(0,85).join('')+'…':chars.join('')});
  if (!d || instant(d.when)>Date.now()+300000) throw Error('Invalid official commit');
  return d;
}
function latestCache() {
  try{return validLatest(JSON.parse(localStorage.getItem(LATEST_KEY)));}catch(_){return null;}
}
function saveLatest(d) {
  try{if(d)localStorage.setItem(LATEST_KEY,JSON.stringify(d));}catch(_){}
}
async function run() {
  try {
    const seed = normalize(JSON.parse(document.querySelector('#profile-seed').textContent),{seed:true});
    if (!seed || !['http:','https:'].includes(location.protocol)) return;
    let current = seed;
    let newestLatest = seed.latest;
    let chartSequence = 0;
    let verifiedPair = null;
    let busy = false;
    const recentStatus = document.querySelector('.recent-check');
    function showRecent() {
      updateLatest(newestLatest);
      if (!recentStatus) return;
      const isConfirmed = verifiedPair && newestLatest && verifiedPair.repo===newestLatest.repo &&
        verifiedPair.sha===newestLatest.sha && instant(verifiedPair.when)===instant(newestLatest.when);
      recentStatus.textContent=isConfirmed?'本次已核对':'保留最近已核实记录 · 未能实时核对';
    }
    function pickLatest(candidate) {
      if (candidate && (!newestLatest || instant(candidate.when)>instant(newestLatest.when))) {
        newestLatest=candidate;
      }
    }
    async function refreshLatest() {
      if (busy) return;
      busy=true;
      verifiedPair=null;
      const aborter=new AbortController();
      const timer=setTimeout(()=>aborter.abort(),4100);
      try {
        const two=await Promise.all([...sourceQueries].map(([repo,query])=>officialLatest(repo,query,aborter.signal)));
        two.sort((a,b)=>instant(b.when)-instant(a.when)||a.repo.localeCompare(b.repo)||a.sha.localeCompare(b.sha));
        verifiedPair=two[0];
        pickLatest(verifiedPair);
        saveLatest(newestLatest);
      } catch (_) { /* Both sources must be validated; retaining the previous record is safer. */ }
      finally {clearTimeout(timer);aborter.abort();busy=false;showRecent();}
    }
    pickLatest(latestCache());
    showRecent();
    function apply(d) {
      if (!newer(d,current)) return;
      current=d;
      pickLatest(d.latest);
      updateStats(d); showRecent();
      const version = ++chartSequence;
      if (d.days) import('./calendar-live.mjs').then(m => {
        if (version === chartSequence) m.updateCalendar(d.days);
      }).catch(()=>{});
    }
    apply(readCache());
    refreshLatest();
    window.addEventListener('pageshow',e=>{if(e.persisted)refreshLatest();});
    const controller = new AbortController();
    const timeout = setTimeout(()=>controller.abort(),3500);
    try {
      const response=await fetch(new URL('./data/profile.json',import.meta.url),{
        cache:'no-store',credentials:'same-origin',signal:controller.signal,redirect:'error'
      });
      if (!response.ok) return;
      const d=normalize(await response.json());
      if (newer(d,current)) {
        apply(d);
        writeCache(d);
        saveLatest(newestLatest);
      }
    } catch (_) { /* Keep the latest validated local snapshot. */ }
    finally { clearTimeout(timeout); }
  } catch (_) { /* HTML remains complete with or without JavaScript. */ }
}
if (typeof document !== 'undefined') run();
