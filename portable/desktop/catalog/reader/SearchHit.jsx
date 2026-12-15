import React from 'react';

// Match visible text only; search aliases remain a query concern.
export function SearchHit({text,term=''}) {
 const value=String(text??'');
 const phrase=String(term).trim();
 const words=[...new Set([phrase,...phrase.split(/\s+/).filter(word=>word.length>1)].filter(Boolean))].sort((a,b)=>b.length-a.length);
 if(!words.length)return value;
 const pattern=new RegExp('('+words.map(w=>w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')+')','giu');
 return value.split(pattern).map((part,i)=>i%2?<mark className="search-hit" key={i}>{part}</mark>:part);
}
