import React,{useEffect,useLayoutEffect,useRef,useState} from "react";
import {useRead,useNarrow,Problem,contents,measurement,readValue,rowName,rawValue,domainNames,saveRecord,csv} from "./model.jsx";

import {support,review,present,first,join,exposure,exposureText,evidenceCounts,evidenceGroup,comparisonFields,withUnit} from "../evidence.mjs";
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
function Evidence({row,network,open,ctx,table}){
 const exp=exposure(row);
 const facts=[
  ["Species","物种",exp.species],["Life stage","发育阶段",exp.stage],["Duration","时长",exp.duration],
  ["Medium","介质",exp.medium],["Temperature","温度",exp.temperature],["pH","酸碱度",exp.ph],
  ["Exposure","暴露",exp.treatment],["Concentration","浓度",exp.concentration],
  ["Endpoint","指标",first(row.endpoint,row.property_name)]];
 const missing=facts.filter(([, ,v])=>!present(v));
 const statistics=[["Sample size · 样本量",first(row.sample_size,row.n)],["Standard deviation · 标准差",first(row.standard_deviation,row.sd)],
   ["Standard error · 标准误",first(row.standard_error,row.se)],["p value · 显著性",first(row.p_value,row.pvalue)],
   ["Confidence interval · 置信区间",first(row.confidence_interval,row.ci)],["Statistics · 来源统计",row.statistics]];
 const id=row.source_id;
 const [copyStatus,setCopyStatus]=useState("");
 // Only an explicit, unique identifier in the same component can supply a title.
 const sources=ctx.tables.filter(t=>!t.derived&&t.component===table?.component&&t.name==="sources"&&t.columns.includes("source_id"));
 const local=sources.filter(t=>t.source===table?.source);
 const link=local.length===1?local[0]:sources.length===1?sources[0]:null;
 const ref=useRead(ctx.read,"browse",link&&present(id)?{table:link.id,filters:[{field:"source_id",op:"eq",value:String(id)}],limit:2,offset:0}:null);
 const item=ref.data?.rows?.length===1&&!ref.data.more?ref.data.rows[0]:{};
 const title=first(row.source_title,item.title,row.reference,row.citation);
 const provenance=[["Record ID","记录编号",first(row.record_id,row.result_id)],["Source ID","来源编号",first(id,row.reference_id)],
   ["Provider","提供方",first(row.provider,item.provider)],["DOI","",first(row.doi,item.doi)],["Year","年份",first(row.publication_year,item.publication_year,item.year)],
   ["File","来源文件",first(row.asset_path,row.source_file,table?.source)],["Row","原始行号",row.source_row],["Review","复核状态",review(row)]];
 const substance=first(row.chemical_name,row.chemical_id,row.cid);
 async function copyReference(){
   const citation=join(title,first(row.publication_year,item.year),first(row.doi,item.doi),id,row.record_id,
      ctx.components?.find(c=>c.key===table?.component)?.revision?.slice(0,12));
   try{await navigator.clipboard.writeText(citation);setCopyStatus("已复制来源定位")}
   catch{setCopyStatus(citation)}
 }
 return <article className="er-record" aria-label="Evidence record / 资料记录">
  <div className="er-layout">
   <div className="er-primary">
    <header className="er-heading"><p className="er-eyebrow">{join(domainNames[row.domain]||row.domain,support(row))}</p>
     <h1>{first(row.property_name,row.endpoint,row.record_id,row.result_id,"来源记录")}</h1>
     {present(substance)&&<p className="er-substance">{rawValue(substance)}</p>}
    </header>
    <section className={"er-outcome"+(measurement(row).length>30?" is-qualitative":"")} aria-label="Reported result / 记录结果"><div className="er-main-value">
      <span className="er-result-kind">{row.value_kind||"Reported value · 来源数值"}</span><p><strong>{measurement(row)}</strong></p></div>
      {present(row.control_value)&&<div className="er-control-value"><span className="er-result-kind">Control · 对照</span><p><strong>{withUnit(row.control_value,row.control_unit??row.unit)}</strong></p></div>}
    </section>
    <section className="er-conditions"><h2>Conditions <small lang="zh-CN">记录条件</small></h2>
     <dl className="er-facts">{facts.filter(([, ,value])=>present(value)).map(([en,zh,value])=>
       <div key={en}><dt>{en}<small>{zh}</small></dt><dd>{rawValue(value)}</dd></div>)}</dl>
     {!!missing.length&&<details className="er-missing"><summary>未列出的条件 · {missing.length}</summary><p>{missing.map(([,zh])=>zh).join("、")}</p></details>}
    </section>
    {statistics.some(([,v])=>present(v))&&<details className="er-statistics"><summary>Statistics <small>统计信息</small></summary><Facts fields={statistics}/></details>}
    <Original record={row}/>
   </div>
   <aside className="er-source" aria-label="Source and provenance / 来源与出处">
    <h2>Source <small lang="zh-CN">来源</small></h2>
    <p className="er-source-type">{support(row)} · {review(row)==="未标注"?"复核状态未标注":review(row)}</p>
    {present(title)?<h3>{rawValue(title)}</h3>:<p className="er-muted">{ref.loading?"正在读取出处…":ref.data?.rows?.length>1||!link&&sources.length>1?"同一编号有多个可能的出处，请核对来源表。":"未找到可对应的来源标题"}</p>}
    <Problem result={ref}/>
    <dl className="er-provenance">{provenance.map(
      ([en,zh,v])=>present(v)?<div key={en}><dt>{en}{zh&&<small>{zh}</small>}</dt><dd>{rawValue(v)}</dd></div>:null)}</dl>
    {row.quality_note&&<p>{rawValue(row.quality_note)}</p>}
    <div className="ws-actions"><button className="ws-button" disabled={!network} onClick={network}>Network · 关系图</button>
     <button className="ws-link" onClick={open}>Source JSON</button>
     <button className="ws-link" onClick={copyReference} disabled={ref.loading}>复制来源定位</button></div>
    {copyStatus&&<p className="er-muted" role="status">{copyStatus}</p>}
   </aside>
  </div>
 </article>
}
function BriefList({label,children,loading}){
 return <div className="live-table-scroll reader-brief" tabIndex={0} role="region" aria-label={label} aria-busy={!!loading}>
   {loading?<p className="reader-note">正在读取记录与条件…</p>:<ul>{children}</ul>}
 </div>
}
function Records({items,onOpen,comparison=false,loading=false,assessment}){
 const differs=(...keys)=>keys.some(k=>assessment?.keys.includes(k))?"is-different":undefined;
 const narrow=useNarrow(740),label=comparison?"已读记录与条件":"记录与条件";
 if(narrow)return <BriefList label={label} loading={loading}>{items.map((r,i)=>{
    const name=first(r.substance,r.chemical_name,r.chemical_id,r.record_id);
    return <li key={i}>
      <div><button className="ws-name" onClick={()=>onOpen(r)} aria-label={comparison?name+" · 查看记录 "+r.record_id:undefined}>{name}</button>
        <span>{measurement(r)}</span></div>
      <p>{join(first(r.property_name,r.endpoint,"指标未报告"),first(exposure(r).species,"物种未报告"))}</p>
      <p>{exposureText(r)||"暴露条件未报告"}</p>
      <p>{support(r)} · {review(r)==="未标注"?"复核状态未标注":review(r)}</p>
      <small>{join(r.record_id,r.source_id)}</small>
    </li>
 })}</BriefList>;
 return <div className="live-table-scroll reader-results" tabIndex={0} role="region" aria-label={label} aria-busy={loading}>
  <table className="live-sortable-table">
  <thead><tr>{["Substance","Species","Exposure","Endpoint","Result","Time","Support · 资料类型","Review · 复核"].map(x=><th key={x}>{x}</th>)}</tr></thead>
  {loading?<tbody aria-hidden="true" className="compare-placeholder">
   {Array.from({length:8},(_,row)=><tr key={row}>{Array.from({length:8},(_,col)=>
    <td key={col}><span style={{width:58+((row+2*col)%4)*9+"%"}}/></td>)}</tr>)}
  </tbody>:<tbody>{items.map((r,i)=>{
    const c=exposure(r),name=first(r.substance,r.chemical_name,r.chemical_id,r.record_id);
    return <tr key={i}>
     <td>{comparison?<button className="ws-name" onClick={()=>onOpen(r)} aria-label={"查看记录 "+r.record_id}>{name}</button>:<button className="ws-name" onClick={()=>onOpen(r)}>{name}</button>}<small>{r.record_id}</small></td>
     <td className={differs("species")}>{rawValue(c.species)}</td>
     <td className={differs("stage","medium","temperature","ph","treatment","concentration")}>{exposureText(r,false)||"—"}</td>
     <td className={differs("endpoint")}>{r.property_name||r.endpoint||"—"}</td><td className={differs("unit","qualifier")}>{measurement(r)}</td><td className={differs("duration")}>{rawValue(c.duration)}</td>
     <td className={differs("support")}>{support(r)}<small>{r.source_id}</small></td><td className={differs("review")}>{review(r)}</td>
    </tr>
  })}</tbody>}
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
 const file=()=>saveRecord(ctx,"source-record.json",{table:table.name,component:table.component,record:r},
   "source_record",{...query,table:table.id,offset:(query.offset||0)+index,limit:1});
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
   <Evidence row={raw} ctx={ctx} table={table} open={file} network={openRow}/>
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
 const pageQuery={table:table.id,tables:[source?.source],key:item.key,criteria:evidenceFilters(facets),offset,limit:25,more:source?.more};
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
    {source&&<button className="profile-button" onClick={()=>saveRecord(ctx,"substance-profile.json",{...source,token:undefined},"profile_page",pageQuery)}>档案与本页结果 JSON</button>}
    {measurements.length>0&&<button className="profile-button" onClick={()=>csv(ctx,"observations.csv",measurements,"observations_page",pageQuery)}>本页记录 CSV</button>}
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
       {!!measurements.length&&<div className="profile-evidence-counts"><p>本页 <strong>{measurements.length}</strong> 条{source.more?" · 还有下一页":""}</p>
        <p>{evidenceCounts(measurements)}</p></div>}
       {measurements.length?<div className="reader-evidence">{measurements.slice(0,3).map((v,i)=>
        <button key={i} onClick={()=>{select(v);change("evidence")}}>
         <span>{v.property_name||v.record_id}<small>{join(exposure(v).species,exposure(v).duration,v.record_id,support(v))}</small></span><span>{measurement(v)}</span></button>)}</div>:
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
      <p className="reader-note">这里展示来源记录中的结构字段。预测记录可在比较页按资料类型查看。</p></>}
    {pane==="evidence"&&(record?<Evidence row={record} ctx={ctx} table={ctx.tables.find(t=>t.id===source?.source)}
      open={()=>saveRecord(ctx,"observation.json",{record},"observation",{...pageQuery,record_id:record.record_id})}
      network={source?.source&&record.record_id!=null?()=>network({table:source.source,filters:[{field:"record_id",op:"eq",value:String(record.record_id)}],limit:1}):null}/>:
     <><h1 className="profile-reader-heading">Experimental evidence <span lang="zh-CN">实验与文献</span></h1>
      {state.loading?<p role="status">正在读取…</p>:<Records items={measurements} onOpen={select}/>}
      <div className="reader-inline">
       <button className="profile-text-button" onClick={()=>page(offset-25)} disabled={!offset||state.loading}>上一页</button>
       <span>{measurements.length?(offset+1)+"–"+(offset+measurements.length):"—"}</span>
       <button className="profile-text-button" onClick={()=>page(offset+25)} disabled={!source?.more||state.loading}>下一页</button>
       <button className="profile-text-button" onClick={showGraph}>Network · 关系图</button>
       <button className="profile-text-button" onClick={()=>change("files")}>Files</button>
      </div></>)}
   </section>}
 </article>
}

// Page each source independently. Sorting/changing tabs never changes the source
// records held for export. Keep large comparisons incremental and cancellable.
// Keep the order within each source, even if profiles arrive or retry out of order.
function alternateSubstances(batches){
 const rows=[];
 let active=batches.filter(batch=>batch.length);
 for(let i=0;active.length;i++){
   const next=[];
   for(const batch of active){
     rows.push(batch[i]);
     if(batch.length>i+1)next.push(batch);
   }
   active=next;
 }
 return rows
}
export function Comparison({ctx,picked,facets,close}){
 const [tab,tabTo]=useState("conditions"),[group,selectGroup]=useState("all");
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
        if(page.more&&!page.observations.length)throw new Error("这一页没有返回记录，请重试未读资料。");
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
 const narrow=useNarrow(740);
 const bySubstance=picked.map(item=>{
   const p=pages.get(item.id);
   return p?p.observations.map(o=>({...o,substance:rowName(p.record),substance_key:p.key,identity_table:item.table,observation_table:p.source,original:o})):[]
 });
 const all=bySubstance.flat();
 const more=pages.size<picked.length||[...pages.values()].some(p=>p.more);
 const unlinked=[...pages.values()].filter(p=>!p.source).length;
 const complete=!busy&&!more&&!errors.size&&!unlinked;
 const [rowOffset,paginate]=useState(0);
 const [inspect,inspectRecord]=useState(null);
 const prior=useRef(null),backButton=useRef(null);
 function preview(row){
   const button=dialog.current.getRootNode().activeElement;
   const table=dialog.current.querySelector(".reader-results,.reader-brief");
   prior.current={button,table,offset:table?.scrollTop,x:table?.scrollLeft};
   inspectRecord(row)
 }
 useLayoutEffect(()=>{
   if(inspect){backButton.current?.focus();return}
   if(prior.current){
     const {button,table,offset,x}=prior.current;
     if(table){table.scrollTop=offset;table.scrollLeft=x}
     button?.focus({preventScroll:true});prior.current=null
   }
 },[inspect]);
 const groups=[["all","全部类型"],["experiment","实验结果"],["inferred","推定注释"],["pending","待核对记录"],["predictions","模型预测"],["other","其他或未标注"]];
 const coverage=tab==="coverage",type=tab==="predictions"?"predictions":group;
 const rows=coverage?picked.map(item=>{
   const p=pages.get(item.id);
   return {name:item.name,key:item.key,identity_table:item.table,families:p?.families.join(" · "),formula:p?.record.formula,
     records:p?.observations.length,reading:errors.has(item.id)?"读取失败":!p?"尚未读取":!p.source?"无法关联":p.more?"还有记录":"已读完",link:p?.link}
 }):alternateSubstances(type==="all"?bySubstance:bySubstance.map(batch=>batch.filter(row=>evidenceGroup(row)===type)));
 const shown=rows.slice(rowOffset,rowOffset+50);
 const assessment=!coverage&&rows.length>1?comparisonFields(rows):null;
 const download=()=>{
   const tables=[...new Set([...picked.map(i=>i.table),...[...pages.values()].map(p=>p.source)].filter(Boolean))];
   const query={tables,criteria:evidenceFilters(facets),selection_size:picked.length,loaded:pages.size,
     source_records:all.length,exported_rows:rows.length,pending_or_failed:picked.length-[...pages.values()].filter(p=>!p.more).length,
     unlinked,group:coverage?"coverage":type,order:coverage?"selection_order":"round_robin",paired:false,
     comparison:assessment?{different:assessment.different,missing:assessment.unknown,units:assessment.units,converted:false}:undefined};
   const records=coverage?rows:rows.map(({original,...row})=>({...row,support_label:support(original),review_label:review(original),observation_json:JSON.stringify(original)}));
   csv(ctx,coverage?"selected-substances-summary.csv":"selected-"+type+".csv",records,coverage?"comparison_summary":"comparison_records",query,complete)
 };
 return <dialog ref={dialog} className="sn-compare-dialog" aria-label="Compare substances · 比较所选物质" onCancel={e=>{e.preventDefault();if(inspect)inspectRecord(null);else close()}}>
  {inspect&&<section className="comparison-source"><button className="ws-link" ref={backButton} onClick={()=>inspectRecord(null)}>← 返回比较</button>
    <Evidence ctx={ctx} row={inspect.original} table={ctx.tables.find(t=>t.id===inspect.observation_table)}
     open={()=>saveRecord(ctx,"observation.json",{record:inspect.original},"observation",{table:inspect.observation_table,record_id:inspect.record_id})}
     network={present(inspect.record_id)&&inspect.observation_table?()=>{close();ctx.network({table:inspect.observation_table,
       filters:[{field:"record_id",op:"eq",value:String(inspect.record_id)}]})}:null}/>
  </section>}
  <section className="ws-compare" hidden={!!inspect}>
   <div className="ws-section-title"><div><h2>已选物质比较</h2>
    <p role="status">{busy?"正在读取 · "+pages.size+" / "+picked.length+" 种物质":picked.length+" 种物质"}
      {(!busy||pages.size>0)&&<> · {all.length} 条{complete?"符合当前条件的":"已读取的"}结果</>}{!busy&&!complete?" · 仅含已读部分":""}</p></div>
    <div className="ws-actions">
      <button className="ws-link" onClick={()=>{close();ctx.advanced(picked)}}>分栏比较</button>
      <button className="ws-button" disabled={!rows.length||!pages.size} onClick={download}>{coverage?"导出概览":(complete?"导出 ":"导出已读 ")+rows.length+" 条记录"}</button>
      <button className="ws-button" onClick={close}>收起比较</button>
    </div>
   </div>
   {(errors.size>0||unlinked>0||!busy&&more)&&<div className="comparison-issues">
     <div>{[...errors.entries()].map(([key,value])=><p key={key} role="alert">{picked.find(p=>p.id===key)?.name} · {value}</p>)}
      {unlinked>0&&<p role="status">{unlinked} 种物质缺少关联来源，详见资料概览。</p>}</div>
     {!busy&&more&&<button className="ws-link" onClick={()=>retry(x=>x+1)}>{errors.size?"重试未读资料":"继续读取结果"}</button>}
   </div>}
   <div className="ws-subtabs">{[["conditions","记录与条件"],["coverage","资料概览"],["predictions","已保存预测"]].map(([v,t])=>
     <button key={v} aria-pressed={tab===v} onClick={()=>{tabTo(v);paginate(0)}}>{t}</button>)}
     {tab==="conditions"&&<select aria-label="比较资料类型" value={group} onChange={e=>{selectGroup(e.target.value);paginate(0)}}>
       {groups.map(([id,title])=><option key={id} value={id}>{title} · {id==="all"?all.length:all.filter(r=>evidenceGroup(r)===id).length}</option>)}
     </select>}
    </div>
    {assessment&&<details className="comparison-fields">
     <summary>{assessment.caution}<span> · 已读 {rows.length} 条，查看核对项</span></summary>
     <p>有差异　{assessment.different.join("、")||"已报告字段未见差异"}</p>
     {!!assessment.unknown.length&&<p>有缺项　{assessment.unknown.join("、")}</p>}
     <p>报告单位　{assessment.units.join("、")||"未报告"}。保留原始数值，未换算。按物质交替显示，行序不代表实验配对。点击物质名称可回看来源。</p>
    </details>}
    {coverage&&narrow?<BriefList label="资料概览">{shown.map((item,i)=><li key={i}>
      <div><strong>{item.name}</strong><span>{item.reading}</span></div>
      <p>{join(item.key,item.families,item.formula)}</p>
      <p>{join(present(item.records)?"已读 "+item.records+" 条":null,item.link)}</p>
    </li>)}</BriefList>:coverage?<div className="live-table-scroll" tabIndex={0} role="region" aria-label="资料概览"><table className="live-sortable-table"><thead><tr>
      {["物质","来源编号","类别","分子式","已读记录","读取状态","标识关联"].map(k=><th key={k}>{k}</th>)}
     </tr></thead><tbody>{shown.map((item,i)=><tr key={i}><td>{item.name}</td><td>{item.key}</td><td>{item.families||"—"}</td>
       <td>{item.formula||"—"}</td><td>{item.records??"—"}</td><td>{item.reading}</td><td>{item.link}</td></tr>)}</tbody></table></div>:
     !rows.length&&!busy?<p className="reader-note">{type==="predictions"?"已读记录中没有标记为模型预测的资料。":"已读记录中没有符合当前类型的资料。"}</p>:
     <Records key={type+":"+rowOffset} items={shown} comparison onOpen={preview} assessment={assessment} loading={busy&&!rows.length}/>}
   {rows.length>50&&<div className="ws-actions">
     <button className="ws-link" onClick={()=>paginate(rowOffset-50)} disabled={!rowOffset}>上一页</button>
     <span>{rowOffset+1}–{rowOffset+shown.length} / {rows.length}</span>
     <button className="ws-link" onClick={()=>paginate(rowOffset+50)} disabled={rowOffset+50>=rows.length}>下一页</button>
   </div>}
  </section>
 </dialog>
}
