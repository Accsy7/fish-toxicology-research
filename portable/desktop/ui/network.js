"use strict";
// Only local, verified relationships are drawn. Space, degree and motion carry no scientific meaning.
const graphColors={toxicity:"#398ba0",properties:"#b89266",environment:"#58937e",bioactivity:"#9282ad",
  record:"#628599",chemical:"#27868f",species:"#548f77",source:"#66879b",endpoint:"#b99162",other:"#8f82aa"};
const graphTypes={record_key:"记录编号",identifier:"来源标识",category:"家族",dtxsid:"物质",chemical:"物质",cid:"物质",cas:"CAS",aid:"测定",sid:"物质",species:"物种",taxon:"物种",taxid:"物种",
  endpoint:"指标",target:"靶点",record:"记录",source:"来源",protein:"蛋白",gene:"基因",pathway:"通路",document:"文档",term:"GO",name:"名称"};
const domains={toxicity:"毒性",properties:"理化性质",environment:"环境与体内过程",bioactivity:"生物作用"};

function graphType(n){return graphTypes[n.kind]||n.kind}
function graphClass(n){
  if(n.kind==="record"&&domains[n.row?.domain])return n.row.domain;
  if(["chemical","cid","sid","cas"].includes(n.kind))return "chemical";
  if(["species","taxon","taxid"].includes(n.kind))return "species";
  return graphColors[n.kind]?n.kind:"other"
}
function networkView(){
  return targetView("network","从一条记录开始","接入资料后可查看来源和关联对象。也可以先体验示例库。")
}
const graphTool=(act,title,symbol)=>`<button type="button" title="${esc(title)}" aria-label="${esc(title)}" class="icon quiet" data-act="ws-graph-${act}">${icon(symbol)}</button>`;
// The form is shared by both progressive canvases. Park it outside #graph-content
// before an asynchronous redraw so an empty result still offers a way to search.
function detachLayerTools(dst){
  const form=$("#graph-form");
  if(form&&dst.contains(form))dst.before(form)
}
function mountLayerTools(dst){
  const box=$(".graph-box",dst),aside=$(".graph-inspector",box);
  aside.id="layer-inspector";
  const tools=document.createElement("div");
  tools.className="layer-reader";
  tools.append(...aside.childNodes);
  const query=document.createElement("details");
  query.className="layer-query";
  query.innerHTML="<summary>范围与筛选</summary>";
  const form=$("#graph-form"),q=work.graphQuery;
  $(".layer-restrictions",form)?.remove();
  if(!work.atlas&&(q.filters?.length||q.facets||q.focus)){
    const info=document.createElement("div");
    info.className="layer-restrictions";
    info.innerHTML='<p></p>'+btn("ws-graph-clear","重置范围","link");
    $("p",info).textContent=q.focus?"已按对象定位，查找会在所选资料表重新检索。":"已保留从检索页带入的筛选条件。";
    form.append(info)
  }
  query.append(form);
  const settings=$(".canvas-options",box);
  tools.prepend(query,settings);
  tools.append($(".graph-note",dst));
  aside.innerHTML='<h2>网络工具</h2>';
  aside.append(tools);
  const toggle=document.createElement("button");
  toggle.type="button";
  toggle.className="layer-toggle quiet icon";
  toggle.setAttribute("aria-controls",aside.id);
  toggle.innerHTML=icon("down");
  const set=open=>{
    aside.hidden=!open;
    box.classList.toggle("is-wide",!open);
    toggle.setAttribute("aria-expanded",String(open));
    toggle.title=open?"收起网络工具":"展开网络工具";
    toggle.setAttribute("aria-label",toggle.title)
  };
  toggle.onclick=()=>set(aside.hidden);
  box.append(toggle);
  const narrow=matchMedia("(max-width:820px)");
  let compact=narrow.matches;
  set(!compact);
  const media=new ResizeObserver(()=>{
    if(!box.isConnected){media.disconnect();return}
    if(compact!==narrow.matches){compact=narrow.matches;set(!compact)}
  });
  media.observe(box)
}
function graphPreview(value){
  const fields=typeof value==="string"&&value.startsWith("{")?parseFields(value):value;
  if(fields&&typeof fields==="object"&&!Array.isArray(fields)){
    const summary=[fields.medium,fields.life_stage,fields.duration,fields.concentration].filter(v=>v!=null&&v!=="");
    if(summary.length)return summary.join(" · ")
  }
  return valueText(value).slice(0,128)
}
function parseFields(value){try{return JSON.parse(value)}catch{return null}}
function graphToolbar(){
  return `<form id="graph-form" class="query-tools"><div class="query-line graph-line">
    <label>资料范围<select id="graph-table">${groupedTables(work.graphQuery.table)}</select></label>
    <label>查找对象<input id="graph-term" type="search" value="${esc(work.graphQuery.term||"")}" placeholder="名称或标识" maxlength="512"></label>
    <label>每次展开<select id="graph-limit">${options([1,5,10,20,40].map(n=>[n,n+" 条"]),work.graphQuery.limit)}</select></label>
    <button class="primary" type="submit">${icon("queries")}查找</button>
    ${(work.scopeFromReader?work.readerScope:work.result)?btn("ws-browse-graph","当前筛选","secondary","","filter"):""}
  </div></form>`
}
function fullObservationNetwork(panel){
  const w=work,c=w.cat,version=c.token;
  const context={available:!!(w.scopeFromReader?w.readerScope:w.result),summary:[currentTable(w.readerScope?.table||w.query?.table)?.title,CatalogWorkbench.evidence.describeQuery(w.readerScope||w.query||{})].filter(Boolean).join(" · ")};
  const check=document.createElement("canvas").getContext("webgl2");
  if(!check){
    w.graphPane="atlas";w.atlas=true;
    message("正在使用兼容绘制，资料范围保持不变。");
    return showNetwork(panel)
  }
  check.getExtension("WEBGL_lose_context")?.loseContext();
  panel.innerHTML=`<div class="network-back">${btn("ws-graph-catalog","← 返回全库资料关系","link")}
     ${btn("ws-graph-compatible","兼容绘制","link")}</div>
     <div class="native-network-shell"><div class="natural-network-root"></div></div>`;
  const transport=async(url,{signal})=>{
    const path=new URL(url,location.href),parts=path.pathname.split("/"),q=path.searchParams;
    if(path.origin!==location.origin||parts[1]!=="api"||parts[2]!=="network"||work!==w||signal.aborted)
      throw new DOMException("Closed","AbortError");
    const blob=parts[3]==="data",args={token:version,op:blob?"buffer":parts[3]};
    if(blob)args.name=parts[4];
    if(args.op==="search")args.q=q.get("q")||q.get("id")||"";
    if(args.op==="nodes")args.ids=q.get("ids").split(",").map(Number);
    for(const k of ["offset","limit","index","node"])if(q.has(k))args[k]=Number(q.get(k));
    const owner={},abort=()=>stopReading(owner);
    signal.addEventListener("abort",abort,{once:true});
    try{
      const result=await readData(owner,"observation-graph",args,blob);
      if(work!==w||signal.aborted)throw new DOMException("Closed","AbortError");
      return blob?new Response(result):Response.json(result);
    }catch(e){
      if(signal.aborted)throw new DOMException("Closed","AbortError");
      if(e?.title)throw new Error([e.title,e.detail,e.action].filter(Boolean).join(" "));
      throw e
    }finally{signal.removeEventListener("abort",abort)}
  };
  const dispose=CatalogWorkbench.observations($(".natural-network-root",panel),{version,context,transport,
    onCurrentScope:()=>graphAction("browse-graph","",null).catch(failure),
    onOpenRecord:async item=>{
      if(w!==work)return;
      const chemical=item.kind==="chemicals",name=chemical?"chemicals":"observations";
      const origins=c.tables.filter(t=>t.name===name&&t.component==="base"&&!t.derived);
      if(origins.length>1){message("有多张同名来源表，请在来源与筛选中按编号核对。");return}
      const t=origins[0];
      if(!t){message("此对象只有索引。请先接入相应的资料表。");return}
      const field=chemical?"chemical_id":"record_id";
      try{
        const q={table:t.id,token:version,limit:2,offset:0,filters:[{field,op:"eq",value:String(item.id)}]};
        const r=await readData(w.pageRead,"browse",q);
        if(w!==work||!panel.isConnected)return;
        if(!r.rows.length){message("此来源编号没有直接对应的资料行，可按标识查询。");return}
        if(r.rows.length>1){message("来源编号不唯一，请在来源与筛选中核对原行。");return}
        show("来源记录",relationDetails(r.rows[0]),btn("close","关闭"),true)
      }catch(e){if(w===work&&panel.isConnected)failure(e)}
    }
  });
  w.disposeCatalog=()=>{delete w.disposeCatalog;dispose()}
}
function relationDetails(row){
  if(row.record_id==null&&!row.support_type)return rowDetails(row);
  const readable=[["来源记录",row.record_id],...CatalogWorkbench.evidence.recordSummary(row)];
  return `<dl class="record-fields readable-fields">${readable.filter(([,v])=>v!=null).map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
    <details class="extra"><summary>查看原始字段</summary>${rowDetails(row)}</details>`
}
function mountCatalog(panel){
  const w=work,c=w.cat;
  const context={version:state.version,atlas:c.tables.some(t=>t.indexed&&t.complete),available:!!(w.scopeFromReader?w.readerScope:w.result),summary:[currentTable(w.readerScope?.table||w.query?.table)?.title,CatalogWorkbench.evidence.describeQuery(w.readerScope||w.query||{})].filter(Boolean).join(" · ")};
  panel.innerHTML='<div class="catalog-network-shell"></div>';
  function navigate(route){
    return async()=>{
      if(w!==work||!panel.isConnected)return;
      if(document.fullscreenElement)await document.exitFullscreen().catch(()=>{});
      if(w!==work||!panel.isConnected)return;
      if(route==="query")return graphAction("browse-graph","",null).catch(failure);
      w.returnToReader=false;
      w.graphPane=route;
      w.atlas=route==="atlas";
      if(route==="table"&&currentTable(w.graphQuery?.table)?.indexed){w.graphQuery=null;w.graph=null}
      showNetwork(panel).catch(failure)
    }
  }
  const dispose=CatalogWorkbench.mount(panel.firstElementChild,{
    context,catalogVersion:c.token,onTables:navigate("scoped"),onObservations:navigate("observations"),onCurrentScope:navigate("query"),
    async transport(args,signal){
      const owner={};
      const cancel=()=>stopReading(owner);
      signal.addEventListener("abort",cancel,{once:true});
      try{
        const data=await readData(owner,"catalog-graph",{...args,token:c.token});
        if(w!==work||signal.aborted)throw new DOMException("Closed","AbortError");
        return data
      }catch(e){
        if(signal.aborted)throw new DOMException("Closed","AbortError");
        if(e?.title)throw new Error([e.title,e.detail,e.action].filter(Boolean).join(" "));
        throw e
      }finally{signal.removeEventListener("abort",cancel)}
    }
  });
  w.disposeCatalog=()=>{delete w.disposeCatalog;dispose()}
}
function mountScoped(panel){
  const w=work,cat=w.cat;
  w.scopedQuery??={table:firstTable(false),term:"",offset:0,token:cat.token};
  panel.innerHTML=`<div class="network-back">${btn("ws-graph-catalog","← 返回全库资料关系","link")}
    ${w.returnToReader?btn("goto","返回检索","link","research"):""}
    ${btn("ws-graph-advanced","逐层展开与布局","link")}</div>
    <div class="native-network-shell scoped-host"></div>`;
  const dispose=CatalogWorkbench.scoped($(".scoped-host",panel),{
    initialQuery:w.scopedQuery,tables:cat.tables,components:cat.components,software:state.version,example:sample(),
    onQuery:q=>{w.scopedQuery=q},
    onAdvanced:()=>graphAction("graph-advanced").catch(failure),
    retry:()=>showNetwork(panel).catch(failure),
    onOpen(node){show("来源记录",relationDetails(node.record),btn("close","关闭"),true)},
    async read(params,signal){
      if(signal.aborted||w!==work)throw new DOMException("Closed","AbortError");
      const owner={},cancel=()=>stopReading(owner);
      signal.addEventListener("abort",cancel,{once:true});
      try{
        const data=await readData(owner,"network",params);
        if(signal.aborted||work!==w)throw new DOMException("Closed","AbortError");
        return data
      }catch(e){
        if(e?.title)throw new Error([e.title,e.detail,e.action].filter(Boolean).join(" "));
        throw e
      }finally{signal.removeEventListener("abort",cancel)}
    }
  });
  w.disposeCatalog=()=>{delete w.disposeCatalog;dispose()}
}
async function showNetwork(panel){
  work.disposeCatalog?.();
  work.destroyAtlas?.();
  if(!work.graphPane||work.graphPane==="catalog")return mountCatalog(panel);
  if(work.graphPane==="scoped")return mountScoped(panel);
  if(work.graphPane==="observations")return fullObservationNetwork(panel);
  const q=work.graphQuery??={table:firstTable(false),term:"",offset:0,limit:5,token:work.cat.token};
  const index=work.cat.tables.find(t=>t.indexed);
  panel.innerHTML=`<div class="network-back">${btn("ws-graph-catalog","← 返回全库资料关系","link")}${index?.complete?btn("ws-graph-atlas","兼容观测图","link"):""}${btn("ws-graph-scoped","分组画布","link")}</div>
    <div class="network-secondary">${graphToolbar()}<div id="graph-content" aria-live="polite"></div></div>`;
  if(work.atlas&&index)return showAtlas(index);
  if(work.graph)return mountGraph();
  return fetchGraph(q)
}
async function runGraphForm(){
  const table=$("#graph-table").value,term=$("#graph-term").value.trim();
  const previous=work.graphQuery;
  const same=!work.atlas&&previous.table===table&&!previous.focus;
  const constraints=same?{filters:previous.filters,facets:previous.facets,sort:previous.sort,desc:previous.desc}:{};
  const q={table,term,token:work.cat.token,offset:0,limit:Number($("#graph-limit").value),...constraints};
  await fetchGraph(q,"replace")
}
async function fetchGraph(q,mode="fresh"){
  const dst=$("#graph-content"),w=work;
  if(!dst)return;
  w.destroyAtlas?.();
  const ticket=dst.dataset.run=crypto.randomUUID();
  const old=w.graph,previous=w.graphQuery;
  detachLayerTools(dst);
  dst.innerHTML=staging("正在读取记录与关系索引…");
  try{
    const data=await readData(w.graphRead,"network",q);
    if(!dst.isConnected||w!==work||dst.dataset.run!==ticket)return;
    if(mode==="replace")w.trail=[];
    if(old&&["expand","append","focus"].includes(mode)){
      w.trail.push({graph:old,query:previous});
      if(w.trail.length>24)w.trail.shift();
    }
    if(old&&(mode==="expand"||mode==="append")){
      const unique=(values,key)=>[...new Map(values.map(v=>[key(v),v])).values()];
      data.nodes=unique([...old.nodes,...data.nodes],n=>n.id);
      data.edges=unique([...old.edges,...data.edges],e=>[e.source,e.target,e.relation].join("|"));
      if(data.nodes.length>1600){w.trail.pop();throw new Error("当前视图较大，请选择节点并单独查看它的关联记录。")}
      data.selected=old.selected;data.layout=old.layout
    }
    w.graph=data;w.graphQuery=q;w.atlas=false;
    $("#graph-table").value=q.table;
    $("#graph-term").value=q.term||"";
    $("#graph-limit").value=String(q.limit);
    mountGraph()
  }catch(e){
    if(dst.isConnected&&dst.dataset.run===ticket){
      dst.innerHTML=detail(e)+(old?btn("ws-graph-return","恢复当前图","secondary"):"")
    }
  }
}
function graphHref(q){
  work.graphPane="scoped";
  work.scopedQuery={token:work.cat.token,offset:0,...q,single:q.limit===1&&!q.focus};
  work.atlas=false;work.graph=null;work.trail=[];
  go("network")
}
function layoutGraph(data){
  const n=data.nodes.length,records=data.nodes.filter(x=>x.kind==="record"),others=data.nodes.filter(x=>x.kind!=="record");
  const adjacent=new Map(data.nodes.map(x=>[x.id,new Set()]));
  for(const e of data.edges){
    adjacent.get(e.source)?.add(e.target);adjacent.get(e.target)?.add(e.source)
  }
  const nodes=[],byId=new Map();
  // Seed the graph by role, then minimize local overlap subject to weak tethers.
  const radius=Math.max(1,Math.sqrt(n/21));
  function put(node,x,y){
    const links=adjacent.get(node.id),c=graphClass(node),r=6.5+Math.min(7,Math.sqrt(links.size)*2.35);
    const p={id:node.id,node,x,y,tx:x,ty:y,r,c,links,vx:0,vy:0};
    nodes.push(p);byId.set(p.id,p)
  }
  const orbit=(i,total)=>2*Math.PI*(i+.5)/Math.max(1,total)-Math.PI/2;
  records.forEach((node,i)=>{
    const a=orbit(i,records.length),k=records.length===1?0:radius;
    put(node,k*Math.cos(a)*178,k*Math.sin(a)*98)
  });
  others.forEach((node,i)=>{
    const a=orbit(i,others.length);
    let x=0,y=0;
    for(const id of adjacent.get(node.id)){
      const p=byId.get(id);if(p){x+=p.x;y+=p.y}
    }
    const count=adjacent.get(node.id).size;
    const angle=count&&Math.abs(x)+Math.abs(y)>1?Math.atan2(y,x)+.32*Math.cos(i*2.4):a;
    const mult=(!records.length||others.length>40)?Math.sqrt((i+.75)/others.length):1;
    put(node,368*radius*mult*Math.cos(angle),190*radius*mult*Math.sin(angle))
  });
  const edges=data.edges.map(e=>({a:byId.get(e.source),b:byId.get(e.target),e})).filter(x=>x.a&&x.b);
  function settle(){
    // A spatial grid avoids quadratic work when many neighbours have been opened.
    const cells=new Map();
    for(const a of nodes){
      const ix=Math.floor(a.x/140),iy=Math.floor(a.y/74);
      for(let x=ix-1;x<=ix+1;x++)for(let y=iy-1;y<=iy+1;y++){
        const bucket=cells.get(x+","+y);
        if(!bucket)continue;
        for(const b of bucket){
          const dx=a.x-b.x||.1,dy=a.y-b.y||.1,rx=dx/135,ry=dy/76;
          const d=Math.hypot(rx,ry);
          if(d>=1)continue;
          const force=.21*(1-d)/Math.max(d,.001);
          a.vx+=dx*force;a.vy+=dy*force;b.vx-=dx*force;b.vy-=dy*force
        }
      }
      const key=ix+","+iy;
      if(!cells.has(key))cells.set(key,[]);
      cells.get(key).push(a)
    }
    for(const {a,b} of edges){
      const dx=a.x-b.x,dy=a.y-b.y,len=Math.hypot(dx,dy)||1;
      const f=.037*(len-152)/len/Math.max(1,Math.sqrt(Math.max(a.links.size,b.links.size)));
      a.vx-=f*dx;a.vy-=f*dy;b.vx+=f*dx;b.vy+=f*dy
    }
    for(const p of nodes){
      if(p.fixed||p.drag){p.vx=p.vy=0;continue}
      p.x+=p.vx=(p.vx+.048*(p.tx-p.x))*.7;
      p.y+=p.vy=(p.vy+.048*(p.ty-p.y))*.7
    }
  }
  for(let k=0;k<(n>200?38:95);k++)settle();
  for(const p of nodes){
    const saved=data.layout?.points?.[p.id];
    if(saved){[p.x,p.y,p.fixed]=saved}
    p.tx=p.x;p.ty=p.y;p.vx=p.vy=0
  }
  return {nodes,byId,edges,settle}
}
function graphSettings(){
  return `<details class="canvas-options"><summary>画布设置与布局</summary>
    <div class="canvas-settings">
      ${[["size","节点大小",100],["line","连线强度",100],["spring","弹性强度",50]].map(([id,t,v])=>`<label>${t}<input type="range" id="graph-${id}" min="10" max="${v*2}" value="${v}"><output>${v}%</output></label>`).join("")}
      <label class="check"><input type="checkbox" id="graph-smooth" checked>平滑镜头</label>
      <div class="actions">${btn("ws-graph-undo","撤销移动","link")}${btn("ws-graph-reset","恢复布局","link")}${btn("ws-graph-save","保存当前视图","link")}${btn("ws-graph-load","恢复已存视图","link")}</div>
      <div class="actions">${btn("ws-graph-json","下载布局 JSON","link")}${btn("ws-graph-import","导入布局 JSON","link")}<input type="file" accept="application/json,.json" id="graph-upload" hidden>
      ${btn("ws-graph-benchmark","6 秒交互测试","link")}</div><p id="graph-measure"></p>
    </div></details>`
}
function graphShell(data){
  const kinds=[...new Set(data.nodes.map(graphClass))];
  const legend=Object.keys(graphColors).filter(k=>kinds.includes(k)).map(k=>`<span><i class="swatch ${k}"></i>${esc(domains[k]||graphTypes[k]||"其他")}</span>`).join("");
  return `<div class="graph-box" id="graph-box">
    <div class="graph-head"><div><h2>资料关系网络 ${data.example?badge("示例","amber"):""}</h2>
      <small>${nfmt(data.nodes.length)} 个节点　·　${nfmt(data.edges.length)} 条联系　·　${esc(currentTable(work.graphQuery.table).title)}</small></div>
      ${actions(work.trail.length?btn("ws-graph-back","收起","link","","back"):"",
        btn("ws-graph-motion","启用动效","link","","play"),btn("ws-graph-labels","标签","link","","type"),btn("ws-graph-png","导出 PNG","link","","download"),graphTool("fullscreen","全屏","expand"))}</div>
    <div class="graph-workspace">
      <div class="canvas-column"><div class="canvas-viewport">
        <canvas id="network-canvas" tabindex="0" aria-label="可拖动关系图，方向键切换节点，回车展开，正负键缩放"></canvas>
        <div class="graph-legend">${legend}</div>
        <div class="graph-tools">${graphTool("down","缩小","minus")}<output id="graph-zoom">100%</output>${graphTool("up","放大","plus")}${graphTool("fit","适应画布","fit")}</div>
        <div id="graph-selection" hidden></div>
      </div><div class="canvas-caption"><span>拖动节点或平移画布　·　Shift 框选　·　双击展开</span>
        ${data.next!=null?btn("ws-graph-more","继续展开","link","","plus"):""}</div></div>
      <aside class="graph-inspector"><label>当前对象<select id="node-picker">${options(data.nodes.map(n=>[n.id,graphType(n)+" · "+n.label]),data.selected)}</select></label>
        <div id="node-detail"></div></aside></div>
    ${graphSettings()}
    </div>
    <p class="graph-note">连线仅表示来源记录中的对应关系。位置、大小与动效不代表风险、效应强度或因果关系。</p>`
}
function showNode(p,g){
  const n=p.node;
  $("#node-picker").value=n.id;
  const related=[...p.links].map(id=>g.byId.get(id)).filter(Boolean);
  const data=n.row||{},t=currentTable(n.table||work.graphQuery.table);
  const summary=Object.keys(data).filter(k=>!["support_type","record_id"].includes(k)).slice(0,3);
  const scope=n.focus&&n.kind!=="record";
  $("#node-detail").innerHTML=`<h3><i class="swatch ${p.c}"></i>${esc(n.label)}</h3>
    <p>${esc(graphType(n))}　·　${esc(labels[t?.component]||n.field||"来源")} ${t?.title?"　·　"+esc(t.title):""}</p>
    ${data.support_type?`<p class="support-mark" title="${esc(data.support_type)}">${badge(CatalogWorkbench.evidence.support(data),data.support_type==="pending_verification"?"amber":"blue")}</p>`:""}
    ${summary.length?`<dl>${summary.map(k=>`<dt>${esc(fieldName(k))}</dt><dd>${esc(k==="domain"&&domains[data[k]]||graphPreview(data[k]))}</dd>`).join("")}</dl>`:""}
    <div class="actions">${scope?btn("ws-graph-expand","展开关系","primary",n.id):""}${btn("ws-graph-details","资料详情","secondary",n.id)}
    ${scope?btn("ws-graph-focus","单独查看","link",n.id):""}${btn("ws-graph-fix",p.fixed?"解除固定":"固定位置","link",n.id)}</div>
    ${related.length?`<div class="related-title">已显示关联对象 <small>${related.length}</small></div>
    <ul>${related.map(r=>`<li>${btn("ws-graph-node",r.node.label,"link",r.id)}<small>${esc(graphType(r.node))}</small></li>`).join("")}</ul>`:""}
    ${scope?actions(btn("ws-graph-all","展开全部关联","link",n.id),btn("ws-graph-level","再展开一层","link",n.id)):""}`;
}
function mountGraph(){
  const data=work.graph,dst=$("#graph-content");
  if(!data.nodes.length){
    dst.innerHTML=empty("network","没有匹配对象","可更换资料表、输入其他关键词，或移除筛选条件。",false)+
      (work.trail.length?btn("ws-graph-back","回到上一步","secondary"):"");
    return
  }
  detachLayerTools(dst);
  dst.innerHTML=graphShell(data);
  mountLayerTools(dst);
  const g=layoutGraph(data),canvas=$("#network-canvas"),viewport=canvas.parentElement;
  let width,height,yScale=1,camera={x:0,y:0,k:1},fitScale=1,drag=null,hover=null;
  let motion=false,showLabels=true,nodeSize=1,edgeWeight=1,spring=.5,animation=0;
  let selected=g.byId.get(data.selected)||g.nodes[0],group=new Set(),benchmark=null;
  const moves=[];
  const point=p=>({x:width/2+(p.x-camera.x)*camera.k,y:height/2+(p.y-camera.y)*camera.k*yScale});
  const undo=()=>{if(moves.length){for(const [p,x,y,f] of moves.pop()){p.x=x;p.y=y;p.fixed=f}save();draw();select(selected)}};
  function snapshot(list){moves.push([...list].map(p=>[p,p.x,p.y,p.fixed]));if(moves.length>40)moves.shift()}
  function save(){
    const points=Object.fromEntries(g.nodes.map(p=>[p.id,[p.x,p.y,!!p.fixed]]));
    data.layout={schema:1,token:work.cat.token,table:work.graphQuery.table,points,camera:{...camera},selected:selected.id,
      options:{showLabels,nodeSize,edgeWeight,spring}}
  }
  function fit(){
    const xs=g.nodes.map(p=>p.x),ys=g.nodes.map(p=>p.y);
    const x=Math.min(...xs),y=Math.min(...ys),w=Math.max(...xs)-x,h=Math.max(...ys)-y;
    const inset=Math.min(44,height*.11);
    const fitX=(width-Math.min(width*.33,134))/Math.max(1,w);
    const fitY=(height-Math.min(height*.42,106+inset))/Math.max(1,h);
    // Space sparse rows in portrait view without changing saved world positions.
    yScale=height>width&&g.nodes.length<80?Math.max(1,Math.min(2.1,fitY/fitX)):1;
    fitScale=Math.max(.02,Math.min(1.65,fitX,fitY/yScale));
    camera={x:x+w/2,y:y+h/2+inset*.65/(fitScale*yScale),k:fitScale};
  }
  function draw(ctx=canvas.getContext("2d"),capture=false){
    if(!canvas.isConnected)return;
    const dpi=ctx.canvas.width/width;
    ctx.setTransform(dpi,0,0,dpi,0,0);
    if(capture){
      const bg=ctx.createLinearGradient(0,height,width,0);
      bg.addColorStop(0,"#eff2f8");bg.addColorStop(.52,"#f6f9fb");bg.addColorStop(1,"#eaf5f8");
      ctx.fillStyle=bg;ctx.fillRect(0,0,width,height)
    }else ctx.clearRect(0,0,width,height);
    const scale=Math.min(1.45,Math.sqrt(camera.k)),active=hover||selected;
    const glyph=p=>Math.max(2,p.r*scale*nodeSize);
    const at=new Map(g.nodes.map(p=>[p,point(p)]));
    for(const focus of [false,true]){
      for(const {a,b} of g.edges){
        const match=a===active||b===active||group.has(a)||group.has(b);
        if(match!==focus)continue;
        const u=at.get(a),v=at.get(b);
        if((u.x<0&&v.x<0)||(u.x>width&&v.x>width)||(u.y<0&&v.y<0)||(u.y>height&&v.y>height))continue;
        ctx.strokeStyle=match?graphColors[a.c]:"#7397ad";
        ctx.globalAlpha=Math.min(.95,edgeWeight*(match?.8:g.nodes.length>100?.19:.42));
        ctx.lineWidth=match?1.8:1.05;
        ctx.beginPath();ctx.moveTo(u.x,u.y);
        ctx.quadraticCurveTo((u.x+v.x)/2+(v.y-u.y)*.055,(u.y+v.y)/2+(u.x-v.x)*.055,v.x,v.y);
        ctx.stroke()
      }
    }
    ctx.globalAlpha=1;
    const labels=[];
    for(const p of g.nodes){
      const {x,y}=at.get(p),r=glyph(p),color=graphColors[p.c];
      if(x<-r||x>width+r||y<-r||y>height+r)continue;
      const strong=p===active||group.has(p)||p===selected;
      if(strong){
        ctx.beginPath();ctx.arc(x,y,r+8,0,2*Math.PI);ctx.fillStyle=color+"20";ctx.fill();
        ctx.beginPath();ctx.arc(x,y,r+4,0,2*Math.PI);ctx.strokeStyle=color;ctx.lineWidth=1.4;ctx.stroke()
      }
      ctx.beginPath();
      if(p.c==="endpoint"){ctx.moveTo(x,y-r-1);ctx.lineTo(x+r+1,y);ctx.lineTo(x,y+r+1);ctx.lineTo(x-r-1,y);ctx.closePath()}
      else ctx.arc(x,y,r,0,2*Math.PI);
      ctx.fillStyle=p.c==="species"?"white":color;ctx.fill();
      ctx.lineWidth=p.c==="species"?3:2;ctx.strokeStyle=p.c==="species"?color:"white";ctx.stroke();
      if(p.node.kind==="record"||p.fixed){
        ctx.beginPath();ctx.arc(x,y,r*(p.fixed?.42:.24),0,2*Math.PI);ctx.fillStyle=p.fixed?"#132f46":"#fff";ctx.fill()
      }
      if(strong||showLabels)labels.push({p,x,y,r,strong,priority:strong?3:active.links.has(p.id)?2:p.links.size>2?1:0})
    }
    ctx.textAlign="center";ctx.textBaseline="middle";
    const drawn=[];
    for(const {p,x,y,r,strong} of labels.sort((a,b)=>b.priority-a.priority)){
      const label=p.node.kind==="record"&&p.node.row?.record_id?p.node.row.record_id:p.node.label;
      const text=[...String(label)].length>21?[...String(label)].slice(0,20).join("")+"…":String(label);
      ctx.font=(strong?"600 13px":"12px")+' "Microsoft YaHei UI", "Segoe UI", sans-serif';
      const w=ctx.measureText(text).width+9;
      const px=Math.max(w/2+3,Math.min(width-w/2-3,x)),delta=r+(strong?19:13);
      const slots=[y+delta,y-delta].filter(z=>z<height-9&&z>32);
      const py=slots.find(z=>!drawn.some(pos=>Math.abs(pos.x-px)<(pos.w+w)/2&&Math.abs(pos.y-z)<18)&&
        !g.nodes.some(v=>v!==p&&Math.abs(at.get(v).x-px)<w/2+glyph(v)&&Math.abs(at.get(v).y-z)<10+glyph(v)))??(strong?slots[0]:null);
      if(py==null)continue;
      ctx.strokeStyle="#fbfdfe";ctx.lineWidth=5;ctx.lineJoin="round";ctx.strokeText(text,px,py);
      ctx.fillStyle=strong?"#12334b":"#3e576b";ctx.fillText(text,px,py);
      drawn.push({x:px,y:py,w})
    }
    if(drag?.box){
      ctx.fillStyle="#007ca512";ctx.strokeStyle="#007ca5";ctx.lineWidth=1;
      const rect=[drag.x,drag.y,drag.px-drag.x,drag.py-drag.y];
      ctx.fillRect(...rect);ctx.strokeRect(...rect)
    }
    if(capture)graphWatermark(ctx,width,height,data.example,nfmt(data.nodes.length)+" nodes  ·  "+nfmt(data.edges.length)+" links");
    $("#graph-zoom").value=Math.round(camera.k/fitScale*100)+"%"
  }
  function select(p){
    selected=p;data.selected=p.id;showNode(p,g);draw();
  }
  function nearest(x,y){
    let distance=Infinity,hit=null;
    for(const p of g.nodes){
      const xy=point(p),d=Math.hypot(xy.x-x,xy.y-y);
      if(d<distance&&d<=Math.max(14,p.r*nodeSize*Math.sqrt(camera.k)+5)){distance=d;hit=p}
    }
    return hit
  }
  function zoom(f,x=width/2,y=height/2){
    animation++;
    const k=Math.max(fitScale/4,Math.min(fitScale*24,camera.k*f));
    camera.x+=(x-width/2)*(1/camera.k-1/k);
    camera.y+=(y-height/2)*(1/camera.k-1/k)/yScale;
    camera.k=k;draw();save()
  }
  function locate(p){
    select(p);
    const xy=point(p);
    if(xy.x>=50&&xy.x<width-50&&xy.y>=52&&xy.y<height-52)return;
    const run=++animation,from={...camera};
    if($("#graph-smooth").checked&&!matchMedia("(prefers-reduced-motion:reduce)").matches){
      const start=performance.now();
      function frame(t){
        if(run!==animation||!canvas.isConnected)return;
        const a=1-Math.pow(1-Math.min(1,(t-start)/240),3);
        camera.x=from.x+(p.x-from.x)*a;camera.y=from.y+(p.y-from.y)*a;
        draw();if(a<1)requestAnimationFrame(frame);else save()
      }
      requestAnimationFrame(frame)
    }else{camera.x=p.x;camera.y=p.y;draw();save()}
  }
  function resize(){
    const w=viewport.clientWidth,h=viewport.clientHeight;
    if(!w||!h||(width===w&&height===h))return;
    width=w;height=h;
    const dpr=Math.min(3,window.devicePixelRatio||1);
    canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);
    fit();draw()
  }
  const observer=new ResizeObserver(()=>{if(!canvas.isConnected)observer.disconnect();else resize()});
  observer.observe(viewport);resize();
  function restore(layout){
    if(layout?.schema!==1||layout.token!==work.cat.token||layout.table!==work.graphQuery.table||
      !layout.points||!layout.camera||!["x","y","k"].every(k=>Number.isFinite(layout.camera[k])&&Math.abs(layout.camera[k])<1e7)||
      layout.camera.k<=0||layout.camera.k>100)throw new Error("布局与当前资料、版本或视图不一致。");
    const points=g.nodes.map(p=>layout.points[p.id]);
    if(points.some(a=>!Array.isArray(a)||a.length!==3||!a.slice(0,2).every(n=>Number.isFinite(n)&&Math.abs(n)<1e7)||typeof a[2]!=="boolean"))throw new Error("当前图的节点与布局不一致。");
    snapshot(g.nodes);
    g.nodes.forEach((p,i)=>{[p.x,p.y,p.fixed]=points[i];p.tx=p.x;p.ty=p.y});
    camera={...layout.camera};
    const o=layout.options||{};
    for(const [id,v] of [["size",o.nodeSize],["line",o.edgeWeight],["spring",o.spring]])if(Number.isFinite(v)){
      const input=$("#graph-"+id);input.value=String(Math.round(v*100));input.dispatchEvent(new Event("input"))
    }
    showLabels=o.showLabels!==false;
    select(g.byId.get(layout.selected)||g.nodes[0]);save()
  }
  for(const el of document.querySelectorAll(".canvas-settings input[type=range]"))el.addEventListener("input",()=>{
    el.nextElementSibling.value=el.value+"%";
    nodeSize=$("#graph-size").value/100;edgeWeight=$("#graph-line").value/100;spring=$("#graph-spring").value/100;draw();save()
  });
  if(data.layout&&data.layout.table===work.graphQuery.table&&g.nodes.every(p=>data.layout.points[p.id]))restore(data.layout);
  select(selected);
  $('[data-act="ws-graph-labels"]',dst).setAttribute("aria-pressed",String(showLabels));
  canvas.addEventListener("wheel",e=>{e.preventDefault();zoom(Math.exp(-Math.max(-100,Math.min(100,e.deltaY))*.0035),e.offsetX,e.offsetY)},{passive:false});
  canvas.addEventListener("pointerdown",e=>{
    if(e.button!==0)return;
    animation++;
    canvas.setPointerCapture(e.pointerId);
    const p=nearest(e.offsetX,e.offsetY);
    if(p&&!group.has(p))group.clear();
    if(p&&!e.shiftKey){select(p);p.drag=true}
    const items=p?[...new Set([...group,p])]:[];
    if(items.length)snapshot(items);
    drag={x:e.offsetX,y:e.offsetY,px:e.offsetX,py:e.offsetY,box:e.shiftKey,p,items,c:{...camera},
      positions:items.map(p=>[p.x,p.y])};
    canvas.classList.add("dragging");
  });
  canvas.addEventListener("pointermove",e=>{
    const x=e.offsetX,y=e.offsetY;
    if(!drag){
      const hit=nearest(x,y);
      if(hit!==hover){hover=hit;canvas.title=hit?.node.label||"";canvas.classList.toggle("over",!!hit);draw()}
      return
    }
    const dx=(x-drag.x)/camera.k,dy=(y-drag.y)/(camera.k*yScale);
    drag.px=x;drag.py=y;
    if(drag.box){
      group.clear();
      for(const p of g.nodes){
        const v=point(p);
        if((v.x-x)*(v.x-drag.x)<=0&&(v.y-y)*(v.y-drag.y)<=0)group.add(p)
      }
    }else if(drag.p){
      drag.items.forEach((p,i)=>{p.x=drag.positions[i][0]+dx;p.y=drag.positions[i][1]+dy;p.drag=true})
    }else{camera.x=drag.c.x-dx;camera.y=drag.c.y-dy}
    draw()
  });
  canvas.addEventListener("lostpointercapture",()=>{
    if(!drag)return;
    for(const p of drag.items){p.drag=false;p.tx=p.x;p.ty=p.y}
    if(drag.box&&group.size)select([...group][0]);
    drag=null;canvas.classList.remove("dragging");draw();save()
  });
  canvas.addEventListener("pointerleave",()=>{hover=null;draw()});
  canvas.addEventListener("dblclick",e=>{
    const p=nearest(e.offsetX,e.offsetY);
    if(p)graphAction(p.node.focus?"graph-expand":"graph-details",p.id).catch(failure)
  });
  canvas.addEventListener("keydown",e=>{
    const i=g.nodes.indexOf(selected);
    if(e.key==="Enter")graphAction(selected.node.focus?"graph-expand":"graph-details",selected.id).catch(failure);
    else if(e.key==="+"||e.key==="=")zoom(1.25);
    else if(e.key==="-")zoom(.8);
    else if(e.key==="Escape"){group.clear();draw()}
    else if(["ArrowLeft","ArrowUp","ArrowRight","ArrowDown"].includes(e.key))locate(g.nodes[(i+g.nodes.length+(/Up|Left/.test(e.key)?-1:1))%g.nodes.length]);
    else return;
    e.preventDefault()
  });
  $("#node-picker").onchange=e=>locate(g.byId.get(e.target.value));
  $("#graph-upload").onchange=async e=>{
    try{
      const f=e.target.files[0];
      if(!f)return;
      if(f.size>1024*1024)throw new Error("布局超过 1 MiB。");
      restore(JSON.parse(await f.text()))
    }catch(err){failure(err)}
    finally{e.target.value=""}
  };
  function tick(){
    if(!canvas.isConnected||!motion)return;
    for(let i=0;i<Math.ceil(spring*3);i++)g.settle();
    draw();requestAnimationFrame(tick)
  }
  const viewKey={token:work.cat.token,table:work.graphQuery.table,nodes:g.nodes.map(p=>p.id)};
  work.graphControls=async(a,id,b)=>{
    switch(a){
      case "node":return locate(g.byId.get(id));
      case "up":return zoom(1.25);
      case "down":return zoom(.8);
      case "fit":fit();draw();save();break;
      case "labels":showLabels=!showLabels;b.setAttribute("aria-pressed",String(showLabels));draw();save();break;
      case "fix":{
        const list=group.has(selected)?group:[selected],to=!selected.fixed;
        snapshot(list);for(const p of list)p.fixed=to;
        select(selected);save();break
      }
      case "motion":motion=!motion;b.innerHTML=icon(motion?"pause":"play")+(motion?"暂停动效":"启用动效");b.setAttribute("aria-pressed",String(motion));if(motion)tick();else save();break;
      case "undo":undo();break;
      case "reset":delete data.layout;mountGraph();break;
      case "save":save();await api("layout",{args:{...viewKey,layout:data.layout}});message("已保存本库的节点布局，重新打开相同版本和节点后可恢复。");break;
      case "load":{
        const stored=await api("layout",{args:viewKey});
        if(!canvas.isConnected)return;
        if(!stored.layout)throw new Error("当前资料版本和节点组合还没有保存的布局。");
        restore(stored.layout);message("已恢复保存的视图。");break
      }
      case "json":save();file(new Blob([JSON.stringify(data.layout)],{type:"application/json"}),"FishToxicology-layout.json");break;
      case "import":$("#graph-upload").click();break;
      case "png":return graphPng(width,height,draw);
      case "benchmark":{
        if(benchmark)return;
        const start=performance.now(),c={...camera};let frames=0;
        const label=$("#graph-measure");benchmark=true;
        function step(now){
          if(!canvas.isConnected)return;
          const t=(now-start)/1000;
          if(t>=6){
            camera=c;draw();label.textContent=`${frames} 帧 · ${(frames/t).toFixed(1)} FPS · 当前视图 ${g.nodes.length} 个节点`;benchmark=false;return
          }
          label.textContent="本机交互测试 · "+Math.ceil(6-t)+" 秒";
          camera.x=c.x+Math.sin(t*2.1)*40/c.k;camera.k=c.k*(1+Math.sin(t*Math.PI/3)*.16);
          draw();frames++;requestAnimationFrame(step)
        }
        requestAnimationFrame(step);break
      }
    }
  }
}
function graphWatermark(ctx,w,h,example,title){
  ctx.textAlign="left";ctx.textBaseline="middle";ctx.font='12px "Segoe UI","Microsoft YaHei UI",sans-serif';
  ctx.fillStyle="#f3f8fb";ctx.fillRect(0,h-26,w,26);ctx.fillStyle="#415e71";
  ctx.fillText((example?"示例数据  ·  ":"")+"FishToxicology    "+title,12,h-13,Math.max(60,w-24))
}
async function graphPng(width,height,draw){
  const out=document.createElement("canvas");
  const scale=Math.min(3,6400/Math.max(width,height));
  out.width=Math.round(width*scale);out.height=Math.round(height*scale);
  await draw(out.getContext("2d"),true);
  const blob=await new Promise(resolve=>out.toBlob(resolve,"image/png"));
  if(!blob)throw new Error("当前画布无法保存，请尝试退出全屏。");
  file(blob,(sample()?"Sample-":"")+"FishToxicology-network.png")
}
async function graphAction(action,id,b){
  if(action==="browse-graph"&&work.scopeFromReader){
    if(!work.readerScope)return message("请先在检索页选择范围。");
    work.returnToReader=true;
    return graphHref({...work.readerScope,offset:0,limit:5})
  }
  if(action==="browse-graph"||action==="record-graph"){
    work.returnToReader=false;
    const {table,filters,term,offset,sort,desc}=work.query;
    if(currentTable(table).indexed){
      const r=work.result.rows[Number(id||0)];
      if(r?.node_id!=null)return graphHref({table,focus:{kind:"indexed",value:r.node_id}});
    }
    return graphHref({table,filters,term,sort,desc,offset:action==="record-graph"?offset+Number(id||0):0,limit:action==="record-graph"?1:5})
  }
  if(action==="quick-graph"){
    const q=queryResult;
    if(!q)throw new Error("请重新查询。");
    const c=await catalogue(),r=q.rows[Number(id)],component=kinds[q.kind][1];
    const preferred={species:"taxa",names:"synonyms",pubchem:"molecules",aid:"activities",cid:"activities",ecotox:"result",reactome:"pathway_directory",hierarchy:"pathway_hierarchy",goa:"assertions"};
    const fields=Object.keys(r);
    const choices=c.tables.filter(t=>t.component===component&&!t.derived);
    const score=t=>t.columns.filter(f=>fields.includes(f)).length+(preferred[q.kind]===t.name?100:0);
    const t=choices.sort((a,b)=>score(b)-score(a))[0];
    if(!t)throw new Error("这项查询还没有可构图的资料表。");
    const filters=[...new Set([...t.primary,...["taxon_id","cid","synonym","result_id","pathway_id","go_id","symbol","parent_id","child_id","AID","CID"],...fields])]
      .filter(k=>t.columns.includes(k)&&r[k]!=null&&String(r[k]).length>0&&String(r[k]).length<=512&&typeof r[k]!=="object")
      .slice(0,8).map(field=>({field,value:String(r[field]),op:"eq"}));
    if(!filters.length)throw new Error("没有可定位这条记录的字段。");
    return graphHref({table:t.id,filters,limit:1})
  }
  const a=action.slice(6),d=work.graph,q=work.graphQuery;
  if(a==="clear")return fetchGraph({table:q.table,offset:0,token:q.token,limit:q.limit,term:""},"replace");
  if(a==="advanced"){
    work.graphPane="table";work.atlas=false;work.graph=null;work.trail=[];
    const {single,...params}=work.scopedQuery;
    work.graphQuery={...params,limit:single?1:5};
    return showNetwork($("#network-workspace"))
  }
  if(a==="scoped"){work.graphPane="scoped";return showNetwork($("#network-workspace"))}
  if(a==="compatible"){work.graphPane="atlas";work.atlas=true;return showNetwork($("#network-workspace"))}
  if(a==="catalog"){work.graphPane="catalog";work.atlas=false;return showNetwork($("#network-workspace"))}
  if(a==="fullscreen"){
    if(document.fullscreenElement)await document.exitFullscreen();
    else await $("#graph-box").requestFullscreen();
    return
  }
  if(a==="atlas")return showAtlas(work.cat.tables.find(t=>t.indexed));
  if(a==="return"){work.atlas=false;return showNetwork($("#network-workspace"))}
  if(a==="back"){
    const old=work.trail.pop();
    if(!old)return;
    work.graph=old.graph;work.graphQuery=old.query;work.atlas=false;
    return showNetwork($("#network-workspace"))
  }
  if(a==="details"){
    const n=d.nodes.find(x=>x.id===id),t=currentTable(n.table||q.table),row=n.row||{[n.field||n.kind]:n.value};
    const related=d.edges.filter(e=>[e.source,e.target].includes(id));
    const context=related.map(e=>{
      const other=d.nodes.find(x=>x.id===(e.source===id?e.target:e.source));
      return `<li><span>${esc(other.label)}<small>${esc(currentTable(e.table)?.title)} · ${esc(e.relation)}</small></span>${btn("ws-graph-jump","定位","link",other.id)}</li>`
    }).join("");
    show("资料详情",`<p>${esc(labels[t.component])} / ${esc(t.source)} / ${esc(t.name)}　${esc(n.revision||"")}</p>${relationDetails(row)}
      ${context?`<h3>关联记录与字段</h3><ul class="picker">${context}</ul>`:""}`,btn("close","关闭"),true);return
  }
  if(a==="jump"){modal.close();return work.graphControls("node",id)}
  if(a==="more")return fetchGraph({...q,offset:d.next},"append");
  if(["focus","expand","all","level"].includes(a)){
    const p=d.nodes.find(x=>x.id===id);
    if(!p?.focus)return;
    const req={table:q.table,token:q.token,focus:p.focus,offset:0,limit:Number($("#graph-limit").value)};
    if(a==="expand"||a==="focus")return fetchGraph(req,a);
    if(p.focus.kind==="indexed"&&a==="all")return showAtlas(currentTable(q.table),p.focus.value);
    const w=work;
    // Requests remain bounded, with a continuation for very high-degree identifiers.
    const neighbours=new Set([id]);
    if(a==="level"){
      const records=new Set(d.edges.filter(e=>e.target===id).map(e=>e.source));
      for(const e of d.edges)if(records.has(e.source))neighbours.add(e.target)
    }
    let total=0;
    for(const key of neighbours){
      const n=d.nodes.find(v=>v.id===key);
      if(!n?.focus)continue;
      let offset=0;
      do{
        const old=w.graph;
        await fetchGraph({...req,focus:n.focus,limit:a==="all"?40:req.limit,offset},"expand");
        if(w!==work||view!=="network"||w.graph===old)return;
        offset=w.graph.next;
        if(++total>=24||w.graph.nodes.length>1390){
          message("当前图节点较多，请用「继续展开」分批查看余下记录。",8000);return
        }
      }while(a==="all"&&offset!=null)
    }
    return
  }
  return work.graphControls?.(a,id,b)
}
