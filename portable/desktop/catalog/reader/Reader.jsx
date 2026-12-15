import React,{useEffect,useLayoutEffect,useRef,useState} from "react";
import {useRead,Problem,contents,measurement,readValue,rowName,conditions,labels,rawValue,domainNames,save,csv} from "./model.jsx";

import {LinkedRecords} from "./LinkedRecords.jsx";

function canAttach(ctx,t){
 const names=t.name==="proteins"?["molecular_records","bulk_headers"]:["pathway_annotations","pathway_graphs"];
 return names.every(n=>ctx.tables.some(x=>x.name===n&&x.component===t.component&&x.source===t.source&&!x.derived))
}

function Icon({name}){
 const d={back:"M19 12H5m6-6-6 6 6 6",arrow:"M5 12h14m-6-6 6 6-6 6",download:"M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4",
  check:"M5 12l4 4L19 6",plus:"M12 4v16M4 12h16",molecule:"M6 6l6 6m0 0 6-6m-6 6v7M9 13l-5 3M3 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M17 6a2 2 0 1 0 4 0a2 2 0 1 0-4 0M10 19a2 2 0 1 0 4 0a2 2 0 1 0-4 0"};
 return <svg aria-hidden="true" className="profile-icon" width="19" height="19" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={d[name]}/></svg>
}
function evidenceFilters(facets){
 const fields={};
 for(const k of ["species","support","endpoint","stage"])if(facets?.[k]?.length)fields[k]=facets[k];
 return Object.keys(fields).length?{facets:fields}:{}
}
function titleFor(t,r){
 return t.name==="observations"?(r.property_name||r.record_id):rowName(r)
}
function Facts({fields,showMissing=false}){
 return <dl className="profile-facts">{fields.map(([key,value],index)=>
   (showMissing||(value!=null&&value!==""))&&<div key={key+":"+index}><dt>{key}</dt><dd>{value!=null&&value!==""?rawValue(value):<span className="profile-missing">Not recorded</span>}</dd></div>)}</dl>
}
function Original({record}){
 return <details className="reader-source"><summary>Source record · 来源完整字段</summary><Facts fields={Object.entries(record)} showMissing/></details>
}
function Structure({record,ctx}){
 const target=useRef(null),source=ctx.structure(record);
 useLayoutEffect(()=>{if(source)ctx.draw(target.current,source)},[source]);
 if(!source)return <figure className="profile-no-structure">2D image unavailable · 当前来源未提供可绘制的结构</figure>;
 return <figure ref={target} key={source} className="ws-structure-figure reader-structure">正在绘制二维结构…</figure>
}
function Nav({back,detail,open,pane,record,substance}){
 const {index,rows}=detail;
 return <nav className="profile-return" aria-label="Profile navigation / 档案导航">
  <button className="profile-text-button" onClick={back}><Icon name="back"/>{record!=null?"Experimental evidence":pane?"Substance profile":detail.parent?"返回"+({pathways:"通路",genes:"基因",proteins:"蛋白"}[detail.parent.kind]||"上一级"):"Search results"}</button>
  {!pane&&<div className="profile-neighbours">
   <span>{index+1} / {rows.length}</span>
   <button aria-label={substance?"Previous substance / 上一个物质":"Previous record / 上一条"} disabled={index===0} onClick={()=>open({...detail,index:index-1})}><Icon name="back"/></button>
   <button aria-label={substance?"Next substance / 下一个物质":"Next record / 下一条"} disabled={index>=rows.length-1} onClick={()=>open({...detail,index:index+1})}><Icon name="arrow"/></button>
  </div>}
 </nav>
}
function Evidence({row,network,open}){
 const c=conditions(row);
 const facts=[
  ["Substance","物质",row.chemical_name||row.chemical_id||row.cid],["Species","物种",row.species||row.scientific_name||row.taxon_id],
  ["Life stage","发育阶段",row.life_stage||c.life_stage],["Duration","时长",row.duration||c.duration],["Medium","介质",row.medium||c.medium],
  ["Temperature","温度",row.temperature_c||c.temperature_c],["Endpoint","指标",row.property_name||row.endpoint],["Exposure","暴露",row.exposure||c.exposure||c.concentration]];
 return <article className="er-record" aria-label="Experimental record / 实验记录">
  <div className="er-layout">
   <div className="er-primary">
    <header className="er-heading"><p className="er-eyebrow">{domainNames[row.domain]||"Experimental result · 实验结果"}</p>
     <h1>{row.property_name||row.endpoint||row.record_id||row.result_id}</h1>
    </header>
    <section className="er-outcome" aria-label="Reported result / 记录结果"><div className="er-main-value">
      <span className="er-result-kind">{row.value_kind||"Reported result · 来源结果"}</span><p><strong>{measurement(row)}</strong></p></div></section>
    <section className="er-conditions"><h2>Experimental conditions <span lang="zh-CN">实验条件</span></h2>
     <dl className="er-facts">{facts.filter(([, ,value])=>value!=null).map(([en,zh,value])=>
       <div key={en}><dt>{en}<small>{zh}</small></dt><dd>{rawValue(value)}</dd></div>)}</dl>
    </section>
    <Original record={row}/>
   </div>
   <aside className="er-source" aria-label="Source and provenance / 来源与出处">
    <h2>Source <span lang="zh-CN">来源</span></h2>
    <p className="er-source-type">{labels[row.support_type]||row.support_type||row.provider}</p>
    <dl className="er-provenance">{[["Record ID",row.record_id||row.result_id],["Source ID",row.source_id||row.reference_id],["DOI",row.doi],["Reference",row.reference],["Provenance",row.source_row]].map(
      ([k,v])=>v!=null?<div key={k}><dt>{k}</dt><dd>{rawValue(v)}</dd></div>:null)}</dl>
    {row.quality_note&&<p>{row.quality_note}</p>}
    <div className="ws-actions"><button className="ws-button" disabled={!network} onClick={network}>Network · 关系图</button>
     <button className="ws-link" onClick={open}>Source JSON</button></div>
   </aside>
  </div>
 </article>
}
function Records({items,onOpen,comparison=false}){
 return <div className="live-table-scroll reader-results"><table className="live-sortable-table">
  <thead><tr>{["Substance","Species","Exposure","Endpoint","Result","Time","Source type"].map(x=><th key={x}>{x}</th>)}</tr></thead>
  <tbody>{items.map((r,i)=>{
    const c=conditions(r),name=r.substance||r.chemical_name||r.chemical_id||r.record_id;
    return <tr key={i}>
     <td>{comparison?name:<button className="ws-name" onClick={()=>onOpen(r)}>{name}</button>}<small>{r.record_id}</small></td>
     <td>{r.species||r.scientific_name||r.taxon_id||"—"}</td>
     <td>{[c.medium,c.life_stage,c.concentration].filter(Boolean).join(" · ")||"—"}</td>
     <td>{r.property_name||r.endpoint||"—"}</td><td>{measurement(r)}</td><td>{c.duration||r.duration||"—"}</td>
     <td>{labels[r.support_type]||r.support_type||"—"}<small>{r.source_id}</small></td>
    </tr>
  })}</tbody>
 </table></div>
}
export function Reader({ctx,detail,open,onBack,network,selected,toggle,compare,facets}){
 const {table,rows,index,query}=detail,raw=rows[index];
 const item=table.compare&&ctx.identity(table,raw);
 const resume=ctx.memory.reader?.detail===detail?ctx.memory.reader:null;
 const [pane,change]=useState(resume?.pane||""),[offset,page]=useState(resume?.offset||0),[record,select]=useState(resume?.record||null);
 useLayoutEffect(()=>{ctx.memory.reader={detail,pane,offset,record}},[detail,pane,offset,record]);
 const state=useRead(ctx.read,"profile",item?{table:table.id,key:item.key,criteria:evidenceFilters(facets),limit:25,offset}:null);
 const source=state.data,r=source?.record||raw;
 const chosen=item&&selected.has(item.id);
 const openRow=()=>network({...query,offset:(query.offset||0)+index,limit:1});
 const file=()=>save("source-record.json",JSON.stringify({table:table.name,component:table.component,record:r},null,2));
 const article=useRef(null);
 useLayoutEffect(()=>{const body=article.current?.closest(".ws-catalog-body");if(body)body.scrollTop=0},[pane,record,offset]);
 function back(){
   if(record)return select(null);
   if(pane)return change("");
   delete ctx.memory.reader;
   if(detail.parent)return open(detail.parent);
   onBack()
 }
 const nav=<Nav {...{back,detail,open,pane,record,substance:!!item}}/>;
 if(domainNames[detail.kind])return <div ref={article} className="chemical-profile reader-observation">{nav}
   <Evidence row={raw} open={file} network={openRow}/>
  </div>;
 if(!item){
   const key=(table.name==="proteins"?r.protein_id:table.name==="pathways"?r.pathway_id:null);
   return <article ref={article} className="chemical-profile">
    {nav}
    <header className="profile-titlebar"><div className="profile-names"><h1>{titleFor(table,r)}</h1></div>
     <div className="profile-main-actions"><button className="profile-button" onClick={file}><Icon name="download"/>Source JSON</button>
      {key&&canAttach(ctx,table)&&<button className="profile-text-button" onClick={()=>ctx.attachment(table,key)}>{table.name==="proteins"?"FASTA":"KGML"}</button>}
      <button className="profile-text-button" onClick={()=>ctx.related(table,r,openRow)}>Network · 关系图<Icon name="arrow"/></button>
     </div></header>
    <Facts fields={Object.entries(r)} showMissing/>
    <p className="profile-form-note">{table.title} · {table.source}</p>
    <LinkedRecords {...{ctx,detail,open}}/>
   </article>
 }
 const measurements=source?.observations||[];
 const ids=source?.identifiers||[];
 const facts=[["CAS",contents(r,"cas").value||ids.find(pair=>pair[0]==="CAS")?.[1]],
   ["Formula",contents(r,"formula").value],["Molecular weight",contents(r,"molecular_weight").value],
   ["Class",source?.families?.join(" · ")||r.category_id],["Aliases",r.synonyms||r.aliases||r.synonym],
   ["Identity source",[r.provider,r.source_id||item.key].filter(Boolean).join(" ")]];
 function showGraph(){
   if(source?.source&&table.name==="chemicals")return network({table:source.source,facets:{...evidenceFilters(facets).facets,chemical:[item.key]}});
   openRow()
 }
 const files=<>
    <button className="profile-button" onClick={file}><Icon name="download"/>Source JSON</button>
    {source&&<button className="profile-button" onClick={()=>save("substance-profile.json",JSON.stringify({...source,token:undefined},null,2))}>档案与本页结果 JSON</button>}
    {measurements.length>0&&<button className="profile-button" onClick={()=>csv("observations.csv",measurements)}>本页实验 CSV</button>}
    {source?.cid&&<button className="profile-button" onClick={()=>ctx.sdf(source.cid)}>结构原件 · CID {source.cid}</button>}
   </>;
 return <article ref={article} className={"chemical-profile"+(pane?" is-reader":"")}>
  {nav}
  <Problem result={state}/>
  {!pane?<><header className="profile-titlebar">
    <div className="profile-names"><h1>{rowName(r)}</h1>{r.name_zh&&r.name_zh!==rowName(r)&&<p lang="zh-CN">{r.name_zh}</p>}</div>
    <div className="profile-main-actions">
      <button className="profile-button" data-profile-open="downloads" onClick={()=>change("files")}><Icon name="download"/>Files</button>
      <button className="profile-button" aria-pressed={!!chosen} onClick={()=>toggle([item],!chosen)}><Icon name={chosen?"check":"plus"}/>{chosen?"Added to comparison":"Compare"}</button>
      {selected.size>1&&<button className="profile-text-button" onClick={compare}>Open comparison</button>}
    </div>
   </header>
   <div className="profile-dossier">
    <div className="profile-identity">
     <Structure record={r} ctx={ctx}/>
     <Facts fields={facts} showMissing/>
     {r.reagent_form&&<p className="profile-form-note">{r.reagent_form}</p>}
     <Original record={r}/>
    </div>
    <div>
     <section className="profile-evidence-entry">
      <h2>Experimental evidence <span lang="zh-CN">实验与文献</span></h2>
      {state.loading&&<p role="status">正在读取来源记录…</p>}
      {source&&<>
       <p className="profile-form-note">{source.link}</p>
       <div className="profile-evidence-counts"><p><strong>{offset+measurements.length}{source.more?"+":""}</strong> result records</p></div>
       {measurements.length?<div className="reader-evidence">{measurements.slice(0,3).map((v,i)=>
        <button key={i} onClick={()=>{select(v);change("evidence")}}>
         <span>{v.property_name||v.record_id}<small>{v.species} · {v.record_id}</small></span><span>{measurement(v)}</span></button>)}</div>:
        <p className="profile-empty">No matching results <span lang="zh-CN">当前条件下未读取到可对应的结果。</span></p>}
      </>}
      <div className="reader-inline">
       <button className="profile-button profile-button-primary" disabled={!measurements.length} onClick={()=>change("evidence")}>Read evidence<Icon name="arrow"/></button>
       <button className="profile-text-button" disabled={!source} onClick={showGraph}>Network · 关系图<Icon name="arrow"/></button>
      </div>
     </section>
     <section className="profile-computation-entry">
      <h2>Structure &amp; computation <span lang="zh-CN">结构与计算</span></h2>
      <div className="profile-computation-body"><Icon name="molecule"/><div>
       <p className="profile-computation-counts">{ctx.structure(r)?"2D structure · 二维结构":"Identity · 来源标识"}</p>
       <button className="profile-text-button" onClick={()=>change("structure")}>View details · 查看详情<Icon name="arrow"/></button>
      </div></div>
     </section>
    </div>
   </div>
   <LinkedRecords {...{ctx,detail,open}}/></>:<section className="profile-panel">
    {pane==="files"&&<><h1 className="profile-reader-heading">Files <span lang="zh-CN">资料文件</span></h1>
     <div className="reader-inline">{files}</div><p className="profile-form-note">{table.source} · {source?.revision?.slice(0,12)}</p></>}
    {pane==="structure"&&<><h1 className="profile-reader-heading">Structure &amp; computation <span lang="zh-CN">结构与计算</span></h1>
      <Structure record={r} ctx={ctx}/><Facts fields={[["SMILES",readValue(r,"smiles","isomeric_smiles","canonical_smiles")],["InChIKey",readValue(r,"inchikey","inchi_key")],...ids]}/>
      <Original record={r}/>
      <p className="reader-note">仅展示已接入的来源字段。原 .21 分发包未附带模型预测或对接坐标。</p></>}
    {pane==="evidence"&&(record?<Evidence row={record} open={()=>save("experiment.json",JSON.stringify(record,null,2))}
      network={source?.source&&record.record_id!=null?()=>network({table:source.source,filters:[{field:"record_id",op:"eq",value:String(record.record_id)}],limit:1}):null}/>:
     <><h1 className="profile-reader-heading">Experimental evidence <span lang="zh-CN">实验与文献</span></h1>
      {state.loading?<p role="status">正在读取…</p>:<Records items={measurements} onOpen={select}/>}
      <div className="reader-inline">
       <button className="profile-text-button" onClick={()=>page(offset-25)} disabled={!offset||state.loading}>上一页</button>
       <span>{offset+1}–{offset+measurements.length}</span>
       <button className="profile-text-button" onClick={()=>page(offset+25)} disabled={!source?.more||state.loading}>下一页</button>
       <button className="profile-text-button" onClick={showGraph}>Network · 关系图</button>
       <button className="profile-text-button" onClick={()=>change("files")}>Files</button>
      </div></>)}
   </section>}
 </article>
}

// Page each source independently. Sorting/changing tabs never changes the source
// records held for export. Keep large comparisons incremental and cancellable.
export function Comparison({ctx,picked,facets,close}){
 const [tab,tabTo]=useState("conditions");
 const [data,set]=useState({pages:new Map(),busy:true,errors:new Map()});
 const [revision,retry]=useState(0);
 const dialog=useRef(null);
 useLayoutEffect(()=>{
   const previous=dialog.current.getRootNode().activeElement;
   dialog.current.showModal();
   return ()=>{dialog.current?.close();if(previous?.isConnected)previous.focus({preventScroll:true})}
 },[]);
 useEffect(()=>{
   const ctl=new AbortController(),signal=ctl.signal;
   const pages=new Map(data.pages),errors=new Map();
   let count=0;
   const publish=busy=>{if(!signal.aborted)set({pages:new Map(pages),errors:new Map(errors),busy})};
   async function load(){
    for(const item of picked){
      let existing=pages.get(item.id);
      if(existing&&!existing.more)continue;
      do{
       if(signal.aborted)return;
       try{
        const page=await ctx.read("profile",{table:item.table,key:item.key,limit:50,offset:existing?.observations.length||0,criteria:evidenceFilters(facets)},signal);
        count+=page.observations.length;
        existing={...page,observations:[...(existing?.observations||[]),...page.observations]};
        pages.set(item.id,existing);
        publish(true);
       }catch(e){if(!signal.aborted)errors.set(item.id,e.message);break}
      }while(existing.more&&count<1000);
      if(count>=1000)break;
    }
    publish(false)
   }
   publish(true);load();
   return ()=>ctl.abort()
 },[revision]);
 const {pages,busy,errors}=data;
 const all=[...pages.values()].flatMap(p=>p.observations.map(o=>({...o,substance:rowName(p.record),substance_key:p.key})));
 const predicted=r=>["model_prediction","predicted"].includes(r.support_type);
 const results=all.filter(r=>!predicted(r)),predictions=all.filter(predicted);
 const more=pages.size<picked.length||[...pages.values()].some(p=>p.more);
 const [rowOffset,paginate]=useState(0);
 const rows=tab==="coverage"?picked:tab==="predictions"?predictions:results;
 const shown=rows.slice(rowOffset,rowOffset+50);
 const download=()=>csv("selected-observations.csv",results);
 return <dialog ref={dialog} className="sn-compare-dialog" aria-label="Compare substances · 比较所选物质" onCancel={e=>{e.preventDefault();close()}}>
  <section className="ws-compare">
   <div className="ws-section-title"><div><h2>已选物质比较</h2>
    <p role="status">{picked.length} 种物质 · {results.length} 条{busy||more?"已读取的":"符合当前条件的"}结果{busy?" · 读取中…":""}</p></div>
    <div className="ws-actions">
      <button className="ws-link" onClick={()=>{close();ctx.advanced(picked)}}>分栏比较</button>
      <button className="ws-button" disabled={!results.length} onClick={download}>{more||busy?"导出已读取的实验":"导出当前条件实验"}</button>
      <button className="ws-button" onClick={close}>收起比较</button>
    </div>
   </div>
   {[...errors.entries()].map(([key,value])=><p key={key} role="alert">{picked.find(p=>p.id===key)?.name} · {value}</p>)}
   {!busy&&more&&<button className="ws-link" onClick={()=>retry(x=>x+1)}>{errors.size?"重试未读资料":"继续读取结果"}</button>}
   <div className="ws-subtabs">{[["conditions","实验条件与结果"],["coverage","资料概览"],["predictions","已保存预测"]].map(([v,t])=>
     <button key={v} aria-pressed={tab===v} onClick={()=>{tabTo(v);paginate(0)}}>{t}</button>)}</div>
   {tab==="coverage"?<div className="live-table-scroll"><table className="live-sortable-table"><thead><tr>
     {["物质","来源编号","类别","分子式","已读记录","标识关联"].map(k=><th key={k}>{k}</th>)}
    </tr></thead><tbody>{shown.map(item=>{
      const p=pages.get(item.id);
      return <tr key={item.id}><td>{item.name}</td><td>{item.key}</td><td>{p?.families.join(" · ")||"—"}</td>
       <td>{p?.record.formula||"—"}</td><td>{p?p.observations.length+(p.more?"+":""):"—"}</td><td>{p?.link}</td></tr>
    })}</tbody></table></div>:
     tab==="predictions"&&!rows.length?<p className="reader-note">已读记录中没有标记为模型预测的资料。独立保存的分析请在对应物质档案中查看。</p>:<Records items={shown} comparison/>}
   {rows.length>50&&<div className="ws-actions">
     <button className="ws-link" onClick={()=>paginate(rowOffset-50)} disabled={!rowOffset}>上一页</button>
     <span>{rowOffset+1}–{rowOffset+shown.length} / {rows.length}</span>
     <button className="ws-link" onClick={()=>paginate(rowOffset+50)} disabled={rowOffset+50>=rows.length}>下一页</button>
   </div>}
  </section>
 </dialog>
}
