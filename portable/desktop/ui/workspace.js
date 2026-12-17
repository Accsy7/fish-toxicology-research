"use strict";
// A catalogue and every page derived from it belong to a single set of active revisions.
let work={};
function syncWorkspace(){
  const stamp=JSON.stringify([state.library,state.online,state.versions.filter(v=>v.active).map(v=>v.id).sort()]);
  if(work.stamp===stamp)return;
  work.disposeCatalog?.();
  window.CatalogWorkbench?.clear();
  work.destroyAtlas?.();
  for(const owner of [work.scan,work.compare,work.pageRead,work.graphRead])stopReading(owner);
  work={stamp,pageRead:{},graphRead:{},scopes:{},trail:[],selection:new Set(),chosen:new Map(),lookup:{},page:25};
  if(modal.open&&modal.querySelector("[data-workspace-confirm]"))modal.close();
}
function options(values,value){
  return values.map(([k,v])=>`<option value="${esc(k)}" ${String(k)===String(value)?"selected":""}>${esc(v)}</option>`).join("");
}
function fieldName(key){
  const names={...fieldTitles,record_id:"记录编号",chemical_id:"化合物",source_id:"资料来源",value:"原始值",
    name_zh:"中文名",preferred_name:"首选名",qualifier:"限定符",assertion_kind:"断言类型",review_status:"复核状态",
    reference:"参考资料",exposure_conditions:"暴露条件",medium:"介质",life_stage:"阶段",temperature_c:"温度 (°C)",
    identifier:"标识值",namespace:"标识类型",source_url:"来源地址",asset_path:"原件位置",source_row:"原始行号",
    category:"类别",accession:"登录号",external_member_id:"外部编号",name:"名称",inchi_key:"InChIKey",
    domain:"领域",property_name:"指标",support_type:"证据类型",unit:"单位",symbol:"符号",category_id:"家族",
    document_id:"文档编号",passage_id:"片段",location:"原文位置",text:"原文",gene_id:"基因",protein_id:"蛋白质",
    title:"标题",year:"年份",publication_year:"发表年份",format:"格式",passages:"片段数",bytes:"字节"};
  return names[key.toLowerCase()]||key;
}
function valueText(v){return v==null?"—":typeof v==="object"?JSON.stringify(v):String(v)}
function rowDetails(row){
  return `<dl class="record-fields">${Object.entries(row).map(([k,v])=>`<dt>${esc(fieldName(k))}${k!==fieldName(k)?`<small>${esc(k)}</small>`:""}</dt><dd>${esc(valueText(v))}</dd>`).join("")}</dl>`
}
function currentTable(id){return work.cat?.tables.find(t=>t.id===id)}
function groupedTables(selected){
  return work.cat.components.map(c=>{
    const tables=work.cat.tables.filter(t=>t.component===c.key);
    return tables.length?`<optgroup label="${esc(c.label)}">${options(tables.map(t=>[t.id,tableName(t)]),selected)}</optgroup>`:""
  }).join("")
}
function tableName(t){
  const others=work.cat.tables.some(x=>x.id!==t.id&&t.component===x.component&&t.title===x.title);
  return t.title+(others?" · "+t.source:"")
}
function firstTable(graph=false){
  const tables=work.cat.tables;
  if(graph&&!sample()){
    const index=tables.find(t=>t.indexed);
    if(index?.complete)return index.id;
  }
  return (tables.find(t=>t.name==="observations"&&!t.derived)||tables.find(t=>t.name==="taxa")||tables[0])?.id;
}
async function catalogue(){
  const w=work;
  if(w.cat)return w.cat;
  try{
    const c=await(w.loading??=api("catalogue"));
    if(work!==w)throw new Error("资料库已改变，请重新操作。");
    return w.cat=c;
  }finally{delete w.loading}
}
function staging(text="正在读取当前资料…"){
  return `<div class="working" role="status"><span aria-hidden="true"></span>${esc(text)}</div>`
}
function targetView(name,head,description){
  if(!state.library||(!state.versions.some(v=>v.active)&&!["papers","inventory"].includes(name)))return empty(name,head,description);
  return `<div id="${name}-workspace">${staging()}</div>`;
}
function browseView(){return targetView("browse","尚无资料表","接入资料或打开示例库后，可按来源和字段查询。")}
function inventoryView(){return targetView("inventory","尚未选择资料库","选择资料库后，可查看文件、版本和存放位置。")}
function papersView(){return targetView("papers","尚未选择资料库","新建或接入个人资料库后可导入文档。")}
async function hydrateWorkspace(){
  const panel=$("#"+view+"-workspace");
  if(!panel)return;
  try{
    if(view==="inventory")return await showInventory(panel);
    if(view==="papers")return await showPapers(panel);
    const c=await catalogue();
    if(!panel.isConnected)return;
    if(view==="research")return showResearch(panel);
    if(!c.tables.length){panel.innerHTML=empty("db","没有可读取的资料表","只登记了文件或原件。请先接入可查询的组件。");return}
    if(view==="network")return await showNetwork(panel);
    if(view==="browse")return await showBrowse(panel);
  }catch(err){if(panel.isConnected)panel.innerHTML=detail(err)+btn("goto","重新读取","secondary",view)}
}
function exportNote(fmt,scope){
  if(scope==="quick")return "本页 "+nfmt(queryResult.rows.length)+" 条 · ."+fmt;
  return fmt==="xlsx"?"按资料表分工作表 · .xlsx":"记录与来源 · .sql"
}
const formatNames={xlsx:"Excel 工作簿",sql:"SQL 脚本",csv:"CSV 明细",schema:"数据库结构",dictionary:"数据字典",sqlite3:"SQLite 原库",manifest:"文件清单",zip:"资料库 ZIP",documents:"个人文档备份"};
const scopeNames={all:"全库资料",page:"筛选当前页",selection:"指定资料表",filtered:"全部筛选结果",files:"所选文件"};
function exportArgs(format,scope="all",query={},tables=[]){
  return {format,token:work.cat?.token||work.files?.token,scope,query,tables}
}
function revisionText(revision){
  return revision?`<code class="version-short" title="${esc(revision)}">${esc(revision.slice(0,12))}</code>`:"未接入";
}
function backupPath(){
  return $("#backup-folder")?.value.trim().replace(/^"(.*)"$/,"$1")||""
}
function exportStem(){
  const field=$("#export-filename"),ext=field.dataset.ext;
  let value=field.value.trim();
  if(value.toLowerCase().endsWith("."+ext))value=value.slice(0,-ext.length-1);
  if(field.dataset.sample&&value.startsWith("Sample-"))value=value.slice(7);
  return value
}
async function exportPlan(input,updated=false){
  const args={...input,query:{...input.query}},w=work,source=updated?$("#backup-folder"):null;
  delete args.query.backup_id;
  const data=await api("export-plan",{args});
  if(data.backup_id)args.query.backup_id=data.backup_id;
  if(w!==work||updated&&(!modal.open||!source?.isConnected||backupPath()!==args.query.backup_folder))return;
  const {format:fmt,scope,query:q}=args,rows=["xlsx","sql","csv"].includes(fmt),t=currentTable(q.table);
  const selection=args.tables.map(id=>currentTable(id)?.title).filter(Boolean).join("、");
  const backup=!data.example&&scope==="all"&&["zip","documents"].includes(fmt);
  const title=backup?fmt==="zip"?"备份当前启用资料":"备份个人文档":"导出"+formatNames[fmt];
  const range=data.historical_files?"保留版本的所选文件":fmt==="documents"?"已导入的个人文档":fmt==="sqlite3"?q.path:fmt==="zip"&&scope==="all"?"当前启用的原件和索引":scopeNames[scope];
  const limited=["page","filtered"].includes(scope),criteria=limited?CatalogWorkbench.evidence.describeQuery(q):"";
  const details=fmt==="xlsx"?"主表每条记录一行。长原文按明细编号另列，超出行数自动分表。":
    rows?"保留来源、版本、导出条件和原始记录。":fmt==="zip"?data.example||scope==="files"?"此 ZIP 仅供查阅，不能恢复成个人资料库。":
      "可恢复当前启用的资料。未启用的旧版、任务记录、未登记文件、下载断点和程序需另行保留。":
    fmt==="documents"?"可从个人文档页恢复文档。仅含已导入的原件和文档清单。":
    fmt==="schema"?"仅含空表结构，不含记录、触发器或视图。":"写完后会回读核对。";
  const versions=Object.entries(data.versions).map(([k,v])=>esc(labels[k]||k)+" "+revisionText(v));
  const stem=data.suggested_filename.slice(0,-data.extension.length-1);
  const label=data.example?"Sample-":"";
  w.export=args;
  show(title,`<div data-workspace-confirm class="export-plan"><dl class="plan">
    <dt>资料库</dt><dd>${data.example?badge("示例","amber"):esc(current().location)}</dd>
    <dt>导出范围</dt><dd>${esc(range)}${t?" · "+esc(t.title):""}${scope==="page"?" · 第 "+nfmt((q.offset||0)+1)+" 条起，最多 "+nfmt(q.limit||25)+" 条":""}</dd>
    ${limited?`<dt>查询条件</dt><dd class="export-criteria">${esc(criteria||"未设置筛选或排序")}</dd>`:""}
    ${selection?`<dt>资料表</dt><dd>${esc(selection)}</dd>`:""}
    <dt>来源版本</dt><dd>${versions.length>3?`<details><summary>${nfmt(versions.length)} 个来源</summary>${versions.join("<br>")}</details>`:versions.join("　")}</dd>
    <dt>涉及资料</dt><dd>${data.tables?nfmt(data.tables)+" 张表　·　":""}${nfmt(data.files)} 个文件　·　原件 ${bytes(data.input_bytes)}</dd>
    <dt>保存位置</dt><dd class="export-destination">${esc(data.output)}<small>可用 ${bytes(data.free)}${backup&&data.same_volume?" · 和资料库同卷，建议另存到独立磁盘":""}</small></dd></dl>
    ${backup?`<details class="backup-target" ${updated?"open":""}><summary>另选备份文件夹</summary>
      ${pathField("backup-folder","位置","留空使用资料库内的导出目录")}
      <div class="backup-status" role="status">${updated?"位置已核对，请确认后开始备份。":""}</div></details>`:""}
    <label class="export-name">文件名<span>${label?`<span>${label}</span>`:""}<input type="text" id="export-filename" data-ext="${esc(data.extension)}" data-sample="${label}" maxlength="100" value="${esc(stem)}" required autocomplete="off"><span>.${esc(data.extension)}</span></span></label>
    ${rows&&scope!=="page"?`<div class="range-fields">${data.tables===1?'<label>从第几条开始<input type="number" id="export-start" min="1" max="1000000000000" value="1" step="1"></label>':""}
      <label>最多导出条数<input type="number" id="export-take" min="1" max="1000000000000" placeholder="全部" step="1"></label></div>`:""}
    <p>${data.historical_files?"导出不会切换当前查询版本。":""}${esc(details)}${backup?" 请单独保存任务中的交接清单或 SHA-256。":""}</p>
    <p class="export-hint">原件大小不代表最终占用。遇到同名文件会追加编号，保留原文件。</p>
    ${data.personal?'<p class="notice amber">含个人资料，请妥善保管。</p>':""}</div>`,
    btn("close","取消")+btn("ws-start-export",backup?"开始备份":"开始导出","primary","","download"));
  if(backup)$("#backup-folder").value=q.backup_folder||"";
}
async function downloadScope(fmt,scope){
  if(scope==="quick"){
    if(!queryResult?.rows.length)throw new Error("请重新查询后再导出。");
    return action({dataset:{act:"export",id:fmt}});
  }
  const w=work;
  if(fmt==="sqlite3"){
    const list=await api("inventory",{args:{databases:true,limit:100}});
    if(w!==work)return;
    if(!list.total)throw new Error("没有已登记的 SQLite 文件。Parquet 资料可使用整库 ZIP 或 SQL 导出。");
    work.databases=list;
    show("SQLite only",`<p>选择一个数据库原件。原有索引及字段类型会保留。其他资料请使用整库 ZIP。</p>
      <ul class="picker">${list.items.map((item,i)=>`<li><span>${esc(item.path)}<small>${esc(labels[item.component])} · ${bytes(item.size)}</small></span>${btn("ws-sqlite","选择","secondary",i)}</li>`).join("")}</ul>`,btn("close","取消"),true);
    return
  }
  if(!["zip","manifest","documents"].includes(fmt))await catalogue();
  else if(!work.cat&&!work.files){
    const f=await api("inventory",{args:{limit:1,page_only:true}});
    if(w!==work)return;
    work.fileToken=f.token
  }
  if(w!==work)return;
  if(fmt==="csv"&&!scope){
    if(work.result)scope="filtered";
    else if(queryResult?.rows.length)return downloadScope(fmt,"quick");
    else scope="selection";
  }
  scope=scope||"all";
  if(scope==="selection"){
    const tables=work.cat.tables.filter(t=>!t.derived);
    show("选择导出资料表",`<p>导出勾选表内的全部记录。如需限定字段条件，请进入「来源与筛选」。</p>
      <div class="table-picker">${tables.map(t=>`<label><input type="checkbox" name="tables" value="${esc(t.id)}" ${t.id===work.query?.table?"checked":""}><span>${esc(tableName(t))}<small>${esc(labels[t.component])} · ${esc(t.name)}</small></span></label>`).join("")}</div>`,
      btn("goto","来源与筛选","link","browse")+btn("close","取消")+btn("ws-selection","核对范围","primary",fmt),true);
    return
  }
  const filtered=["filtered","page"].includes(scope);
  if(filtered&&!work.result)throw new Error("请在来源与筛选中完成一次查询。");
  const args=exportArgs(fmt,scope,filtered?{...work.query}:{});
  args.token??=work.fileToken;
  await exportPlan(args);
}
function conditionRow(t,f={},remove="ws-remove-condition"){
  const operators=[["contains","包含"],["eq","等于"],["prefix","开头为"],["ge","≥"],["le","≤"],["empty","为空"]];
  if(t.engine==="sqlite"&&t.columns.includes("exposure_conditions"))operators.push(["stage","生命阶段等于"]);
  return `<div class="condition"><select aria-label="字段" class="key">${options(t.columns.map(k=>[k,fieldName(k)+(k!==fieldName(k)?" · "+k:"")]),f.field)}</select>
    <select class="op" aria-label="条件">${options(operators,f.op)}</select><input aria-label="筛选值" type="text" maxlength="1024" value="${esc(f.value||"")}" placeholder="输入筛选值" ${f.op==="empty"?"disabled":""}>
    <button type="button" class="quiet icon" data-act="${remove}" aria-label="移除条件">${icon("close")}</button></div>`
}
function browserForm(t,q){
  return `${topics(t)}<form id="browse-form" class="query-tools">
    <div class="query-line"><label>资料表<select id="browse-table">${groupedTables(t.id)}</select></label>
    <label>关键词<input id="browse-term" autocomplete="off" type="search" maxlength="512" value="${esc(q.term||"")}" placeholder="搜索名称、标识或文本"></label>
    <button type="submit" class="primary">${icon("queries")}查询</button>
    ${btn("ws-add-condition","添加条件","secondary","","filter")}</div>
    <div id="conditions">${(q.filters||[]).map(f=>conditionRow(t,f)).join("")}</div>
    <div class="source-note"><span>${esc(labels[t.component])}　/　${esc(t.source)}${t.parts>1?" 等 "+nfmt(t.parts)+" 个分片":""}　/　${esc(t.name)}${sample()?"　"+badge("示例","amber"):""}</span>${actions(btn("ws-scan","跨表检索","link","","queries"),btn("ws-fields","查看字段","link",t.id,"list"))}</div>
  </form>`
}
function readConditions(f){
  return [...f.querySelectorAll(".condition")].map(r=>({field:$(".key",r).value,op:$(".op",r).value,value:$("input",r).value}))
}
function readBrowse(){
  const f=$("#browse-form");
  return {token:work.cat.token,table:$("#browse-table",f).value,term:$("#browse-term",f).value.trim(),limit:work.page,offset:0,
    filters:readConditions(f)}
}
async function showBrowse(panel,selected){
  work.scopeFromReader=false;work.readerScope=null;work.returnToReader=false;
  const id=selected||work.query?.table||firstTable();
  const t=currentTable(id),q=work.query?.table===id?work.query:{token:work.cat.token,table:id,term:"",limit:work.page,offset:0};
  panel.innerHTML=browserForm(t,q)+'<div id="browse-results" aria-live="polite"></div>';
  if(work.result&&q===work.query)drawRows();
  else await runBrowse(q);
}
function staleBrowse(){
  const dst=$("#browse-results");
  if(!dst)return;
  delete dst.dataset.run;
  stopReading(work.pageRead);
  work.result=null;
  dst.innerHTML='<p class="subtle">查询条件已改变，请点击「查询」刷新结果。</p>';
}
async function runBrowse(q){
  const dst=$("#browse-results"),w=work;
  if(!dst)return;
  const run=dst.dataset.run=crypto.randomUUID();
  dst.innerHTML=staging("正在按来源筛选…")+btn("ws-browse-stop","停止查询","secondary");
  w.result=null;
  try{
    const data=await readData(w.pageRead,"browse",q);
    if(!dst.isConnected||run!==dst.dataset.run||w!==work)return;
    work.query=q;work.result=data;
    drawRows()
  }catch(e){if(dst.isConnected&&run===dst.dataset.run)dst.innerHTML=detail(e)}
}
function drawRows(){
  const q=work.query,r=work.result,t=currentTable(q.table),dst=$("#browse-results");
  work.visible=r.rows.map(row=>chemicalRow(t,row));
  const hasChoices=work.visible.some(Boolean);
  const fields=t.columns,sort=q.sort;
  const header=fields.map(k=>`<th scope="col" aria-sort="${sort===k?q.desc?"descending":"ascending":"none"}">
    ${btn("ws-sort",fieldName(k),"link",k,sort===k?q.desc?"down":"up":"")}<small>${esc(k)}</small></th>`).join("");
  const rows=r.rows.map((row,i)=>`<tr><td><div class="record-control">${work.visible[i]?`<input type="checkbox" name="compare-row" value="${i}" aria-label="勾选物质 ${esc(work.visible[i].name)}">`:""}${btn("ws-row","详情","link",i)}</div></td>${fields.map(k=>{
    const value=valueText(row[k]);return `<td title="${esc(value.slice(0,400))}">${tableCell(k,row[k])}</td>`
  }).join("")}</tr>`).join("");
  dst.innerHTML=`<div class="result-line"><h2>${esc(t.title)} <small>${r.rows.length?nfmt(q.offset+1)+" – "+nfmt(q.offset+r.rows.length)+" 条":"0 条"}　·　${r.elapsed_ms} ms</small></h2>
    ${actions(btn("ws-browse-graph","Network","link","","network"),btn("ws-scope","导出","secondary","","download"))}</div>
    <div id="comparison-tools" hidden></div>
    ${rows?`<div class="tablewrap browse-table"><table><thead><tr><th><div class="record-control">${hasChoices?'<input id="compare-page" type="checkbox" aria-label="选择本页全部物质">':""}记录</div></th>${header}</tr></thead><tbody>${rows}</tbody></table></div>`:
      empty("queries","没有匹配的记录","请检查关键词、字段及资料版本。",false)}
    <div class="result-foot"><label>每页<select id="row-limit">${options([5,10,25,50,100,200].map(n=>[n,n+" 条"]),q.limit)}</select></label>
      <small>版本 ${esc(r.version)}</small>${paginator(q.offset,q.limit,r.more,"ws-browse-page")}</div>`;
  refreshSelection();
}
function showRow(i){
  const row=work.result.rows[i],t=currentTable(work.query.table);
  work.selectedRow=row;
  show(t.title,`<p data-workspace-confirm>${esc(labels[t.component])}　·　${esc(t.source)}　·　${esc(work.result.version)}</p>${structurePreview(row)}${rowDetails(row)}`,
    relatedButtons(t,row)+
    (t.component==="personal"&&row.document_id?btn("ws-read","阅读原文","secondary",row.document_id,"book"):"")+
    btn("ws-record-graph","在关系图中定位","secondary",i,"network")+btn("close","关闭"),true);
  drawStructure($(".structure",modal),sourceStructure(row))
}
const extraSources={"epa-toxval":"EPA ToxVal",fulltext:"全文资料","kegg-local":"本地 KEGG","molecular-sources":"分子来源",
  originals:"原始资料","rebuilt-sources":"重建来源","source-catalogs":"来源目录",toxref:"ToxRef",ecotox:"ECOTOX 快照",
  "reactome-goa":"Reactome / GOA 快照","activity-source":"活性记录快照","bioassay-snapshots":"BioAssay 原件","synonym-source":"同义词原件"};
function copyRows(){
  const rows=state.versions.filter(v=>v.registration!=="removed");
  if(!rows.length)return "";
  return `<section class="panel"><div class="group"><h2>Registered copies <small>本机副本</small></h2>${btn("goto","全部版本","link","versions")}</div>
    <p class="footnote">显示当前与最近核对的副本。停用或移除登记不删除文件，也不改变查询来源。</p>
    <ul class="list">${rows.map(v=>`<li class="item"><div class="copy"><h3>${esc(labels[v.component])} ${badge(v.registration==="disabled"?"已停用":v.active?"当前版本":"保留版本",v.registration!=="disabled"&&v.active?"green":"")}</h3>
      <p>${esc(v.label)}　·　${esc(v.revision.slice(0,12))}</p></div>
      ${actions(v.registration==="enabled"?btn("ws-copy-files","文件明细","link",v.id,"list"):"",btn("ws-manage","管理","secondary",v.id,"settings"))}</li>`).join("")}</ul></section>`
}
function manageCopy(v){
  const enabled=v.registration==="enabled";
  show("管理本机副本",`<p>${esc(v.label)}</p><p class="path">${esc(v.revision)}</p>
    <p>停用后，本机副本列表不再提供该版本的文件浏览。移除登记后，可在「来源与批次」重新登记。不删除资料，不改变当前查询来源。</p>`,
    btn("close","取消")+(v.registration==="removed"?"":btn("ws-copy-removed","移除登记","secondary",v.id))+
    btn(enabled?"ws-copy-disabled":"ws-copy-enabled",enabled?"停用管理入口":v.registration==="removed"?"恢复登记":"启用管理入口","primary",v.id))
}
function legacyDialog(){
  show("接入旧版资料",`<p>使用原版 .21 清单，按组核对旧库。请选择包含 data、addons 或 materials 的资料目录。预览只检查已登记路径和大小。</p>
    ${pathField("legacy-root","资料目录","原资料根目录或 current 目录")}
    ${pathField("legacy-owner",".21 软件目录（已有清单可留空）","已解压的 FishToxicology")}
    <p>本库内的匹配文件可直接登记。外部文件会复制到本库，按 SHA-256 核验。程序、依赖和临时文件不会接入。</p>`,
    btn("close","取消")+btn("ws-legacy-plan","预览文件","primary"))
  $("#legacy-root").value=current().location;
  $("#legacy-owner").value=state.owner||""
}
function legacyBudget(){
  const groups=checked("legacy");
  const total=work.legacy.groups.filter(r=>groups.includes(r.group)).reduce((sum,r)=>sum+r.copy_bytes,0);
  $("#legacy-budget").textContent=`选择 ${groups.length} 组　·　需复制 ${bytes(total)}　·　可用 ${bytes(state.space.free)}`;
  $('[data-act="ws-legacy-start"]').disabled=!groups.length||total>state.space.free;
  return total
}
async function planLegacy(){
  const w=work,args={path:$("#legacy-root").value.trim().replace(/^"(.*)"$/,"$1"),owner:$("#legacy-owner").value.trim().replace(/^"(.*)"$/,"$1")};
  const r=await api("legacy-plan",{args});
  if(w!==work||!modal.open||!$("#legacy-root"))return;
  w.legacy={...r,args};
  show("选择接入资料",`<p>以下为符合路径与大小的文件。正式接入前逐个核对摘要。缺项不会计入已核验数量。</p>
    <div class="table-picker">${r.groups.map(g=>`<label>
      <input name="legacy" type="checkbox" value="${esc(g.group)}" ${g.can_import?"":"disabled"}>
      <span>${esc(g.label)}<small>${nfmt(g.found)} / ${nfmt(g.required)} 份　·　复制 ${bytes(g.copy_bytes)}${g.changed?"　·　大小不符 "+g.changed:""}</small></span></label>`).join("")}</div>
      <p id="legacy-budget" aria-live="polite"></p><p>部分接入只开放已有表或文件。需要对应许可，全文、原始资料和个人文献请勿公开分发。</p>`,
      btn("ws-old-data","返回","link")+btn("close","取消")+btn("ws-legacy-start","核对并接入","primary"),true);
  legacyBudget()
}

const fileStates={verified:"已核验",present:"待核验",changed:"需复核",missing:"缺失"};
function inventoryName(path,index){
  const parts=path.split(/[\\/]/),name=parts.pop();
  // Keep the actual file name visible. Only shorten directory identifiers
  // for display. The full relative path remains available to assistive tech.
  const directory=parts.map(p=>/^[0-9a-f]{32,}$/i.test(p)?p.slice(0,8)+"…"+p.slice(-4):p).join("/");
  return `<div class="inventory-name" title="${esc(path)}">${btn("ws-file",name,"link",index,"",path)}${directory?`<small aria-hidden="true">${esc(directory)}</small>`:""}</div>`;
}
async function showInventory(panel){
  const chosen=state.versions.find(v=>v.id===work.copy)||(work.copy&&work.copyRecord?.id===work.copy?work.copyRecord:null);
  if(work.copy&&!chosen)throw new Error("副本信息已变化，请重新选择版本。");
  const q=(work.fileQuery?.generation===work.copy?work.fileQuery:null)||(chosen?{generation:chosen.id}:{});
  if(chosen&&chosen.registration!=="enabled"){
    panel.innerHTML=empty("settings","管理入口已停用","请在本地维护中启用副本，再查看文件。",false)+btn("goto","本地维护","secondary","settings");return
  }
  const components=(chosen?[chosen]:state.versions.filter(v=>v.active)).map(v=>[v.component,labels[v.component]]);
  panel.innerHTML=`<div class="section"><h2>Local files <small>本地文件</small></h2>${actions(btn("goto","本地维护","link","settings","back"),btn("open","打开目录","secondary","library","library"))}</div>
    ${chosen?`<div class="notice">${chosen.active?"当前版本":"保留版本"}　·　${esc(chosen.label)}　·　${esc(chosen.revision.slice(0,12))} ${btn("ws-current-files","查看当前库的全部文件","link")}</div>`:""}
    <form class="query-tools" id="file-form">
    <div class="query-line files-line">
      <label>文件或目录<input id="file-term" type="search" value="${esc(q.term||"")}" maxlength="512" placeholder="输入文件名或文件夹"></label>
      <label>来源<select id="file-component">${options([["","全部"],...components],q.component)}</select></label>
      <label>状态<select id="file-status">${options([["","全部"],...Object.entries(fileStates)],q.status)}</select></label>
      <label>最小 MiB<input type="number" id="file-min" min="0" step="any" value="${q.minimum?q.minimum/1048576:""}"></label>
      <label>最大 MiB<input type="number" id="file-max" min="0" step="any" value="${q.maximum!=null?q.maximum/1048576:""}"></label>
      <button type="submit" class="primary">${icon("filter")}筛选</button>
    </div></form><div class="file-address"><input id="file-location" readonly aria-label="完整路径" placeholder="选择文件以查看完整路径">${btn("ws-copy","复制路径","secondary","","copy")}</div>
    <div id="file-list"></div>`;
  await runInventory(q)
}
async function runInventory(q,measureAll=false){
  const dst=$("#file-list"),w=work;
  if(!dst)return;
  const run=dst.dataset.run=crypto.randomUUID();
  dst.innerHTML=staging("正在核对文件…")+btn("ws-files-stop","停止读取","secondary");
  try{
    const r=await readData(w.pageRead,"inventory",{...q,page_only:!measureAll});
    if(!dst.isConnected||dst.dataset.run!==run||w!==work)return;
    if(w.files&&w.files.selection_key!==r.selection_key)w.selection.clear();
    w.files=r;w.fileQuery={...q,token:r.token};
    const head=Object.entries({path:"文件名与相对路径",component:"来源",size:"大小",status:"状态"}).map(([key,name])=>
      `<th scope="col">${btn("ws-file-sort",name,"link",key,key===(q.sort||"path")?q.desc?"down":"up":"")}</th>`).join("");
    const body=r.items.map((item,i)=>`<tr>
      <td><input type="checkbox" name="files" aria-label="选择 ${esc(item.path)}" value="${i}" ${w.selection.has(item.number)?"checked":""}></td>
      <td>${inventoryName(item.path,i)}</td><td>${esc(labels[item.component])}</td><td>${bytes(item.size)}</td>
      <td>${badge(fileStates[item.status],item.status==="verified"?"green":"amber")}</td></tr>`).join("");
    dst.innerHTML=`<div class="result-line"><h3>${nfmt(r.total)} 份文件 <small>${r.bytes==null?`本页 ${bytes(r.page_bytes)} ${btn("ws-files-measure","统计总大小","link")}`:bytes(r.bytes)}</small> <small id="selection-elsewhere" role="status"></small></h3>
      ${actions(btn("ws-files-clear","清空选择","link"),btn("ws-files-zip","导出所选 ("+w.selection.size+")","secondary","","download"))}</div>
      <div class="tablewrap inventory-table"><table><thead><tr><th><input type="checkbox" id="all-files" aria-label="选择本页"></th>${head}</tr></thead>
      <tbody>${body}</tbody></table></div>
      <div class="result-foot">${paginator(r.offset,r.limit,r.offset+r.limit<r.total,"ws-files-page",r.total)}
        ${r.total>r.limit?`<form id="jump-form"><label>跳至<input type="number" min="1" max="${Math.ceil(r.total/r.limit)}" value="${Math.floor(r.offset/r.limit)+1}" id="jump-page" required></label><button class="secondary" type="submit">前往</button></form>`:""}</div>`;
    updateFileSelection();
  }catch(e){if(dst.isConnected&&run===dst.dataset.run)dst.innerHTML=detail(e)}
}
function updateFileSelection(){
  const all=$("#all-files"),items=[...document.querySelectorAll('[name="files"]')];
  if(!all)return;
  for(const el of items)el.checked=work.selection.has(work.files.items[Number(el.value)].number);
  all.checked=!!items.length&&items.every(el=>el.checked);
  all.indeterminate=!all.checked&&items.some(el=>el.checked);
  const action=$('[data-act="ws-files-zip"]');
  action.innerHTML=icon("download")+"导出所选 ("+work.selection.size+")";
  action.disabled=!work.selection.size;
  const elsewhere=work.selection.size-items.filter(el=>el.checked).length;
  $("#selection-elsewhere").textContent=elsewhere>0?"当前页外已选 "+nfmt(elsewhere)+" 份":"";
}
const collectionPlans=new WeakMap();
const collectionName=kind=>kind==="names_online"?labels.names:jobs[kind];
function resetBudget(){
  const budget=$("#collect-budget",modal);
  if(!budget)return;
  budget.replaceChildren();
  collectionPlans.delete(budget);
  const start=$('[data-act="ws-run-all"]',modal);
  start.disabled=true;
  start.textContent="检查并获取";
  const estimate=$('[data-act="ws-estimate-all"]',modal);
  estimate.disabled=!checked("collect").length;
  estimate.textContent="联网估算";
}
async function collectBudget(target,chosen,lib){
  // Bind the plan to this dialog, library and device. A quote is never
  // transferable after a change of checkboxes, mount, version or task scope.
  const previous=collectionPlans.get(target);
  const start=$('[data-act="ws-run-all"]',modal);
  const estimate=$('[data-act="ws-estimate-all"]',modal);
  const controls=[...modal.querySelectorAll('[name="collect"],[data-act="ws-pick-none"],[data-act="ws-pick-missing"]')];
  const current=()=>modal.open&&target.isConnected&&lib===state.library&&chosen.join()===checked("collect").join();
  const fresh=previous?.lib===lib&&previous.missing.length&&previous.selection===chosen.join();
  const probes=fresh?new Map(previous.probes):new Map();
  const errors=new Map();
  collectionPlans.delete(target);
  controls.forEach(el=>el.disabled=true);
  start.disabled=true;
  start.textContent="检查并获取";
  estimate.textContent="估算中…";
  try{
    // Only failed requests are retried. Free space is refreshed before queuing.
    let last;
    for(const kind of chosen){
      if(!current())return;
      if(probes.has(kind))continue;
      target.innerHTML=staging("正在读取 "+collectionName(kind)+"…");
      try{
        const data=await api("estimate",{kind});
        sourceQuote(data);
        if(!data.volume)throw new Error("请重新核对目标磁盘");
        probes.set(kind,data);
        last=data;
      }catch(e){
        if(["version_conflict","no_library","damaged_state","unsafe_path"].includes(e.code))throw e;
        errors.set(kind,e);
      }
    }
    if(!current())return;
    const missing=chosen.filter(k=>!probes.has(k)),available=chosen.filter(k=>probes.has(k));
    const latest=last||probes.get(available.at(-1));
    const quotes={};
    let amount=0,reserve=0,transfer=0,reuse=0,scratch=0;
    const rows=chosen.map(kind=>{
      const data=probes.get(kind);
      if(!data){
        const err=errors.get(kind),importable=err.code==="network_access"&&["ecotox","names_online"].includes(kind);
        return `<div><span>${esc(collectionName(kind))}</span><span>${esc(err.title||err.message||"无法估算")}${importable?" · 可从本地导入":""}</span></div>`
      }
      if(data.volume!==latest.volume)throw new Error("目标磁盘已变化，请重新估算。");
      quotes[kind]=sourceQuote(data);
      amount+=data.budget-data.reserve;reserve=Math.max(reserve,data.reserve);
      transfer+=data.transfer_bytes;reuse+=data.reusable_bytes;scratch+=data.index_workspace;
      return `<div><span>${esc(collectionName(kind))}</span><b>${data.reuse_generation?"本版复用 "+bytes(data.reusable_bytes):bytes(data.budget-data.reserve)}</b></div>`
    });
    const total=amount+reserve;
    if(![total,transfer,reuse].every(Number.isSafeInteger))throw new Error("容量读数过大，请分批选择。");
    if(latest){
      $("#collect-free",modal).textContent=bytes(latest.free);
      $("#collect-time",modal).textContent=latest.checked?stamp(latest.checked)+" 核对":"";
    }
    target.innerHTML=rows.join("")+(latest?`<p>${missing.length?"已估算部分":"预计需预留"} <strong>${bytes(total)}</strong>${reserve?"，含一次 "+bytes(reserve)+" 运行余量":""}${scratch?"、"+bytes(scratch)+" 索引临时空间，保留的索引另计":""}。</p>
      <p class="muted">预计下载 ${bytes(transfer)}　·　同版复用 ${bytes(reuse)}。${transfer?"开始后会核对断点，实际传输可能更少。":"本次仅核对已登记文件。"}</p>
      ${total>latest.free?`<p class="notice amber">还差 ${bytes(total-latest.free)}。减少勾选项，或先检查已有资料。${btn("migrate","迁移资料库","link")}</p>`:""}`:"")+
      (missing.length?`<p class="notice amber">${missing.length} 项未取得估算。${available.length?"本次仅处理 "+esc(available.map(k=>collectionName(k)).join("、"))+"，其余来源不会启动。":"请重试或检查已有资料。"}</p>`:"");
    collectionPlans.set(target,{selection:chosen.join(),lib,volume:latest?.volume,available,missing,probes,quotes,total,request:crypto.randomUUID()});
    start.textContent=missing.length&&available.length?"仅处理可用的 "+available.length+" 项":transfer||missing.length?"检查并获取":"核对并复用";
    start.disabled=!latest||total>latest.free;
  }catch(error){
    if(current())target.innerHTML=detail(error);
  }finally{
    controls.forEach(el=>el.disabled=false);
    estimate.textContent=collectionPlans.get(target)?.missing.length?"重试未估算项":"联网估算";
  }
}
async function startCollection(target,chosen,b){
  const plan=collectionPlans.get(target);
  if(!plan||plan.selection!==chosen.join()||plan.lib!==state.library||!plan.available.length)
    throw new Error("选择已变化，请重新估算。");
  await checkDownloadSpace(plan.total,plan.lib,plan.volume);
  if(!target.isConnected||!modal.open||plan.lib!==state.library||b.disabled||
     collectionPlans.get(target)!==plan||checked("collect").join()!==plan.selection)return;
  await api("queue-sources",{library:plan.lib,kinds:plan.available,quotes:plan.quotes,request_id:plan.request});
  if(plan.lib===state.library&&target.isConnected&&modal.open){
    offset=0;await go("tasks");
    if(plan.missing.length)message("已跳过 "+plan.missing.map(k=>collectionName(k)).join("、")+"，可稍后单独获取。",8000);
  }
}
function collectionDialog(){
  const items=["names_online","ecotox","pathways","bioassay","pubchem"];
  show("检查并补齐公开资料",`<p>查鱼类实验可选 EPA ECOTOX，查通路可选 Reactome 与 GOA。大型来源可能需要数天。</p>
    <div class="group-tools">${btn("ws-pick-missing","选择全部未接入来源","link")}${btn("ws-pick-none","清空","link")}</div>
    <div class="table-picker">${items.map(k=>{
      const v=active(k==="names_online"?"names":k),large=["pubchem","bioassay","names_online"].includes(k);
      return `<label><input type="checkbox" name="collect" value="${k}" ${v?'data-present="yes"':large?"":"checked"}><span>${esc(collectionName(k))}<small>${v?"已接入，选中后更新":"未接入"}${large?" · 大型来源":""}</small></span></label>`
    }).join("")}</div>
    <p class="muted">${esc(current().location)}</p>
    <p class="space-line">当前可用 <span id="collect-free">${bytes(state.space.free)}</span><small id="collect-time"></small></p>
    <div id="collect-budget" aria-live="polite"></div>`,
    btn("check-existing","仅检查已有资料","link")+btn("close","取消")+btn("ws-estimate-all","联网估算","secondary")+btn("ws-run-all","检查并获取","primary"),true);
  resetBudget()
}
const checked=name=>[...modal.querySelectorAll('input[name="'+name+'"]:checked')].map(el=>el.value);
async function workspaceAction(a,id,b){
  if(a==="browse-stop"){
    staleBrowse();$("#browse-results").innerHTML='<p class="subtle">已停止读取。点击「查询」可重新开始。</p>';return
  }
  if(a==="topic"||a==="scan"||a.startsWith("scan-"))return scanAction(a,id);
  if(a.startsWith("cmp-"))return compareAction(a.slice(4),id,b);
  if(a.startsWith("graph-")||a==="quick-graph"||a==="browse-graph"||a==="record-graph")return graphAction(a,id,b);
  if(a==="references"){
    show("原版 .21 · 基础发行参考文件",`<p>从本人保存的 .21 换机 ZIP 读取所选文件，无需先接入基础库。参考文件描述原版发行范围，无法证明本机已安装这些资料。</p>
      ${pathField("release-zip","原换机包","选择原始 .21 ZIP","restore")}
      <label>参考文件<select id="release-name">${options(Object.values(releaseFiles).map(([name,label])=>[name,label+" · "+name]),releaseFiles[id][0])}</select></label>
      <p class="muted">按登记的 SHA-256 核对文件内容。不执行旧版程序，不上传换机包。</p>`,
      btn("ws-release-notes","查看项目研究笔记","link")+btn("close","取消")+btn("ws-reference-file","核对并下载","primary","","download"));
    $("#release-zip").value=work.releasePath||"";return
  }
  if(a==="release-notes"){
    const input=$("#release-zip");
    if(input&&b.dataset.id==="open"&&!input.value.trim())throw new Error("请选择原版 .21 换机 ZIP。");
    if(!input||!input.value.trim()){
      show("原版 .21 · 项目研究笔记",pathField("release-zip","原换机包","选择原始 .21 ZIP","restore")+
        "<p>只读查阅随包的历史笔记。不会把记录加入当前资料库或更改研究结论。</p>",
        btn("close","取消")+btn("ws-release-notes","核对并打开","primary","open","book"));
      $("#release-zip").value=work.releasePath||"";return
    }
    const path=input.value.trim().replace(/^"(.*)"$/,"$1");
    const data=await api("release-notes",{path});
    if(!input.isConnected||!modal.open)return;
    work.releasePath=path;openHistoricNotes(data);return
  }
  if(a==="reference-file"){
    const src=$("#release-zip"),path=src.value.trim().replace(/^"(.*)"$/,"$1"),name=$("#release-name").value;
    const blob=await api("release-reference",{path,name},true);
    if(!src.isConnected||!modal.open)return;
    work.releasePath=path;file(blob,name);return
  }
  if(a==="zip-list"){
    show("从换机包导入清单",`<p>选择原版 .21 换机 ZIP，无需另行解压。将核对并保存 6 份清单，再检查此资料库中的现有文件。</p>
      ${pathField("catalog-zip","原换机包","选择 .21 版本 ZIP","restore")}
      <p>只读取登记的清单，保留原 ZIP。数据库、程序和个人文献都不会从包中解压。缺失资料会分项列出。</p>`,
      btn("close","取消")+btn("ws-zip-start","核对并导入","primary"));return
  }
  if(a==="zip-start")return task("catalog_zip",{path:$("#catalog-zip").value.trim().replace(/^"(.*)"$/,"$1")});
  if(a==="base-media"){
    show("基础分发库",`<p>选择获准下载的发行清单与归档所在文件夹，支持整包、浏览器下载包和分片。</p>
      ${pathField("media-path","归档所在目录","包含 fish-base-current-release.json 的目录")}
      <p class="muted">分发版共 399 项，授权别名另计。原始发行清单可直接核对，无需旧软件。</p>
      <details class="extra"><summary>使用 .21 或个人历史版</summary>
      ${pathField("media-owner","旧版软件目录（可选）","已解压的 FishToxicology")}
      <p class="muted">仅有 .21 换机包时先导入清单。个人历史版的 98 个归档需与同版发行清单放在一起。</p>
      ${actions(btn("ws-references","从 .21 提取发行文件","link","release","download"),btn("ws-release-notes","研究笔记","link","","book"),btn("ws-zip-list","导入 .21 清单","link"))}</details>`,
      btn("close","取消")+btn("ws-media-plan","检查归档","primary"));
    $("#media-owner").value=work.media?.owner||state.owner||"";
    $("#media-path").value=work.media?.path||"";return
  }
  if(a==="media-plan"){
    const w=work,args={owner:$("#media-owner").value.trim().replace(/^"(.*)"$/,"$1"),path:$("#media-path").value.trim().replace(/^"(.*)"$/,"$1")};
    const data=await api("base-plan",{args});
    if(!$("#media-owner")||!modal.open||w!==work)return;
    w.media=args;
    show(data.historical?"个人历史版 · 核对结果":"基础分发库 · 核对结果",`<dl class="plan"><dt>已恢复</dt><dd>${nfmt(data.restored)} / ${nfmt(data.total)} 个文件</dd>
      <dt>就绪归档</dt><dd>${nfmt(data.ready)} / ${nfmt(data.archives)} 个</dd>
      <dt>新增原件</dt><dd>${bytes(data.expanded)}　·　临时空间 ${bytes(data.overhead)}</dd>
      <dt>空间预算</dt><dd>${bytes(data.budget)}（含 16 GiB 余量）　·　可用 ${bytes(state.space.free)}</dd></dl>
      ${data.missing.length?`<p class="notice amber">缺少 ${nfmt(data.missing.length)} 个附件。${data.historical?"请补齐同版原始归档，勿混用公开版附件。":data.standalone?"请从获准来源补齐同版附件，整包或完整分片均可。":"请在有访问权限的浏览器中分批下载，保留原名，完成后重新检查。"}</p>
        <div class="actions">${data.batches.map((g,i)=>`<a class="publisher" href="${esc(g.url)}" rel="noreferrer noopener" target="_blank">Harvard Dataverse · 第 ${i+1} 批 (${bytes(g.bytes)})</a>`).join("")}</div>
        <details><summary>查看缺件</summary><ul>${data.missing.map(n=>`<li>${esc(n)}</li>`).join("")}</ul></details>`:
      "<p>已定位所需附件，开始后核对摘要并在资料目录恢复，保留原有数据。</p>"}
      ${data.budget>state.space.free?'<p class="notice amber">空间不足，请确认资料目录和可用空间。</p>':""}`,
      btn("ws-base-media","重新选择","secondary")+btn("close","关闭")+(!data.missing.length&&data.budget<=state.space.free?btn("ws-media-start","核对并恢复","primary"):""),true);return
  }
  if(a==="media-start")return task("base_media",work.media);
  if(a==="handoff-save"){
    const data=state.jobs.items.find(j=>j.id===id)?.receipt?.handoff;
    if(!data)throw new Error("请重新打开备份任务。");
    file(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}),`FishToxicology-交接-${data.archive_sha256.slice(0,12)}.json`);
    return
  }
  if(a==="handoff-load"){
    $("#restore-handoff").click();return
  }
  if(a==="handoff-clear"){
    $("#restore-handoff").value="";
    $("#restore-handoff").dispatchEvent(new Event("change"));$("#restore-sha").focus();return
  }
  if(a==="digest"){
    const digest=state.jobs.items.find(j=>j.id===id)?.receipt?.sha256;
    if(digest){try{await navigator.clipboard.writeText(digest);message("已复制 SHA-256。")}catch{show("SHA-256",`<input readonly id="copy-digest" value="${esc(digest)}">`,btn("close","关闭"));$("#copy-digest").select()}}
    return
  }
  if(a==="restore-library"){
    show("恢复整库 ZIP",`<p>请选择完整备份。文件选集和示例包不支持恢复。</p>
      ${pathField("restore-path","资料库归档","选择完整 ZIP","restore")}
      <div class="restore-proof"><div class="group"><label for="restore-sha">导出时的 SHA-256</label>
        <span id="handoff-control">${btn("ws-handoff-load","使用交接清单","link")}</span></div>
      <input type="file" id="restore-handoff" accept=".json,application/json" hidden aria-label="交接清单">
      <textarea id="restore-sha" rows="2" maxlength="128" placeholder="粘贴 64 位摘要，或从交接清单填入" autocomplete="off" autocapitalize="off" spellcheck="false"></textarea></div>
      <p class="hint">请使用备份时单独保存的可信清单或摘要。恢复时逐份核对，保留原件和旧版。</p>`,
      btn("close","取消")+btn("ws-restore-plan","查看范围","primary"));
    const picker=$("#restore-handoff"),field=$("#restore-sha"),control=$("#handoff-control");
    picker.onchange=async()=>{
      const selected=picker.files[0];
      picker.handoff=null;
      field.value="";field.readOnly=false;$("#issue").replaceChildren();
      control.innerHTML=btn("ws-handoff-load","使用交接清单","link");
      if(!selected)return;
      try{
        if(selected.size>16384)throw new Error();
        const raw=await selected.text(),record=JSON.parse(raw);
        if(record?.format!=="FishToxicology.handoff"||record.schema!==1||
           typeof record.archive_sha256!=="string"||!/^[a-f0-9]{64}$/.test(record.archive_sha256))throw new Error();
        if(!picker.isConnected||picker.files[0]!==selected||!modal.open)return;
        picker.handoff=raw;
        field.value=record.archive_sha256;field.readOnly=true;
        control.innerHTML=btn("ws-handoff-clear","移除交接清单","link");
      }catch{
        if(!picker.isConnected||picker.files[0]!==selected||!modal.open)return;
        picker.value="";failure(new Error("无法读取交接清单。请在原备份任务中重新保存，或粘贴单独保管的 SHA-256。"));
      }
    };
    return
  }
  if(a==="restore-plan"){
    const path=$("#restore-path").value.trim().replace(/^"(.*)"$/,"$1"),sha256=$("#restore-sha").value.trim().toLowerCase(),w=work;
    if(!/^[a-f0-9]{64}$/.test(sha256))throw new Error("请输入导出时记录的完整 SHA-256。");
    const picker=$("#restore-handoff"),args={path,sha256},selected=picker.handoff,requested=$("#restore-path").value;
    if(selected)args.handoff=selected;
    const plan=await api("restore-plan",{args});
    if(!picker.isConnected||!modal.open||w!==work||picker.handoff!==selected||$("#restore-path").value!==requested||
       $("#restore-sha").value.trim().toLowerCase()!==sha256)return;
    w.restore={path,sha256,token:plan.token,review:plan.review};
    show("核对恢复范围",`<div data-workspace-confirm>
      <p class="restore-filename" title="${esc(path)}">${esc(path.split(/[\\/]/).pop())}</p>
      <p>${nfmt(plan.files)} 个文件　·　原件 ${bytes(plan.total)}　·　可用 ${bytes(state.space.free)}</p>
      ${selected?"<p class=\"muted\">交接清单与归档目录一致。</p>":""}
      ${plan.partial.length?`<p class="notice amber">备份时有缺项或跳过的文件　${esc(plan.partial.map(c=>labels[c.component]||c.component).join("、"))}。仅恢复已收录内容。</p>`:""}
      <ul class="picker restore-versions">${plan.sources.map(c=>`<li><span>${esc(labels[c.component]||c.component)}　·　${nfmt(c.count)} 份
        <small>当前 ${revisionText(c.current)}　归档 ${revisionText(c.incoming)}</small></span>${badge(c.current===c.incoming?"同版另存":c.active?"切换并保留旧版":"新增版本",c.current===c.incoming?"":c.active?"amber":"green")}</li>`).join("")}</ul>
      ${plan.retained.length?`<p>以下资料保持不变　${esc(plan.retained.map(k=>labels[k]||k).join("、"))}</p>`:""}
      ${plan.can_repair?`<p>文件清单与当前版本相符。可只补回缺失或损坏的文件，按需另存索引配套文件，原件保留。</p>`:""}
      <p class="path">将另存于 ${esc(current().location)}。恢复时核对完整摘要，路径变化可能生成新的版本号。</p></div>`,
      btn("close","取消")+(plan.can_repair?btn("ws-repair-start","仅修复异常文件","primary"):"")+btn("ws-restore-start","核对并恢复",plan.can_repair?"secondary":"primary"));return
  }
  if(a==="repair-start")return task("repair_library",work.restore);
  if(a==="restore-start")return task("restore_library",work.restore);
  if(a==="old-data")return legacyDialog();
  if(a==="legacy-plan")return planLegacy();
  if(a==="legacy-start")return task("adopt_legacy",{...work.legacy.args,groups:checked("legacy"),max_copy:legacyBudget()});
  if(a==="manage")return manageCopy(versionById(id));
  if(["copy-removed","copy-disabled","copy-enabled"].includes(a)){
    await api("copy-registration",{generation:id,registration:a.slice(5)});
    modal.close();message("副本管理入口已更新，原文件保留。");await refresh();return
  }
  if(a==="copy-files"||a==="current-files"){
    work.copy=a==="copy-files"?id:undefined;
    work.copyRecord=work.copy?versionById(id):null;
    work.selection.clear();work.fileQuery=null;work.files=null;go("inventory");return
  }
  if(a==="collect")return collectionDialog();
  if(a==="pick-missing"||a==="pick-none"){
    modal.querySelectorAll('input[name="collect"]').forEach(el=>{el.checked=a==="pick-missing"&&!el.dataset.present});
    resetBudget();return
  }
  if(a==="end-group"){
    show("停止整批任务",`<p>停止这一批正在处理和等待中的任务。已完成的资料会保留，可单独继续各项任务。</p>`,
      btn("close","取消")+btn("ws-end-confirm","停止整批","primary",id));return
  }
  if(a==="end-confirm"){
    const data=await api("cancel-batch",{batch:id});
    modal.close();message("已请求停止 "+data.stopped+" 项任务。");await refresh();return
  }
  if(a==="estimate-all"||a==="run-all"){
    const chosen=checked("collect"),target=$("#collect-budget"),lib=state.library;
    if(!chosen.length)throw new Error("请至少选择一个来源。");
    return a==="estimate-all"?collectBudget(target,chosen,lib):startCollection(target,chosen,b)
  }
  if(a==="download")return downloadScope(id,$('[data-scope="'+id+'"]')?.value);
  if(a==="selection")return exportPlan(exportArgs(id,"selection",{},checked("tables")));
  if(a==="sqlite"){
    const db=work.databases,entry=db.items[Number(id)];
    return exportPlan({...exportArgs("sqlite3","all",{path:entry.path}),token:db.token});
  }
  if(a==="start-export"){
    const args=work.export,cap=$("#export-take"),start=$("#export-start");
    if(cap&&!cap.reportValidity()||start&&!start.reportValidity())return;
    const field=$("#export-filename");
    if(!field.reportValidity())return;
    args.query.filename=exportStem();
    if(!args.query.filename)throw new Error("请填写文件名。");
    const folder=backupPath();
    if(folder!==(args.query.backup_folder||"")){
      return exportPlan({...args,query:{...args.query,backup_folder:folder}},true)
    }
    args.query.take=Number(cap?.value||0);
    args.query.start=Number(start?.value||1);
    return task("export_library",args)
  }
  if(a==="scope"){
    show("导出查询结果",`<p>${esc(currentTable(work.query.table).title)} · 依照已执行的条件和排序导出。</p>
      <label>范围<select id="filtered-scope">${options([["filtered","全部筛选结果"],["page","当前页"]],"filtered")}</select></label>`,
      ["csv","xlsx","sql"].map(f=>btn("ws-filtered",f==="xlsx"?"Excel":f.toUpperCase(),"secondary",f,"download")).join(""));return
  }
  if(a==="filtered")return downloadScope(id,$("#filtered-scope").value);
  if(a==="fields"){
    const t=currentTable(id);
    show("字段与类型",`<p>${esc(t.source)}　/　${esc(t.name)}</p><dl>${t.columns.map((f,i)=>`<dt>${esc(f)}</dt><dd>${esc(fieldName(f))}　·　${esc(t.types[i]||"未声明")}${t.primary.includes(f)?"　主键":""}</dd>`).join("")}</dl>`,btn("close","关闭"),true);return
  }
  if(a==="row")return showRow(Number(id));
  if(a==="sort")return runBrowse({...work.query,offset:0,sort:id,desc:work.query.sort===id&&!work.query.desc});
  if(a==="browse-page")return runBrowse({...work.query,offset:Number(id)});
  if(a==="add-condition"){
    const c=$("#conditions");
    if(c.children.length>=12)throw new Error("最多可组合 12 个字段条件。");
    c.insertAdjacentHTML("beforeend",conditionRow(currentTable($("#browse-table").value)));
    $("select",c.lastElementChild).focus();staleBrowse();return
  }
  if(a==="remove-condition"){b.closest(".condition").remove();staleBrowse();return}
  if(a==="file"){
    const item=work.files.items[Number(id)],input=$("#file-location");
    for(const r of document.querySelectorAll(".inventory-table tbody tr"))r.classList.toggle("chosen",r===b.closest("tr"));
    input.value=item.location;input.title=item.location+" · SHA-256 "+item.sha;input.select();return
  }
  if(a==="copy"){
    const input=$("#file-location");
    if(!input.value)throw new Error("请先点选一份文件。");
    input.select();
    try{await navigator.clipboard.writeText(input.value);message("已复制完整路径。")}
    catch{message("路径已选中，按 Ctrl+C 复制。")}return
  }
  if(a==="files-clear"){work.selection.clear();updateFileSelection();return}
  if(a==="files-stop"){
    const dst=$("#file-list");delete dst.dataset.run;stopReading(work.pageRead);
    dst.innerHTML='<p class="subtle">已停止读取。点击「筛选」可重新开始。</p>';return
  }
  if(a==="files-zip"){
    const chosen=work.selection;
    if(!chosen.size||work.copy!==work.fileQuery.generation)throw new Error("请重新选择文件。");
    let max=0;
    for(const index of chosen){
      if(!Number.isSafeInteger(index)||index<0||index>=300000)throw new Error("文件编号超出可选范围。");
      max=Math.max(max,index);
    }
    const bits=new Uint8Array((max>>3)+1);
    for(const index of chosen)bits[index>>3]|=1<<(index&7);
    const query={selection_key:work.files.selection_key,file_bits:btoa(String.fromCharCode(...bits))};
    if(work.copy)query.file_generation=work.copy;
    return exportPlan({...exportArgs("zip","files",query),token:work.files.token})
  }
  if(a==="file-sort")return runInventory({...work.fileQuery,sort:id,desc:(work.fileQuery.sort||"path")===id&&!work.fileQuery.desc,offset:0});
  if(a==="files-measure")return runInventory(work.fileQuery,true);
  if(a==="files-page")return runInventory({...work.fileQuery,offset:Number(id)});
  return personalAction(a,id,b)
}
document.addEventListener("input",e=>{
  if(e.target.closest("#browse-form")&&e.target.id!=="browse-table")staleBrowse();
  if(e.target.name==="collect")resetBudget();
  if(e.target.id==="backup-folder"){
    const changed=backupPath()!==(work.export.query.backup_folder||"");
    $(".backup-status",modal).textContent=changed?"请先核对新位置和可用空间。":"";
    $('[data-act="ws-start-export"]',modal).textContent=changed?"核对位置":"开始备份";
  }
});
document.addEventListener("change",async e=>{
  const el=e.target;
  try{
    if(el.name==="legacy")legacyBudget();
    if(el.dataset.scope){
      const key=el.dataset.scope;
      work.scopes[key]=el.value;
      el.closest(".data-alternate-format").outerHTML=formatPanel(key);
      $('[data-scope="'+key+'"]').focus({preventScroll:true});
    }
    if(el.id==="browse-table")await showBrowse($("#browse-workspace"),el.value);
    if(el.classList.contains("op")){
      $("input",el.parentElement).disabled=el.value==="empty";
      if(el.value==="stage")$(".key",el.parentElement).value="exposure_conditions"
    }
    if(el.classList.contains("key")&&el.value!=="exposure_conditions"&&$(".op",el.parentElement).value==="stage")$(".op",el.parentElement).value="eq";
    if(el.id==="row-limit"){
      work.page=Number(el.value);
      await runBrowse({...work.query,limit:work.page,offset:0});
    }
    if(el.id==="all-files"||el.name==="files"){
      for(const item of el.id==="all-files"?work.files.items:[work.files.items[Number(el.value)]])
        if(el.checked)work.selection.add(item.number);else work.selection.delete(item.number);
      updateFileSelection()
    }
  }catch(e){failure(e)}
});
document.addEventListener("submit",async e=>{
  const f=e.target;
  if(f.id==="search-form")return;
  e.preventDefault();
  try{
    if(f.id==="browse-form")await runBrowse(readBrowse());
    if(f.id==="graph-form")await runGraphForm();
    if(f.id==="papers-form")await searchPapers();
    if(f.id==="file-form"){
      const q={generation:work.copy,term:$("#file-term").value.trim(),component:$("#file-component").value,status:$("#file-status").value};
      if($("#file-min").value)q.minimum=Math.round(Number($("#file-min").value)*1048576);
      if($("#file-max").value)q.maximum=Math.round(Number($("#file-max").value)*1048576);
      if(q.minimum>q.maximum)throw new Error("最大值应不小于最小值。");
      await runInventory(q)
    }
    if(f.id==="jump-form")await runInventory({...work.fileQuery,offset:(Number($("#jump-page").value)-1)*work.files.limit})
  }catch(err){failure(err)}
});
