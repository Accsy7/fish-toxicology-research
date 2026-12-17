import {labels as supportLabels,recordSummary,exposureText,review} from "./evidence.mjs";
import React,{useEffect,useRef,useState,useMemo} from 'react';
import {CatalogRenderer} from './renderer.js';
import {networkFigure} from './figure.mjs';
import {noFilters,observationIndex,observationScope,validateLayout,replay} from './exploration.mjs';
import {RelationScope} from './RelationScope.jsx';
import {SearchPicker} from './SearchPicker.jsx';
import {readNetworkSession,saveNetworkSession} from './catalog-session.mjs';
import {readAnimationPreferences,saveAnimationPreference,clearAnimationPreferences} from './animation-preferences.mjs';
import './style.css';
import './desktop.css';
import asset_chevron_right from "./assets/chevron-right.svg";
import asset_download from "./assets/download.svg";
import asset_maximize from "./assets/maximize.svg";
import asset_medaka_loading from "./assets/medaka-loading.svg";
import asset_minimize from "./assets/minimize.svg";
import asset_minus from "./assets/minus.svg";
import asset_pause from "./assets/pause.svg";
import asset_play from "./assets/play.svg";
import asset_plus from "./assets/plus.svg";
import asset_target from "./assets/target.svg";
import asset_type from "./assets/type.svg";
const assets={"chevron-right":asset_chevron_right,"download":asset_download,"maximize":asset_maximize,"medaka-loading":asset_medaka_loading,"minimize":asset_minimize,"minus":asset_minus,"pause":asset_pause,"play":asset_play,"plus":asset_plus,"target":asset_target,"type":asset_type};
// Reuse the original light-canvas palette; the graph's source categories stay intact.
const palette={identity:'#6b91b0',chemical:'#3c8e9b',observation:'#3c8e9b',gene:'#9386ad',protein:'#9386ad',pathway:'#9386ad',species:'#599780',taxa:'#599780',endpoint:'#b48e60',assay:'#b48e60',activity:'#b48e60',source:'#577f8e'};
const number=n=>Number(n||0).toLocaleString('en-US');
const Icon=({name})=><img className="icon" src={assets[name]} alt=""/>;
const fieldNames={chemical_id:"物质编号",entity_key:"对象标识",node_id:"节点编号",degree:"关联数",label:"名称",kind:"索引类型",source_identifier:'来源标识',source_degree:'观测关系数',record_id:'来源记录',provider:'提供方',domain:'资料领域',property_name:'指标',value:'结果数值',value_text:'原始结果',unit:'单位',temperature_c:'温度（°C）',species:'来源物种',support_type:'资料类型',review_status:'复核状态',source_url:'来源网址',asset_path:'来源文件',source_file:'来源文件',source_row:'来源行号',reference:'引用',exposure_conditions:'实验条件',gene_id:'基因编号',protein_id:'蛋白编号',pathway_id:'通路编号',taxon_id:'库内物种编号',ncbi_taxid:'NCBI TaxID',scientific_name:'科学名称',name:'名称',description:'来源描述',gene_label:'基因标签',sequence_length:'序列长度',raw_id:'原始编号',source_version:'来源版本',cid:'PubChem CID',title:'名称',identity_basis:'身份依据',source_id:'来源编号'};
const values={...supportLabels,toxicity:'毒性',properties:'理化性质',environment:'环境与体内过程',bioactivity:'生物作用'};
const prefersReducedMotion=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
// The drawer omits fields repeating the heading or object id, shows each label and value once,
// and shortens local paths and long text; "查看来源记录" (all) keeps every field verbatim.
const pathFields=new Set(['asset_path','source_file']);
const fieldText=v=>Object.hasOwn(values,v)?values[v]:(typeof v==='object'?JSON.stringify(v):String(v));
function RecordFields({node,all=false}){const seen=new Set(),list=Object.entries(node?.detail||{}).filter(([k,v])=>{if(all)return true;if(v===null||v===''||v===undefined)return false;if(!fieldNames[k]||String(v)===node.key||String(v)===node.label)return false;const id=fieldNames[k]+'|'+fieldText(v);if(seen.has(id))return false;seen.add(id);return true;}).slice(0,all?undefined:14);return <dl className={all?'record-fields':'record-fields compact'}>{list.map(([k,v])=>{const text=all?(v==null?"—":v===""?"（空字符串）":typeof v==="object"?JSON.stringify(v):String(v)):k==="exposure_conditions"?exposureText(node.detail)||"见来源字段":k==="review_status"?review(node.detail):fieldText(v),short=!all&&pathFields.has(k)?text.split(/[\\/]/).pop():text;return <React.Fragment key={k}><dt>{Object.hasOwn(fieldNames,k)?<>{fieldNames[k]}{all&&<small>{k}</small>}</>:k}</dt><dd title={!all&&(short!==text||text.length>60)&&text.length<=600?text:undefined}>{k==='source_url'&&/^https?:\/\//.test(v)?<a href={v} target="_blank" rel="noreferrer">{all?text:"查看原始来源"}</a>:short}</dd></React.Fragment>;})}</dl>;}
function SourceRecord({source,transport}){
 const [result,set]=useState(null),[attempt,retry]=useState(0),[copied,setCopied]=useState("");
 useEffect(()=>{
  const controller=new AbortController();
  set(null);
  transport({op:"record",id:source.id},controller.signal).then(info=>{
    if(!controller.signal.aborted)set(info)
  }).catch(e=>{if(!controller.signal.aborted)set({error:e.message})});
  return ()=>controller.abort()
 },[source.id,transport,attempt]);
 if(!result)return <p className="subtle" role="status">正在核对来源编号…</p>;
 const record=result.fields||source.detail||{};
 const observation=source.kind==="observation";
 const citation=[result.citation?.title||result.citation?.name||record.reference||record.provider,
  result.citation?.doi||record.doi,result.table,record.record_id||source.key,result.revision?.slice(0,12)]
  .filter(value=>value!=null&&value!==""&&!/(?:[a-z]:[\\/]|file:|\\\\)/i.test(value)).join(" · ");
 async function copyCitation(){
  try{await navigator.clipboard.writeText(citation);setCopied("已复制来源定位")}
  catch{setCopied(citation)}
 }
 return <div data-source-scope={result.scope||"error"}>
   {result.error?<p className="subtle" role="alert">{result.error} <button onClick={()=>retry(n=>n+1)}>重试</button></p>:
     <p className="subtle">{result.fields?(result.scope==="index"?"关系索引":"来源表")+" · "+result.source+" / "+result.table+" · "+result.revision.slice(0,8):"仅显示已加载字段，当前版本中未定位到唯一来源行。"}</p>}
   {observation?<><dl className="record-fields readable-fields">{recordSummary(record,result.citation).map(([key,text])=>
      <React.Fragment key={key}><dt>{key}</dt><dd>{text}</dd></React.Fragment>)}</dl>
    <details className="raw-source"><summary>{result.fields?"查看原始字段":"查看已加载字段"}</summary>
     <RecordFields node={{...source,detail:record}} all/>
    </details></>:<RecordFields node={result.fields?{...source,detail:result.fields}:source} all/>}
   {result.fields&&<div className="object-actions"><button onClick={copyCitation}>复制来源定位</button><span role="status" className="subtle">{copied}</span></div>}
   <p className="subtle">目录归属和成员注释不自动构成生物学因果关系。</p>
 </div>
}
export function CatalogNetwork({context,catalogVersion,onCurrentScope,onObservations,onTables,onRows,transport}){
 // A canvas left earlier in this page session comes back as it was when the catalog version is unchanged.
 const restored=useRef();if(restored.current===undefined)restored.current=readNetworkSession(catalogVersion);const session=restored.current,saved=session?.state||{};
 const animation=useRef();if(animation.current===undefined)animation.current=readAnimationPreferences(prefersReducedMotion());
 const canvas=useRef(),overlay=useRef(),renderer=useRef(),worker=useRef(),modal=useRef(),graph=useRef(session?.graph||{nodes:[],edges:[]}),seq=useRef(0),requestSeq=useRef(0),handlers=useRef({}),expansions=useRef(new Map(session?.expansions||[])),jobs=useRef(new Map()),layoutJob=useRef(null),latest=useRef({});
 const [meta,setMeta]=useState(()=>session?.meta||null),[busy,setBusy]=useState(()=>session?'':'正在读取资料关系'),[error,setError]=useState(''),[selected,setSelected]=useState(()=>saved.selected||null),[multi,setMulti]=useState(()=>saved.multi||0),[stats,setStats]=useState({}),[closed,setClosed]=useState(()=>saved.closed??window.innerWidth<700),[q,setQ]=useState(()=>saved.q||''),[kind,setKind]=useState(()=>saved.kind||'all'),[results,setResults]=useState(()=>saved.results||null),[searching,setSearching]=useState(false),[tab,setTab]=useState(()=>saved.tab||'explore'),[motion,setMotion]=useState(()=>animation.current.motion??(saved.reduced===prefersReducedMotion()?Boolean(saved.motion):false)),[labels,setLabels]=useState(()=>saved.labels??true),[reduced,setReduced]=useState(prefersReducedMotion),[smooth,setSmooth]=useState(()=>animation.current.smooth??(saved.smooth!==undefined&&saved.reduced===prefersReducedMotion()?saved.smooth:!prefersReducedMotion())),[fish,setFish]=useState(null),[opacity,setOpacity]=useState(()=>saved.opacity??0.085),[scale,setScale]=useState(()=>saved.scale??1),[notice,setNotice]=useState(''),[source,setSource]=useState(null),[expanded,setExpanded]=useState(()=>Object.fromEntries(expansions.current)),[expandingId,setExpandingId]=useState(''),[version,setVersion]=useState(0),[coverage,setCoverage]=useState(()=>saved.coverage??true),[help,setHelp]=useState(false);
 const [filters,setFilters]=useState(()=>saved.filters||noFilters),[restoring,setRestoring]=useState(false);
 latest.current={catalogVersion,filters,selected,multi,closed,q,kind,results,tab,motion,labels,smooth,reduced,opacity,scale,coverage};
 const pending=useRef(new Set()),alive=useRef(false);
 function changeMotion(on){setMotion(on);saveAnimationPreference('motion',on,prefersReducedMotion());}
 function changeSmooth(on){setSmooth(on);saveAnimationPreference('smooth',on,prefersReducedMotion());}
 async function request(op,params={}){
  const controller=new AbortController();
  pending.current.add(controller);
  try{
   const value=await transport({op,...params},controller.signal);
   if(!alive.current||controller.signal.aborted)throw new DOMException('Unmounted','AbortError');
   return value;
  }finally{pending.current.delete(controller);}
 }
 const notify=text=>{setNotice(text);clearTimeout(handlers.current.noticeTimer);handlers.current.noticeTimer=setTimeout(()=>setNotice(''),4500);};
 // Busy lasts while an overview, expand or locate request is unfinished or the newest layout has not replied.
 function refreshBusy(){if(!alive.current)return;let label='';for(const text of jobs.current.values())label=text;setBusy(label||layoutJob.current?.label||'');}
 function begin(label){const id={};jobs.current.set(id,label);refreshBusy();return id;}
 function end(id){jobs.current.delete(id);refreshBusy();}
 // Drawn objects keep their coordinates by id; objects still awaiting layout stay unplaced.
 function postLayout(label,reset=false){
  const r=renderer.current;if(!reset)for(const n of graph.current.nodes){const i=r?.index?.get(n.id);if(i!==undefined)n.position=[r.positions[2*i],r.positions[2*i+1]];}
  layoutJob.current={seq:++seq.current,label,reset};
  // The layout reads ids, kinds, domains, fixed positions and relations only; record details stay here.
  worker.current.postMessage({seq:seq.current,nodes:graph.current.nodes.map(n=>({id:n.id,kind:n.kind,key:n.key,domain:n.domain||n.detail?.domain,position:n.position})),edges:graph.current.edges.map(e=>({source:e.source,target:e.target,relation:e.relation}))});
  refreshBusy();
 }
 // Existing node objects are updated in place. Returns false when the response adds nothing, so no layout pass is requested.
 function materialize(value,{reset=false,label}={}){
  const key=e=>JSON.stringify([e.source,e.target,e.relation]);let added=0;
  const nodes=new Map(reset?[]:graph.current.nodes.map(n=>[n.id,n])),edges=new Map(reset?[]:graph.current.edges.map(e=>[key(e),e]));
  for(const n of value.nodes||[]){const old=nodes.get(n.id);if(old){if(!Object.keys(old.detail||{}).length||Object.keys(n.detail||{}).length)Object.assign(old,n,{detail:{...old.detail,...n.detail}});}else{nodes.set(n.id,{...n});added++;}}
  for(const e of value.edges||[])if(!edges.has(key(e))){edges.set(key(e),e);added++;}
  setVersion(v=>v+1);if(!reset&&!added)return false;
  if(nodes.size>50000||edges.size>160000)throw Error("当前画布较大，请返回全库资料关系后重新选择对象。");
  graph.current={nodes:[...nodes.values()],edges:[...edges.values()]};postLayout(label,reset);return true;
 }
 async function load(){const job=begin('正在读取资料关系');setError('');try{const raw=await request('overview');const value={...raw,modules:raw.modules.map(m=>({...m,color:palette[m.id]||m.color}))};setMeta(value);handlers.current.meta=value;expansions.current.clear();setExpanded({});setSelected(null);setMulti(0);if(renderer.current.nodes.length)renderer.current.select([],{restoreCamera:false});handlers.current.fitNext=true;materialize(value,{reset:true,label:'正在读取资料关系'});}catch(e){if(e.name!=='AbortError'&&alive.current)setError(e.message);}finally{end(job);}}
 function cancelPendingFocus(){handlers.current.focusVersion=(handlers.current.focusVersion||0)+1;handlers.current.focusAfter=null;handlers.current.focusNeighborhood=false;}
 // Applied when the layout replies; cameraVersion lets the reply leave a camera the user moved meanwhile.
 function focusLater(id,neighborhood,cameraVersion){Object.assign(handlers.current,{focusAfter:id,focusNeighborhood:neighborhood,focusCamera:cameraVersion});}
 function clearSelection(){cancelPendingFocus();setSelected(null);setMulti(0);renderer.current.select([]);}
 function choose(node,{focus=true}={}){if(!node)return;cancelPendingFocus();setSelected(node);setMulti(0);setTab('explore');const r=renderer.current;if(!r.index?.has(node.id)){focusLater(node.id,false,r.userCameraVersion);if(!materialize({nodes:[node],edges:[]},{label:'正在定位对象'})&&!layoutJob.current)postLayout('正在定位对象');}else r.select([node.id],{focus});setResults(null);if(window.innerWidth<700)setClosed(true);}
 function showNeighborhood(id,cameraVersion){const r=renderer.current;if(!r.index?.has(id))return;r.select([id]);if(cameraVersion===undefined||cameraVersion===r.userCameraVersion)r.focusNeighborhood(id);}
 // One request at a time (double-click bypasses disabled buttons). An expanded object
 // continues from its offset while more remains, otherwise only refocuses its loaded relations.
 async function expand(node=selected){
  if(!node||handlers.current.expanding)return;const state=expansions.current.get(node.id);
  if(state&&!state.more){cancelPendingFocus();showNeighborhood(node.id);return;}
  const focusVersion=handlers.current.focusVersion||0,cameraVersion=renderer.current?.userCameraVersion,job=begin('正在展开来源关系');
  handlers.current.expanding=true;setExpandingId(node.id);setError('');
  try{
   const value=await request("expand",{id:node.id,offset:state?.offset||0}),next={offset:value.nextOffset||0,more:Boolean(value.hasMore),count:value.nodes?.length||0,scopeNotice:value.scopeNotice};
   expansions.current.set(node.id,next);setExpanded(v=>({...v,[node.id]:next}));
   const focusHere=focusVersion===(handlers.current.focusVersion||0);if(focusHere)focusLater(node.id,true,cameraVersion);
   // Nothing new: refocus now, unless a pending layout still has to draw the object.
   if(!materialize(value,{label:'正在展开来源关系'})&&focusHere&&!layoutJob.current){focusLater(null,false);showNeighborhood(node.id,cameraVersion);}
   if(value.scopeNotice)notify(value.scopeNotice);
  }catch(e){if(e.name!=='AbortError'&&alive.current)setError(e.message);}
  finally{handlers.current.expanding=false;if(alive.current)setExpandingId('');end(job);}
 }
 async function doSearch(e,append=false,filter=kind,term=q){
  e?.preventDefault();
  if(!append)setTab('explore');
  const searchVersion=++requestSeq.current;
  setSearching(true);setError('');
  try{
   let value;const offset=append?results?.matches.length||0:0;
   if(filter==='all'||!moduleMap[filter]?.available||['画布检索','按测定定位'].includes(moduleMap[filter]?.status)){
     const query=term.trim().toLowerCase();
     const matches=graph.current.nodes.filter(n=>(filter==='all'||n.kind===filter)&&[n.label,n.key,n.id].join(' ').toLowerCase().includes(query));
     value={matches:matches.slice(offset,offset+40),hasMore:matches.length>offset+40,scope:'当前已加载来源切片'};
   }else value=await request("search",{kind:filter,q:term,offset});
   if(searchVersion!==requestSeq.current)return;
   setResults(append?{...value,matches:[...results.matches,...value.matches]}:value);
   if(!append){const panel=canvas.current?.closest('.catalog-network-root')?.querySelector('.drawer-body');if(panel)panel.scrollTop=0}
  }catch(e){
    if(alive.current&&e.name!=='AbortError'&&searchVersion===requestSeq.current)setError(e.message);
  }finally{if(alive.current&&searchVersion===requestSeq.current)setSearching(false)}
 }
 function moduleSelect(module){
   cancelPendingFocus();requestSeq.current++;setSearching(false);setResults(null);setKind(module.id);setQ('');
   renderer.current.select([],{restoreCamera:false});setSelected(null);setMulti(0);
   if(localCounts[module.id])renderer.current.focusKind(module.id);
   else if(module.available&&['目录检索','按编号检索'].includes(module.status))doSearch(null,false,module.id,'');
   else setTab('coverage')
 }
 const frameChange=useRef(false),beforeJoin=useRef(null);
 function changeFilters(next){
  frameChange.current=true;
  setFilters(next);
 }
 function fitView(all=false){const r=renderer.current;r.noteUserCamera();if(all===true||!r.fitScope())r.fit();}
 function reset(){beforeJoin.current=null;frameChange.current=false;setFilters(noFilters);requestSeq.current++;setSearching(false);cancelPendingFocus();setKind('all');setQ('');setResults(null);setSelected(null);setMulti(0);renderer.current.select([],{restoreCamera:false});fitView(true);}
 function download(blob,name){const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
 function saveLayout(exploration=false){
  const r=renderer.current;
  const data={format:exploration?'catalog-exploration-v1':'catalog-layout-v1',catalog:meta.catalogVersion,
   positions:r.nodes.map((n,i)=>[n.id,r.positions[2*i],r.positions[2*i+1],Boolean(n.pinned)]),
   camera:{...(r.transition?.target||r.camera)}};
  if(exploration)Object.assign(data,{selected:[...r.selected],filters,query:q,kind,opacity:Number(opacity),scale:Number(scale),labels,
   expanded:[...expansions.current].map(([id,value])=>[id,value.offset]),edges:r.edges.length});
  try{
   validateLayout(data,meta);
   const blob=new Blob([JSON.stringify(data)],{type:'application/json'});
   if(blob.size>16*1024**2)throw Error("探索文件超过 16 MiB，请仅保存布局或缩小范围。");
   download(blob,exploration?'关系探索记录.json':'关系画布布局.json');
   notify(exploration?'已保存布局、焦点、检索与筛选，未导出记录原文。':'布局已导出，来源数据未改变。');
  }catch(e){setError(e.message)}
 }
 function applyLayout(data){
  const r=renderer.current;
  if(!alive.current)return;
  let loaded=0;
  for(const [id,x,y,pinned] of data.positions){
   const i=r.index?.get(id);if(i===undefined)continue;
   r.positions[2*i]=x;r.positions[2*i+1]=y;r.nodes[i].pinned=pinned;loaded++;
  }
  if(!loaded)throw Error('当前画布没有与布局对应的对象。');
  const {x,y,z}=data.camera;
  r.noteUserCamera();r.manualCamera=true;
  if(data.format==="catalog-exploration-v1"){
   beforeJoin.current=null;frameChange.current=false;setFilters(data.filters);setKind(data.kind);setQ(data.query);setResults(null);
   setLabels(data.labels);setOpacity(data.opacity);setScale(data.scale);
   r.fit(false);r.focusReturnView=null;r.select([],{restoreCamera:false});r.select(data.selected);
   const single=data.selected.length===1?r.nodes[r.index.get(data.selected[0])]:null;
   setSelected(single);setMulti(single?0:data.selected.length);setTab('explore');
   r.manualCamera=true;r.to({x,y,z},false);
  }else r.to({x,y,z});
  r.upload();r.request();setVersion(v=>v+1);
  notify(`已恢复 ${number(loaded)} 个对象的位置${data.format==="catalog-exploration-v1"?"、展开关系和筛选。":"。"}`);
 }
 async function importLayout(e){
  const file=e.target.files[0];e.target.value='';if(!file||restoring)return;
  const job=begin("正在核对布局与来源版本");
  try{
   if(!meta||file.size>16*1024**2)throw Error("请先载入画布并选择小于 16 MiB 的布局文件。");
   setError("");const data=JSON.parse(await file.text());
   validateLayout(data,meta);if(!alive.current)return;
   if(data.format==="catalog-layout-v1"){applyLayout(data);return}
   setRestoring(true);
   const {graph:next,expanded:steps}=await replay(data,request);
   if(!alive.current)return;
   ++requestSeq.current;setSearching(false);cancelPendingFocus();
   handlers.current.restore={data,previous:graph.current,steps};
   graph.current=next;postLayout("正在恢复探索记录",true);
  }catch(e){if(alive.current){setRestoring(false);setError(e instanceof SyntaxError?"请导入有效的布局或探索 JSON。":e.message)}}
  finally{end(job)}
 }
 async function exportFigure(format){
  const r=renderer.current;
  try{
   const blob=await networkFigure(r,{meta,version:context.version,palette,filters:r.scope?.descriptions||[]},format);
   if(alive.current){download(blob,"全库资料关系."+format);notify("已导出当前视口，图内附版本、图例和关系范围。")}
  }catch(e){if(alive.current)notify(e.message)}
 }
 // Esc anywhere in the workbench clears the selection, except where Esc already means something:
 // text fields, the category menu (it closes itself) and the source dialog. The canvas handles its own.
 function workbenchKey(e){
  if(e.key!=='Escape'||e.defaultPrevented||source||e.target===canvas.current)return;
  if(e.target.closest?.('.search-picker,textarea,select,[contenteditable=""],[contenteditable="true"],input:not([type=checkbox]):not([type=radio]):not([type=range])'))return;
  if(!selected&&!multi&&!renderer.current?.selected.size)return;
  e.preventDefault();clearSelection();
 }
 // Kept on unmount; a later mount with the same catalog version restores the graph, layout, expansion offsets,
 // camera and return view, selection and settings, and requests again a layout that had not replied.
 function saveSession(){
  const r=renderer.current,h=handlers.current,s=latest.current;
  if(h.restore){graph.current=h.restore.previous;h.restore=null;layoutJob.current=null}
  if(!h.meta||!graph.current.nodes.length||!s.catalogVersion||String(s.catalogVersion)!==String(h.meta.catalogVersion)){saveNetworkSession(null);return;}
  saveNetworkSession(s.catalogVersion,{meta:h.meta,graph:graph.current,layout:r?.positions?r.snapshot():null,pending:layoutJob.current&&{label:layoutJob.current.label,reset:layoutJob.current.reset},focus:{focusAfter:h.focusAfter,focusNeighborhood:h.focusNeighborhood,focusCamera:h.focusCamera,fitNext:h.fitNext},expansions:[...expansions.current],state:{selected:s.selected,filters:s.filters,multi:s.multi,closed:s.closed,q:s.q,kind:s.kind,results:s.results,tab:s.tab,motion:s.motion,labels:s.labels,smooth:s.smooth,reduced:s.reduced,opacity:s.opacity,scale:s.scale,coverage:s.coverage}});
 }
 handlers.current.choose=choose;handlers.current.expand=expand;
 useEffect(()=>{let mounted=true;alive.current=true;
  try{
   const r=renderer.current=new CatalogRenderer(canvas.current,overlay.current,{onStats:s=>{if(mounted)setStats(s);},onSelect:(n,count)=>{cancelPendingFocus();setSelected(n);setMulti(count||0);setTab('explore');if((n||count)&&window.innerWidth<700)setClosed(false);},onExpand:n=>handlers.current.expand(n),onMove:(n,x,y)=>{n.position=[x,y];}});
   worker.current=new Worker("/catalog-worker.js");
   worker.current.onmessage=({data})=>{
    if(!mounted||data.seq!==seq.current)return;const job=layoutJob.current,h=handlers.current;layoutJob.current=null;
    try{
     if(data.error)throw Error(data.error);
     r.setData(graph.current.nodes,graph.current.edges,data.positions,data.degree,h.meta.modules,data.anchors,data.groups,data.regions,data.layoutMs,data.neighborhoods,data.overview,data.edgeStyle,{reset:job?.reset});
     if(h.restore){
      const {data:layout,steps}=h.restore;
      expansions.current=steps;setExpanded(Object.fromEntries(steps));
      applyLayout(layout);h.restore=null;setRestoring(false);
     }
     if(h.fitNext){r.fit(false);h.fitNext=false;}
     // The reply highlights the object; the camera moves only if the user has not moved it meanwhile.
     if(h.focusAfter&&r.index.has(h.focusAfter)){const still=h.focusCamera===undefined||h.focusCamera===r.userCameraVersion;r.select([h.focusAfter],{focus:still&&!h.focusNeighborhood});if(still&&h.focusNeighborhood)r.focusNeighborhood(h.focusAfter);}
     h.focusAfter=null;h.focusNeighborhood=false;
    }catch(e){if(h.restore){graph.current=h.restore.previous;h.restore=null;setRestoring(false)}setError(e.message);}
    finally{refreshBusy();}
   };
   worker.current.onerror=e=>{if(!mounted)return;
    if(handlers.current.restore){graph.current=handlers.current.restore.previous;handlers.current.restore=null;setRestoring(false)}
    layoutJob.current=null;setError(e.message||'布局计算未完成');refreshBusy();};
   r.panelClosed=latest.current.closed;r.resize();
   if(session){
    const h=handlers.current;h.meta=session.meta;Object.assign(h,session.focus);
    if(session.layout){const l=session.layout;r.setData(l.nodes,l.edges,l.positions,l.degree,l.modules,l.anchors,l.groups,l.regions,l.layoutMs,l.neighborhoods,l.overview,l.edgeStyle,{reset:true});r.restoreView(l.view);}
    if(session.pending)postLayout(session.pending.label,session.pending.reset);
    refreshBusy();
   }else load();
  }catch(e){if(e.name!=='AbortError'&&alive.current){setError(e.message);setBusy('');}}
  return()=>{mounted=false;saveSession();alive.current=false;++requestSeq.current;++seq.current;layoutJob.current=null;jobs.current.clear();clearTimeout(handlers.current.noticeTimer);for(const c of pending.current)c.abort();pending.current.clear();worker.current?.terminate();renderer.current?.destroy();};
 },[]);
 // Opening or closing the drawer keeps a manual camera and the focus return view; only an untouched overview refits.
 useEffect(()=>{const r=renderer.current;if(r){r.panelClosed=closed;r.resize();}},[closed]);
 useEffect(()=>{renderer.current?.setMotion(motion);},[motion]);
 useEffect(()=>{const query=matchMedia('(prefers-reduced-motion: reduce)'),change=e=>{clearAnimationPreferences();setReduced(e.matches);setSmooth(!e.matches);setMotion(false);};query.addEventListener?.('change',change);return()=>query.removeEventListener?.('change',change);},[]);
 // Short requests show nothing; longer ones show only the fish, centred on the first load and beside the
 // status line once a graph is drawn. It fades out unless reduced motion is preferred; the status text stays for screen readers.
 const working=Boolean(busy);
 useEffect(()=>{
  if(working){if(fish?.leaving)setFish({...fish,leaving:false});if(fish)return;const timer=setTimeout(()=>setFish({place:renderer.current?.nodes.length?'inline':'center',leaving:false}),320);return()=>clearTimeout(timer);}
  if(!fish)return;if(reduced){setFish(null);return;}if(!fish.leaving){setFish({...fish,leaving:true});return;}
  const timer=setTimeout(()=>setFish(null),200);return()=>clearTimeout(timer);
 },[working,fish,reduced]);
 useEffect(()=>{if(renderer.current){renderer.current.labels=labels;renderer.current.request();}},[labels]);
 useEffect(()=>{if(renderer.current)renderer.current.animateCamera=smooth;},[smooth]);
 useEffect(()=>{if(renderer.current){renderer.current.edgeOpacity=Number(opacity);renderer.current.nodeScale=Number(scale);renderer.current.request();}},[opacity,scale]);
 useEffect(()=>{if(!source)return;const previous=document.activeElement,dialog=modal.current;dialog.querySelector('button')?.focus();const key=e=>{if(e.key==='Escape'){e.preventDefault();setSource(null);}if(e.key==='Tab'){const items=[...dialog.querySelectorAll('button:not(:disabled),a[href],input,select,summary,[tabindex="0"]')],first=items[0],last=items.at(-1);if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus();}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus();}}};dialog.addEventListener('keydown',key);return()=>{dialog.removeEventListener('keydown',key);previous?.focus();};},[source]);
 const modules=meta?.modules||[],moduleMap=Object.fromEntries(modules.map(m=>[m.id,m]));const selectedModule=selected&&moduleMap[selected.kind];
 const localCounts=useMemo(()=>{const counts={};for(const n of graph.current.nodes)counts[n.kind]=(counts[n.kind]||0)+1;return counts;},[version]);const nodeMap=useMemo(()=>new Map(graph.current.nodes.map(n=>[n.id,n])),[version]);
 useEffect(()=>{if(meta)onRows?.(modules.map(m=>({'资料模块':m.label,'当前加载对象':localCounts[m.id]||0,'目录':m.count,'状态':m.status})));},[meta,version,onRows]);
 // Scanned only when the selection or loaded graph changes, not on every canvas stats update.
 const observationData=useMemo(()=>observationIndex(graph.current),[version]);
 const scope=useMemo(()=>observationScope(observationData,filters),[observationData,filters]);
 useEffect(()=>{
  const r=renderer.current;if(!r)return;
  r.setScope(scope);
  // Only an explicit change to the comparison moves the view. Importing
  // a study or returning to the tab must keep its saved camera.
  if(!frameChange.current)return;
  frameChange.current=false;
  const prior=beforeJoin.current;
  if(scope?.joined){
   if(!scope.nodes.size||r.scope!==scope)return;
   if(!prior)beforeJoin.current={view:{...(r.transition?.target||r.camera)},manual:r.manualCamera,width:r.width,height:r.height};
   r.noteUserCamera();r.fitScope();
   beforeJoin.current.version=r.userCameraVersion;
  }else if(prior){
   beforeJoin.current=null;
   if(prior.version===r.userCameraVersion&&prior.width===r.width&&prior.height===r.height){
    r.noteUserCamera();r.manualCamera=prior.manual;r.to(prior.view);
   }
  }
 },[scope]);
 const selectedId=selected?.id;
 const [linkCount,setLinkCount]=useState(30);
 useEffect(()=>setLinkCount(30),[selectedId,scope]);
 const links=useMemo(()=>{if(!selectedId)return [];const unique=new Map();for(const [index,edge] of graph.current.edges.entries()){if(scope&&!scope.edges.has(index))continue;if(edge.source!==selectedId&&edge.target!==selectedId)continue;const node=nodeMap.get(edge.source===selectedId?edge.target:edge.source);if(node&&!unique.has(node.id+'|'+edge.relation))unique.set(node.id+'|'+edge.relation,{edge,node});}return [...unique.values()];},[selectedId,nodeMap,scope]);
 const expansion=selected&&expanded[selected.id],drawn=Boolean(selected&&renderer.current?.index?.has(selected.id)),pinned=selected&&Boolean(nodeMap.get(selected.id)?.pinned??selected.pinned);
 function togglePin(){const r=renderer.current,i=r.index?.get(selected.id);if(i===undefined)return;const on=!r.nodes[i].pinned;r.setPinned(i,on);setSelected({...selected,pinned:on});notify(on?'位置已固定，仍可手动拖动。':'已解除固定。');}
 const fishImage=<img src={assets["medaka-loading"]} alt=""/>;
 return <div className="catalog-network-root" data-reviewed-rows>
  <section id="catalog-workbench" aria-busy={restoring} inert={restoring?true:undefined} aria-label="全库资料关系" className={closed?'drawer-closed':''} onKeyDown={workbenchKey}>
   <section className="canvas-area" aria-label="全库资料关系画布"><canvas ref={canvas} id="network-canvas" tabIndex="0" aria-label="关系画布，可拖拽、滚轮缩放，使用侧栏查询对象"/><canvas ref={overlay} className="label-canvas"/>
    <div className="canvas-heading"><h1>全库资料关系</h1><p>物质、观测与分子资料的连接</p><div className="scope-line"><span className="scope-pill">12 个资料模块</span><span>目录 {meta?.displayVersion||'…'} · 来源切片</span><button onClick={()=>{setClosed(false);setTab('coverage');}}>查看覆盖范围</button></div></div>
    <button type="button" className="catalog-more" aria-label="按表查看关系" title="按表查看关系" onClick={onTables}>···</button>
    <div className="canvas-toolbar glass" role="toolbar" aria-label="画布操作"><button aria-label={motion?"暂停动效":"启用动效"} onClick={()=>changeMotion(!motion)} aria-pressed={motion}><Icon name={motion?'pause':'play'}/>{motion?'暂停动效':'启用动效'}</button><button aria-label="标签" onClick={()=>setLabels(!labels)} aria-pressed={labels}><Icon name="type"/>标签</button><button aria-label="导出 PNG" onClick={()=>exportFigure("png")} disabled={!stats.nodes||working}><Icon name="download"/>导出 PNG</button><button aria-label="全屏" onClick={async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await document.querySelector(".catalog-network-root").requestFullscreen();}catch{notify("无法进入全屏，可使用浏览器的全屏操作。")}}}><Icon name="maximize"/>全屏</button></div>
    <div className="canvas-footer"><div className="legend"><span style={{color:palette.chemical}}>物质与观测</span><span style={{color:palette.gene}}>分子资料</span><span style={{color:palette.species}}>物种</span><span style={{color:palette.endpoint}}>指标与测定</span><span style={{color:palette.source}}>来源</span></div><div className="camera-row"><div className="glass zoom"><button aria-label="缩小" onClick={()=>renderer.current.zoom(.8)}><Icon name="minus"/></button><output>{stats.zoom||100}%</output><button aria-label="放大" onClick={()=>renderer.current.zoom(1.25)}><Icon name="plus"/></button></div><button className="glass fit" onClick={fitView}><Icon name="minimize"/>适应画布</button><button className="overview-link" onClick={reset}>回到总览</button></div><p className="canvas-hint">拖动节点自由布局 · 拖动空白平移 · Shift 框选 · 双击展开 · Esc 取消</p></div>
    <div className="view-caption">当前 {number(stats.nodes)} 个对象 · {number(stats.edges)} 条已加载关系 · 绘制 {number(stats.drawnEdges)} 条<button aria-label="图谱说明" onClick={()=>setHelp(!help)}>?</button>{fish?.place==='inline'&&<span className={'fish-loader is-inline'+(fish.leaving?' is-leaving':'')} aria-hidden="true">{fishImage}</span>}</div>
    <p className="sr-only" role="status">{busy}</p>{!busy&&!stats.nodes&&<div className="catalog-empty">{error||meta?.notes?.[0]||"暂无已接入的关系"}<button onClick={onTables}>按表查看关系</button></div>}
    {fish?.place==='center'&&<div className={'fish-loader is-center'+(fish.leaving?' is-leaving':'')} aria-hidden="true">{fishImage}</div>}
    {notice&&<div role="status" className="notice">{notice}</div>}
    {help&&<div className="help glass"><button className="close-button" aria-label="关闭说明" onClick={()=>setHelp(false)}><Icon name="chevron-right"/></button><h3>怎样阅读这张图</h3><p>点对应实际资料对象，线表示来源记录、目录归属或成员注释。颜色区分资料类别。</p><p>首屏是限定来源切片；分区大小和空间距离不表示全库比例、毒性强弱或因果关系。</p><p>使用侧栏模块切换目录检索。点击对象后可展开邻域、查看关系含义和来源。</p></div>}
   </section>
   {closed?<button className="drawer-toggle glass" aria-label="展开网络工具" aria-expanded="false" onClick={()=>setClosed(false)}><Icon name="chevron-right"/></button>:<aside className="drawer glass" aria-label="网络工具"><header className="drawer-heading"><h2>网络工具</h2><button aria-label="收起网络工具" aria-expanded="true" onClick={()=>setClosed(true)}><Icon name="chevron-right"/></button></header>
    <form className="search-form drawer-search" onSubmit={doSearch}><label className="sr-only" htmlFor="catalog-query">Search · 检索</label><div className="search-input"><input id="catalog-query" autoComplete="off" maxLength="512" placeholder="名称、来源编号、基因或通路" value={q} onChange={e=>{requestSeq.current++;setQ(e.target.value);setSearching(false);setResults(null)}}/><button aria-label="搜索" disabled={searching}>{searching?'…':'检索'}</button></div><div className="catalog-category-picker"><SearchPicker inline label="检索资料类别" ariaLabel="检索资料类别" multiple={false} clearable={false} searchable={false} selected={[kind]} options={[{id:'all',label:'当前画布中的全部类别'},...modules.map(m=>({id:m.id,label:m.label,scope:m.status}))]} suffix={option=>option.scope} triggerText={kind==='all'?'当前画布中的全部类别':`${moduleMap[kind]?.label||kind} · ${moduleMap[kind]?.status}`} onChange={ids=>{requestSeq.current++;setSearching(false);setKind(ids[0]);setResults(null);}}/></div></form>
    <div className="drawer-tabs"><button aria-pressed={tab==='explore'} onClick={()=>setTab('explore')}>探索关系</button><button aria-pressed={tab==='coverage'} onClick={()=>setTab('coverage')}>资料范围</button><button aria-pressed={tab==='appearance'} onClick={()=>setTab('appearance')}>画布设置</button></div>
    <div className="drawer-body" key={tab}>
     {error&&<div className="error" role="alert">{error}{!meta&&<button onClick={load}>重试</button>}</div>}
     {meta?.notes.map((note,i)=><p className="subtle" key={i}>{note}</p>)}
     {tab==='explore'&&<>
      {results&&<section className="search-results"><div className="section-title"><h3>检索结果</h3><button onClick={()=>setResults(null)}>关闭</button></div><p className="subtle">{results.scope} · 已返回 {number(results.matches.length)} 项</p>{results.matches.length?results.matches.map(n=><button className="result" key={n.id} onClick={()=>choose(n)}><i style={{background:moduleMap[n.kind]?.color}}/><span><strong>{n.label}</strong><small>{moduleMap[n.kind]?.label} · {n.key}</small></span></button>):<p className="empty">没有匹配对象。可尝试精确来源编号或切换资料类别。</p>}{results.hasMore&&<button className="more" disabled={searching} onClick={e=>doSearch(e,true)}>继续读取</button>}</section>}
      {context?.available&&<div className="current-query-entry"><span>{context.summary||'Search 当前筛选范围'}</span><button onClick={onCurrentScope}>查看当前筛选关系</button></div>}
      <RelationScope index={observationData} filters={filters} scope={scope} change={changeFilters} choose={choose} preview={setSource}/>
      {selected?<section className="object-panel"><div className="section-title"><span className="object-type" style={{color:selectedModule?.color}}>{selectedModule?.label}</span><button onClick={clearSelection}>清除</button></div><h3 className="object-name">{selected.label}</h3><div className="object-id">{selected.key}</div><div className="object-actions"><button className="primary" disabled={Boolean(expandingId)||(Boolean(expansion)&&!expansion.more&&!drawn)} onClick={()=>expand(selected)}>{!expansion?'展开关系':expansion.more?'继续展开':'聚焦关系'}</button><button disabled={!drawn} onClick={togglePin}>{pinned?'解除固定':'固定位置'}</button><button onClick={()=>setSource(nodeMap.get(selected.id)||selected)}>查看来源记录</button></div>{expansion?.scopeNotice&&<p className="subtle">{expansion.scopeNotice}</p>}<div className="section-title"><h3>直接关系</h3><span>{number(links.length)} 条{scope?"符合筛选":"已加载"}</span></div><div className="relations">{links.slice(0,linkCount).map(({node,edge})=><div className="relation-row" key={node.id+edge.relation}><button className="relation" title={node.label} onClick={()=>choose(node)}><small>{edge.label} · {moduleMap[node.kind]?.label}{node.kind==="observation"&&node.label!==node.key?" · "+node.key:""}</small><strong>{node.label}</strong></button><button className="peek-source" aria-label={"预览来源 "+node.key} onClick={()=>setSource(node)}>预览</button></div>)}{links.length>linkCount&&<button className="relation" onClick={()=>setLinkCount(n=>n+30)}>继续查看直接关系 · 还剩 {number(links.length-linkCount)} 条</button>}{!links.length&&<p className="empty">{scope?"当前筛选内没有直接关系，可清除筛选或展开关系。":"点击“展开关系”读取这个对象的来源邻域。"}</p>}</div><RecordFields node={selected}/></section>:<section className="explore-intro"><div className="section-title"><h3>{multi>1?`已框选 ${multi} 个对象`:'从一个对象开始'}</h3>{multi>1&&<button onClick={clearSelection}>清除</button>}</div><p>点选画布中的节点，或搜索一个来源编号，逐层查看它连接的资料。</p><div className="examples">{meta?.examples.map(e=><button key={e.id} onClick={()=>{const n=nodeMap.get(e.id);if(n)choose(n);}}>{e.label}<Icon name="chevron-right"/></button>)}</div><details open={coverage} onToggle={e=>setCoverage(e.currentTarget.open)}><summary>资料模块 <span>图上 / 目录</span></summary>
        <div className="module-compact">{modules.map(m=>{
          const count=localCounts[m.id]||0,lookup=!count&&['目录检索','按编号检索'].includes(m.status);
          const directory=m.count??(m.status==="未接入"?"未接入":m.status==="画布检索"?"仅画布":m.status==="按测定定位"?"按测定":"未计数");
          return <button key={m.id} data-module={m.id} onClick={()=>moduleSelect(m)} title={m.note}
            aria-label={m.label+"，图上 "+number(count)+" 个对象，目录 "+directory+(m.count!=null?" "+m.unit:"")+(lookup?"，查目录":"")}>
             <i style={{background:m.color}}/><span>{m.label}</span>
             <small>{number(count)} / {directory}{lookup&&<em>查目录</em>}</small></button>
        })}</div></details>
        <p className="subtle">图上为已加载对象，目录为来源条目。各模块分别计数。</p></section>}
     </>}
     {tab==='coverage'&&<section className="coverage-panel"><h3>全库目录，分层读取</h3><button className="more" onClick={onObservations} disabled={!context.atlas}>打开完整观测关系图</button>
        {!context.atlas&&<p>还需接入完整观测索引。</p>}<button className="more" onClick={onTables}>按表查看关系</button>
        <p>首屏为已接入来源的分层切片。点击类别可定位画布区域并切换检索范围。</p>{modules.map(m=><button className="module-card" key={m.id} onClick={()=>{setTab('explore');moduleSelect(m);}}><div><i style={{background:m.color}}/><strong>{m.label}</strong><span>{m.status}</span></div><b>图上 {number(localCounts[m.id])} <small>个对象</small>　目录 {m.count??(m.available?'未计数':'未接入')} <small>{m.count!=null?m.unit:''}</small></b><p>{m.note}</p></button>)}<p className="subtle">仅在有对应目录时跨页检索。画布检索只包含已加载的对象。各模块计数不能相加为去重对象数。</p></section>}
     {tab==='appearance'&&<section className="appearance"><h3>显示与操作</h3><label className="switch"><span>平滑镜头</span><input type="checkbox" checked={smooth} onChange={e=>changeSmooth(e.target.checked)}/></label><p className="subtle">定位对象和展开关系时平滑移动；关闭后直接切换视图。</p><label className="switch"><span>节点动效</span><input type="checkbox" checked={motion} onChange={e=>changeMotion(e.target.checked)}/></label><label className="switch"><span>显示标签</span><input type="checkbox" checked={labels} onChange={e=>setLabels(e.target.checked)}/></label><label className="range">连线清晰度<input aria-label="连线清晰度" type="range" min=".005" max=".12" step=".005" value={opacity} onChange={e=>setOpacity(e.target.value)}/></label><label className="range">节点大小<input aria-label="节点大小" type="range" min=".7" max="2" step=".1" value={scale} onChange={e=>setScale(e.target.value)}/></label><details><summary>保存与恢复布局</summary><p className="subtle">布局只保留位置、固定状态与镜头。探索记录还包含对象编号、检索词、筛选和展开步骤，请妥善保管。同版资料可在本机重新读取。</p>
        <div className="object-actions">
          <button onClick={()=>saveLayout(false)} disabled={!stats.nodes||working}>导出布局</button>
          <button onClick={()=>saveLayout(true)} disabled={!stats.nodes||working}>保存探索记录</button>
          <label className="file-button">导入布局或探索<input type="file" disabled={working} accept="application/json" onChange={importLayout}/></label></div></details><details><summary>导出研究图件</summary>
        <p className="subtle">保留当前视口、图例和筛选范围。标明已加载与绘制数量，部分线条可能在视口外。分享前请检查图中标签。</p>
        <div className="object-actions">
          <button disabled={!stats.nodes||working} onClick={()=>exportFigure("png")}>高清 PNG</button>
          <button disabled={!stats.nodes||working} onClick={()=>exportFigure("svg")}>导出 SVG</button>
        </div></details><details><summary>本机性能记录</summary><dl className="record-fields"><dt>当前对象</dt><dd>{number(stats.nodes)}</dd><dt>当前关系</dt><dd>{number(stats.edges)}</dd><dt>绘制提交 P95</dt><dd>{stats.drawP95?.toFixed(1)} ms</dd><dt>活跃帧间隔 P95</dt><dd>{stats.frameP95?.toFixed(1)} ms</dd><dt>顶点缓冲</dt><dd>{stats.bufferMB?.toFixed(1)} MB</dd></dl><p className="subtle">当前浏览器测量；提交耗时不等于 GPU 完成时间，缓冲大小不等于整体内存。</p></details></section>}
    </div>
   </aside>}
  </section>
  {source&&<div className="modal-scrim" onClick={()=>setSource(null)}><section ref={modal} className="source-modal glass" role="dialog" aria-modal="true" aria-label="来源记录" onClick={e=>e.stopPropagation()}><div className="section-title"><h2>来源记录</h2><button onClick={()=>setSource(null)}>关闭</button></div><h3>{source.label}</h3><p className="object-id">{source.key}</p><SourceRecord source={source} transport={transport}/></section></div>}
  <output className="qa-state" data-testid="canvas-state" data-nodes={stats.nodes||0} data-edges={stats.edges||0} data-camera-x={stats.camera?.x} data-camera-y={stats.camera?.y} data-camera-z={stats.camera?.z} data-camera-ms={stats.cameraMs||0} data-transitioning={!!stats.transitioning} data-selection={selected?.id||''} data-focus-level={stats.focusLevel||0} data-motion={motion} data-motion-level={stats.motionLevel||0} data-smooth={smooth} data-reduced={reduced} data-layout-ms={stats.layoutMs} data-drawn-edges={stats.drawnEdges} data-common={scope?.common.length??0} data-matching={scope?.edges.size??stats.edges} data-draw-p95={stats.drawP95} data-frame-p95={stats.frameP95} data-drag-p95={stats.dragP95} data-version={version} data-regions={JSON.stringify(stats.regions||[])} data-labels={JSON.stringify(stats.labels||[])}/>
 </div>;
}
