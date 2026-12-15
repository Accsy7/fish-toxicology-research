import React,{useEffect,useLayoutEffect,useRef,useState} from "react";
import {Problem,rawValue,labels,csv,useRead} from "./model.jsx";
import {ResultPager,SortableTable} from "./Table.jsx";

const names={members:"Members · 通路成员",pathways:"Pathway memberships · 通路归属",annotation:"Annotations · 来源注释",
 functions:"Function annotations · 逐项功能注释",notes:"Evidence notes · 历史笔记",mechanisms:"Mechanism evidence · 历史机制记录",
 gaps:"Evidence gaps · 历史缺口",saved:"Saved analyses · 已保存分析"};
const history=new Set(["notes","mechanisms","gaps","saved"]);
const preferred={
 members:["external_member_id","member_symbol","gene_id","member_proteins","protein_id","entity_id","entity_type","support_type"],
 pathways:["name","pathway_id","provider","support_type"],functions:["property_id","property_name","qualifier","support_type","source_code","source_reference"]
};
const headers={external_member_id:"Member",member_symbol:"Gene",gene_id:"Gene ID",protein_id:"Protein",member_proteins:"Proteins",support_type:"Support",
 name:"Pathway",pathway_id:"Pathway ID",property_id:"GO",property_name:"Function",qualifier:"Qualifier",source_code:"Source code",source_reference:"Source"};
const keys={genes:"gene_id",proteins:"protein_id",pathways:"pathway_id"};

export function LinkedRecords({ctx,detail,open}){
 const {table,rows,index}=detail,options=Object.keys(table.links||{});
 const subject=rows[index][table.name.slice(0,-1)+"_id"];
 const memory=ctx.memory.links??=new WeakMap();
 const [view,change]=useState(()=>memory.get(detail)||{section:options[0],offset:0,limit:25});
 const {section,offset,limit,sort}=view;
 const valid=!!section&&subject!=null;
 const target=ctx.tables.find(t=>t.id===table.links?.[section]);
 const query=valid?{table:table.id,key:String(subject),section,offset,limit,sort:sort?.field||"",desc:sort?.direction==="desc"}:null;
 const result=useRead(ctx.read,"reader-links",query);
 const [problem,report]=useState("");
 const request=useRef(null);
 useLayoutEffect(()=>{memory.set(detail,view)},[view,detail]);
 useEffect(()=>{report("");return ()=>request.current?.abort()},[view]);
 if(!valid)return null;
 const records=result.data?.rows||[];
 function directory(kind){
   const same=ctx.tables.filter(t=>t.component===table.component&&t.source===table.source&&t.name===kind&&!t.derived&&t.columns.includes(keys[kind]));
   return same.length===1?same[0]:null
 }
 async function follow(kind,key){
   const table=directory(kind);
   const query={table:table.id,filters:[{field:keys[kind],op:"eq",value:String(key)}],limit:2,offset:0};
   request.current?.abort();
   const ctl=request.current=new AbortController();
   report("");
   try{
     const data=await ctx.read("browse",query,ctl.signal);
     if(ctl.signal.aborted)return;
     if(data.rows.length!==1)return report("来源编号未能唯一对应到目录，请查看原始字段。");
     let parent=detail;
     while(parent){
       if(parent.table.id===table.id&&String(parent.rows[parent.index][keys[kind]])===String(key))return open(parent);
       parent=parent.parent
     }
     open({kind,table,rows:data.rows,index:0,query,parent:detail})
   }catch(e){if(!ctl.signal.aborted)report(e.message)}
 }
 function link(kind,value,label=value){
   return value!=null&&value!==""&&directory(kind)?<button className="ws-name live-node-link" onClick={()=>follow(kind,value)}>{rawValue(label)}</button>:rawValue(label)
 }
 function render(field,value,row){
   if(field==="gene_id")return link("genes",value);
   if(field==="member_symbol")return link("genes",row.gene_id,value||row.gene_id);
   if(field==="protein_id")return link("proteins",value);
   if(section==="pathways"&&field==="name")return link("pathways",row.pathway_id,value||row.pathway_id);
   if(field==="pathway_id")return link("pathways",value);
   if(field==="entity_id"&&["protein","gene"].includes(row.entity_type))return link(row.entity_type+"s",value);
   if(field==="member_proteins"&&Array.isArray(value))return value.length?value.map(v=><span key={v}>{link("proteins",v)} </span>):"—";
   if(field==="support_type"&&Object.hasOwn(labels,value))return labels[value];
   const s=rawValue(value);
   return s.length>112?s.slice(0,111)+"…":s
 }
 const fields=Object.keys(records[0]||{}),list=(preferred[section]||[]).filter(k=>fields.includes(k));
 const chosen=list.length?list:fields.slice(0,5);
 const columns=chosen.map(field=>({field,label:headers[field]||field,sortable:target?.columns.includes(field),renderCell:(value,row)=>render(field,value,row)}));
 columns.push({field:"__source",label:"Source",renderCell:(_,row)=><details><summary>原始字段</summary><dl>{Object.entries(row).map(([k,v])=>
   <React.Fragment key={k}><dt>{k}</dt><dd>{rawValue(v)}</dd></React.Fragment>)}</dl></details>});
 return <section className="profile-panel reader-linked" aria-label={names[section]}>
   <h2>{names[section]}</h2>
   {options.length>1&&<nav className="ws-subtabs" aria-label="关联资料">{options.map(k=>
    <button key={k} aria-pressed={section===k} onClick={()=>change({section:k,offset:0,limit:25})}>{names[k].split(" · ")[1]}</button>)}</nav>}
   {history.has(section)&&<p className="reader-note">历史资料仅供回查。笔记按样本与研究的明确对应关系读取，具体实验条件仍需逐条核对。历史判断和预测不计入实验结果。</p>}
   {result.loading&&<p role="status">正在读取关联资料…</p>}
   <Problem result={result}/>{problem&&<p role="alert">{problem}</p>}
   {result.data&&<>
    <div className="reader-inline"><span>{target?.source} / {target?.name}</span>
     <button disabled={!records.length} className="ws-link" onClick={()=>csv(ctx,section+".csv",records,"linked_page",{...query,tables:[table.links?.[section]]})}>导出本页 CSV</button></div>
    <div className="live-table-scroll"><SortableTable title={names[section]} columns={columns} rows={records} sort={sort} onSortChange={sort=>change({...view,sort,offset:0})}/></div>
    <ResultPager kind={section} settings={view} result={{returned:records.length,has_more:result.data.more}} onChange={page=>change({...view,...page})}/>
   </>}
 </section>
}
