"use strict";
const $ = (s, root=document) => root.querySelector(s);
const esc = s => String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const token=$('meta[name="fish-session"]').content, modal=$("#modal"), main=$("#main");
const icons={
  network:'<circle cx="5" cy="15" r="3"/><circle cx="12" cy="5" r="3"/><circle cx="19" cy="16" r="3"/><path d="m7 12.5 3-5M14 7.5l3.4 6M8 15l8 .7"/>',
  minus:'<path d="M5 12h14"/>',back:'<path d="M20 12H4m6-6-6 6 6 6"/>',
  fit:'<path d="M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5"/><circle cx="12" cy="12" r="2.5"/>',
  list:'<path d="M8 6h13M8 12h13M8 18h13M3 6h.5M3 12h.5M3 18h.5"/>',
  play:'<path d="M6 3.5v17L20 12Z"/>',pause:'<path d="M7 4v16M17 4v16"/>',type:'<path d="M4 7V4h16v3M12 4v16M8 20h8"/>',
  filter:'<path d="M3 4h18l-7 8v6l-4 2v-8Z"/>',
  copy:'<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 5V3H4v13h1"/>',
  up:'<path d="m6 15 6-6 6 6"/>',
  expand:'<path d="M14 4h6v6M4 14v6h6M20 4l-7 7m-9 9 7-7"/>',
  book:'<path d="M12 5c-3-2-6-2-10-1v15c4-1 7-1 10 1 3-2 6-2 10-1V4c-4-1-7-1-10 1Zm0 0v15"/>',
  code:'<path d="M5 3h10l4 4v14H5zM14 3v5h5M10 12l-1.5 2 1.5 2m4-4 1.5 2-1.5 2"/>',
  library:'<path d="M3.5 6a2 2 0 0 1 2-2h4l2 2h7a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2Z"/><path d="M4 10h16"/>',
  tasks:'<rect x="5" y="4.5" width="14" height="17" rx="2"/><rect x="9" y="2" width="6" height="5" rx="1.5"/><path d="m8 12 1.3 1.3 2-2.5M14 12h2M8 17h8"/>',
  queries:'<circle cx="10" cy="10" r="6.8"/><path d="m15 15 5.6 5.6"/>',
  versions:'<path d="M3.5 11a8.5 8.5 0 1 1 2.2 6M3.5 5.5V11H9M12 7.5V12l3.5 2"/>',
  settings:'<path d="M3 7h5m5 0h8M3 17h9m5 0h4"/><circle cx="10.5" cy="7" r="2.5"/><circle cx="14.5" cy="17" r="2.5"/>',
  exit:'<path d="M11 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h6M10 12h11m-5-5 5 5-5 5"/>',
  right:'<path d="M4 12h15m-6-6 6 6-6 6"/>',down:'<path d="m6 9 6 6 6-6"/>',
  plus:'<path d="M12 4v16M4 12h16"/>',close:'<path d="m6 6 12 12M6 18 18 6"/>',
  help:'<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.6 2.3c-.8.4-1.1.7-1.1 1.7m0 3h.01"/>',
  db:'<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
  link:'<path d="M9 15l6-6m-7 2-2 2a4 4 0 1 0 5 5l2-2m3-3 2-2a4 4 0 1 0-5-5l-2 2"/>',
  read:'<path d="M5 3h10l4 4v14H5zM14 3v5h5M9 12h6M9 16h4"/>',
  download:'<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>',
  ok:'<path d="m4.5 12 5 5L20 6.5"/>',warn:'<path d="M12 3 2 20h20zM12 9v4m0 3h.01"/>',
  sample:'<path d="M8 3h8M10 3v6L4 19q-.5 2 2 2h12q2.5 0 2-2L14 9V3M7 14h10"/>',
  shield:'<path d="M12 2.5 4 6v5c0 5 4 9 8 10.5C16 20 20 16 20 11V6zM8.5 12l2.5 2.5 4.5-5"/>',
  drive:'<path d="m3 14 3-9h12l3 9v5H3zM3 14h18m-5 2.5h.01m2 0h.01"/>',
  grid:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18m-12 0v10"/>',
};
const icon=k=>`<svg class="i" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${icons[k]??""}</svg>`;
const btn=(act,label,cls="",data="",symbol="",accessible="")=>`<button type="button" class="${cls}" data-act="${act}" data-id="${esc(data)}"${accessible?` aria-label="${esc(accessible)}"`:""}>${symbol?icon(symbol):""}${esc(label)}</button>`;
const topViews={queries:["Search","查询与导出"],network:["Network","关系图"],library:["Data & versions","数据与版本"]};
const searchViews={research:["Catalog","资料目录"],queries:["Quick search","快速查询"],browse:["Sources","来源与筛选"],papers:["Personal documents","个人文档"]};
const dataViews={library:["Downloads","整库下载"],coverage:["Coverage","收录范围"],
  versions:["Sources & batches","来源与批次"],settings:["Local tools","本地维护"]};
const views={...topViews,...dataViews,...searchViews,tasks:["Tasks","任务记录"],inventory:["Files","本地文件"]};
const labels={...Object.fromEntries(Object.entries(extraSources).map(([k,v])=>["legacy-"+k,v])),personal:"个人文档",supplement:"其他来源",base:"基础库",names:"PubChem 同义词",documents:"个人文献",pubchem:"PubChem 分子结构",
  bioassay:"PubChem BioAssay",ecotox:"EPA ECOTOX",pathways:"Reactome 与 GOA",archive:"独立归档文件"};
const jobs={...labels,migrate_library:"迁移资料库",verify_library:"核验当前库",catalog_zip:"导入 .21 换机清单",base_media:"恢复基础分发库",restore_library:"恢复整库归档",repair_library:"从备份修复",adopt_legacy:"接入旧版资料",export_library:"导出资料",personal_import:"导入个人文档",personal_embed:"建立语义索引",personal_restore:"恢复文档备份",personal_index:"解析已有文献",ecotox_local:"从本地 ECOTOX 归档建库",audit:"检查已有资料",names_local:"从原件建立同义词索引",names_online:"获取 PubChem 同义词",
  rollback:"切换数据版本",verify:"重新核验版本",example:"建立示例库"};
const states={queued:"排队中",running:"执行中",cancelling:"正在停止",complete:"已完成",cancelled:"已停止",
  failed:"失败",blocked:"需要处理",interrupted:"已中断"};
const kinds={species:["物种","base","学名、中文名或编号","Oryzias melastigma"],names:["同义词","names","完整名称","Norfloxacin"],
  ecotox:["鱼类试验结果","ecotox","物种、化学品或 CAS 号",""],pubchem:["分子属性","pubchem","CID 编号","4539"],
  cid:["活性记录 · CID","bioassay","CID 编号","4539"],aid:["活性记录 · AID","bioassay","AID 编号",""],
  reactome:["通路","pathways","通路名或编号",""],hierarchy:["通路层级","pathways","父级或子级编号",""],
  goa:["GO 注释","pathways","基因符号或 GO 编号",""]};
let versionFilter={offset:0,term:"",component:""};
const versionById=id=>state.history?.items.find(v=>v.id===id)||state.versions.find(v=>v.id===id);
let state=null,view="library",offset=0,serial=0,timer,toastTimer,queryResult,selectedKind="",stopped=false,renderKey="";
const active=k=>state.versions.find(v=>v.active&&v.component===k);
const current=()=>state.libraries.find(x=>x.id===state.library);
const sample=()=>current()?.mode==="example";
const busy=j=>["queued","running","cancelling"].includes(j.status);
const nfmt=n=>Number(n).toLocaleString("zh-CN");
const stamp=n=>new Date(n).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false});
function bytes(n) {
  if(n==null)return "—";
  let i=0;while(n>=1024&&i<4){n/=1024;i++}
  return (i?n.toFixed(1):Math.trunc(n))+" "+["B","KiB","MiB","GiB","TiB"][i];
}
function message(t,hold=4000){
  const el=$("#toast");el.textContent=t;el.hidden=false;
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.hidden=true,hold);
}
function detail(err){
  const e=err?.error||err||{};
  return `<div class="errorbox" role="alert"><strong>${icon("warn")}${esc(e.title||e.message||"操作未完成")}</strong>
    ${e.stage?`<p>发生步骤　${esc(e.stage)}</p>`:""}
    ${e.retry_after_seconds>0?`<p>来源建议等待 ${esc(e.retry_after_seconds)} 秒后重试。</p>`:""}
    ${e.detail?`<p>${esc(e.detail)}</p>`:""}<p>${esc(e.action||"请检查本机程序是否仍在运行。")}</p>
    ${e.code?`<small>错误代码　${esc(e.code)}</small>`:""}</div>`;
}
async function api(action,data={},file=false){
  const res=await fetch("/api/"+action,{method:"POST",cache:"no-store",
    headers:{"Content-Type":"application/json","X-Fish-Session":token},
    body:JSON.stringify({library:state?.library,...data})});
  if(res.status===204)throw {code:"cancelled",title:"已停止读取",action:"可以重新查询。"};
  if(!res.ok)throw (await res.json()).error;
  return file?res.blob():res.json();
}
let dialogOpener=null;
function originalFocus(){
  const el=document.activeElement;
  return el?.shadowRoot?.activeElement||el;
}
modal.addEventListener("close",()=>{
  if(modal.open)return;
  const el=dialogOpener;
  dialogOpener=null;
  if(el?.isConnected&&(!document.activeElement||document.activeElement===document.body))
    el.focus({preventScroll:true});
});
function show(title,body,actions="",wide=false){
  if(!modal.open)dialogOpener=originalFocus();
  modal.className=wide?"wide":"";
  modal.innerHTML=`<div class="d-head"><h2 id="modal-title">${esc(title)}</h2><button type="button" class="quiet icon" data-act="close" aria-label="关闭">${icon("close")}</button></div>
    <div class="d-body">${body}<div id="issue"></div></div>${actions?`<div class="d-foot">${actions}</div>`:""}`;
  if(!modal.open)modal.showModal();
  else {modal.scrollTop=0;$("#modal-title").tabIndex=-1;$("#modal-title").focus({preventScroll:true})}
}
function failure(e){
  if(modal.open&&$("#issue")){
    const target=$("#issue"),mode=$('[data-act="connect"]',modal)?.dataset.id;
    const remedy=e.code==="no_library"&&mode==="attach"?btn("reselect","在此位置新建资料库","link","new","plus"):
      e.code==="version_conflict"&&["new","restore"].includes(mode)?btn("reselect","接入已有资料库","link","attach","link"):"";
    target.innerHTML=detail(e)+remedy;
    target.scrollIntoView({block:"nearest"});
  }
  else show("操作未完成",detail(e),btn("close","知道了","primary"));
}
function go(next){
  if(modal.open)modal.close();
  if(!views[next])return;
  if(view!==next){
    work.disposeCatalog?.();work.destroyAtlas?.();stopReading(work.pageRead);stopReading(work.graphRead);
    offset=0;window.scrollTo(0,0);
    clearTimeout(toastTimer);$("#toast").hidden=true;
  }
  view=next;renderKey="";return refresh();
}
function file(blob,name){
  const url=URL.createObjectURL(blob),a=document.createElement("a");
  a.href=url;a.download=name;document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),60000);
}
function badge(label,cls=""){return `<span class="badge ${cls}">${esc(label)}</span>`}
function actions(...bs){return `<div class="actions">${bs.join("")}</div>`}
function section(title,copy,buttons=""){return `<div class="section"><div><h2>${esc(title)}</h2><p>${esc(copy)}</p></div>${buttons}</div>`}
const sourceInfo={
  base:{format:"sqlite3",title:"Base library",summary:"基础库与物种名录",action:"核对基础库",
    detail:"核对原基础库或导入分发归档。可检索物种、物质、观测、来源及已登记的附表。完整观测图需配套索引。"},
  names:{format:"gz",title:"PubChem Synonyms",summary:"化合物同义词与 CID 对照",
    detail:"从 CID 与名称的对应记录检索同义词。可导入 .gz 原件。"},
  ecotox:{format:"zip",title:"EPA ECOTOX",summary:"鱼类毒性试验结果",
    detail:"查询 EPA 的鱼类试验结果、终点和参考文献。"},
  bioassay:{format:"tsv.gz",title:"PubChem BioAssay",summary:"生物活性与测定目录",
    detail:"按 CID 或 AID 查询生物活性及测定目录。"},
  pubchem:{format:"sdf.gz",title:"PubChem Compound",summary:"化合物结构与分子属性",
    detail:"按 CID 检索分子属性并定位 SDF 原件。数据量很大。"},
  pathways:{format:"txt · gaf",title:"Reactome & GOA",summary:"通路层级与基因功能注释",
    detail:"查询斑马鱼通路、层级关系与 GO 注释。"},
  documents:{format:"多格式",title:"Personal documents",summary:"个人文献原件（PDF、HTML 与 XML）",action:"接入文献",
    detail:"核对旧版文献并另存原件，也能提取文字。个人文档可独立导入、检索与备份。"}
};
const kindFor={base:"species",names:"names",ecotox:"ecotox",pubchem:"pubchem",bioassay:"cid",pathways:"reactome"};
const localOnly=k=>k==="base"||k==="documents";
function libraryActions(k,v){
  if(!state.library)return btn("about-source","来源说明","link",k,"read");
  const use=k==="documents"?btn("docs","查看资料","link"):btn("look","查询","link",kindFor[k]);
  if(sample())return v?use:"";
  const task=k==="names"?"names_online":k;
  const running=state.jobs.items.find(j=>busy(j)&&(j.kind===task||(k==="names"&&j.kind==="names_local")||(k==="ecotox"&&j.kind==="ecotox_local")));
  return (v?use:"")+(k==="base"?btn("ws-base-media","基础分发库","link"):k==="names"?btn("import","本地导入","link"):k==="ecotox"?btn("import-epa","本地导入","link"):"")+
    (running?btn("goto","查看任务","link","tasks","tasks"):btn("source",v?localOnly(k)?"重新核对":"检查更新":sourceInfo[k].action||"获取官方版",
      "link",task,localOnly(k)?"link":"download"));
}
function componentList(coverage=false){
  const keys=sample()&&!coverage?["base","names"]:Object.keys(sourceInfo);
  return `<ul class="data-support-list${state.library&&!sample()&&!coverage?" connected":""}">${keys.map(k=>{
    const v=active(k),partial=v&&v.required&&v.required>v.count;
    const status=v?(partial?"部分接入":sample()?"示例":"已接入"):state.library?"未接入":localOnly(k)?"本地核对":"公开来源";
    const info=sourceInfo[k],copy=coverage?info.detail:v?v.label:info.summary;
    const links=coverage?btn("about-source","来源说明","link",k,"read"):libraryActions(k,v);
    return `<li><span class="format">${info.format}</span><div class="copy"><h3>${esc(info.title)}</h3>
      <p>${esc(copy)}</p></div><span class="status ${partial?"amber":v?"green":""}">${status}</span>${actions(links)}</li>`;
  }).join("")}</ul>`
}
function formatPanel(fmt){
  const excel=fmt==="xlsx",ready=state.versions.some(v=>v.active&&!["documents","archive"].includes(v.component));
  const q=queryResult?.rows.length?queryResult:null;
  const scopes=[["all","All records　全库资料"],["selection","Collections　选择资料表"]];
  if(work.result)scopes.push(["filtered","Filtered records　筛选结果"],["page","Current page　筛选当前页"]);
  if(q)scopes.push(["quick","Quick search　快速查询本页"]);
  const scope=scopes.some(x=>x[0]===work.scopes[fmt])?work.scopes[fmt]:"all";
  const name=exportNote(fmt,scope);
  return `<section class="data-alternate-format">
    <div class="data-format-heading">${icon(excel?"read":"code")}
      <div><h3 lang="en">${excel?"Excel workbook":"SQL export"}</h3>
      <div class="format-select"><select data-scope="${fmt}" aria-label="${excel?"Excel":"SQL"} 导出范围">${options(scopes,scope)}</select>${icon("down")}</div></div>
    </div>
    <div class="data-alternate-action"><span data-name="${fmt}">${name}</span>
      ${q&&scope!=="quick"?btn("export","快速查询本页","link small-action",fmt):""}
      ${ready?btn("ws-download","Download","link",fmt,"download","Download · "+formatNames[fmt]):`<button type="button" class="link" disabled title="接入资料后可下载">${icon("download")}Download</button>`}
    </div></section>`;
}
const releaseFiles={dictionary:["data-dictionary.csv","字段说明"],schema:["schema.sql","空库结构模板"],
  manifest:["base-files.json","基础文件清单"],release:["fish-base-current-release.json","基础发行清单"]};
function supporting(){
  const ready=state.versions.some(v=>v.active&&!["documents","archive"].includes(v.component));
  const any=state.versions.some(v=>v.active);
  const rows=[
    ["csv","Filtered records","当前筛选资料明细","csv"],
    ["csv","Data dictionary","字段说明","dictionary"],
    ["sql","Database schema","空库结构模板","schema"],
    ["json","File manifest","文件清单与 SHA-256","manifest"]
  ];
  return `<section class="data-support-section"><h2>Supporting files <span>明细与辅助文件</span></h2>
    <ul class="support-downloads">${rows.map(([type,title,desc,fmt])=>{
      const available=fmt==="manifest"?any:ready;
      const reference=!available&&releaseFiles[fmt];
      return `<li>
      <span class="format">${type}</span><div class="copy"><h3>${title}</h3><p>${desc}</p></div>
      <span class="file-hint">${reference?"原版 .21":available?fmt==="csv"?(work.result?"已筛选":queryResult?.rows.length?"快速查询本页":"选择范围"):"当前版本":"—"}</span>
      ${available?btn("ws-download","Download","link",fmt,"download","Download · "+formatNames[fmt]):reference?btn("ws-references","Download","link",fmt,"download","Download · .21 "+desc):'<button class="link" type="button" title="接入资料后可下载" disabled>'+icon("download")+'Download</button>'}
    </li>`}).join("")}</ul>${any?btn("ws-references","查看 .21 基础发行参考文件","link","release","read"):""}</section>`
}
function library(){
  const item=current(),s=sample(),count=state.versions.filter(v=>v.active&&v.component!=="archive").length;
  const ready=state.versions.some(v=>v.active&&!["documents","archive"].includes(v.component));
  if(!item)return `<div class="data-main-formats welcome">
    <section class="data-primary-format">
      <div class="data-format-heading">${icon("db")}<div><h2 lang="en">Library</h2><span>开始使用</span></div></div>
      <div class="description"><p>先用示例查一条记录，再查看关系图。</p><p>新建资料库不会自动下载数据。</p></div>
      <div class="install-actions">${btn("example","打开示例库","primary","","sample")}${btn("new","新建资料库","secondary","","plus")}</div>
    </section>
    <div class="data-alternate-formats welcome-paths">
      <section class="data-alternate-format">${btn("attach","接入已有资料库","link","","link")}<p>资料库还在，选择原文件夹即可。</p></section>
      <section class="data-alternate-format">${btn("restore","恢复整库 ZIP","link","","db")}<p>已有完整备份和 SHA-256，可恢复到新位置。</p></section>
      <div class="welcome-foot">${btn("help","旧版资料与换机说明","link","","book")}${btn("ws-references","旧版 .21 参考文件","link","dictionary")}</div>
    </div></div>
    <section class="data-support-section"><h2>Data components <span>数据组件</span></h2>${componentList()}</section>`;
  const activeJob=state.jobs.items.find(busy);
  const pending=state.jobs.items.find(j=>["failed","blocked","interrupted"].includes(j.status)&&
    !state.jobs.items.some(later=>later.kind===j.kind&&later.updated>j.updated&&later.status==="complete"));
  const intro=s?"<p>可查询物种、同义词和实验记录，查看关系图并导出。</p><p>示例仅供体验，不能用于研究或恢复个人资料库。</p>":
    `<p class="location">${esc(item.location)}</p><p>${count?"已接入 "+count+" 类组件":"空库，可获取公开资料或接入原件"}　·　可用空间 ${bytes(state.space?.free)}</p>`;
  const sampleReady=!s||!!active("base")&&!!active("names");
  const buttons=!sampleReady?btn("goto",activeJob?"正在准备示例资料":"查看准备记录","secondary","tasks","tasks"):s?
    btn("look","查询示例","primary","species","queries")+btn("new","新建资料库","secondary","","plus"):
    !count&&!state.owner&&!state.checklists?btn("ws-collect","获取公开资料","primary","","download")+btn("audit","检查已有资料","secondary","","shield"):
    btn("audit","检查已有资料","primary","","shield")+btn("ws-collect","检查并补齐","secondary","","download");
  const meta=(ready?btn("ws-download","SQLite only","link","sqlite3"):"")+
    (count?btn("ws-download",s?"示例 ZIP":"备份当前库","link","zip"):"")+
    (!s&&ready?btn("ws-restore-library","恢复整库 ZIP","link"):"")+btn("open","打开目录","link","library");
  const alternate=ready?formatPanel("xlsx")+formatPanel("sql"):s?'<p class="subtle">示例准备完成后可导出。</p>':
    `<section class="data-alternate-format">${btn("ws-restore-library","恢复整库 ZIP","link","","db")}<p>恢复备份中启用的资料，保留旧版本。</p></section>
      <section class="data-alternate-format">${btn("ws-base-media","接入基础分发库","link","","library")}<p>使用获准取得的发行清单和归档。</p></section>
      <div class="welcome-foot">${btn("ws-zip-list","导入 .21 清单","link","","list")}${btn("ws-old-data","接入旧版资料","link")}</div>`;
  return `<div class="data-main-formats">
    <section class="data-primary-format">
      <div class="data-format-heading">${icon("db")}<div><h2 lang="en">Current library</h2><span>${s?"示例库":"当前资料库"}</span></div></div>
      <div class="description">${intro}</div>
      <div class="install-actions">${buttons}</div>
      <div class="data-library-meta">${meta}</div>
    </section>
    <div class="data-alternate-formats${ready?"":" welcome-paths"}">${alternate}</div>
  </div>
  ${activeJob?`<div class="notice">${icon("download")}<span>${esc(jobs[activeJob.kind])}　${esc(activeJob.stage)}</span>${btn("goto","查看进度","link","tasks")}</div>`:""}
  ${pending?`<div class="notice amber">${icon("warn")}<span>${esc(jobs[pending.kind])}　${esc(pending.error?.title||pending.stage)}</span>${btn("goto","查看处理方法","link","tasks")}</div>`:""}
  ${ready?supporting():""}
  <section class="data-support-section"><h2>Data components <span>数据组件</span></h2>${componentList()}</section>
  ${ready&&!s?`<div class="inset">${section("旧版资料",state.checklists?"已找到本库清单。接入时会核对资料版本和文件摘要。":"使用原版 .21 清单核对已有文件，清单不包含原件。",actions(btn("ws-zip-list",state.checklists?"重新核对 .21 清单":"导入 .21 清单","secondary","","list"),btn("ws-old-data","接入旧版资料","secondary","","link")))}</div>`:""}
  ${item&&!s?`<div class="inset">${section("按摘要保存归档","按 SHA-256 核验主来源和备用来源。归档文件不会自动解压或接入。",btn("archive","添加下载","secondary","","plus"))}</div>`:""}
  <div class="footnote">本版按组件接入资料，部分来源另需原件或授权。${btn("goto","查看收录范围","link","coverage")}</div>`;
}
function coverage(){
  return `${section("资料来源",sample()?"当前是示例库。以下为个人资料库可接入的来源。":"支持按需获取五组公开来源。基础库和个人文献需使用已有文件核对。")}
    ${componentList(true)}
    <section class="inset"><h2>另需原件、清单或授权</h2>${scopeDetails(false)}</section>`;
}
function recoveryAction(j){
  const code=j.error?.code;
  if(["interrupted","cancelled"].includes(j.status)||j.error?.retryable)
    return btn("retry","继续任务","secondary",j.id,"right");
  const local={
    names_local:["import","重选同义词原件"],ecotox_local:["import-epa","重选归档"],
    base_media:["ws-base-media","核对附件"],restore_library:["ws-restore-library","重选备份"],repair_library:["ws-restore-library","重选备份"],
    catalog_zip:["ws-zip-list","重选换机包"],archive:["archive","重新核对来源"],
    adopt_legacy:["ws-old-data","重选资料目录"],personal_restore:["ws-restore-papers","重选备份"],
    personal_import:["goto","重新导入","papers"],personal_embed:["goto","查看文档设置","papers"],
    export_library:["goto","重新选择范围","library"],rollback:["goto","核对版本","versions"],
    verify:["goto","核对版本","versions"],documents:["goto","核对资料","library"]
  };
  if(["missing","hash_mismatch","bad_index"].includes(code)&&["verify_library","verify","audit"].includes(j.kind)&&!sample())
    return btn("ws-restore-library","从备份修复","secondary")+btn("goto","核对版本","link","versions");
  if(["proxy","proxy_auth","portal"].includes(code))return btn("retry","处理后继续","secondary",j.id);
  if(code==="response_invalid")return btn("retry","重新核对并继续","secondary",j.id);
  if(code==="busy"||code==="locked")return btn("retry","重新检查","secondary",j.id);
  if(j.kind==="migrate_library")return btn("migrate","重选位置","link")+btn("retry","处理后继续","secondary",j.id);
  if(code==="space"&&current()&&!sample())
    return btn("migrate","迁移资料库","link")+btn("retry","处理后重试","secondary",j.id);
  if(["permission","space","no_library"].includes(code))
    return btn("switch","选择资料库","link")+btn("retry","处理后重试","secondary",j.id);
  if(code==="network_access"&&j.kind==="ecotox")return btn("import-epa","导入获准归档","secondary");
  if(code==="network_access"&&j.kind==="names_online")return btn("import","导入获准原件","secondary");
  if(["names_online","pubchem","pathways","bioassay","ecotox"].includes(j.kind))
    return btn("source","重新核对来源","secondary",j.kind);
  const [action,title,target]=local[j.kind]||["goto","查看资料库","library"];
  return btn(action,title,"secondary",target)
}
let receiptDownload;
const checkLabels={species:"物种名录",names:"同义词与 CID",ecotox:"鱼类试验",reactome:"通路",goa:"GO 注释",
  cid:"BioAssay 活性",pubchem:"分子属性",sdf:"SDF 原件",pdf:"文献 PDF",original:"文献原件",personal:"个人文档"};
const checkAction={
  missing:"确认原件位置及当前启用版本",bad_index:"先核对该版的收录范围和索引",
  no_probe:"没有可抽查的记录，请检查收录范围",lookup_mismatch:"核对来源版本与索引",
  hash_mismatch:"核对备份摘要及原件",source_changed:"等文件稳定后重新核验",export:"重新导出并核对记录",
  space:"腾出工作空间，再重新核验",data_schema:"请核对文件格式及版本"
};
const checkName=kind=>checkLabels[kind]||"来源回读";
function showReceipt(j){
  const r=j?.receipt?.verification;
  if(!r)throw new Error("请重新打开该任务的核验回执。");
  receiptDownload=r;
  const names=keys=>keys.map(k=>esc(labels[k]||k)).join("、");
  const gaps=r.components.filter(c=>c.missing||c.skipped);
  const legacy=r.schema===1;
  const matched=r.archive_sha256?(r.archive_matches?"范围与版本一致":"范围或版本已变化"):"未执行恢复，仅核对当前库";
  const passed=r.checks.filter(c=>c.ok).length;
  const reading=r.checks.length?`${passed} / ${r.checks.length} 项通过`:"仅核对文件";
  const entry=(label,value)=>`<div><dt>${label}</dt><dd>${value}</dd></div>`;
  const checkRows=r.checks.map(c=>`<li><b>${esc(checkName(c.kind))}</b>
    <span>${c.ok?esc(c.formats?.join("、").toUpperCase()||"原件回读"):esc(checkAction[c.code]||"请核对对应组件")}
    ${!c.ok?`<small> · ${esc(c.code)}</small>`:""}</span>${badge(c.ok?"通过":"待处理",c.ok?"green":"amber")}</li>`);
  show(r.verified_recovery?"恢复核验通过":"当前库核验回执",`<div class="receipt-view">
    <p class="muted">${esc(new Date(r.utc).toLocaleString())}　·　${nfmt(r.components.length)} 个组件　·　${bytes(r.bytes)}</p>
    <dl class="receipt-facts">
      ${entry("文件完整性",`${nfmt(r.files)} 份文件摘要一致`)}
      ${entry("已启用资料",gaps.length?`${gaps.length} 个组件有缺项`:`${nfmt(r.tables)} 张可读表`)}
      ${entry("备份比对",matched)}
      ${entry("回读抽查",reading)}
    </dl>
    ${r.notes.map(n=>`<p>${esc(n)}</p>`).join("")}
    ${r.changed.length?`<p>已变化或未启用　${names(r.changed)}</p>`:""}
    ${r.additional.length?`<p>另有启用　${names(r.additional)}</p>`:""}
    ${gaps.map(c=>`<p>${names([c.component])}　缺 ${nfmt(c.missing)} 项，跳过 ${nfmt(c.skipped)} 项</p>`).join("")}
    ${checkRows.length?`<details ${passed<checkRows.length?"open":""}><summary>查看回读明细</summary>
      ${legacy?"<p>旧版按固定样本核对。缺少样本不代表索引损坏。</p>":""}
      <ul class="checks">${checkRows.join("")}</ul></details>`:""}
    <details><summary>本次核验范围</summary><p>已启用　${names(r.components.map(c=>c.component))}</p>
      ${r.file_only?.length?`<p>仅核对文件　${names(r.file_only)}</p>`:""}
      ${r.inactive?.length?`<p>未接入，未计作失败　${names(r.inactive)}</p>`:""}
      ${r.handoff_checked?"<p>恢复前已比对交接清单。</p>":""}
      ${r.inventory_compared?`<p class="path">组件及文件摘要　SHA-256　${esc(r.inventory_sha256)}</p>`:""}
      ${r.archive_sha256?`<p class="path">上次恢复的备份摘要　SHA-256　${esc(r.archive_sha256)}</p>`:""}
    </details>
    <p class="hint">仅核验已启用的资料。回执不含文件名、路径或原文。</p></div>`,
    btn("close","关闭","link")+btn("save-receipt","保存回执","primary"));
}
function timeLeft(seconds){
  if(seconds<60)return "不足 1 分钟";
  const mins=Math.ceil(seconds/60);
  return mins<60?`约 ${mins} 分钟`:`约 ${Math.floor(mins/60)} 小时${mins%60?" "+mins%60+" 分钟":""}`;
}
function transferNote(j,p){
  if(!p.mode||!p.total||p.done==null||j.status==="complete")return "";
  const left=p.total-p.done,active=j.status==="running";
  if(!active&&p.mode==="whole")return `<span>来源不支持续传，重试需重下 ${bytes(p.total)}</span>`;
  if(!active&&["source_changed","hash_mismatch","range","response_invalid"].includes(j.error?.code))return "<span>请先核对来源版本，暂无法估算可复用量</span>";
  if(left<=0)return "<span>文件仍需完整核对</span>";
  if(!active)return `<span>按上次记录还需 ${bytes(left)}，继续前将复核断点</span>`;
  const fresh=Date.now()-j.updated<20000&&!p.wait;
  return `<span>本文件剩余 ${bytes(left)}</span>${fresh&&p.rate?`<span>${bytes(p.rate)}/s${p.eta?"　"+timeLeft(p.eta):""}</span>`:""}`
}
function taskRow(j){
  const p=j.progress??{},r=j.receipt??{},b=busy(j),ok=j.status==="complete";
  const percent=p.total&&p.done!=null?Math.min(100,100*p.done/p.total):null;
  const unit=n=>p.unit==="bytes"?bytes(n):nfmt(n);
  let extra="";
  if(b||!ok)extra=`<div class="progressinfo"><span>${esc(j.kind==="verify_library"?labels[p.label]||p.label||j.stage:p.label||"")}</span>
      ${j.kind==="verify_library"&&p.received?`<span>已读取 ${bytes(p.received)}</span>`:""}
      ${p.total&&p.done!=null?`<span>${unit(p.done)} / ${unit(p.total)}　${percent.toFixed(1)}%</span>`:""}
      ${transferNote(j,p)}${p.reused?`<span>复用 ${bytes(p.reused)}</span>`:""}
      ${j.status==="running"&&p.connections?`<span>${esc(p.connections)} 个连接</span>`:""}${j.status==="running"&&p.wait?`<span>等待 ${esc(p.wait)} 秒</span>`:""}</div>`;
  const ready=ok&&r.lookup&&r.revision&&active(kinds[r.lookup]?.[1])?.revision===r.revision;
  const retry=["cancelled","interrupted","failed","blocked"].includes(j.status);
  const issues=ok&&["audit","adopt_legacy","catalog_zip","verify_library"].includes(j.kind)&&(r.issues||r.checked?.some(c=>c.error||c.partial||c.pending));
  const actionFor=c=>{
    if(c.error?.code!=="missing"||c.error.detail)return c.error?.action;
    const help={names:"可从资料库页导入原件或获取公开版。",documents:"请在整库下载中导入 .21 清单，确认原件位置后点「接入文献」。",ecotox:"可从资料库页获取，或导入获准的日期归档。"};
    return help[c.component]||"已有文件请确认资料盘和版本目录，也可以按需获取。";
  };
  const fix=c=>{
    if(sample()||(!c.error&&!c.partial&&!c.pending&&!c.optional))return "";
    if(c.component==="base")return btn("ws-base-media","核对归档","link");
    if(c.component==="documents")return btn("source","接入文献","link","documents");
    if(["names","pubchem","bioassay","ecotox","pathways"].includes(c.component))
      return btn("source","查看来源","link",c.component==="names"?"names_online":c.component);
    return "";
  };
  const available=r.checked?.filter(c=>c.optional)??[];
  const empty=ok&&r.empty&&!issues;
  const checkRow=c=>`<li><b>${esc(labels[c.component])}</b><span>${esc(c.label||c.error?.title)}${c.error?` · ${esc(c.error.detail||actionFor(c))}`:""}</span>${fix(c)}</li>`;
  const checks=r.checked?.filter(c=>!c.optional).map(checkRow).join("");
  return `<article class="panel task" data-job="${esc(j.id)}">
    <div class="group"><h3>${esc(jobs[j.kind]||j.kind)} ${badge(issues?"已检查 · 有待处理项":empty?"尚未接入资料":ready?"已可查询":states[j.status],issues?"amber":empty?"":ok?"green":b?"blue":"amber")}</h3><small>${stamp(j.updated)}</small></div>
    ${j.error&&j.status!=="cancelled"?"":`<p>${esc(r.message||j.stage)}</p>`}${extra}
    ${b?`<progress aria-label="完成进度" max="100" ${percent!=null?`value="${percent}"`:""}></progress>`:""}
    ${j.error&&j.status!=="cancelled"?detail(j.error):""}
    ${j.post_commit?`<p>结果已保存，后续整理未完成。请检查已有资料。 · ${esc(j.post_commit)}</p>`:""}
    ${ok&&r.file&&j.kind==="export_library"?`<p class="path">${r.backup_folder?esc(r.backup_folder)+"<br>":""}${bytes(r.bytes)}　·　SHA-256　${esc(r.sha256)}</p>`:""}
    ${checks?`<ul class="checks">${checks}</ul>`:""}
    ${available.length?`<details class="optional-checks"><summary>可按需接入 · ${available.length} 类</summary><ul class="checks">${available.map(checkRow).join("")}</ul></details>`:""}
    <div class="task-footer"><small>${esc(j.id.slice(0,8))} ${j.parent_id?" · 接续任务":""}</small>
    ${actions(ok&&r.file&&j.kind==="export_library"?btn("ws-digest","复制摘要","link",j.id,"copy"):"",ok&&r.handoff?btn("ws-handoff-save","保存交接清单","link",j.id):"",ok&&r.file&&j.kind==="export_library"?r.backup_folder?btn("open-backup","打开备份目录","secondary",j.id,"library"):btn("open","打开导出目录","secondary","exports","library"):"",!offset&&ok&&["restore_library","repair_library"].includes(j.kind)&&state.jobs.items.find(t=>["restore_library","repair_library"].includes(t.kind)&&t.status==="complete")?.id===j.id?btn("verify-library","核验当前库","secondary"):"",ok&&r.verification?btn("receipt","核验回执","secondary",j.id):"",btn("events","处理记录","link",j.id),b&&j.status!=="cancelling"?btn("stop","停止","secondary",j.id):"",
        b&&j.batch&&j.status!=="cancelling"?btn("ws-end-group","停止整批","link",j.batch):"",
        issues&&!sample()&&j.kind!=="verify_library"?btn("goto","前往资料库","secondary","library"):"",
        ready?btn("look","打开查询","secondary",r.lookup):"",
        ok&&j.kind==="migrate_library"&&r.destination?btn("select","切换到新库","secondary",r.destination):"",
        retry?recoveryAction(j):"")}</div>
    </article>`
}
function tasks(){
  const {items,total,legacy,elsewhere}=state.jobs;
  const other=state.libraries.filter(r=>elsewhere[r.id]).map(r=>`<div class="notice">
    ${icon("tasks")}<span>还有 ${nfmt(elsewhere[r.id])} 项任务在其他资料库执行或排队<br>${esc(r.location)}</span>
    ${btn("select-tasks","查看任务","link",r.id)}</div>`).join("");
  return `${section("任务进度",`共 ${nfmt(total)} 项。${legacy?`另有 ${nfmt(legacy)} 项旧版历史记录。`:""}中断后可手动继续。`,btn("summary","预览诊断摘要","secondary","","read"))}
    ${other}
    ${items.length?items.map(taskRow).join(""):empty("tasks","当前没有任务","接入资料或核验组件后，可在此查看进度和处理方法。")}
    ${paginator(offset,25,offset+items.length<total,"page",total)}`
}
function paginator(begin,limit,more,act,total){
  if(!begin&&!more)return "";
  return actions(begin?btn(act,"上一页","secondary",Math.max(0,begin-limit)):"",
    `<small>第 ${Math.floor(begin/limit)+1} 页${total!=null?` / 共 ${Math.ceil(total/limit)} 页`:""}</small>`,
    more?btn(act,"下一页","secondary",begin+limit):"");
}
function empty(symbol,title,body,button=true){
  return `<div class="panel empty"><span class="glyph">${icon(symbol)}</span><h2>${title}</h2><p>${body}</p>
    ${button?btn("goto","前往资料库","secondary","library"):""}</div>`
}
function versions(){
  const page=state.history||{items:[],total:0,offset:0,limit:25};
  const choices=[["","全部组件"],...Object.entries(labels).filter(([key])=>key!=="supplement")];
  const filter=`<form id="versions-form" class="versions-tools">
    <select id="version-component" aria-label="筛选组件">${options(choices,versionFilter.component)}</select>
    <input id="version-term" type="search" placeholder="名称或摘要" aria-label="按版本名称或 SHA-256 查询" maxlength="80" value="${esc(versionFilter.term)}">
    <button type="submit" class="secondary">查询</button>
    ${versionFilter.component||versionFilter.term?btn("version-reset","清除","link"):""}
    <span class="subtle" role="status">共 ${nfmt(page.total)} 个版本</span></form>`;
  const items=page.items.map(v=>`<li class="item"><span class="glyph small">${icon("versions")}</span>
    <div class="copy"><h3>${esc(labels[v.component])} ${badge(v.active?"当前使用":"已保留",v.active?"green":"")}</h3>
    <p>${esc(v.label)}</p><small>${esc(v.revision.slice(0,12))}　核对时间 ${new Date(v.checked).getFullYear()}/${stamp(v.checked)}</small></div>
    ${v.registration==="enabled"?btn("ws-copy-files","文件明细","link",v.id):btn("ws-manage",v.registration==="removed"?"恢复登记":"启用管理入口","link",v.id)}
    ${btn(v.active?"verify":"rollback",v.active?"重新核验":"切换至此版本","secondary",v.id)}</li>`).join("");
  return `${section("数据版本","切换前会重新核对所选文件。原版本将保留在资料盘。")}
    ${filter}
    ${items?`<ul class="panel list">${items}</ul>`:versionFilter.term||versionFilter.component?'<p class="subtle">没有匹配的版本，请更换条件。</p>':empty("versions","尚未接入可用版本","可以先核对原资料，也可按组件取得资料。")}
    ${paginator(page.offset,page.limit,page.offset+page.items.length<page.total,"version-page",page.total)}`
}

const fieldTitles={taxon_id:"物种标识",ncbi_taxid:"NCBI TaxID",scientific_name:"学名",common_name:"常用名",
  cid:"CID",synonym:"来源名称",lookup_key:"检索键",chemical:"化学品",species:"物种",endpoint:"终点",
  effect:"效应",concentration:"浓度",concentration_unit:"单位",name:"名称",formula:"分子式",pathway_id:"通路编号",
  symbol:"基因符号",negated:"否定注释",relation:"来源关系",assertion_kind:"证据类型",revoked:"已撤销"};
const kindTitles={species:"Species",names:"Synonyms",ecotox:"Test results",pubchem:"Compound properties",
  cid:"Bioactivity by CID",aid:"Bioactivity by AID",reactome:"Pathways",hierarchy:"Pathway hierarchy",goa:"GO annotations"};
function queryView(){
  const enabled=Object.keys(kinds).filter(k=>active(kinds[k][1]));
  if(!enabled.length)return empty("queries","尚无可查询的组件","接入已有资料，或先使用独立的示例库。");
  if(!enabled.includes(selectedKind))selectedKind=enabled[0];
  const opts=enabled.map(k=>`<option value="${k}" ${k===selectedKind?"selected":""}>${esc(kinds[k][0])}</option>`).join("");
  const links=enabled.map(k=>`<button type="button" data-act="look" data-id="${k}" ${k===selectedKind?'aria-current="page"':""}>
    ${esc(kindTitles[k])}<span>${esc(kinds[k][0])}</span></button>`).join("");
  const [,component,hint,example]=kinds[selectedKind];
  const g=active(component);
  return `<section class="search">
      <form id="search-form">
        <label>查询类型<select id="kind">${opts}</select></label>
        <label>查询内容<input id="term" type="search" maxlength="512" value="${esc(queryResult?.term??example)}" placeholder="${esc(hint)}" autocomplete="off"></label>
        <button type="submit" class="primary">${icon("queries")}查询</button>
      </form>
      ${btn("accept","核对查询和导出","secondary","","shield")}
      <p>${sample()?"示例库，仅供体验。　":""}${esc(labels[component])}　${esc(g.revision.slice(0,12))}　${selectedKind==="names"?"精确匹配名称，忽略大小写。同义词记录不能单独确认化学品身份。":esc(hint)}</p>
    </section>
    <div class="ws-browser-layout">
      <nav class="collection" aria-label="已接入的查询类型">${links}</nav>
      <div id="results" aria-live="polite">${queryResult?results():`<p class="subtle">输入查询内容后点击「查询」。</p>`}</div>
    </div>`
}
function results(){
  const q=queryResult,rows=q.rows;
  if(!rows.length)return empty("queries","当前来源没有匹配记录",q.kind==="names"?"同义词索引按完整名称匹配。可在资料目录或其他来源表继续检索。":"请核对查询内容和所用的数据版本。",false);
  const identifiers=q.kind==="names"?` · 本页 ${nfmt(new Set(rows.map(r=>r.cid).filter(v=>v!=null)).size)} 个 CID`:"";
  const columns={names:["cid","synonym","lookup_key"],ecotox:["chemical","species","endpoint","concentration","concentration_unit"],
    pubchem:["cid","name","formula","molecular_weight"],cid:["AID","CID","Activity Outcome","assertion_kind","revoked"],
    aid:["AID","CID","Activity Outcome","assertion_kind","revoked"],goa:["symbol","go_id","negated","relation","evidence_code"]}[q.kind]||Object.keys(rows[0]).slice(0,5);
  const head=columns.map(k=>`<th scope="col">${esc(fieldTitles[k]||k)}</th>`).join("");
  const body=rows.map((r,i)=>`<tr>${columns.map(k=>`<td>${esc(r[k]??"—")}</td>`).join("")}<td>${btn("record","详情","link",i)}</td></tr>`).join("");
  return `<section class="panel"><div class="group"><h2>${q.total==null?`本页 ${rows.length} 条`:`共 ${nfmt(q.total)} 条`}${identifiers} ${q.example?badge("示例","amber"):""}</h2>
      <small>${q.cached?"缓存命中 · ":""}${esc(q.elapsed_ms)} ms</small></div>
    <div class="tablewrap"><table><thead><tr>${head}<th>记录</th></tr></thead><tbody>${body}</tbody></table></div>
    <div class="exportbar"><span>导出当前页</span>${actions(...["csv","xlsx","sql"].map(f=>btn("export",f==="xlsx"?"Excel":f.toUpperCase(),"secondary",f,"download")),q.kind==="pubchem"?btn("sdf","SDF 原件","secondary"):"")}</div>
    </section>${paginator(q.offset,q.limit,q.has_more,"querypage",q.total)}`;
}
async function search(begin=0){
  const key=state.library,kind=$("#kind").value;
  const args={kind,term:$("#term").value,offset:begin,limit:25,generation:active(kinds[kind][1]).id};
  const dst=$("#results");
  dst.innerHTML='<p class="subtle">正在核对版本并查询…</p>';
  const nonce=dst.dataset.id=crypto.randomUUID();
  queryResult=null;
  try{
    const result=await api("query",{args});
    if(dst.isConnected&&view==="queries"&&state.library===key&&nonce===dst.dataset.id){
      queryResult=result;
      dst.innerHTML=results();
    }
  }catch(e){if(dst.isConnected&&nonce===dst.dataset.id)dst.innerHTML=detail(e)}
}
function settings(){
  const limit=[1,2,3,4].map(n=>`<option value="${n}" ${state.connections===n?"selected":""}>最多 ${n} 个连接</option>`).join("");
  const row=(name,text,buttons)=>`<li class="item"><div class="copy"><h3>${name}</h3><p>${esc(text)}</p></div>${actions(...buttons)}</li>`;
  return `${section("本机设置",`FishToxicology ${state.version} · 仅在本机运行`)}
    <section class="panel"><div class="group"><h2>下载与存储</h2></div><ul class="list">
      ${row("查询来源与副本","查看本机文件、状态和路径，管理各版本的本机副本。",[btn("goto","来源与批次","link","versions"),btn("goto","文件明细","secondary","inventory","library")])}
      ${row("个人文档","导入、阅读、检索和备份个人资料。",[btn("goto","文档管理","secondary","papers","book")])}
      ${row("并行下载上限","连接数会随网络情况调整。新任务使用新设置。",['<select id="connections" aria-label="并行下载上限">'+limit+'</select>'])}
      ${row("校验缓存",`已登记 ${nfmt(state.cache)} 项文件摘要。清空后，下次使用会重新核对。`,[btn("cache","清空缓存","secondary")])}
      ${current()?row(sample()?"示例资料":"当前资料库",current().location,[btn("open","打开目录","link","library"),!sample()?btn("migrate","迁移资料库","link"):"",!sample()&&state.versions.some(v=>v.active)?btn("verify-library","核验当前库","secondary"):""]):""}
      ${row("管理记录",state.home+"　保存设置与任务历史，备份记录不含资料原件。",[btn("open","打开目录","link","home"),btn("backup","备份记录","secondary","","db")])}
      ${current()&&!sample()?row("资料备份","完整 ZIP 可在新库恢复当前启用的原件与索引。建议选择独立磁盘。",[btn("review-handoff","核对回执","link"),btn("ws-restore-library","从备份恢复","link"),state.versions.some(v=>v.active)?btn("ws-download","备份当前库","secondary","zip"):""]):""}
    </ul></section>
    ${copyRows()}
    <section class="panel"><div class="group"><h2>诊断与维护</h2></div><ul class="list">
      ${row("本机诊断","可先查看版本、任务类型、用时和错误代码。程序不会自动发送。",[btn("open","日志目录","link","logs"),btn("summary","预览摘要","secondary")])}
      ${row("桌面程序",state.installation,[btn("removal-info","卸载说明","link"),btn("open","打开安装目录","secondary","app")])}
      ${row("使用说明","了解资料接入、程序退出和换机注意事项。",[btn("help","查看说明","secondary")])}
    </ul></section>`
}
function refreshHeader(){
  const item=current(),top=dataViews[view]||view==="inventory"?"library":searchViews[view]?"queries":view;
  const buttons=(items,selected,bilingual)=>Object.entries(items).map(([k,[en,zh]])=>
    `<button type="button" data-act="goto" data-id="${k}" aria-label="${en} ${zh}" title="${zh}" ${k===selected?'aria-current="page"':""}>${en}${bilingual?`<span>${zh}</span>`:""}${k==="tasks"&&state.jobs.active?`<b>${nfmt(state.jobs.active)}</b>`:""}</button>`
  ).join("");
  function updateNav(nav,html){
    if(nav.dataset.html===html)return;
    const id=nav.contains(document.activeElement)?document.activeElement.dataset.id:null;
    nav.innerHTML=nav.dataset.html=html;
    if(id)nav.querySelector(`[data-id="${id}"]`)?.focus({preventScroll:true});
  }
  updateNav($("#nav"),buttons(topViews,top,false));
  const tabs=top==="library"?dataViews:top==="queries"&&view!=="research"?searchViews:null;
  $("#subnav").hidden=!tabs;
  updateNav($("#subnav"),tabs?buttons(tabs,view==="inventory"?"settings":view,true):"");
  $("#heading").textContent=(topViews[top]||views[top])[0];
  $("#subtitle").textContent=(topViews[top]||views[top])[1];
  $("#tasks").innerHTML=icon("tasks")+"任务记录"+(state.jobs.active?`<b>${nfmt(state.jobs.active)}</b>`:"");
  $("#tasks").setAttribute("aria-current",view==="tasks"?"page":"false");
  $("#connection").classList.toggle("offline",!!state.health);
  $("#connection").textContent=state.health?"任务服务异常":"本机服务已连接";
  $("#version").textContent="v"+state.version;
  $("#help").innerHTML=icon("book")+"<span>User guide</span><small>使用说明</small>";
  const parent=item?.location.split(/[\\/]/).filter(Boolean).at(-2);
  const caption=item?sample()?"示例库":state.online?(parent||"个人资料库"):"资料盘离线":"选择资料库";
  $("#switch").innerHTML=`<span>${esc(caption)}</span>`+icon("down");
  $("#switch").setAttribute("aria-label",item?"切换资料库 · "+caption:"选择资料库");
  $("#switch").title=item?.location||"选择资料库";
  document.documentElement.style.setProperty("--bar-height",$(".masthead").offsetHeight+"px");
  document.title="FishToxicology · "+views[view][1];
}
function render(){
  refreshHeader();
  const missing=state.library&&!state.online&&view!=="settings"&&view!=="tasks";
  const busyKeys=["library","tasks","versions","coverage"].includes(view);
  const key=JSON.stringify([state.library,state.online,view,state.health,state.versions,state.connections,
    busyKeys&&view!=="versions"?state.jobs:view==="settings"?state.cache:null,offset,state.libraries,state.history]);
  if(key===renderKey)return;
  const focus=document.activeElement;
  const focused=main.contains(focus)&&focus.dataset?.act?[focus.dataset.act,focus.dataset.id]:null;
  const focusedJob=focus?.closest?.(".task")?.dataset.job;
  const expanded=new Set([...main.querySelectorAll(".optional-checks[open]")].map(d=>d.closest(".task").dataset.job));
  // Keep exports available only for this library and this exact revision.
  if(queryResult&&(!state.online||queryResult.generation!==active(kinds[queryResult.kind][1])?.id))queryResult=null;
  renderKey=key;
  main.setAttribute("aria-busy","false");
  work.disposeCatalog?.();
  work.destroyAtlas?.();
  syncWorkspace();
  document.body.dataset.view=view;
  document.body.classList.toggle("network-mode",view==="network"&&!missing&&!!state.library&&state.versions.some(v=>v.active));
  document.body.classList.toggle("research-mode",view==="research"&&!missing&&!!state.library&&state.versions.some(v=>v.active));
  const panels={library,coverage,research:researchView,queries:queryView,tasks,versions,settings,network:networkView,browse:browseView,papers:papersView,inventory:inventoryView};
  main.innerHTML=(state.health?detail(state.health):"")+(missing?detail(state.location_error)+btn("switch","切换资料库","primary"):panels[view]());
  if(!missing)hydrateWorkspace();
  for(const item of main.querySelectorAll(".optional-checks")){
    const id=item.closest(".task").dataset.job;
    item.open=expanded.has(id);
    if(focus?.tagName==="SUMMARY"&&id===focusedJob)item.querySelector("summary").focus({preventScroll:true});
  }
  if(focused)[...main.querySelectorAll("button")].find(b=>b.dataset.act===focused[0]&&b.dataset.id===focused[1]&&
    (!focusedJob||b.closest(".task")?.dataset.job===focusedJob))?.focus({preventScroll:true});
}
async function refresh(){
  if(stopped)return;
  const ticket=++serial;
  clearTimeout(timer);
  try{
    const data=await api("state",{offset,...(view==="versions"?{history:versionFilter}:{})});
    if(ticket!==serial||stopped)return;
    if(state?.library!==data.library){
      versionFilter={offset:0,term:"",component:""};
      selectedKind="";
      if(state&&modal.open){
        modal.close();
        message("资料库已切换，请核对目录后再操作。");
      }
      queryResult=null;
      if(offset){offset=0;return refresh()}
    }
    state=data;
    $("#offline").hidden=true;
    render();
  }catch(e){
    if(ticket!==serial||stopped)return;
    $("#offline").hidden=false;
    $("#offline").textContent=e?.title||"本机连接中断。请确认程序仍在运行，或从开始菜单重新打开。";
    $("#connection").textContent="本机服务离线";$("#connection").classList.add("offline");
  }finally{
    if(ticket===serial&&!stopped)timer=setTimeout(refresh,state?.jobs.active?1200:9000);
  }
}

function pathField(id,title,text,kind="folder"){
  return `<label class="pathfield">${title}<span><input type="text" autocomplete="off" id="${id}" placeholder="${text}">${btn("pick","浏览","secondary",id+":"+kind,"library")}</span></label>`
}
const migrationPlans=new WeakMap();
function migrationDialog(path=""){
  if(!current()||sample())throw new Error("请先选择个人资料库。");
  show("迁移资料库",`<p data-workspace-confirm>将启用的资料和可续传的断点复制到新位置。原库保留，全部核验后再自行切换。</p>
    ${pathField("migration-folder","新库的上级文件夹","选择其他磁盘上的文件夹")}
    <p class="muted" id="migration-state" role="status">将新建 FishToxicology-Library 子目录。</p>`,
    btn("close","取消")+btn("plan-migration","预览迁移","primary",state.library));
  $("#migration-folder").value=path;
}
async function previewMigration(button){
  const library=button.dataset.id,field=$("#migration-folder"),status=$("#migration-state"),read_id=crypto.randomUUID();
  if(library!==state.library)throw new Error("当前库已变化，请重新选择。");
  const stop=()=>api("stop-read",{library,read_id}).catch(()=>{});
  modal.addEventListener("close",stop,{once:true});
  status.textContent="正在核对文件、断点和可用空间…";
  field.readOnly=true;
  const pick=$('[data-act="pick"]',modal);pick.disabled=true;
  try{
    const data=await api("migration-plan",{library,read_id,path:field.value.trim().replace(/^"(.*)"$/,"$1")});
    if(!modal.open||!field.isConnected||library!==state.library)return;
    const enough=data.free>=data.budget;
    show("确认迁移范围",`<div data-workspace-confirm><p class="path">${esc(data.path)}\\FishToxicology-Library</p>
      <dl class="plan"><dt>启用文件</dt><dd>${nfmt(data.files)} 份</dd>
      <dt>可携带断点</dt><dd>${nfmt(data.partial)} 组${data.skipped?"，另有 "+nfmt(data.skipped)+" 组只留在原库":""}</dd>
      <dt>需要空间</dt><dd>${bytes(data.budget)}（含 128 MiB 余量）</dd>
      <dt>目标可用</dt><dd>${bytes(data.free)}${data.same_volume?" · 与原库同盘":""}</dd></dl>
      ${!enough?`<p class="notice amber">还差 ${bytes(data.budget-data.free)}，请另选位置。</p>`:
        data.same_volume?'<p class="notice amber">复制到同一卷会占用更多空间。需要腾出空间时，请另选磁盘。</p>':""}
      <p>逐份复制并回读。原库保留，任务完成后可切换到新库。</p>
      <details class="extra"><summary>未迁移的内容与断点使用方法</summary>
      <p>历史版本、导出、未登记文件、任务历史和旧清单另存。新库不继承语义检索授权。</p>
      <p>请在新库重新选择同一来源。程序会核对可携带断点，只复用与本次版本一致且校验通过的数据块。另留后续下载与建索引的空间。</p></details></div>`,
      btn("migrate","重选位置","link")+btn("close","取消")+(enough?btn("start-migration","复制并核验","primary"):""));
    if(enough)migrationPlans.set($('[data-act="start-migration"]',modal),{library,args:{path:data.path,token:data.token,quote:data.quote}});
  }catch(e){
    if(field.isConnected&&modal.open){status.textContent="未开始复制。";throw e}
  }finally{
    modal.removeEventListener("close",stop);field.readOnly=false;pick.disabled=false;
  }
}
function pathDialog(mode){
  const restore=mode==="restore",isNew=mode==="new"||restore,local=mode==="import";
  const text=local?"导入两列制表符分隔的 gzip 文件。首列为 CID，第二列为名称，无表头。外部文件将先复制到当前资料库。":
    restore?"先选择存放位置，新建空库后再选完整 ZIP 并核对摘要。已有目标库时请先接入，再选择「恢复整库 ZIP」。":
    isNew?"选择一个已经存在的上级文件夹。程序会在其中新建 FishToxicology-Library 子目录，不会自动下载数据库。":
    "先从通知区域退出旧版。选择带有 .fish-intake.json 的资料库或它的上级文件夹。接入后将检查已有资料。";
  show(local?"导入同义词原件":restore?"选择恢复位置":isNew?"新建资料库":"接入已有资料库",
    `<p>${text}</p>${pathField("location",local?"同义词文件":isNew?"存放位置":"原资料库",local?"请选择 .gz 文件":"浏览或粘贴完整路径",local?"names":"folder")}
      ${local||restore?"":`<details class="extra"><summary>使用旧版软件清单（可选）</summary>${pathField("owner","旧版软件目录","已解压的 FishToxicology 文件夹")}<p class="muted">只读取清单，不启动旧程序。</p></details>`}`,
    btn("close","取消")+btn("connect",local?"开始导入":restore?"创建并选择备份":isNew?"创建空库":"接入并检查","primary",mode))
}
function choose(){
  const rows=state.libraries.map(r=>`<li><span><strong>${r.mode==="example"?"示例库":"个人资料库"}</strong>
    ${state.jobs.elsewhere[r.id]?badge(nfmt(state.jobs.elsewhere[r.id])+" 项任务","blue"):""}
    <small>${esc(r.location)}</small></span>${r.id===state.library?badge("当前","green"):btn("select","切换","secondary",r.id)}</li>`).join("");
  show("选择资料库",`${rows?`<ul class="picker">${rows}</ul>`:""}
    <div class="stack">${btn("attach","接入已有资料库","secondary","","link")}${btn("new","新建资料库","secondary","","plus")}
    ${state.libraries.some(r=>r.mode==="example")?"":btn("example","打开示例库","secondary","","sample")}</div>`)
}
function help(){
  show("使用说明",`<div class="guide">
    <h3>已有资料怎么接入？</h3><p>退出旧软件，保留旧目录、清单、原件和下载分片。在 Data &amp; versions → Downloads 选择「接入已有资料库」。有完整备份和 SHA-256，可直接点「恢复整库 ZIP」。仅剩零散文件时，先新建资料库。</p>
    <h3>只剩换机包或下载文件</h3><p>原始发行清单和归档可从「接入基础分发库」直接核对。旧库散件可先从 .21 原包导入清单，再点「接入旧版资料」。只有清单无法恢复已删除的原件。</p>
    <h3>查找与比较</h3><p>Search 按目录检索，「···」可看字段、选列或改查同义词。档案中点 Read evidence 查阅条件和出处。跨页勾选物质后点 Compare。只看实验时选「实验结果」，再核对复核状态。导出跟随当前标签和类型，未读完时会注明。</p>
    <h3>Network 关系图</h3><p>「图上」是当前切片，「目录」是可查范围。图上为零时仍可查非空目录。展开对象后点编号核对来源。「画布设置」可保存布局。</p>
    <p>从「资料范围」可打开完整观测关系图，需要对应的完整索引。按表查看关系可以筛选、勾选对象和导出关系。也可在档案或实验记录内点 Network 查看对应范围。距离和连线不能用来判断效应或因果关系。</p>
    <h3>导出与换机</h3><p>Search 的 Export 可导出本页、全部匹配和整库。也可在 Downloads 选择 Excel 或 SQL 的全库、指定表、筛选结果或当前页。SQLite only 保存单个原库。换机用「备份当前库」，建议另选磁盘并从 Tasks 单独保存 SHA-256。归档含启用的原件和索引，可能含个人资料。旧版、断点和管理记录另存。</p>
    <h3>个人文档</h3><p>在 Search → Personal documents 导入、检索和备份。扫描件不执行 OCR，阅读时请核对原件。关键词检索无需模型。本机语义检索需你先配置并同意发送文字给本机服务。</p>
    <h3>重试与核对</h3><p>「检查并补齐」可先离线检查。勾选来源后联网估算，再决定是否下载。中断时在 Tasks 查看处理方法。重启后分别核对查询、文件、文献和导出。</p>
    <h3>退出和卸载</h3><p>关闭标签页后任务仍会运行。用「退出软件」或通知区域完全退出。开始菜单和安装目录均有卸载入口，资料和管理记录会保留。</p></div>`,
    btn("scope","支持范围","link")+btn("close","知道了","primary"),true)
}
function scopeDetails(includePublic=true){
  const online=`<p>桌面版可以按组件取得 PubChem 分子结构、同义词、BioAssay、EPA ECOTOX、Reactome 与 GOA 五组公开来源。具体可用性取决于来源许可、当前版本和网络。</p>`;
  return `${includePublic?online:""}<p>原整库清单的下列九类仍需个人材料、专用清单或独立授权。新版没有把它们计入在线可用组件。</p>
    <div class="tags">${["基础库","EPA ToxVal","全文资料","本地 KEGG","分子来源","原始资料","重建来源","来源目录","ToxRef"].map(x=>badge(x)).join("")}</div>
    <p>在「接入旧版资料」按清单预览可用文件。旧项目的专用分析与第三方全文的许可仍需单独核验。请保留旧版软件和原件。</p>`;
}
function scope(){
  show("资料与版本范围",scopeDetails(),btn("close","知道了","primary"))
}
// A failed response does not say whether the worker received the request.
// Keep the id only for this confirmation form and the exact same inputs.
const confirmations=new WeakMap();
async function task(kind,args={}){
  const form=modal.open?$("#modal-title",modal):null;
  const key=JSON.stringify([state.library,kind,args]);
  const previous=form&&confirmations.get(form);
  const request_id=previous?.key===key?previous.request_id:crypto.randomUUID();
  if(form)confirmations.set(form,{key,request_id});
  try{
    await api("task",{kind,args,request_id});
  }catch(error){
    if(error instanceof TypeError||error instanceof SyntaxError){
      const title="未收到任务回执";
      if(form&&(!form.isConnected||!modal.open)){message(title+"，请检查任务记录。");return}
      throw {title,action:form?"任务可能已提交。保持内容不变再次确认，可找回同一任务。也可检查任务记录。":"请先检查任务记录，确认提交结果。"};
    }
    if(form&&(!form.isConnected||!modal.open)){message(error?.title||"任务未能提交。");return}
    throw error;
  }
  if(form&&(!form.isConnected||!modal.open)){
    message("任务已提交，可在任务记录中查看。");return refresh()
  }
  modal.close();offset=0;return go("tasks");
}
function sourceQuote(p){
  if(![p.free,p.bytes,p.budget,p.reserve,p.reusable_bytes,p.transfer_bytes,p.index_workspace].every(n=>Number.isSafeInteger(n)&&n>=0)||
     (p.indexes_extra?(!p.index_workspace||p.budget<p.transfer_bytes+p.reserve+p.index_workspace):p.index_workspace!==0)||
     p.bytes<=0||p.reusable_bytes+p.transfer_bytes!==p.bytes||p.reserve>p.budget||!/^[0-9a-f]{64}$/.test(p.source_version)||
     (p.reuse_generation?(!/^[0-9a-f]{64}$/.test(p.reuse_generation)||p.transfer_bytes!==0||p.budget!==0):p.budget<=0))
    throw new Error("来源或空间读数不完整，请重新估算。");
  return {source_version:p.source_version,...(p.reuse_generation?{reuse_generation:p.reuse_generation}:{})}
}
async function checkDownloadSpace(budget,lib,volume){
  const data=await api("state",{offset:0});
  if(data.library!==lib||!data.online||!data.space)throw new Error("请重新选择资料库。");
  if(!volume||volume!==data.space.volume)throw new Error("目标磁盘已变化，请重新估算空间。");
  if(data.space.free<budget)throw new Error("资料盘可用空间已变化，请重新估算后再获取。");
}
function consent(kind){
  const copy={base:"核对现有基础库文件。只有匹配已知清单的资料才接入。",documents:"将按 .21 清单核对资料库或旧版目录中的个人资料。需要复制的文件只会保存到当前资料库，不会联网。",
    ecotox:"连接 EPA，获取当前 ECOTOX 日期归档，建立鱼类结果索引。",names_online:"连接 NCBI，下载官方同义词文件并建立分桶索引。此操作需要较大磁盘空间。",
    pathways:"连接 Reactome 和 EMBL-EBI，取得通路目录、层级及 GO 注释。",pubchem:"从 NCBI 获取完整 SDF 快照。文件和索引很大，下载可能需要数天。",
    bioassay:"连接 NCBI，下载官方测定目录、活动表和撤销清单，并在本机建立索引。"};
  const online=!["base","documents"].includes(kind);
  show(jobs[kind],`<p>${copy[kind]}</p><p class="path">${esc(current().location)}</p>
    ${online?`<p>当前可用 <span id="space-free">${bytes(state.space?.free)}</span>。下载保留 15 GiB 运行空间。请在具备使用权限时继续。</p>
      <div id="estimate" aria-live="polite"><p class="muted">估算时只联网读取官方目录、版本或文件头，不启动下载任务。</p></div>`:""}
    ${!online&&!state.owner&&!state.checklists?`<div class="notice amber">如需配套清单，可在「旧版资料」导入 .21 原始 ZIP，或在接入已有资料库时选择旧版软件目录。</div>`:""}`,
    (online?btn("check-existing","仅检查已有资料","link"):"")+btn("close","取消")+(online?btn("estimate","联网估算空间","secondary",kind):"")+btn("confirm-task",online?"开始获取":"开始核对","primary",kind));
  if(online)$('[data-act="confirm-task"]',modal).disabled=true;
}
async function action(b){
  const a=b.dataset.act,id=b.dataset.id||"";
  if(a==="close"){modal.close();return}
  if(a==="goto"){
    if(id==="queries"&&b.closest("#nav")&&state.library&&state.versions.some(v=>v.active)){go("research");return}
    if(id==="network"){work.graphPane="catalog";work.atlas=false}if(id==="inventory"){work.copy=undefined;work.fileQuery=null;work.selection.clear()}go(id);return}
  if(a==="help"){help();return}
  if(a==="scope"){scope();return}
  if(!state)return;
  if(a.startsWith("ws-"))return workspaceAction(a.slice(3),id,b);
  if(a==="switch"){choose();return}
  if(a==="migrate"){migrationDialog();return}
  if(a==="plan-migration")return previewMigration(b);
  if(a==="start-migration"){
    const spec=migrationPlans.get(b);
    if(!spec||spec.library!==state.library)throw new Error("当前库已变化，请重新预览。");
    return task("migrate_library",spec.args);
  }
  if(["attach","new","import","restore"].includes(a)){pathDialog(a);return}
  if(a==="reselect"){
    const value=$("#location").value;
    pathDialog(id);$("#location").value=value;$("#location").focus();return
  }
  if(a==="pick"){
    const [field,kind]=id.split(":");
    const target=$("#"+field),result=await api("pick",{kind});
    if(result.path&&target.isConnected){
      target.value=result.path;
      if(field==="backup-folder")target.dispatchEvent(new Event("input",{bubbles:true}));
    }
    return;
  }
  if(a==="connect"||a==="example"){
    const kind=a==="example"?"example":id==="restore"?"new":id;
    const path=$("#location")?.value.trim().replace(/^"(.*)"$/,"$1");
    if(kind==="import"){await task("names_local",{path});return}
    const res=await api("connect",{kind,path,owner:$("#owner")?.value.trim().replace(/^"(.*)"$/,"$1"),request_id:crypto.randomUUID()});
    await go(kind==="attach"?"tasks":"library");
    if(res.notice)failure(res.notice);
    else if(id==="restore"&&state?.library===res.library&&!sample())return workspaceAction("restore-library");
    return;
  }
  if(a==="select"||a==="select-tasks"){
    await api("select",{library:id});
    offset=0;go(a==="select-tasks"?"tasks":"library");return;
  }
  if(a==="about-source"){
    show(labels[id],`<p>${esc(sourceInfo[id].detail)}</p><p>${id==="base"?"新建或接入个人资料库后，选择「接入基础分发库」。获准下载的发行清单和附件可直接核对。":localOnly(id)?"请在「接入已有资料库」时指定旧版软件目录，保留配套清单和原件。":"请先接入或新建个人资料库，再在「资料下载」选择获取。联网前可以查看获取说明，按需估算空间。"}</p>`,
      (sample()||!state.library?btn("switch","选择资料库","secondary"):btn("goto","前往资料下载","secondary","library"))+btn("close","知道了","primary"));return
  }
  if(a==="source"){consent(id);return}
  if(a==="estimate"){
    const target=$("#estimate"),key=state.library;
    const confirm=$('[data-act="confirm-task"]',modal);
    confirm.disabled=true;
    delete confirm.dataset.budget;
    delete confirm.dataset.quote;
    confirm.textContent="开始获取";
    target.textContent="正在读取来源清单…";
    try{
      const p=await api("estimate",{kind:id});
      if(!target.isConnected||!modal.open||key!==state.library)return;
      const quote=sourceQuote(p);
      $("#space-free",modal).textContent=bytes(p.free);
      const need=p.budget-p.free;
      if(need<=0){
        confirm.dataset.volume=p.volume;
        confirm.dataset.library=key;
        confirm.dataset.budget=String(p.budget);
        confirm.dataset.quote=JSON.stringify(quote);
        confirm.disabled=false;
      }
      if(p.reuse_generation){
        target.innerHTML=`<p>当前登记与来源版本一致，预计复用 ${bytes(p.reusable_bytes)} 原件。本次只核对本地文件，不下载。</p>`;
        confirm.textContent="核对并复用";
        return
      }
      target.innerHTML=`<p>公开原件共 ${nfmt(p.files)} 份，${p.rounded?"约 ":""}${bytes(p.bytes)}。</p>
        <p>按新库估算，含建库和运行余量约需 ${bytes(p.budget)}。
        ${p.indexes_extra?`其中 ${bytes(p.index_workspace)} 用于临时建索引，保留的索引另计。`:""}</p>
        ${need>0?`<p class="notice amber">按此估算，当前空间还差 ${bytes(need)}。${btn("migrate","迁移资料库","link")}</p>`:""}
        <p class="muted">现有文件复用可能减少用量，实际占用随版本与索引变化。开始任务时会重新核对。</p>`;
    }catch(error){
      if(target.isConnected&&modal.open&&key===state.library)target.innerHTML=detail(error);
    }
    return;
  }
  if(a==="confirm-task"){
    if(!["base","documents"].includes(id)){
      const {budget,quote}=b.dataset;
      if(!quote||!(Number(budget)>=0))throw new Error("请先估算空间。");
      if(b.dataset.library!==state.library)throw new Error("资料库已切换，请重新估算。");
      await checkDownloadSpace(Number(budget),state.library,b.dataset.volume);
      if(!b.isConnected||!modal.open||b.disabled||b.dataset.library!==state.library||b.dataset.quote!==quote||b.dataset.budget!==budget)return;
      await task(id,JSON.parse(quote));return
    }
    await task(id);return
  }
  if(a==="audit"||a==="check-existing"){await task("audit");return}
  if(a==="import-epa"){
    show("导入本地 ECOTOX 归档",`<p>使用已获准的原始日期归档。保留 ecotox_ascii_MM_DD_YYYY.zip 文件名。导入过程不会联网。</p>
      ${pathField("eco-path","ECOTOX 归档","请选择 .zip 文件","ecotox")}
      <label>归档 SHA-256<input id="eco-sha" placeholder="内置登记的版本可以留空" maxlength="64"></label>
      <p class="muted">请使用可信清单的摘要。未登记的版本必须提供摘要。通过核对后，程序会保留一份副本并建立查询索引。</p>`,
      btn("close","取消")+btn("eco-build","导入并建库","primary"));return;
  }
  if(a==="eco-build"){
    await task("ecotox_local",{path:$("#eco-path").value.trim().replace(/^"(.*)"$/,"$1"),sha256:$("#eco-sha").value.trim()});return
  }
  if(a==="archive"){
    show("添加独立归档",`<p>仅支持登记来源的 HTTPS 固定地址。请从可信清单获取 SHA-256。归档不会自动执行或解压。</p>
      <label>主来源<input type="url" id="primary-url" placeholder="https://…"></label>
      <label>备用来源（可选）<input type="url" id="mirror-url" placeholder="同版文件的 HTTPS 地址"></label>
      <label>预期 SHA-256<input maxlength="64" id="sha" placeholder="64 位十六进制摘要"></label>`,
      btn("close","取消")+btn("request-archive","下载并核验","primary"));return;
  }
  if(a==="request-archive"){
    await task("archive",{urls:[$("#primary-url").value.trim(),$("#mirror-url").value.trim()].filter(Boolean),sha256:$("#sha").value.trim()});return
  }
  if(a==="version-reset"||a==="version-page"){
    versionFilter=a==="version-reset"?{offset:0,term:"",component:""}:{...versionFilter,offset:Number(id)};
    await refresh();$("#version-component")?.focus();return
  }
  if(a==="page"){offset=Number(id);refresh();return}
  if(a==="stop"){await api("cancel",{job:id});refresh();return}
  if(a==="retry"){await api("retry",{job:id,request_id:crypto.randomUUID()});offset=0;refresh();return}
  if(a==="events"){
    const r=await api("events",{job:id});
    const desc={...states,plan:"已锁定来源版本",retry:"准备重试",resume:"接续下载",whole_file:"来源仅支持完整下载",reused:"复用原件",shard_reused:"跨版本复用分片与索引",hint_skipped:"跨盘接续提示未能保存",checkpoint_rebuilt:"重新核验并补齐断点登记",old_index_retained:"已保留旧索引",previous_retained:"已保留旧版本"};
    show("处理记录",`<ul class="picker">${r.events.map(e=>`<li><span>${esc(desc[e.kind]||e.kind)}
      <small>${esc([e.fields.mirror?"改用同版备用来源":"",e.fields.code,e.fields.attempt?"第 "+e.fields.attempt+" 次":"",e.fields.bytes?bytes(e.fields.bytes):"",e.fields.version].filter(Boolean).join(" · "))}</small></span><small>${stamp(e.created)}</small></li>`).join("")}</ul>`);return
  }
  if(a==="verify"||a==="rollback"){
    const v=versionById(id);
    if(!v)throw new Error("版本列表已更新，请重新选择。");
    const key=state.library,change=a==="rollback",plan=await api("version-delta",{generation:id});
    if(key!==state.library||v.component!==plan.component||change===(id===plan.expected))throw new Error("当前版本已变化，请重新选择。");
    show(change?"切换数据版本":"重新核验当前版本",
      (change&&plan.expected?`<p>当前　${esc(plan.current)}　<small>${esc(plan.revision.slice(0,12))}</small></p>`:"")+
      `<p>${change?"所选":"当前"}　${esc(v.label)}　<small>${esc(v.revision.slice(0,12))}</small></p>`+
      (change?`<p>按已登记的文件摘要比较</p><p>相同 ${nfmt(plan.shared)} 份　仅当前 ${nfmt(plan.outgoing)} 份　仅所选 ${nfmt(plan.incoming)} 份</p>`:"")+
      `<p>重新读取所选版本的 ${nfmt(plan.shared+plan.incoming)} 份文件并比对 SHA-256。${change?"通过后才切换，原版本保留。":"大文件可能需要较长时间。"}</p>`,
      btn("close","取消")+btn("switch-generation","确认并核验","primary",id));
    const confirm=$('[data-act="switch-generation"]',modal);
    confirm.dataset.library=key;confirm.dataset.expected=plan.expected||"";return;
  }
  if(a==="switch-generation"){
    const v=versionById(id);
    const expected=b.dataset.expected||null;
    if(!v||b.dataset.library!==state.library||(active(v.component)?.id??null)!==expected)
      throw new Error("版本列表已更新，请重新选择。");
    await task(id===expected?"verify":"rollback",{generation:id,expected});return;
  }

  if(a==="docs"){go("papers");return}
  if(a==="look"){
    if(selectedKind!==id)queryResult=null;
    selectedKind=id;go("queries");return;
  }
  if(a==="querypage"){await search(Number(id));return}
  if(a==="record"){const row=queryResult.rows[Number(id)];show("记录详情",`${structurePreview(row)}<dl>${Object.entries(queryResult.rows[Number(id)]).map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v===null?"—":typeof v==="object"?JSON.stringify(v):v)}</dd>`).join("")}</dl>`,btn("ws-quick-graph","在关系图中定位","secondary",id,"network")+btn("close","关闭"),true);drawStructure($(".structure",modal),sourceStructure(row));return}
  if(a==="export"||a==="sdf"){
    const {kind,term,limit,offset,generation,version,example}=queryResult;
    const raw=await api(a,{args:{kind,term,limit,offset,generation},format:id},true);
    file(raw,(example?"示例-":"")+kind+"-"+version+"-"+(offset+1)+"."+(id||"sdf"));return;
  }
  if(a==="review-handoff")return openReceiptComparison();
  if(a==="receipt-input"&&["sent-ticket","returned-proof"].includes(id)){
    $("#"+id,modal)?.click();return
  }
  if(a==="verify-library"){
    show("核验当前库",`<p>逐份读取启用文件，核对 SHA-256，再检查查询和导出。全程离线，可在任务页停止。</p><p>换机后请先完全退出程序再重新打开。核验会与上次恢复的备份范围比对。</p>`,
      btn("close","取消","link")+btn("run-verification","开始核验","primary",state.library));return
  }
  if(a==="run-verification"){
    if(state.library!==id||sample())throw new Error("资料库已切换，请重新选择。");
    return task("verify_library")
  }
  if(a==="receipt")return showReceipt(state.jobs.items.find(j=>j.id===id));
  if(a==="save-receipt"&&receiptDownload){
    file(new Blob([JSON.stringify(receiptDownload,null,2)],{type:"application/json"}),`FishToxicology-核验-${receiptDownload.utc.slice(0,10)}.json`);
    return
  }
  if(a==="accept"){
    const r=await api("acceptance");
    show(!r.checks.length?"暂无可抽查的查询":r.passed?"查询与导出回读通过":"部分回读未完成",`<p>${r.example?"当前为示例数据，仅用于体验。":r.checks.length?"只抽查已接入组件的实际记录。逐份核对文件请用「核验当前库」。":"当前库尚无可用的快速查询组件。可在「本地维护」逐份核对文件。"}</p>
      ${r.checks.map(c=>`<h3>${esc(checkName(c.kind))}</h3>${c.ok?`<p>${icon("ok")} ${nfmt(c.rows)} 条记录　${esc(c.formats.join("、").toUpperCase())} 回读一致</p>`:detail(c.error)}`).join("")}`,
      btn("close","完成","primary"));return
  }
  if(a==="backup"){
    const r=await api("backup");
    show("管理记录备份已完成",`<p>已用 SQLite 备份并复核管理记录。备份包含个人路径，请保管好 .sqlite 和配套 .json。恢复时先退出软件，从开始菜单打开「恢复管理记录」。资料原件和索引需要另行备份。</p><p class="path">${esc(r.path)}</p>`,
      btn("open","打开备份目录","secondary","backup")+btn("close","完成","primary"));return
  }
  if(a==="cache"){show("清空校验缓存","<p>将移除已保存的文件摘要缓存和查询缓存。断点、资料文件、版本和任务记录都会保留。</p>",btn("close","取消")+btn("confirm-cache","清空缓存","primary"));return}
  if(a==="confirm-cache"){const r=await api("cache",{confirmed:true});modal.close();message(`已清空 ${r.removed} 项校验缓存。`);refresh();return}
  if(a==="removal-info"){
    show("程序与个人资料",`<h3>卸载桌面版 · ${esc(state.version)}</h3>
      <p>退出软件后，在开始菜单选择本版卸载项，或运行以下文件。</p>
      <p class="path">${esc(state.installation)}\\Uninstall.exe</p>
      <h3>核对并移除旧便携版</h3><p>使用交付目录的「旧版卸载」工具，选择旧程序目录。部分早期版本还需匹配的原 ZIP。</p>
      <p class="dialog-data-note">两种方式都保留资料库、个人文档、设置、下载断点和导出文件。</p>`,
      btn("open","打开安装目录","secondary","app")+btn("close","关闭","primary"));return
  }
  if(a==="summary"){
    const data=await api("summary");
    const problems=data.tasks.filter(t=>t.error);
    show("预览诊断摘要",`<p>${esc(data.version)}　·　最近 ${nfmt(data.tasks.length)} 项任务　·　${nfmt(problems.length)} 项有错误记录</p>
      <p>下方是可复制或保存的全部内容，不会自动发送。提交 GitHub 问题前请再次检查隐私。</p>
      <pre class="diagnostic-text" tabindex="0" aria-label="诊断摘要文件内容">${esc(JSON.stringify(data,null,2))}</pre>`,
      btn("close","取消")+btn("copy-summary","复制摘要","secondary","","copy")+btn("save-summary","保存到本机","primary","","download"));return
  }
  if(a==="copy-summary"){
    const preview=$(".diagnostic-text",modal);
    try{await navigator.clipboard.writeText(preview.textContent);message("已复制诊断摘要，未自动发送。")}
    catch{
      const range=document.createRange();range.selectNodeContents(preview);preview.focus();
      const selection=getSelection();selection.removeAllRanges();selection.addRange(range);
      message("已选中摘要，请按 Ctrl+C 复制。");
    }
    return
  }
  if(a==="save-summary"){
    const contents=$(".diagnostic-text",modal).textContent;
    file(new Blob([contents],{type:"application/json"}),"FishToxicology-report.json");
    modal.close();message("摘要已交给浏览器保存，未自动发送。");return
  }
  if(a==="open-backup"){await api("open",{kind:"completed-backup",job:id});return}
  if(a==="open"){await api("open",{kind:id});return}
  if(a==="exit"){
    show("退出软件",`<p>${state.jobs.active?`仍有 ${state.jobs.active} 项任务。退出将中断任务，重启后可从记录手动继续。`:"将停止本机服务。下次可从开始菜单重新打开。"}</p>`,
      btn("close","取消")+btn("confirm-exit","退出软件","primary"));return
  }
  if(a==="confirm-exit"){
    await api("exit");stopped=true;clearTimeout(timer);modal.close();
    document.body.innerHTML='<main class="exit-page"><img src="/medaka-filled.png" width="108" height="27" alt=""><h1>已请求退出软件</h1><p>可关闭此标签页。再次使用时请从开始菜单打开。</p></main>';
  }
}
document.addEventListener("click",async e=>{
  const b=e.target.closest("button[data-act]");
  if(!b||b.disabled||b.getAttribute("aria-busy")==="true")return;
  // Leave the invoking button focusable so a native dialog can return keyboard focus.
  b.setAttribute("aria-busy","true");
  try{await action(b)}catch(error){failure(error)}
  finally{b.removeAttribute("aria-busy")}
});
document.addEventListener("submit",async e=>{
  e.preventDefault();
  if(e.target.id==="versions-form"){
    versionFilter={component:$("#version-component").value,term:$("#version-term").value.trim(),offset:0};
    await refresh();$("#version-term")?.focus();return
  }
  if(e.target.id!=="search-form")return;
  const b=$('button[type="submit"]',e.target);
  b.disabled=true;
  try{await search()}catch(err){failure(err)}finally{b.disabled=false}
});
document.addEventListener("input",e=>{
  if(e.target.id!=="term")return;
  const results=$("#results");
  if(!queryResult&&!results?.dataset.id)return;
  // A late response or an export must never appear to match an edited search.
  queryResult=null;
  delete results.dataset.id;
  results.innerHTML='<p class="subtle">查询内容已更改，请重新查询。</p>';
});
document.addEventListener("change",async e=>{
  if(e.target.id==="version-component")e.target.form?.requestSubmit();
  if(e.target.id==="kind"){selectedKind=e.target.value;queryResult=null;renderKey="";render();$("#term")?.focus()}
  if(e.target.id==="connections"){
    try{await api("configure",{connections:Number(e.target.value)});message("下载上限已更新。");refresh()}
    catch(err){failure(err);e.target.value=state.connections}
  }
});
new ResizeObserver(([entry])=>document.documentElement.style.setProperty("--bar-height",entry.target.offsetHeight+"px")).observe($(".masthead"));
document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh()});
refresh();
