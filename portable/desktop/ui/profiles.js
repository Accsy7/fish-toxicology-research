"use strict";

// A small, version-local cache avoids redrawing the unchanged columns as each
// dossier arrives. No source string is sent to an external origin or put in a URL.
let drawingWorker,drawingTimer;
const drawingRequests=new Map();
function disposeDrawing(){
  drawingWorker?.terminate();drawingWorker=null;
  for(const reply of drawingRequests.values())reply({error:"绘图组件没有响应，原始数据仍可查看。"});
  drawingRequests.clear()
}
function requestDrawing(source){
  clearTimeout(drawingTimer);
  drawingTimer=setTimeout(disposeDrawing,30000);
  if(!drawingWorker){
    drawingWorker=new Worker("/depict.js");
    drawingWorker.onmessage=({data})=>{drawingRequests.get(data.id)?.(data);drawingRequests.delete(data.id)};
    drawingWorker.onerror=e=>{e.preventDefault();disposeDrawing()}
  }
  const id=crypto.randomUUID();
  return new Promise(resolve=>{drawingRequests.set(id,resolve);drawingWorker.postMessage({id,source})})
}
function sourceStructure(row){
  const r=lowFields(row);
  return r.molfile||r.molblock||r.smiles||r.isomeric_smiles||r.canonical_smiles
}
function structureCell(i=0){
  return `<div class="structure" data-structure="${i}"><small>正在绘制二维结构…</small></div>`
}
async function drawStructure(target,source){
  if(!target)return;
  try{
    const cache=work.structures??=new Map();
    if(!cache.has(source)){
      if(cache.size>16)cache.delete(cache.keys().next().value);
      cache.set(source,requestDrawing(source))
    }
    const response=await cache.get(source);
    if(!target.isConnected)return;
    if(response.error){cache.delete(source);throw new Error(response.error)}
    // Do not inject SVG markup in the document.
    const img=new Image(),url=URL.createObjectURL(new Blob([response.svg],{type:"image/svg+xml"}));
    img.alt="来源结构的二维示意图";img.src=url;
    try{await img.decode()}finally{URL.revokeObjectURL(url)}
    target.replaceChildren(img)
  }catch(e){target.textContent=e.message||"无法绘制，请查看原始结构字段。"}
}
function structurePreview(row){
  return sourceStructure(row)?structureCell():""
}

// The selection belongs to a snapshot. Identity is source table + exact key, never a label.
function chemicalRow(t,row){
  let source=t,field=t.compare;
  if(!field&&row.chemical_id){
    const matches=work.cat.tables.filter(x=>x.component===t.component&&x.compare==="chemical_id");
    if(matches.length===1){source=matches[0];field="chemical_id"}
  }
  if(!field||row[field]==null||!String(row[field]).trim())return;
  const key=String(row[field]);
  return {id:JSON.stringify([source.id,key]),key,table:source.id,
    name:source===t?(row.preferred_name||row.name||row.PREFERRED_NAME||row.title||key):key}
}
function selectChemicals(i,checked){
  for(const item of i==="all"?work.visible:[work.visible[Number(i)]]){
    if(!item)continue;
    if(checked)work.chosen.set(item.id,item);
    else work.chosen.delete(item.id)
  }
  refreshSelection()
}
function refreshSelection(){
  const bar=$("#comparison-tools");
  if(!bar)return;
  const data=[...document.querySelectorAll('input[name="compare-row"]')];
  for(const box of data){
    box.checked=work.chosen.has(work.visible[Number(box.value)].id);
    box.closest("tr").classList.toggle("chosen",box.checked)
  }
  const all=$("#compare-page"),count=data.filter(b=>b.checked).length;
  if(all){all.checked=!!count&&count===data.length;all.indeterminate=count>0&&count<data.length}
  const n=work.chosen.size;
  bar.hidden=!n;
  bar.innerHTML=n?`<span><strong>${nfmt(n)}</strong> 种物质已选　<small>跨页保留</small></span>
    ${actions(btn("ws-cmp-open","比较已选物质","primary","","grid"),btn("ws-cmp-clear","清除全部选择","link"))}`:""
}
function relatedButtons(t,row){
  const links=[],direct=chemicalRow(t,row);
  if(direct)links.push(btn("ws-cmp-single","物质档案","secondary","","list"));
  if(t.component==="personal")return links.join("");
  if(t.name==="proteins"&&row.protein_id)links.push(btn("ws-cmp-file","蛋白 FASTA","secondary","protein_id","download"));
  if(t.name==="pathways"&&row.pathway_id)links.push(btn("ws-cmp-file","参考 KGML","secondary","pathway_id","download"));
  const fields=["gene_id","protein_id","pathway_id","chemical_id","taxon_id","source_id","category_id","record_id"];
  const targets=["pathway_members","pathway_source_members","pathway_member_links","pathway_annotations","pathways",
    "protein_annotations","gene_annotations","chemical_identifiers","chemical_category_memberships","identifiers","taxa","sources","annotations","assertions","genes","proteins","chemicals"];
  work.links=[];
  for(const name of targets){
    const tables=work.cat.tables.filter(x=>x.name===name&&x.component===t.component&&!x.derived&&x.id!==t.id);
    for(const target of tables){
      const field=fields.find(k=>target.columns.includes(k)&&row[k]!=null&&row[k]!=="");
      let filters;
      if(field)filters=[{field,value:String(row[field]),op:"eq"}];
      else if(target.columns.includes("entity_id")&&target.columns.includes("entity_type")&&(row.protein_id||row.gene_id)){
        const kind=row.protein_id?"protein":"gene";
        filters=[{field:"entity_id",value:String(row[kind+"_id"]),op:"eq"},{field:"entity_type",value:kind,op:"eq"}]
      }
      if(!filters)continue;
      const i=work.links.push({token:work.cat.token,table:target.id,term:"",limit:work.page,offset:0,filters})-1;
      links.push(btn("ws-cmp-link",tableName(target),"link",i,"right"))
    }
  }
  return links.join("")
}
function compareGroup(c){
  return c.custom||c.items.slice(c.begin,c.begin+c.size)
}
function compareCurrent(c){
  return c===work.compare&&modal.open&&!!$("#comparison-body")
}
function initialCriteria(){
  const q=work.query,t=currentTable(q?.table);
  const fromRecords=t?.name==="observations";
  const table=work.cat.tables.find(t=>t.name==="observations"&&!t.derived&&t.component==="base");
  const domain=fromRecords?t.domain:"",filters=fromRecords?[...(q.filters||[])]:[];
  if(domain)filters.unshift({field:"domain",op:"eq",value:domain});
  return {table,criteria:{term:fromRecords?q.term||"":"",filters}}
}
function compareFilters(c){
  if(!c.table)return "";
  const {term,filters}=c.criteria;
  const count=filters.length+(term?1:0);
  return `<details class="criteria-picker" name="compare-options"><summary>筛选实验与性质${count?" · "+count+" 项":""}</summary>
    <div class="criteria-panel"><label>关键词<input type="search" id="cmp-term" maxlength="512" value="${esc(term)}" placeholder="名称、编号或来源"></label>
      <div id="cmp-conditions">${filters.map(f=>conditionRow(c.table,f,"ws-cmp-remove")).join("")}</div>
      <div>${actions(btn("ws-cmp-add","添加条件","secondary","","plus"),btn("ws-cmp-apply","应用筛选","primary"),btn("ws-cmp-reset","清除条件","link"))}
        <small>应用到所有组，重新读取匹配记录。物质选择保留。</small></div></div></details>`
}
function openComparison(items){
  if(!items.length)return;
  const c=work.compare={...initialCriteria(),items,begin:0,size:4,loaded:new Map(),errors:new Map(),ticket:0,stopped:false};
  show(items.length===1?"Substance · 物质档案":"Compare substances · 比较物质",
    `<div data-workspace-confirm id="comparison-body"><div id="comparison-controls"></div>
     <div id="comparison-status" role="status"></div><div id="comparison-grid"></div></div>`,
    btn("ws-cmp-export","导出已读取的结果","secondary","","download")+btn("close","关闭"),true);
  modal.classList.add("compare");
  compareControls(c);
  return loadGroup(c)
}
function compareControls(c){
  const group=compareGroup(c),n=c.items.length;
  const selected=new Set(group.map(x=>x.id));
  $("#comparison-controls").innerHTML=`<div class="group-label">
    <div>${badge(sample()?"示例":"来源记录",sample()?"amber":"")} <b>${nfmt(n)}</b> 种物质　·　${c.custom?"自选组":`第 ${Math.floor(c.begin/c.size)+1} / ${Math.ceil(n/c.size)} 组`}</div>
    ${n<2?"":actions(`<label>每组<select id="cmp-size">${options([2,3,4,5,6].map(i=>[i,i+" 种"]),c.size)}</select></label>`,
      c.custom?btn("ws-cmp-page","按顺序分组","secondary",0):
        (c.begin?btn("ws-cmp-page","上一组","secondary",c.begin-c.size):"")+
        (c.begin+c.size<n?btn("ws-cmp-page","下一组","secondary",c.begin+c.size):""))}
    </div>
    <div class="comparison-options">${n>1?`<details class="group-picker" name="compare-options"><summary>选择比较对象</summary><div class="table-picker">
      ${c.items.map((v,i)=>`<label><input type="checkbox" name="compare-group" value="${i}" ${selected.has(v.id)?"checked":""}><span>${esc(v.name)}<small>${esc(v.key)} · ${esc(currentTable(v.table).title)}</small></span></label>`).join("")}
    </div>${btn("ws-cmp-chosen","比较当前勾选","secondary")}<small>　可自选 1 – 6 种</small></details>`:""}${compareFilters(c)}</div>`;
}
function lowFields(row){
  return Object.fromEntries(Object.entries(row||{}).map(([k,v])=>[k.toLowerCase(),v]))
}
const profileNames={toxicity:"毒性",properties:"理化性质",environment:"环境行为",bioactivity:"生物活性"};
function displayObservation(row){
  const {first,join,exposure,exposureText,support,review,present}=CatalogWorkbench.evidence;
  const property=first(row.property_name,row.endpoint,row.record_id);
  const number=first(row.value,row.value_text,row.result,row.activity_value);
  const context=join(first(row.provider,row.source_id),row.record_id,exposure(row).species,exposureText(row),support(row),
    present(row.review_status)||present(row.manual_review_status)?review(row):null);
  return `<details class="obs"><summary><span>${esc(profileNames[row.domain]||row.domain||"原始记录")} · ${esc(property)}</span>
    <b>${present(number)?esc([row.qualifier,number,row.unit].filter(present).join(" ")):"—"}</b>
    <small>${esc(context)}</small></summary>
    ${rowDetails(row)}</details>`
}
function comparePlaceholder(){
  return `<div class="reading-placeholder" role="status">
    <div><span aria-hidden="true"></span>正在读取档案…</div>
    ${[0,1,2].map(()=>'<div aria-hidden="true"><i></i><i></i><i></i></div>').join("")}</div>`
}
function drawComparison(c){
  if(!compareCurrent(c))return;
  const group=compareGroup(c),results=group.map(i=>c.loaded.get(i.id));
  const pending=group.filter(i=>!c.loaded.has(i.id)).length;
  const n=group.length-pending;
  const assessment=CatalogWorkbench.evidence.comparisonFields(results.flatMap(p=>p?.observations||[]));
  const button=$('[data-act="ws-cmp-export"]',modal);
  button.disabled=!c.loaded.size;
  $("#comparison-status").innerHTML=`<span>本组已读取 <b>${n} / ${group.length}</b>　·　共 ${nfmt(c.loaded.size)} 种</span>
    <progress value="${n}" max="${group.length}"></progress>
    ${c.busy?btn("ws-cmp-stop","停止读取","link"):pending?btn("ws-cmp-resume",c.stopped?"继续读取":"重试失败项","link"):""}
    ${btn("ws-cmp-focus",c.focus?"显示全部字段":"只看实验与性质","link")}
    ${group.length>1&&!c.focus?btn("ws-cmp-differences",c.differences?"还原相同字段":"只看差异字段","link"):""}
    <small>${n>1?esc(assessment.caution)+"。":""}保留来源单位。展开记录可查看原文和实验条件。</small>`;
  const header=group.map((v,i)=>{
    const d=lowFields(results[i]?.record);
    const name=d.preferred_name||d.name||d.name_zh||d.title||v.name;
    return `<th scope="col"><span>${esc(currentTable(v.table).title)}　/　${esc(v.key)}</span>
      <strong>${esc(name)}</strong></th>`
  }).join("");
  const line=(label,values,raw=false)=>`<tr><th scope="row">${esc(label)}</th>${values.map(v=>`<td>${v==null||v===""?"—":raw?v:esc(valueText(v))}</td>`).join("")}</tr>`;
  const keys=[["家族",p=>p.families.join("、")],["来源标识",p=>p.identifiers.map(a=>a.join(" ")).join("\n")],
    ["分子式",(p,d)=>d.formula||d.molecular_formula],["分子量",(p,d)=>d.molecular_weight??d.average_mass],
    ["精确质量",(p,d)=>d.exact_mass],["InChIKey",(p,d)=>d.inchikey||d.inchi_key],["SMILES",(p,d)=>d.smiles],
    ["物质说明",(p,d)=>d.note||d.formulation||d.description]];
  const values=keys.map(([label,read])=>{
    const cells=results.map(p=>p&&read(p,lowFields(p.record)));
    const distinct=new Set(cells.map(v=>v==null||v===""?null:valueText(v)));
    if(c.differences&&n===group.length&&group.length>1&&distinct.size<2)return "";
    return cells.some(v=>v!=null&&v!=="")?line(label,cells):""
  }).join("");
  const structures=results.map(p=>sourceStructure(p?.record));
  const drawings=structures.some(Boolean)?line("二维结构",structures.map((v,i)=>v?structureCell(i):"未收录"),true):"";
  const evidence=group.map((v,i)=>{
    const p=results[i],err=c.errors.get(v.id);
    if(!p)return err?detail(err):c.stopped?'<div class="paused-note">已停止，尚未读取</div>':comparePlaceholder();
    const empty=!p.source?p.link:c.criteria.term||c.criteria.filters.length?"没有符合筛选条件的关联记录":"未找到关联记录";
    return `<div class="obs-set">${p.observations.map(displayObservation).join("")||"<small>"+esc(empty)+"</small>"}
      ${p.more?btn("ws-cmp-more","继续读取记录","link",i,"plus"):""}</div>`
  });
  const info=results.map((p,i)=>p?`<small>${esc(p.link)}</small><details class="profile-raw"><summary>原始字段 · ${esc(p.revision.slice(0,12))}</summary>${rowDetails(p.record)}</details>
    ${p.cid?btn("ws-cmp-sdf","结构原件 · CID "+p.cid,"link",i,"download"):""}`:"");
  const target=$("#comparison-grid"),scroll=target.scrollTop,x=target.scrollLeft;
  const opened=new Set([...target.querySelectorAll("td details[open]")].map(d=>d.dataset.cell));
  target.innerHTML=`<table data-columns="${group.length}"><thead><tr><th>比较项目</th>${header}</tr></thead>
    <tbody>${c.focus?"":drawings+values+line("关联方式",info,true)}${line("实验与性质",evidence,true)}</tbody></table>`;
  target.querySelectorAll("td").forEach(cell=>cell.querySelectorAll("details").forEach((d,j)=>{
    d.dataset.cell=cell.parentElement.firstElementChild.textContent+"-"+cell.cellIndex+"-"+j;
    d.open=opened.has(d.dataset.cell)
  }));
  if(!c.focus)structures.forEach((v,i)=>{if(v)drawStructure($('[data-structure="'+i+'"]',target),v)});
  target.scrollTop=scroll;target.scrollLeft=x
}
async function loadGroup(c){
  if(!compareCurrent(c))return;
  stopReading(c);
  const ticket=++c.ticket;
  c.busy=true;c.stopped=false;c.errors.clear();
  drawComparison(c);
  for(const v of compareGroup(c)){
    if(c.loaded.has(v.id))continue;
    if(!compareCurrent(c)||ticket!==c.ticket)return;
    try{
      const data=await readData(c,"profile",{token:work.cat.token,table:v.table,key:v.key,criteria:c.criteria});
      if(!compareCurrent(c)||ticket!==c.ticket)return;
      c.loaded.set(v.id,data)
    }catch(e){
      if(!compareCurrent(c)||ticket!==c.ticket)return;
      c.errors.set(v.id,e)
    }
    drawComparison(c)
  }
  c.busy=false;drawComparison(c)
}
function saveComparison(c){
  const columns=["record_id","domain","property_name","endpoint","qualifier","value","value_text","unit","species","taxon_id",
    "life_stage","medium","temperature_c","ph","exposure_conditions","support_type","provider","source_id","reference","asset_path","source_row"];
  const rows=[["library","table","source","revision","key","name","identifiers","families","link","record_json",
    "observation_source","observation_revision","criteria",...columns,"observation_json","more","export_version","export_utc","export_scope","export_complete"]];
  const trace=[state.version,new Date().toISOString(),"comparison_loaded",c.loaded.size===c.items.length&&[...c.loaded.values()].every(p=>!p.more)];
  for(const v of c.items){
    const p=c.loaded.get(v.id);
    if(!p)continue;
    const t=currentTable(v.table);
    const fields=lowFields(p.record);
    const header=[sample()?"example":"library",t.name,t.source,p.revision,p.key,fields.preferred_name||fields.name||fields.title||v.name,JSON.stringify(p.identifiers),
      JSON.stringify(p.families),p.link,JSON.stringify(p.record),
      currentTable(p.source)?.source,p.source_revision,JSON.stringify(c.criteria)];
    for(const r of p.observations.length?p.observations:[null]){
      let extra={};
      if(r?.exposure_conditions){try{extra=JSON.parse(r.exposure_conditions)||{}}catch{}}
      rows.push([...header,...columns.map(k=>r?.[k]??extra[k]),r?JSON.stringify(r):"",p.more?"yes":"no",...trace])
    }
  }
  const cell=v=>{
    const s=String(v??"");
    return '"'+(typeof v!=="number"&&/^\s*[=+@-]|^[\t\r\n]/.test(s)?"'":"")+s.replaceAll('"','""')+'"'
  };
  file(new Blob(["\ufeff",rows.map(r=>r.map(cell).join(",")).join("\r\n"),"\r\n"],{type:"text/csv;charset=utf-8"}),
    (sample()?"示例-":"")+"comparison-"+c.loaded.size+".csv")
}
async function compareAction(a,id,b){
  if(a==="clear"){work.chosen.clear();refreshSelection();return}
  if(a==="open")return openComparison([...work.chosen.values()]);
  if(a==="single")return openComparison([chemicalRow(currentTable(work.query.table),work.selectedRow)]);
  if(a==="file"){
    const key=String(work.selectedRow[id]),args={table:work.query.table,key,token:work.cat.token};
    const data=await api("attachment",{args},true);
    file(data,key.replace(/[^\w.-]/g,"_")+(id==="protein_id"?".fasta":".kgml"));return
  }
  if(a==="link"){
    const q=work.links[Number(id)];
    modal.close();work.result=null;work.query=q;
    return showBrowse($("#browse-workspace"),q.table)
  }
  const c=work.compare;
  if(!compareCurrent(c))return;
  if(a==="differences"){
    c.differences=!c.differences;drawComparison(c);$('[data-act="ws-cmp-differences"]',modal)?.focus();return
  }
  if(a==="focus"){
    c.focus=!c.focus;
    $("#comparison-grid").scrollTop=0;drawComparison(c);return
  }
  if(a==="remove"){b.closest(".condition").remove();return}
  if(a==="add"){
    const target=$("#cmp-conditions");
    if(target.children.length>=12)throw new Error("最多可添加 12 项条件。");
    const field=c.table.columns.includes("property_name")?"property_name":c.table.columns[0];
    target.insertAdjacentHTML("beforeend",conditionRow(c.table,{field},"ws-cmp-remove"));
    $("input",target.lastElementChild).focus();return
  }
  if(a==="apply"||a==="reset"){
    const filters=a==="apply"?readConditions($("#cmp-conditions")):[];
    if(filters.some(f=>f.op!=="empty"&&!f.value.trim()))throw new Error("请填写筛选值或移除空白条件。");
    c.criteria={filters,term:a==="apply"?$("#cmp-term").value.trim():""};
    c.loaded.clear();c.focus=true;
    $("#issue").replaceChildren();$("#comparison-grid").replaceChildren();
    compareControls(c);return loadGroup(c)
  }
  if(a==="export")return saveComparison(c);
  if(a==="stop"){stopReading(c);c.stopped=true;c.busy=false;c.ticket++;drawComparison(c);return}
  if(a==="resume")return loadGroup(c);
  if(a==="more"||a==="sdf"){
    const v=compareGroup(c)[Number(id)],previous=c.loaded.get(v.id);
    if(a==="sdf"){
      const blob=await api("sdf",{args:{generation:active("pubchem").id,term:previous.cid}},true);
      file(blob,"PubChem-"+previous.cid+".sdf");return
    }
    const data=await api("profile",{args:{token:work.cat.token,table:v.table,key:v.key,criteria:c.criteria,offset:previous.observations.length,limit:24}});
    if(compareCurrent(c)&&previous===c.loaded.get(v.id)){
      c.loaded.set(v.id,{...data,observations:[...previous.observations,...data.observations]});
      drawComparison(c)
    }
    return
  }
  if(a==="chosen"){
    const selected=[...modal.querySelectorAll('input[name="compare-group"]:checked')].map(el=>c.items[Number(el.value)]);
    if(!selected.length||selected.length>6)throw new Error("请勾选 1 到 6 种物质。");
    c.custom=selected
  }else{
    c.custom=null;c.begin=Number(id)
  }
  $("#issue").replaceChildren();$("#comparison-grid").replaceChildren();
  compareControls(c);return loadGroup(c)
}
document.addEventListener("change",e=>{
  const el=e.target;
  if(el.id==="compare-page"||el.name==="compare-row")selectChemicals(el.id==="compare-page"?"all":el.value,el.checked);
  if(el.id==="cmp-size"){work.compare.size=Number(el.value);compareAction("page",0).catch(failure)}
});
