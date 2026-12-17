"use strict";

// Both records are user-selected and untrusted. Show only fixed conclusions,
// validated counts and hash prefixes. Never send either file to the service.
function openReceiptComparison(){
  const digest=value=>typeof value==="string"&&/^[a-f0-9]{64}$/.test(value);
  const number=value=>Number.isSafeInteger(value)&&value>=0;
  const group=value=>typeof value==="string"&&/^[a-z][a-z0-9-]{0,63}$/.test(value);
  const version=v=>typeof v==="string"&&/^\d{1,5}\.\d{1,5}\.\d{1,5}(?:-rc\.\d{1,5})?$/.test(v);
  const fileOnly=c=>c==="archive"||c.startsWith("legacy-");
  const reads=new Map([
    ["base",["species"]],["names",["names"]],["personal",["personal"]],["pubchem",["pubchem","sdf"]],
    ["bioassay",["cid"]],["ecotox",["ecotox"]],["pathways",["reactome","goa"]]
  ]);
  function coverage(b){
    const kinds=new Set(b.checks.map(c=>c.kind));
    const active=new Set(b.components.map(c=>c.component));
    const inactive=new Set(b.inactive);
    const missing=[...reads.keys(),"documents"].filter(c=>!active.has(c));
    if(inactive.size!==b.inactive.length||inactive.size!==missing.length||missing.some(c=>!inactive.has(c)))return false;
    for(const check of b.checks){
      if(["personal","sdf","pdf","original"].includes(check.kind))continue;
      const required=check.kind==="species"?["xlsx","sql"]:["csv"];
      if(!number(check.rows)||!check.rows||!Array.isArray(check.formats)||check.formats.length!==required.length||
         !required.every(fmt=>check.formats.includes(fmt)))return false;
    }
    const declared=new Set(b.file_only);
    if(kinds.size!==b.checks.length||declared.size!==b.file_only.length)return false;
    for(const {component:key} of b.components){
      if(fileOnly(key)){
        if(!declared.delete(key))return false;
      }else if(key==="documents"){
        if(!kinds.delete("pdf")&&!kinds.delete("original"))return false;
      }else if(!reads.has(key)||!reads.get(key).every(kind=>kinds.delete(kind)))return false;
    }
    return kinds.size===0&&declared.size===0;
  }
  function valid(r,ticket){
    if(!r||r.scope!=="active_files"||!version(r.version)||
       !number(r.files)||!number(r.bytes)||
       !digest(r.inventory_sha256)||!Array.isArray(r.components)||r.components.length>128||
       !r.components.every(c=>group(c?.component)&&number(c.files)&&c.files>0&&number(c.missing)&&number(c.skipped))||
       new Set(r.components.map(c=>c.component)).size!==r.components.length||
       !r.components.length||!r.files||r.components.some(c=>c.files>r.files))return false;
    // Multiple components may use the same file. Count each path once in
    // the archive and once per referencing component in the inventory.
    const references=r.components.reduce((total,c)=>total+c.files,0);
    if(!number(references)||references<r.files)return false;
    if(ticket)return r.format==="FishToxicology.handoff"&&r.schema===1&&digest(r.archive_sha256)&&
      digest(r.versions_sha256)&&number(r.archive_bytes)&&r.archive_bytes>0&&r.files>0;
    const origin=r.backup_origin;
    if(origin!==undefined&&(!origin||!version(origin.version)||!digest(origin.versions_sha256)||
       !number(origin.archive_bytes)||origin.archive_bytes<1))return false;
    return r.schema===2&&(r.archive_sha256===null||digest(r.archive_sha256))&&
      typeof r.utc==="string"&&Number.isFinite(Date.parse(r.utc))&&
      ["verified_recovery","has_baseline","file_integrity","archive_matches","inventory_compared",
       "coverage_complete","handoff_checked","restarted"].every(k=>typeof r[k]==="boolean")&&
      ["additional","changed","file_only","inactive","checks","notes"].every(k=>Array.isArray(r[k]))&&
      r.checks.every(c=>group(c?.kind)&&typeof c.ok==="boolean");
  }
  const empty=list=>list.length===0;
  function compare(a,b){
    if(!b.has_baseline||!b.archive_sha256)return ["pending","没有恢复记录","请接收方在恢复后的资料库中重新核验。"];
    if(a.archive_sha256!==b.archive_sha256)return ["different","不是同一份备份","请确认两份 JSON 对应同一份整库 ZIP。"];
    if(b.backup_origin&&["version","versions_sha256","archive_bytes"].some(k=>a[k]!==b.backup_origin[k]))
      return ["different","原备份信息不同","请核对备份版本、归档大小和版本摘要，重新选择原交接清单。"];
    const components=new Map(b.components.map(c=>[c.component,c]));
    const same=a.components.length===components.size&&a.components.every(c=>
      ["files","missing","skipped"].every(k=>components.get(c.component)?.[k]===c[k]));
    if(!same||a.files!==b.files||a.bytes!==b.bytes||a.inventory_sha256!==b.inventory_sha256||
       !b.archive_matches||!empty(b.changed)||!empty(b.additional))
      return ["different","资料范围或内容不同","请核对接收方是否切换、增删或更新过资料，再重新核验。"];
    if(!b.inventory_compared||!b.file_integrity||!b.coverage_complete||a.components.some(c=>c.missing||c.skipped))
      return ["pending","文件核验未完成","请先核对缺项或跳过的文件。"];
    if(!b.restarted)return ["pending","接收方尚未重启核验","请接收方完全退出程序，重新打开后再核验当前库。"];
    if(!b.checks.length)return ["pending","仅完成文件核对","当前回执没有查询或原件回读记录。"];
    if(!b.verified_recovery||b.readback_ok!==true||!empty(b.notes)||b.checks.some(c=>!c.ok))
      return ["pending","接收方核验未通过","请查看接收方回执中的回读明细和待处理项。"];
    if(!coverage(b))return ["pending","回读范围不完整","请重新核验，确认每个可查询组件都有对应的回读记录。"];
    const method=b.handoff_checked?"恢复前已比对清单。":"恢复时仅使用摘要，本次已补比清单。";
    const only=b.file_only.length?"其中 "+nfmt(b.file_only.length)+" 个组件仅核对文件。":"";
    const note=b.backup_origin?"":"旧记录未包含原备份版本摘要。";
    return ["matched","清单与回执一致",nfmt(a.files)+" 份启用文件，"+nfmt(b.checks.length)+" 项回读通过。"+only+method+note];
  }

  const row=(id,title,label)=>'<li class="item"><div class="copy"><h3>'+title+
    '</h3><p class="muted" id="'+id+'-state">未选择</p></div>'+
    '<input type="file" id="'+id+'" accept=".json,application/json" hidden aria-label="'+title+'">'+
    btn("receipt-input",label,"secondary",id)+'</li>';
  show("核对接收回执",
    '<p>选择备份时保存的交接清单和接收方返回的核验回执。无需打开整库 ZIP。</p>'+
    '<ul class="list" id="handoff-pair">'+row("sent-ticket","交接清单","选择清单")+row("returned-proof","核验回执","选择回执")+'</ul>'+
    '<div id="comparison" role="status" aria-live="polite" aria-atomic="true"></div>'+
    '<details hidden class="receipt-origin"><summary>版本、核验时间和摘要</summary><div></div></details>'+
    '<p class="muted">只在本机比对两份记录，无法验证对方身份。请保留原件。</p>',
    btn("close","关闭","secondary"));
  const result=$("#comparison"),ticket=$("#sent-ticket"),proof=$("#returned-proof");
  const data=new Map(),requests=new Map(),origin=$(".receipt-origin",modal),facts=$("div",origin);
  function describe(a,b){
    const add=(text,cls="")=>{
      const p=document.createElement("p");
      p.textContent=text;p.className=cls;facts.append(p);
    };
    add("备份版本 "+a.version+"　·　接收版本 "+b.version);
    add("回执核验时间（本机时区） "+new Date(b.utc).toLocaleString());
    for(const [label,key] of [["归档","archive_sha256"],["组件与文件","inventory_sha256"]]){
      if(a[key]===b[key])add(label+" SHA-256　"+a[key],"path");
      else{
        add("交接清单 · "+label+" SHA-256　"+a[key],"path");
        add("核验回执 · "+label+" SHA-256　"+(b[key]||"无记录"),"path");
      }
    }
    if(b.backup_origin){
      const src=b.backup_origin;
      add("原备份版本 "+src.version+"　·　"+nfmt(src.archive_bytes)+" 字节");
      add("原版本清单 SHA-256　"+src.versions_sha256,"path");
    }
    origin.hidden=false;
  }
  function render(kind="",title="",detail=""){
    result.dataset.outcome=kind;
    result.replaceChildren();
    origin.hidden=true;origin.open=false;facts.replaceChildren();
    if(!title)return;
    const h=document.createElement("h3"),p=document.createElement("p");
    h.textContent=title;p.textContent=detail;result.append(h,p);
  }
  function clear(){
    data.clear();requests.clear();
    ticket.value=proof.value="";
    for(const input of [ticket,proof]){
      if(input.isConnected)$("#"+input.id+"-state").textContent="未选择";
    }
    render();
  }
  modal.addEventListener("close",clear,{once:true});
  for(const input of [ticket,proof])input.addEventListener("change",async()=>{
    const file=input.files[0],state=$("#"+input.id+"-state"),key={};
    input.value="";
    requests.set(input,key);data.delete(input);render();
    state.textContent=file?"正在读取…":"未选择";
    if(!file)return;
    try{
      if(file.size<2||file.size>65536)throw new Error();
      const record=JSON.parse(await file.text());
      if(requests.get(input)!==key||!modal.open||!input.isConnected)return;
      if(!valid(record,input===ticket))throw new Error();
      data.set(input,record);
      const hash=document.createElement("span"),count=document.createElement("span");
      hash.textContent=record.archive_sha256?record.archive_sha256.slice(0,12)+"…":"无备份摘要";
      count.textContent=nfmt(record.files)+" 份文件";state.replaceChildren(hash,count);
      if(data.size===2){
        const a=data.get(ticket),b=data.get(proof);
        render(...compare(a,b));describe(a,b);
      }
    }catch{
      if(requests.get(input)!==key||!modal.open||!input.isConnected)return;
      data.delete(input);
      state.textContent="请重新选择";
      render("invalid",input===ticket?"无法读取交接清单":"无法读取核验回执",
        "请从对应任务重新保存 JSON，文件应不超过 64 KiB。");
    }
  });
}
