import React,{useEffect,useMemo,useRef,useState} from 'react';
import {NetworkCanvas} from './NetworkCanvas.jsx';
import {SearchPicker} from '../SearchPicker.jsx';
import {recordSummary,describeQuery} from '../evidence.mjs';
import {provenance,fileName} from '../provenance.mjs';
import {groupNetwork,kindLabels} from './model.mjs';
import {createStore,titles,names,saveCsv,downloadJSON} from './store.mjs';

const number=n=>(n||0).toLocaleString("en-US");
const initial={data:{nodes:[],edges:[]},loaded:0,loading:true,complete:false,phase:"querying"};
const labels=[...new Set(Object.values(names))];

// Publish progressively. Continue in bounded batches on very large scopes,
// preserving each table's stable ordering and never claiming a partial result is complete.
function useCollection(query,tables,read){
 const [revision,retry]=useState(0),[state,set]=useState(initial);
 const job=useRef(null);
 useEffect(()=>{
  const store=createStore(tables),controller=new AbortController();
  const signal=controller.signal;
  const table=tables.find(t=>t.id===query.table);
  let offset=query.offset||0,limit=query.single?1:table?.indexed?40:180;
  let published=0;
  function publish(extra){const data=store.snapshot();set({query,data,loaded:data.loaded,complete:false,...extra});}
  async function load(){
    if(signal.aborted||job.current?.busy)return;
    job.current.busy=true;
    set(v=>({...v,loading:true,phase:"querying",cancelled:false,paused:false}));
    let ceiling=store.size+12000;
    try{
     do{
       const params={...query,offset,limit,scoped:true};
       delete params.single;
       let page;
       try{page=await read(params,signal)}
       catch(error){
        if(!signal.aborted&&limit>1&&error.message?.includes("内容过长")){
          limit=Math.max(1,Math.floor(limit/2));continue;
        }
        throw error
       }
       if(signal.aborted)return;
       store.append(page);
       if(page.next==null||query.single){
         publish({complete:true,phase:"complete"});return;
       }
       if(page.next<=offset)throw new Error("资料读取位置没有前进，请核对关系索引。");
       offset=page.next;
       if(store.size>=ceiling){
        publish({paused:true,phase:"paused"});return;
       }
       if(performance.now()-published>250){
        published=performance.now();publish({loading:true,phase:"streaming"});
       }
     }while(!signal.aborted);
    }catch(error){
      if(!signal.aborted)publish({error:error.message||"读取关系索引时发生错误。",phase:"error"});
    }finally{if(!signal.aborted)job.current.busy=false;}
  }
  job.current={load,cancel(){controller.abort();publish({cancelled:true,phase:"cancelled"})}};
  set(initial);load();
  return ()=>controller.abort()
 },[query,tables,read,revision]);
 return {...(state.query===query?state:initial),cancel:()=>job.current?.cancel(),retry:()=>retry(x=>x+1),resume:()=>job.current?.load()};
}
function SourceFields({record}){
 if(!record)return null;
 return <>{(record.record_id!=null||record.support_type)&&<dl className="sn-record sn-facts">
    {recordSummary(record).map(([key,value])=><React.Fragment key={key}><dt>{key}</dt><dd>{value}</dd></React.Fragment>)}</dl>}
   <details className="ws-disclosure"><summary>来源字段</summary>
  <dl className="sn-record">{Object.entries(record).filter(([,v])=>v!=null).map(([key,value])=>
   <React.Fragment key={key}><dt>{key}</dt><dd>{typeof value==="object"?JSON.stringify(value):String(value)}</dd></React.Fragment>)}</dl></details></>
}
function Filters({query,tables,onChange}){
 const [term,setTerm]=useState(query.term||"");
 useEffect(()=>setTerm(query.term||""),[query]);
 const captions={chemical:"物质",class:"类别",species:"物种",support:"资料类型",stage:"发育阶段",domains:"资料类别",assertion:"判断范围",endpoint:"指标"};
 const applied=Object.entries(query.facets||{});
 function reset(table){
   onChange({table,term:"",offset:0,token:query.token});
 }
 function submit(e){
   e.preventDefault();
   const {table,token,filters,facets,sort,desc}=query;
   onChange({table,token,filters,facets,sort,desc,term:term.trim(),offset:0})
 }
 return <form className="sn-tool-section sn-form" onSubmit={submit}>
  <label className="sn-field">Search · 检索<input type="search" aria-label="检索关系对象" maxLength={512} placeholder="在当前表中检索名称或编号" value={term} onChange={e=>setTerm(e.target.value)}/></label>
  <div className="sn-selection-actions"><button type="button" className="ws-link" onClick={()=>reset(query.table)}>Reset · 重置</button>
  <button type="submit" className="ws-link">检索</button></div>
  <details className="sn-display-settings"><summary>资料表与筛选条件{applied.length||query.filters?.length?" · "+(applied.length+(query.filters?.length||0)):""}</summary>
   <select aria-label="关系资料表" value={query.table} onChange={e=>reset(e.target.value)}>
    {tables.map(t=><option value={t.id} key={t.id}>{t.title} · {t.name} ({t.component})</option>)}
   </select>
   {query.single&&<p>当前仅显示这一条来源记录及其关联对象。</p>}
   {query.focus&&<p>对象标识　{query.focus.value}</p>}
   {applied.map(([k,v])=><p key={k}>{captions[k]||k}　{(Array.isArray(v)?v:[v]).map(x=>k==="domains"?titles[x]||x:k==="support"?x==="all"?"全部非预测资料":names[x]||x:x).join("、")}</p>)}
   {query.filters?.map((f,i)=><p key={i}>{describeQuery({filters:[f]})}</p>)}
  </details>
 </form>
}
function PageList({items,identity,render,label,pageSize=50}){
 const [page,setPage]=useState(0),last=Math.max(0,Math.ceil(items.length/pageSize)-1),current=Math.min(page,last);
 useEffect(()=>setPage(0),[identity]);
 return <><div className="sn-item-list">{items.slice(current*pageSize,(current+1)*pageSize).map(render)}</div>{items.length>pageSize&&<nav className="sn-item-pages" aria-label={label+'分页'}><button className="ws-link" disabled={!current} onClick={()=>setPage(current-1)}>上一页</button><span>{current+1} / {last+1}</span><button className="ws-link" disabled={current===last} onClick={()=>setPage(current+1)}>下一页</button></nav>}</>;
}


export function ScopedNetwork({initialQuery,tables,components,software,onOpen,read,onQuery,example}){
 const [query,setQuery]=useState(initialQuery);
 const table=tables.find(t=>t.id===query.table);
 const requestKey=JSON.stringify(query),request=useCollection(query,tables,read),data=request.data;
 const sourceRevision=components.find(c=>c.key===table?.component)?.revision;
 const summary=describeQuery(query);
 const [showScope,setShowScope]=useState(false);
 const drawerRef=useRef(null),lastFocus=useRef(false);
 const scopeTitle=titles[table?.domain||table?.name]||(table?.title||"资料")+"关系";
 function change(value){onQuery(value);setQuery(value);}
 const [mode,setMode]=useState('overview'),[expanded,setExpanded]=useState(new Set()),[selected,setSelected]=useState(null),[drawer,setDrawer]=useState(()=>window.innerWidth>760),[tool,setTool]=useState('filters'),[edge,setEdge]=useState(null),[hiddenTypes,setHiddenTypes]=useState([]),[checked,setChecked]=useState([]),[selectionSearch,setSelectionSearch]=useState(''),[displayLimit,setDisplayLimit]=useState(''),[draftLimit,setDraftLimit]=useState('');
 useEffect(()=>{setSelected(null);setEdge(null);setExpanded(new Set());setChecked([]);setShowScope(false);},[requestKey]);
 const filtered=useMemo(()=>{
  if(!hiddenTypes.length&&!checked.length)return {nodes:data.nodes,edges:data.edges};
  const hidden=new Set(hiddenTypes),picked=new Set(checked);
  let edges=data.edges.filter(e=>!hidden.has(e.support_type));
  const recordKey=e=>e.record_key;
  if(picked.size){const records=new Set(edges.filter(e=>picked.has(e.source)||picked.has(e.target)).map(recordKey));edges=edges.filter(e=>records.has(recordKey(e)));}
  const ids=new Set();for(const e of edges){ids.add(e.source);ids.add(e.target);}
  const originalIds=new Set();if(hidden.size)for(const e of data.edges){originalIds.add(e.source);originalIds.add(e.target);}
  const nodes=picked.size?data.nodes.filter(n=>ids.has(n.id)||picked.has(n.id)):hidden.size?data.nodes.filter(n=>ids.has(n.id)||!originalIds.has(n.id)&&!hidden.has(n.support_type||n.record?.support_type)):data.nodes;
  return {nodes,edges};
 },[data,hiddenTypes,checked]);
 const visible=useMemo(()=>{
  const n=Number(displayLimit);
  if(!n||n>=filtered.nodes.length)return filtered;
  const nodes=filtered.nodes.slice(0,n),ids=new Set(nodes.map(x=>x.id));
  return {nodes,edges:filtered.edges.filter(e=>ids.has(e.source)&&ids.has(e.target))};
 },[filtered,displayLimit]);
 const graph=useMemo(()=>{
  if(mode==='all')return visible;

  return groupNetwork(visible,mode,expanded);
 },[data,visible,mode,expanded,hiddenTypes,checked,displayLimit]);
 const byId=useMemo(()=>data.nodeById||new Map(data.nodes.map(n=>[n.id,n])),[data]);
 const node=selected?(byId.get(selected)||graph.nodes.find(x=>x.id===selected)):null,drawnEdge=edge?(data.edgeById?.get(edge)||graph.edges.find(x=>x.id===edge)):null;
 const sourceEdges=useMemo(()=>{if(!drawnEdge)return [];if(!drawnEdge.edge_ids)return [drawnEdge];if(data.edgeById)return drawnEdge.edge_ids.map(id=>data.edgeById.get(id)).filter(Boolean);const ids=new Set(drawnEdge.edge_ids);return data.edges.filter(e=>ids.has(e.id));},[data,drawnEdge]);
 const selectables=useMemo(()=>{const term=selectionSearch.trim().toLocaleLowerCase();return term?data.nodes.filter(n=>String(n.label||n.id).toLocaleLowerCase().includes(term)):data.nodes;},[data,selectionSearch]);
 const checkedSet=useMemo(()=>new Set(checked),[checked]);
 const grouped=graph.nodes.length!==visible.nodes.length;
 const displayRestricted=visible.nodes.length<filtered.nodes.length;
 const status=request.loading?(request.phase==="streaming"?"正在读取全部匹配资料":"正在查询匹配资料"):request.cancelled?"已停止，仅显示已读取的资料":request.error?"读取未完成":request.paused?"已分批读取部分资料":request.complete?(query.single?"已读取当前记录":"全部匹配资料已读取"):"等待查询";
 function inspect(id){setSelected(id);setEdge(null);setTool('details');setDrawer(true);}
 function expand(id){setExpanded(v=>new Set([...v,id]));setSelected(null);setEdge(null);}
 function trace(){
   const {token,limit,offset,...scope}=query;
   return provenance({software,example,tables,components},"network_relations",{
     ...scope,...(query.single?{limit,offset}:{}),loaded_source_records:request.loaded,
     selected_count:checked.length,hidden_support_types:hiddenTypes
   },!!request.complete)
 }
 function toggleDrawer(show){lastFocus.current=true;setDrawer(show)}
 useEffect(()=>{
   if(lastFocus.current){
     drawerRef.current?.querySelector(".sn-drawer-header button,.sn-drawer-rail button")?.focus({preventScroll:true});
     lastFocus.current=false
   }
 },[drawer]);
 function exportJSON(){
  const keys=new Set(filtered.edges.map(e=>e.record_key));
  const {token,...scope}=query;
  const meta=trace();
   downloadJSON(fileName("network.json",meta),{query:scope,relationship_scope:scopeTitle,example,provenance:meta,
   complete:!!request.complete,cancelled:!!request.cancelled,error:request.error||null,
   loaded_source_records:request.loaded,selected_node_ids:checked,hidden_support_types:hiddenTypes,
   display_node_limit:displayLimit?Number(displayLimit):null,nodes:filtered.nodes,edges:filtered.edges,
   record_references:[...keys].map(key=>({key,record:data.recordById?.get(key)}))});
 }
 function applyDisplayLimit(){const value=draftLimit.trim(),n=Number(value);if(!value){setDisplayLimit('');return;}if(Number.isSafeInteger(n)&&n>0)setDisplayLimit(String(n));}
 return <section className={'scoped-network sn-workbench sn-live-network'+(drawer?' is-drawer-open':'')} data-network-stream-phase={request.phase} data-network-complete={request.complete}>
  <div className="sn-canvas-area">
   <div className="sn-workbench-heading"><div><h2>{scopeTitle}</h2>
    <p className="sn-query-context">
      <button type="button" className="sn-context-toggle" title="查看范围与来源版本" aria-expanded={showScope}
        aria-controls="scope-versions" onClick={()=>setShowScope(v=>!v)}
        onKeyDown={e=>{if(e.key==="Escape")setShowScope(false)}}>
        当前{query.single?"记录":query.focus?"对象":"筛选"}范围{example?" · 示例":""} · {sourceRevision?.slice(0,8)}{summary?" · "+summary:""}
      </button>
    </p>
    <div id="scope-versions" role="region" aria-label="范围与来源版本" hidden={!showScope} tabIndex={0}
      onKeyDown={e=>{if(e.key==="Escape"){setShowScope(false);e.currentTarget.previousElementSibling.firstElementChild.focus()}}}>
      <strong>{table?.title||table?.name}</strong>　{summary||"未设置其他条件"}<br/>版本　{sourceRevision}
    </div>
    <p role="status">{status} · {number(request.loaded)} 条记录</p></div>
    <div className="sn-read-actions">
     {request.loading?<button className="ws-link" onClick={request.cancel}>取消读取</button>:
      request.paused?<button className="ws-link" onClick={request.resume}>继续读取</button>:
      (request.cancelled||request.error)&&<button className="ws-link" onClick={request.retry}>重新读取</button>}
    </div></div>
   {request.error&&<p className="sn-read-error" role="alert">{request.error}</p>}
   <div className="sn-canvas-summary">
    <span>{grouped&&<>{number(graph.nodes.length)} 个画布节点 · </>}{number(visible.nodes.length)}{displayRestricted&&<> / {number(filtered.nodes.length)}</>} 个对象 · {number(visible.edges.length)} 条关系</span>
    {displayRestricted&&<span>仅限制画布显示，数据导出仍按筛选结果</span>}
   </div>
   <div className="sn-figure"><div className="sn-source-frame">
    <NetworkCanvas key={requestKey} nodes={graph.nodes} edges={graph.edges} selected={selected} onNode={inspect} onEdge={id=>{setEdge(id);setSelected(null);setTool('details');setDrawer(true);}} onExpand={expand} layoutKey={mode+requestKey+displayLimit} streaming={request.loading} label="关系画布" emptyContent={<div><h3>{request.loading?status:request.error||'当前范围没有关系记录'}</h3></div>}/>
   </div></div>
   <div className="sn-legend"><span>{node?"已选　"+node.label:drawnEdge?"关系　"+drawnEdge.relation:grouped?"双击分组展开，点击节点或连线查看资料":"点击节点或连线查看资料"}</span></div>
  </div>
  <aside ref={drawerRef} onKeyDown={event=>{
     if(event.key==="Escape"&&drawer&&!event.defaultPrevented&&!event.target.closest(".search-picker.is-open")){
       event.preventDefault();toggleDrawer(false)
     }
   }} className={'sn-drawer'+(drawer?'':' is-collapsed')} aria-label="网络工具栏">{drawer?<>
   <header className="sn-drawer-header"><strong>网络工具</strong><button aria-label="收起网络工具" aria-expanded="true" onClick={()=>toggleDrawer(false)}>›</button></header>
   <nav className="sn-drawer-tabs" role="tablist" aria-label="网络工具" onKeyDown={event=>{
      if(!["ArrowLeft","ArrowRight","Home","End"].includes(event.key))return;
      event.preventDefault();
      const tabs=[...event.currentTarget.querySelectorAll("button")],current=tabs.indexOf(event.target);
      const next=event.key==="Home"?0:event.key==="End"?tabs.length-1:(current+(event.key==="ArrowLeft"?-1:1)+tabs.length)%tabs.length;
      tabs[next].focus();tabs[next].click()
    }}>{[['filters','范围与筛选'],['selection','对象勾选'],['details','节点与连线'],['export','导出']].map(([id,name])=><button role="tab" key={id} id={"tool-"+id} aria-controls="network-options" tabIndex={tool===id?0:-1} aria-selected={tool===id} onClick={()=>setTool(id)}>{name}</button>)}</nav>
   <div className="sn-drawer-content" role="tabpanel" id="network-options" aria-labelledby={"tool-"+tool}>
    {tool==='filters'&&<>
     <Filters query={query} tables={tables} onChange={change}/>
     <section className="sn-tool-section sn-display-options"><SearchPicker label="节点显示" ariaLabel="节点显示" options={[{id:'overview',label:'按类型合并'},{id:'all',label:'展开全部对象'}]} selected={[mode]} multiple={false} searchable={false} clearable={false} inline onChange={v=>{setMode(v[0]);setExpanded(new Set());}}/>
      <details className="sn-display-settings"><summary>更多显示设置</summary><label className="sn-field">最多显示对象数<input type="number" min="1" step="1" aria-label="最多显示对象数" placeholder="不限" value={draftLimit} onChange={e=>setDraftLimit(e.target.value)} onBlur={applyDisplayLimit} onKeyDown={e=>{if(e.key==='Enter'){applyDisplayLimit();e.currentTarget.blur();}}}/></label><p>留空显示全部。此设置只改变画布，资料查询和导出保留当前完整范围。</p>{displayLimit&&<button className="ws-link" onClick={()=>{setDraftLimit('');setDisplayLimit('');}}>显示全部对象</button>}</details>
     </section>
     <section className="sn-tool-section"><h3>显示资料类型</h3>
      {[...new Set([...labels,...data.edges.map(e=>e.support_type).filter(Boolean)])].map(key=>
       <label className="ws-check" key={key}><input type="checkbox" checked={!hiddenTypes.includes(key)}
        onChange={e=>setHiddenTypes(v=>e.target.checked?v.filter(x=>x!==key):[...v,key])}/>{key}</label>)}
     </section>
    </>}
    {tool==='selection'&&<section className="sn-tool-section"><h3>已读取对象</h3><label className="sn-field">查找对象<input type="search" aria-label="筛选网络对象" value={selectionSearch} onChange={e=>setSelectionSearch(e.target.value)}/></label><div className="sn-selection-actions"><button className="ws-link" onClick={()=>setChecked(selectables.map(n=>n.id))}>全选匹配对象</button><button className="ws-link" onClick={()=>setChecked([])}>清除勾选</button></div><p>{number(checked.length)} 个已选 / {number(selectables.length)} 个匹配对象{request.loading?' · 正在继续读取':''}</p><PageList items={selectables} identity={selectionSearch+requestKey} label="网络对象" render={n=><label className="ws-check live-node-link" key={n.id}><input type="checkbox" aria-label={'勾选 '+n.label} checked={checkedSet.has(n.id)} onChange={e=>setChecked(v=>e.target.checked?[...v,n.id]:v.filter(id=>id!==n.id))}/><span>{n.label}<small>{kindLabels[n.kind]||n.kind}</small></span></label>}/></section>}
    {tool==='export'&&<section className="sn-tool-section sn-exports"><h3>关系数据</h3><p>{number(filtered.nodes.length)} 个对象，{number(filtered.edges.length)} 条关系。{request.complete?'当前查询已完成。':'当前导出包含已读取的资料。'}</p><button onClick={exportJSON}>JSON <span>对象、关系与来源编号</span></button><button onClick={()=>saveCsv('network-relations.csv',filtered.edges,byId,trace(),checkedSet)}>CSV <span>关系明细</span></button><p>PNG 可从画布上方工具栏导出。</p></section>}

    {tool==='details'&&<section className="sn-detail">{node?<><h3>{node.label}</h3><p>{kindLabels[node.kind]||node.kind}</p>
     {node.isGroup?<><button className="ws-button" onClick={()=>expand(node.id)}>展开 {number(node.member_ids.length)} 个成员</button>
      <PageList items={node.member_ids} identity={node.id} label="分组成员" render={id=>
       <button className="ws-link live-node-link" key={id} onClick={()=>inspect(id)}>{byId.get(id)?.label||id}</button>}/></>:
      <>{node.record&&<button className="ws-button" onClick={()=>onOpen(node)}>打开资料详情</button>}
       {node.focus&&<button className="ws-link" onClick={()=>change({table:query.table,focus:node.focus,token:query.token})}>展开关联记录</button>}
       <SourceFields key={node.id} record={node.record}/>
       <PageList items={filtered.edges.filter(e=>e.source===node.id||e.target===node.id)} identity={node.id} label="相关对象" pageSize={20} render={e=>{
        const other=byId.get(e.source===node.id?e.target:e.source);
        return <button key={e.id} className="ws-link live-node-link" onClick={()=>inspect(other.id)}>{other.label}<small>{e.relation}</small></button>;
       }}/></>}
      </>:sourceEdges.length?<><h3>{drawnEdge.relation}</h3><p>{number(sourceEdges.length)} 条来源关系</p>
       <PageList items={sourceEdges} identity={drawnEdge.id} label="来源关系" pageSize={20} render={e=>
        <div key={e.id} className="live-edge-record"><strong>{e.support_type||e.source_title}</strong><p>{e.record_id}</p>
         <SourceFields record={data.recordById?.get(e.record_key)}/></div>}/></>:
       <><p>点击画布节点或连线查看资料。</p>
        <PageList items={graph.nodes} identity={requestKey+mode} label="画布节点" pageSize={20}
         render={n=><button key={n.id} className="ws-link live-node-link" onClick={()=>inspect(n.id)}>{n.label}{n.isGroup?" · "+number(n.count):""}</button>}/></>}
     </section>}
   </div>
  </>:<div className="sn-drawer-rail"><button aria-label="展开网络工具" aria-expanded="false" onClick={()=>toggleDrawer(true)}>‹</button>{[['filters','筛选'],['selection','勾选'],['details','详情'],['export','导出']].map(([id,name])=><button key={id} aria-pressed={tool===id} onClick={()=>{setTool(id);toggleDrawer(true);}}>{name}</button>)}</div>}</aside>
 </section>;
}
