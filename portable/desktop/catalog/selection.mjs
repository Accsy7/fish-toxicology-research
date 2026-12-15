import {searchableText} from './browsing.mjs';
export function casNumber(row){return row.cas||String(row.aliases||'').split(';').map(s=>s.trim()).find(s=>/^\d{2,7}-\d{2}-\d$/.test(s))||'';}
export function displayName(row){
 const raw=String(row.label||row.name_zh||row.preferred_name||row.name_en||row.id||'未命名对象');
 if(row.name_zh)return row.name_zh;
 if(raw.length<=54)return raw;
 const cas=casNumber(row);return cas?'CAS '+cas:raw.slice(0,42)+'…';
}
export function matchingOptions(rows,query){const q=query.trim().toLocaleLowerCase();return rows.filter(r=>!q||searchableText(r).includes(q));}
export function addMatching(selected,rows){return [...new Set([...selected,...rows.map(r=>r.id)])];}
export function removeMatching(selected,rows){const ids=new Set(rows.map(r=>r.id));return selected.filter(id=>!ids.has(id));}
export function familyMemberships(nodes,edges){const byId=new Map(nodes.map(n=>[n.id,n])),out=new Map();for(const e of edges){if(e.basis==='classification'&&byId.get(e.source)?.kind==='family'&&byId.get(e.target)?.kind==='chemical'){if(!out.has(e.target))out.set(e.target,new Set());out.get(e.target).add(e.source);}}for(const n of nodes.filter(n=>n.kind==='chemical'))if(!out.has(n.id))out.set(n.id,new Set([n.family||'family:unknown']));return new Map([...out].map(([k,v])=>[k,[...v]]));}
export function csvText(rows){if(!rows.length)return'\ufeff';const keys=[...new Set(rows.flatMap(Object.keys))];const quote=v=>'"'+String(v??'').replace(/"/g,'""')+'"';return'\ufeff'+[keys.map(quote).join(','),...rows.map(r=>keys.map(k=>quote(r[k]!=null&&typeof r[k]==='object'?JSON.stringify(r[k]):r[k])).join(','))].join('\r\n');}
export function saveCsv(filename,rows){const url=URL.createObjectURL(new Blob([csvText(rows)],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
