"use strict";
// Keep a request ID for reads, so stopping a search also interrupts the driver.
function stopReading(owner){
  const request=owner?.reading;
  if(!request)return;
  delete owner.reading;
  api("stop-read",request).catch(()=>{})
}
async function readData(owner,action,args,file=false){
  stopReading(owner);
  const request=owner.reading={read_id:crypto.randomUUID(),library:state.library};
  try{return await api(action,{...request,args},file)}
  finally{if(owner.reading===request)delete owner.reading}
}
const sourceTopics=[
  ["chemicals","物质"],["taxa","物种"],["toxicity","毒性"],["properties","理化性质"],["environment","环境行为"],
  ["bioactivity","生物活性"],["pathways","通路"],["genes","基因"],["proteins","蛋白质"],["sources","参考资料"]
];
function topics(t){
  const links=sourceTopics.map(([key,title])=>{
    const table=work.cat.tables.find(row=>row.domain===key||row.name===key);
    if(!table)return "";
    return `<button class="link" type="button" data-act="ws-topic" data-id="${esc(table.id)}" ${table.id===t.id?'aria-current="page"':""}>${title}</button>`
  }).join("");
  return links?`<nav class="source-topics" aria-label="常用资料目录">${links}</nav>`:""
}
function tableCell(field,v){
  const value=valueText(v);
  if(field==="domain"&&domains[value])return `<span class="domain-cell"><i class="swatch ${esc(value)}"></i>${esc(domains[value])}</span>`;
  if(field==="support_type")return esc(CatalogWorkbench.evidence.support({support_type:v}));
  if(field==="review_status")return esc(CatalogWorkbench.evidence.review({review_status:v}));
  if(field==="scientific_name"&&v)return `<i>${esc(value.slice(0,100))}</i>`;
  if(field==="exposure_conditions"&&v){
    const text=CatalogWorkbench.evidence.exposureText({exposure_conditions:v});
    if(text)return esc(text.length>100?text.slice(0,100)+"…":text);
  }
  return esc(value.length>100?value.slice(0,100)+"…":value)
}
function scanCurrent(scan){
  return modal.open&&$("#scan-list")&&scan===work.scan
}
function drawScan(scan){
  if(!scanCurrent(scan))return;
  const complete=scan.i===scan.tables.length;
  const matches=scan.matches;
  $("#scan-summary").innerHTML=`<div><strong>${nfmt(matches.length)} 张表匹配</strong>
    <small>已查 ${nfmt(scan.i)} / ${nfmt(scan.tables.length)}　${scan.errors.length?"· "+nfmt(scan.errors.length)+" 项读取失败":""}</small></div>
    ${!complete?(scan.stopped?btn("ws-scan-resume","继续检索","secondary"):btn("ws-scan-stop","停止检索","secondary")):""}
    <progress value="${scan.i}" max="${scan.tables.length}"></progress>`;
  $("#scan-current").textContent=complete?(matches.length?"检索结束，可进入匹配的资料表查看全部结果。":"检索结束，已读取的表中未找到匹配。"):
    scan.stopped?"已停止，保留已读取的结果。":"正在检索 "+tableName(scan.tables[scan.i])+"…";
  $("#scan-details").innerHTML=scan.errors.length?`<details><summary>查看读取失败项</summary>${scan.errors.map(({t,err})=>`<h3>${esc(t.title)}</h3>${detail(err)}`).join("")}</details>`:"";
  $("#scan-empty").innerHTML=scan.misses.length?`<details><summary>${nfmt(scan.misses.length)} 张表未找到匹配</summary><p>${esc(scan.misses.join("、"))}</p></details>`:""
}
function scanRow(t,data){
  const excerpts=data.rows.map(row=>{
    const values=Object.values(row).filter(v=>v!=null&&typeof v!=="object"&&String(v).length>0);
    const hit=values.find(v=>String(v).toLowerCase().includes(work.scan.term.toLowerCase()));
    const title=row.preferred_name||row.name||row.synonym||row.scientific_name||row.title||row.record_id||row.symbol||values[0];
    const text=[...new Set([title,hit].filter(Boolean))].map(v=>String(v).slice(0,160)).join("　·　");
    return `<li>${esc(text)}</li>`
  }).join("");
  return `<section class="scan-row"><div><h3>${esc(tableName(t))}</h3><small>${esc(labels[t.component]||t.component)} · ${esc(t.name)}</small></div>
    <ul>${excerpts}</ul>${btn("ws-scan-show",data.more?"全部匹配":"查看结果","link",t.id,"right")}</section>`
}
async function runScan(scan){
  scan.stopped=false;
  const ticket=++scan.ticket;
  drawScan(scan);
  while(scan.i<scan.tables.length&&scanCurrent(scan)&&scan.ticket===ticket){
    const t=scan.tables[scan.i];
    try{
      const data=await readData(scan,"browse",{table:t.id,token:work.cat.token,term:scan.term,limit:3});
      if(!scanCurrent(scan)||scan.ticket!==ticket)return;
      if(data.rows.length){
        scan.matches.push({t,data});
        $("#scan-list").insertAdjacentHTML("beforeend",scanRow(t,data))
      }else scan.misses.push(tableName(t))
    }catch(err){
      if(!scanCurrent(scan)||scan.ticket!==ticket)return;
      scan.errors.push({t,err})
    }
    scan.i++;drawScan(scan)
  }
}
async function showScan(value){
  const term=(value??$("#browse-term").value).trim();
  if(!term)throw new Error("请先输入要跨表查找的名称或标识。");
  const tables=work.cat.tables.filter(t=>!t.derived&&t.name!=="molecule_locators");
  if(!tables.length)throw new Error("当前资料库没有可检索的来源表。");
  const rank=name=>["chemicals","taxa","synonyms","genes","proteins","pathways","sources","observations"].indexOf(name);
  tables.sort((a,b)=>(rank(a.name)<0?100:rank(a.name))-(rank(b.name)<0?100:rank(b.name)));
  const key=work.query?.table;
  const pos=tables.findIndex(t=>t.id===key);
  if(pos>0)tables.unshift(tables.splice(pos,1)[0]);
  if(work.scan?.term!==term)work.scan={term,tables,matches:[],errors:[],misses:[],i:0,ticket:0};
  const scan=work.scan;
  show("Search all · 跨表检索",`<div data-workspace-confirm><p>检索「${esc(term)}」　·　按名称、标识和各表的主要文字字段查找。每张表先显示 3 条。仅沿用关键词，不附加目录或单表的筛选条件。</p>
    <div id="scan-summary"></div><div id="scan-current" role="status"></div>
    <div id="scan-list">${scan.matches.map(({t,data})=>scanRow(t,data)).join("")}</div>
    <div id="scan-details"></div><div id="scan-empty"></div></div>`,btn("close","关闭"),true);
  modal.classList.add("global-search");
  return runScan(scan)
}
async function scanAction(a,id){
  if(a==="topic"){
    work.result=null;
    return showBrowse($("#browse-workspace"),id)
  }
  if(a==="scan")return showScan();
  const scan=work.scan;
  if(a==="scan-stop"){
    scan.stopped=true;scan.ticket++;stopReading(scan);drawScan(scan);return
  }
  if(a==="scan-resume")return runScan(scan);
  if(a==="scan-show"){
    scan.ticket++;stopReading(scan);modal.close();
    work.result=null;
    work.query={table:id,token:work.cat.token,term:scan.term,limit:work.page,offset:0,filters:[]};
    if(view!=="browse")return go("browse");
    return showBrowse($("#browse-workspace"),id)
  }
}
document.addEventListener("close",e=>{
  if(e.target!==modal||modal.open)return;
  for(const obj of [work.scan,work.compare]){
    if(obj){obj.ticket++;stopReading(obj)}
  }
},true);
