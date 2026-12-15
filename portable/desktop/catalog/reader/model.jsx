import React,{useEffect,useState} from "react";
export const groups=[['chemicals','Substances','物质与家族'],['results','Results','实验与性质'],['species','Species & systems','物种与实验体系'],['endpoints','Endpoints','效应指标'],['pathways','Pathways & proteins','通路与蛋白'],['sources','Sources','研究文献']];
export const domains=[['toxicity','Toxicity · 毒性'],['properties','Properties · 理化性质'],['environment','Environment · 环境与体内过程'],['bioactivity','Bioactivity · 生物作用']];
export const molecular=[['pathways','Pathways · 通路'],['genes','Genes · 基因'],['proteins','Proteins · 蛋白']];
export const categories={chemicals:["chemicals","molecules","chemical","dsstox"],species:["taxa","species"],sources:["sources","paper","documents"],
  endpoints:["endpoints"],pathways:["pathways","pathway_directory"],genes:["genes"],proteins:["proteins"]};
export {labels,conditions} from "../evidence.mjs";
import {provenance,provenanceFields,fileName} from "../provenance.mjs";
export const domainNames=Object.fromEntries(domains);
export const findField=(t,...names)=>names.map(k=>t.columns.find(c=>c.toLowerCase()===k)).find(Boolean);
export function useNarrow(width){
 const query="(max-width:"+width+"px)";
 const [matches,setMatches]=useState(()=>matchMedia(query).matches);
 useEffect(()=>{
   const media=matchMedia(query),update=()=>setMatches(media.matches);
   media.addEventListener("change",update);
   update();
   return ()=>media.removeEventListener("change",update)
 },[query]);
 return matches
}
export function tablesFor(tables){
 const map={};
 for(const [kind,choices] of Object.entries(categories)){
   for(const name of choices){
     const items=tables.filter(t=>t.name===name&&(!t.derived||name==="endpoints"));
     const t=items.find(t=>t.component==="base")||items[0];
     if(t){map[kind]=t;break}
   }
 }
 for(const [name] of domains)map[name]=tables.find(t=>t.domain===name&&t.component==="base")||
  tables.find(t=>t.domain===name)||tables.find(t=>({toxicity:"result",bioactivity:"activities"})[name]===t.name);
 return map
}
export function queryFor(table,search,facets,page,sort){
 const params={table:table.id,term:search.trim(),limit:page?.limit||25,offset:page?.offset||0,with_total:true};
 if(sort){params.sort=sort.field;params.desc=sort.direction==="desc"}
 if(table.engine==="sqlite"&&Object.keys(facets).length)params.facets=facets;
 return params
}
export function useRead(read,action,params,delay=0){
 const key=JSON.stringify([action,params]);
 const [result,set]=useState({});
 const [attempt,retry]=useState(0);
 useEffect(()=>{
   if(!params)return;
   const ctrl=new AbortController();
   const timer=setTimeout(async()=>{
     try{
      const data=await read(action,params,ctrl.signal);
      if(!ctrl.signal.aborted)set({key,data})
     }catch(e){if(!ctrl.signal.aborted)set({key,error:e.message||"读取失败，请检查资料版本。"})}
   },delay);
   return ()=>{clearTimeout(timer);ctrl.abort()}
 },[read,key,attempt]);
 const current=result.key===key?result:{};
 return {...current,loading:!!params&&!current.error&&!current.data,retry(){set({});retry(v=>v+1)}}
}
export function Problem({result}){
 return result.error?<div className="ws-empty" role="alert"><p>{result.error}</p><button className="ws-button" onClick={result.retry}>Retry · 重试</button></div>:null
}
export const rawValue=v=>v==null||v===""?"—":typeof v==="object"?JSON.stringify(v):String(v);
export function readValue(r,...keys){
 const k=keys.map(k=>Object.keys(r).find(name=>name.toLowerCase()===k&&r[name]!=null&&r[name]!=="")).find(Boolean);
 return k?r[k]:undefined
}
export function rowName(r){
 return String(readValue(r,"preferred_name","name","chemical_name","title","symbol","scientific_name","synonym","property_name","record_id","chemical_id","cid","source_id","protein_id","pathway_id","gene_id")??"—")
}
export function contents(r,key){
 const aliases={name:["preferred_name","name","title","symbol","chemical_id","cid"],source_id:["source_id","chemical_id","cid","chemical_number","dtxsid"],chemical_name:["chemical_name","chemical_id","record_id","cid","result_id"],
 cas:["cas","casrn","cas_number"],property_name:["property_name","endpoint","effect"],value:["value","value_text","result","activity_value"],species:["species","scientific_name","species_name","taxon_id"],support_type:["support_type","support_label"],
 provider:["provider","source","source_name"],formula:["formula","molecular_formula"],molecular_weight:["molecular_weight","mass","mw"],scientific_name:["scientific_name","species_name","taxon_id"],title:["title","doi","source_id","document_id"],
 publication_year:["publication_year","year"],pathway_id:["pathway_id","id"],exposure_conditions:["exposure_conditions","duration"]};
 const fields=aliases[key]||[key],k=findField({columns:Object.keys(r)},...fields);
 return {value:readValue(r,...fields),k,fields}
}
export function measurement(r){
 const value=contents(r,"value").value;
 return value==null?"—":[r.qualifier,value,r.unit].filter(x=>x!=null&&x!=="").join(" ")
}
export function saveRecord(ctx,name,value,scope,query,complete=true){
 const meta=provenance(ctx,scope,query,complete);
 save(fileName(name,meta),JSON.stringify({...value,provenance:meta},null,2))
}
export function csv(ctx,name,rows,scope,query,complete=true){
 const meta=provenance(ctx,scope,query,complete),fields=provenanceFields(meta);
 const keys=[...new Set(rows.flatMap(r=>Object.keys(r)))];
 // Keep every original column intact, including a source's own export_* fields.
 const suffix=Object.keys(fields).map(k=>{while(keys.includes(k))k="_"+k;return k});
 const values=Object.values(fields);
 const cell=v=>{
  let s=v==null?"":rawValue(v);
  if(typeof v==="string"&&/^(?:\s*[+=@-]|[\t\r\n])/.test(s))s="'"+s;
  return '"'+s.replaceAll('"','""')+'"'
 };
 save(fileName(name,meta),"\ufeff"+[[...keys,...suffix].map(cell).join(","),...rows.map(r=>[...keys.map(k=>r[k]),...values].map(cell).join(","))].join("\r\n"),"text/csv;charset=utf-8")
}
export function save(name,contents,type="application/json"){
 const url=URL.createObjectURL(new Blob([contents],{type}));
 const link=document.createElement("a");link.href=url;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(url),10000)
}
