const NS = 'http://www.w3.org/2000/svg';
const DAY=86400000;
const round=x=>Math.round(x*100)/100;
const original=new WeakMap();
function svgNode(doc, name, attrs={}, text) {
  const e=doc.createElementNS(NS,name);
  for (const [k,v] of Object.entries(attrs)) e.setAttribute(k,String(v));
  if (text != null) e.textContent=text;
  return e;
}
const dlabel=row=>row.date.slice(5).replace('-','.');
function isMonthText(node,mobile) {
  if (node.localName!=='text') return false;
  const c=node.getAttribute('class'),y=Number(node.getAttribute('y'));
  return mobile ? c==='ml' && [62,79,169,186].includes(y) : c==='day' && [95,213].includes(y);
}
function variant(encoded, days) {
  const prefix='data:image/svg+xml;base64,';
  if (!encoded.startsWith(prefix)) throw Error('Invalid calendar template');
  const bytes = Uint8Array.from(atob(encoded.slice(prefix.length)),c=>c.charCodeAt(0));
  const doc=new DOMParser().parseFromString(new TextDecoder().decode(bytes),'image/svg+xml');
  const svg=doc.documentElement;
  if (svg.localName!=='svg') throw Error('Invalid calendar SVG');
  const mobile=svg.getAttribute('viewBox')==='0 0 328 305';
  const children=Array.from(svg.children);
  const first=children.find(n=>n.localName==='rect'&&n.hasAttribute('data-count'));
  if (!first) throw Error('No day coordinates');
  const layer=svgNode(doc,'g',{'data-calendar-dynamic':'true'});
  svg.insertBefore(layer,first);
  for (const n of children) {
    if ((n.localName==='rect'&&(n.hasAttribute('data-count')||n.getAttribute('filter')==='url(#bloom)')) ||
        (!mobile && n.localName==='g' && n.getAttribute('class')==='numeric') ||
        isMonthText(n,mobile)) n.remove();
  }
  const start=Date.parse(days[0].date+'T00:00:00Z');
  const base=start-new Date(start).getUTCDay()*DAY;
  const withPos=days.map(row=>{
    const t=Date.parse(row.date+'T00:00:00Z');
    return {...row,col:Math.floor((t-base)/(DAY*7)),weekDay:new Date(t).getUTCDay()};
  });
  const count=withPos.at(-1).col+1, split=Math.floor(count/2);
  const upper=mobile?{x:25,y:87,dX:10.35,dY:10.2,size:8.25,r:1.64,dateY:62,monthY:79,maxX:285,right:305}
                    :{x:125,y:106,dX:17.10,dY:10.6,size:8.4,r:1.6,dateY:75,monthY:95,maxX:564,right:580};
  const lower=mobile?{x:25,y:194,dX:10.35,dY:10.2,size:8.25,r:1.64,dateY:169,monthY:186,maxX:285,right:305}
                    :{x:42,y:224,dX:19.60,dY:14.6,size:12.7,r:2.4,dateY:193,monthY:213,maxX:550,right:580};
  for (const [startCol,before,layout,isUpper] of [[0,split,upper,true],[split,count,lower,false]]) {
    const rows=withPos.filter(d=>d.col>=startCol&&d.col<before);
    if (!rows.length) throw Error('Empty calendar volume');
    const lc=mobile?'ml':'day';
    layer.append(svgNode(doc,'text',{x:layout.right,y:layout.dateY,class:lc,'text-anchor':'end'},dlabel(rows[0])+' – '+dlabel(rows.at(-1))));
    const lights=[], cells=[];
    let lastLabel=-100;
    for (const d of rows) {
      const x=round(layout.x+(d.col-startCol)*layout.dX),y=round(layout.y+d.weekDay*layout.dY);
      if (d.date.endsWith('-01') && x-lastLabel >= (mobile?36:53) && x<=layout.maxX) {
        layer.append(svgNode(doc,'text',{x,y:layout.monthY,class:lc},Number(d.date.slice(5,7))+'月'));
        lastLabel=x;
      }
      const attrs={x,y,width:layout.size,height:layout.size,rx:layout.r,class:'l'+d.level};
      if (!mobile&&!isUpper&&d.level>0) lights.push(svgNode(doc,'rect',{...attrs,opacity:'.20',filter:'url(#bloom)'}));
      const rect=svgNode(doc,'rect',{...attrs,...(!mobile&&isUpper?{opacity:'.67'}:{}),'data-count':d.count});
      rect.append(svgNode(doc,'title',{},d.date));
      cells.push(rect);
    }
    layer.append(...lights,...cells);
  }
  const text=new XMLSerializer().serializeToString(svg);
  const arr=new TextEncoder().encode(text);
  let binary='';
  for(let i=0;i<arr.length;i+=8192) binary+=String.fromCharCode(...arr.subarray(i,i+8192));
  return prefix+btoa(binary);
}
export function updateCalendar(days) {
  const items=Array.from(document.querySelectorAll('.calendar-link picture source,.calendar-link picture img'));
  if (!items.length || !Array.isArray(days)) return false;
  // Stage all four renditions before updating any attributes.
  let updates;
  try {
    updates=items.map(el=>{
      const attr=el.localName==='source'?'srcset':'src';
      if(!original.has(el)) original.set(el,el.getAttribute(attr));
      return [el,attr,variant(original.get(el),days)];
    });
  } catch (_) { return false; }
  for (const [el,attr,value] of updates) el.setAttribute(attr,value);
  return true;
}
