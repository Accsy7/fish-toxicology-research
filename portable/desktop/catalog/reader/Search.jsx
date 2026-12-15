import React,{useLayoutEffect,useMemo,useRef,useState} from "react";
import {SearchPicker} from "../SearchPicker.jsx";
import {SearchHit} from "./SearchHit.jsx";
import {ResultPager,SortableTable} from "./Table.jsx";
import {Reader,Comparison} from "./Reader.jsx";
import {exposureText,support as supportName} from "../evidence.mjs";
import {groups,domains,molecular,labels,domainNames,contents,csv,measurement,tablesFor,findField,queryFor,useRead,Problem,rowName,rawValue} from "./model.jsx";

function KindChoices({options,selected,onChange,label}){
 const all=options.every(([id])=>selected.includes(id));
 return <fieldset className="catalog-kind-choices"><legend className="catalog-visually-hidden">{label}</legend>
  <label className="ws-check"><input type="checkbox" aria-label={label+'全选'} checked={all} onChange={e=>onChange(e.target.checked?options.map(([id])=>id):[])}/>全选</label>
  {options.map(([id,name])=><label className="ws-check" key={id}><input type="checkbox" checked={selected.includes(id)} onChange={e=>onChange(e.target.checked?[...selected,id]:selected.filter(k=>k!==id))}/>{name.split(' · ').at(-1)}</label>)}
 </fieldset>;
}
function Menu({name,title,meta,facets,set,read}){
 const [draft,change]=useState("");
 const partial=meta.partial.includes(name);
 const more=useRead(read,"research-meta",partial&&draft?{table:meta.table,facet:name,term:draft}:null,220);
 const found=more.data?.options[name]||meta.options[name]||[];
 const chosen=facets[name]||[];
 const items=found.slice();
 if(partial&&draft.trim()&&!items.some(i=>i.id===draft.trim()))items.push({id:draft.trim(),label:"按原始值精确选择 "+draft.trim()});
 for(const id of chosen)if(!items.some(o=>o.id===id))items.push({id,label:id});
 return <SearchPicker label={title} selected={chosen} options={items} maxVisible={100} query={draft} onQueryChange={change}
  onChange={ids=>set(name,ids)} suffix={partial?"可继续输入名称或编号":undefined}/>
}
function Filters({read,table,kind,facets,setFacets,term,onSearch,actions,reset,meta}){
 const fields=meta?.options||{};
 const [expanded,toggleFilters]=useState(false);
 const count=["class","species","support"].filter(key=>facets[key]?.length).length;
 const collapsible=!!(fields.class||fields.species&&kind!=="species"||fields.support);
 const set=(key,value)=>{
   const data={...facets};
   if(value?.length)data[key]=value;else delete data[key];
   setFacets(data)
 };
 const menu=(name,title)=>fields[name]&&<Menu name={name} title={title} meta={meta} read={read} set={set} facets={facets}/>;
 const supports=fields.support?.map(({id})=>({id,label:labels[id]||id}))||[];
 const support=facets.support;
 const defaults=kind==="chemicals"?"默认：身份记录分类":"默认分类";
 const stages=table&&findField(table,"life_stage","exposure_conditions");
 const molecular=kind==="genes"||kind==="proteins";
 return <section className="ws-scope" aria-label="Research filters / 研究范围">
  <div className={"ws-filter-grid"+(expanded?" reader-expanded":"")} id="reader-filters">
    <label className="ws-search">检索<input type="search" aria-label="Search catalog" maxLength={512} placeholder={molecular?"Name, gene symbol or ID · 名称、基因或编号":"Name, synonym or CAS · 名称、别名或 CAS"}
      value={term} onChange={e=>onSearch(e.target.value)}/></label>
    {menu("class","Class · 类别")}
    {kind!=="species"&&menu("species","Species · 物种")}
    {fields.support&&<SearchPicker label="Support · 资料类型" maxVisible={100}
      triggerText={!support?defaults:support==="all"?"全部非预测资料":support.map(s=>labels[s]||s).join("、")}
      options={[{id:"default",label:defaults},{id:"all",label:"全部非预测资料"},...supports]}
      selected={!support?["default"]:support==="all"?["all"]:support} multiple clearable={false}
      onChange={ids=>set("support",ids.includes("all")&&support!=="all"?"all":ids.includes("default")&&support?[]:ids.filter(id=>id!=="default"&&id!=="all"))}/>}
  </div>
  <div className="ws-filter-bottom">
    {collapsible&&<button aria-controls="reader-filters" className="reader-toggle ws-link" type="button" aria-expanded={expanded} onClick={()=>toggleFilters(v=>!v)}>
      {expanded?"收起筛选":"筛选条件"}{count>0?" ("+count+")":""}</button>}
    {(fields.endpoint||stages||fields.assertion)&&<details><summary>More filters · 更多条件</summary><div className="ws-extra-filters">
      {menu("endpoint","Endpoint · 具体指标")}{menu("assertion","判断范围")}
      {stages&&<label>Life stage · 发育阶段<input value={facets.stage||""} aria-label="Life stage" maxLength={512} placeholder="原来源阶段名称" onChange={e=>set("stage",e.target.value)}/></label>}
    </div></details>}
    <button className="ws-link" onClick={reset}>Reset · 重置</button>{actions}
  </div>
 </section>
}

function fieldsFor(kind){
 if(kind==="chemicals")return [["__select","Select"],["name","Record / 记录"],["source_id","Source ID"],["cas","CAS"],["formula","Formula"],["molecular_weight","Molecular weight"],["provider","Source"]];
 if(domainNames[kind])return [["chemical_name","Substance / 物质"],["property_name","Endpoint"],["value","Result"],["species","Species"],["exposure_conditions","Exposure"],["support_type","Support"],["source_id","Source"]];
 if(kind==="species")return [["scientific_name","Species"],["common_name","Common name"],["ncbi_taxid","NCBI TaxID"]];
 if(kind==="endpoints")return [["property_name","Endpoint"],["domain","Data domain"],["records","Records"]];
 if(kind==="sources")return [["title","Source"],["publication_year","Year"],["doi","DOI"],["pmid","PMID"]];
 return [["name","Record / 记录"],[kind==="genes"?"gene_id":kind==="proteins"?"protein_id":"pathway_id","ID"],["scientific_name","Species"],["provider","Source"],["support_type","Support"]];
}
function CatalogTable({table,kind,rows,term,open,toggle,selected,identity,sort,onSort,stale}){
 const columns=fieldsFor(kind).map(([field,label],index)=>{
  const names=contents({},field).fields;
  const key=findField(table,...names);
  const numeric=["molecular_weight","value","ncbi_taxid","records","publication_year"].includes(field);
  function renderCell(v,r){
    if(field==="__select"){
      const item=identity(table,r);
      return <input type="checkbox" aria-label={"Select "+rowName(r)} checked={!!item&&selected.has(item.id)} disabled={stale||!item} onChange={e=>toggle([item],e.target.checked)}/>
    }
    let value=contents(r,field).value;
    if(field==="value")value=measurement(r);
    if(field==="domain")value=domainNames[value]||value;
    if(field==="support_type")return <span className="live-support">{supportName(r)}</span>;
    if(field==="exposure_conditions"){
      value=exposureText(r)||value;
    }
    if(index===(kind==="chemicals"?1:0))return <button className="ws-name ws-record-open" disabled={stale} onClick={()=>open(rows.indexOf(r))}>
      <SearchHit text={value??rowName(r)} term={term}/></button>;
    return <SearchHit text={rawValue(value)} term={term}/>
  }
  return {field,label,renderCell,sortable:!!key,original:key,sortType:numeric?"number":"text"}
 });
 const bySort=columns.find(c=>c.original===sort?.field&&c.sortable);
 return <div className={"live-table-block"+(stale?" is-stale":"")} aria-busy={!!stale}>
  <div className="dashboard-component"><div className="live-table-scroll" tabIndex={0} role="region" aria-label={kind+" 表格区域"}>
   <SortableTable rows={rows} columns={columns} title={kind} sort={bySort&&{field:bySort.field,direction:sort.direction}}
     onSortChange={s=>onSort({...s,field:columns.find(c=>c.field===s.field).original})} stale={stale}/>
  </div></div></div>
}
function Result({kind,table,term,query,ctx,settings,active,toggle,selected,open,onPage,onSort,saveResult}){
 const result=useRead(ctx.read,"browse",query,term||query.facets?.stage?260:25);
 const el=useRef(null),ready=result.data;
 const key=JSON.stringify(query);
 useLayoutEffect(()=>{
   if(ready){
     const scroller=el.current.querySelector(".live-table-scroll");
     scroller.scrollTop=ctx.memory.scroll?.key===key?ctx.memory.scroll.top:0;
     const keep=()=>{ctx.memory.scroll={key,top:scroller.scrollTop}};
     scroller.addEventListener("scroll",keep,{passive:true});
     return ()=>scroller.removeEventListener("scroll",keep)
   }
 },[key,ready]);
 useLayoutEffect(()=>{saveResult(kind,key,ready)},[key,ready,kind,saveResult]);
 const rows=ready?.rows||[];
 return <section ref={el} className="catalog-result-section">
   {!active&&<h3>{domainNames[kind]||table.title}</h3>}
   <Problem result={result}/>
   <CatalogTable {...{kind,table,term,rows,toggle,selected,onSort,identity:ctx.identity,sort:settings.sort}}
     open={index=>open({kind,table,rows,index,query})} stale={!ready}/>
   <ResultPager kind={kind} settings={query} result={{total:ready?.total,returned:rows.length,has_more:!!ready?.more,error:result.error}} loading={result.loading} onChange={onPage}/>
 </section>
}
export function Search(ctx){
 const {tables,memory,read,go,identity,network,exportData}=ctx;
 const map=useMemo(()=>tablesFor(tables),[tables]);
 const [options,update]=useState(()=>memory.settings||{collection:map.chemicals?"chemicals":map.toxicity?"results":map.species?"species":"chemicals",
   term:"",facets:{},pages:{},results:domains.filter(([id])=>map[id]).map(([id])=>id),pathways:molecular.filter(([id])=>map[id]).map(([id])=>id)});
 const {collection,term,facets,pages}=options;
 const change=value=>update(prev=>({...prev,...value}));
 const filter=value=>change({...value,pages:{}});
 const [detail,setDetail]=useState(memory.detail||null);
 const [selected,setSelected]=useState(()=>new Map(ctx.chosen));
 const [compare,setCompare]=useState(false);
 const [loaded,setLoaded]=useState({});
 const frame=useRef(null),picker=useRef(null);
 const saveResult=React.useCallback((kind,key,data)=>setLoaded(v=>({...v,[kind]:{key,data}})),[]);
 const kinds=options[collection]||[collection];
 const visible=kinds.filter(k=>map[k]);
 const first=map[visible[0]];
 const meta=useRead(read,"research-meta",first&&first.engine==="sqlite"?{table:first.id}:null);
 const queries=Object.fromEntries(visible.map(k=>[k,queryFor(map[k],term,facets,pages[k],pages[k]?.sort)]));
 const current=visible.map(k=>({k,q:queries[k],data:loaded[k]?.key===JSON.stringify(queries[k])?loaded[k].data:null}));
 const ready=current.length&&current.every(i=>i.data);
 // Only combine domain views that resolve to one physical observation table.
 const physical=visible.length>1&&visible.every(k=>map[k].domain===k&&map[k].name==="observations"&&map[k].component===first.component&&map[k].source===first.source)
    ?tables.filter(t=>t.name==="observations"&&!t.derived&&t.component===first.component&&t.source===first.source):[];
 const combined=physical.length===1?{table:physical[0].id,term:term.trim(),facets:{...facets,domains:visible}}:null;
 const activeQuery=combined||(visible.length===1?current[0].q:null);
 const rows=ready?current[0].data.rows:[];
 const picked=[...selected.values()];
 useLayoutEffect(()=>{
   memory.settings=options;memory.detail=detail;
   const surface=frame.current.closest(".workspace-search-frame");
   surface.classList.toggle("is-profile",!!detail);
   surface.classList.toggle("is-result-reading",!!domainNames[detail?.kind]);
   if(detail)frame.current.scrollTop=0;
 },[options,detail]);
 useLayoutEffect(()=>{
   const activeFilters=collection!=="chemicals"||term.trim()||Object.keys(facets).length;
   ctx.currentScope(ready&&activeFilters?activeQuery:null)
 },[ready,collection,JSON.stringify(queries)]);
 function toggle(items,checked){
   const next=new Map(selected);
   for(const x of items)if(x){if(checked)next.set(x.id,x);else next.delete(x.id)}
   setSelected(next);ctx.select(next)
 }
 const configure=(kind,patch)=>change({pages:{...pages,[kind]:{...pages[kind],...patch}}});
 const action=(q,scope,format)=>{
   picker.current.open=false;
   exportData(q,scope,format)
 };
 function openGraph(q){network(q)}
 function choose(value){
   if(value===collection)return;
   const preserve=(value==="results"||value==="chemicals")&&(collection==="results"||collection==="chemicals");
   const carried=preserve?Object.fromEntries(Object.entries(facets).filter(([k])=>["class","species","support"].includes(k))):{};
   filter({collection:value,facets:carried});setDetail(null)
 }
 const pickKinds=collection==="results"?domains:collection==="pathways"?molecular:null;
 const actions=<div className="ws-scope-actions">
   {picked.length>0&&<><span>已选 {picked.length} 种</span><button className="ws-link" onClick={()=>toggle(picked,false)}>清空</button>
    <button className="ws-button" disabled={picked.length<2} onClick={()=>setCompare(true)}>Compare · 比较所选物质</button></>}
   {first?.compare&&collection==="chemicals"&&<button className="ws-button" disabled={!rows.length} onClick={()=>toggle(rows.map(r=>identity(first,r)),true)}>Select page · 全选本页物质</button>}
   <details className="ws-export-menu" ref={picker} onKeyDown={e=>{if(e.key==="Escape")e.currentTarget.open=false}}>
    <summary className="ws-button ws-primary">Export ⌄</summary>
    <div className="ws-export-options">
     {current.map(({q,data,k})=><React.Fragment key={k}><strong>{current.length===1?"Current filters · 当前条件":map[k].title}</strong>
      <button disabled={!data?.rows.length} onClick={()=>action(q,"page","csv")}>Current page CSV · 当前页记录</button>
      <button disabled={!data?.rows.length} onClick={()=>action(q,"filtered","csv")}>All matching CSV · 全部匹配记录</button>
      <button disabled={!data?.rows.length} onClick={()=>action(q,"filtered","xlsx")}>Excel · 全部匹配记录</button>
     </React.Fragment>)}
     {!!picked.length&&<button onClick={()=>csv(ctx,"selected-substances.csv",picked.map(({table,key,name})=>({table,key,name})),"selected_substances",{tables:[...new Set(picked.map(i=>i.table))]})}>Selected substances CSV · 已选物质</button>}
     <strong>Library · 整库</strong>
     <button onClick={()=>action({},"all","zip")}>整库 ZIP</button><button onClick={()=>action({},"all","xlsx")}>整库 Excel</button>
     <button onClick={()=>go("library")}>更多格式与版本</button>
    </div>
   </details>
 </div>;
 return <>
   <div className="ws-search-filters" hidden={!!detail}>
    <Filters table={first} kind={visible[0]} term={term} onSearch={term=>filter({term})} read={read} facets={facets} setFacets={facets=>filter({facets})}
      meta={meta.data} reset={()=>filter({term:"",facets:{}})} actions={actions}/>
    <Problem result={meta}/>
   </div>
   <div className={"ws-browser-layout"+(detail?" is-profile":"")}>
    <nav className="ws-catalog-nav" hidden={!!detail} aria-label="Database collections / 数据库目录">
     {groups.map(([id,en,zh])=><button key={id} aria-current={collection===id?"page":undefined} onClick={()=>choose(id)}><span><strong>{en}</strong><small>{zh}</small></span></button>)}
     <div className="reader-shortcuts">
       <button data-act="goto" data-id="queries" onClick={()=>go("queries")}>快速查询</button>
       <button data-act="goto" data-id="browse" onClick={()=>go("browse")}>来源与筛选</button>
       <button data-act="goto" data-id="papers" onClick={()=>go("papers")}>个人文档</button>
     </div>
    </nav>
    <section className={"ws-catalog-body"+(!detail?" is-catalog-list":"")+(!detail&&visible.length===1?" is-single-collection":"")} ref={frame}>
     {detail&&<Reader {...{ctx,detail,selected,toggle,facets,network}} key={detail.kind+":"+detail.index}
       open={setDetail} onBack={()=>setDetail(null)} compare={()=>setCompare(true)}/>}
     <div className="research-list" hidden={!!detail}>
      <div className="ws-section-title">
       <div><h2>{groups.find(g=>g[0]===collection)[1]}<small>{groups.find(g=>g[0]===collection)[2]}</small></h2></div>
       {pickKinds&&<KindChoices options={pickKinds.filter(([id])=>map[id])} selected={kinds}
        onChange={ids=>filter({[collection]:ids,facets:{}})} label={collection==="results"?"资料类别":"分子资料类别"}/>}
       {!!visible.length&&<details className="reader-tools">
        <summary aria-label="资料操作">···</summary>
        <div>{combined&&<button disabled={!ready} onClick={()=>openGraph(combined)}>Network · 全部所选类别</button>}{current.map(({k,q,data})=><button key={k} disabled={!data?.rows.length} onClick={()=>openGraph(q)}>Network · {current.length===1?"当前条件关系图":domainNames[k]||map[k].title}</button>)}
         <button data-act="goto" data-id="browse" onClick={()=>go("browse")}>按原始字段筛选</button>
         <button onClick={()=>go("inventory")}>文件明细</button></div>
       </details>}
      </div>
      {!visible.length&&<div className="ws-empty"><p>{pickKinds?.some(([id])=>map[id])?"请选择资料类别。":"当前版本尚未接入这类资料。"}</p>
        <button className="ws-link" onClick={()=>go("library")}>Data &amp; versions · 管理资料</button></div>}
      <div className={"catalog-result-list"+(visible.length===1?" is-single":"")}>
       {visible.map(k=><Result key={k} kind={k} table={map[k]} query={queries[k]} active={visible.length===1}
         settings={pages[k]||{}} onPage={page=>configure(k,page)} onSort={sort=>configure(k,{sort,offset:0})}
         {...{term,ctx,toggle,selected,saveResult}} open={setDetail}/>)}
      </div>
     </div>
    </section>
   </div>
   {compare&&<Comparison {...{ctx,picked,facets}} close={()=>setCompare(false)}/>}
 </>;
}
