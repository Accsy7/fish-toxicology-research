"use strict";
async function showPapers(panel){
  if(sample()){
    panel.innerHTML=empty("book","示例库不保存个人文档","切换到个人资料库后可导入、阅读和备份个人文档。",false)+
      actions(btn("switch","切换资料库","primary","","library"));
    return
  }
  const current=active("personal"),legacy=active("documents"),model=state.semantic;
  panel.innerHTML=`<div class="section paper-head"><div><h2>Personal documents <small>个人文档</small></h2>
    <p>${current?esc(current.label)+" · 检索文件名和已提取的文字，扫描页未做 OCR。":"原件与提取的文字分开保存。关键词检索无需模型。"}</p></div>
    ${actions(btn("ws-import-papers","导入文档","primary","","plus"),current?btn("ws-download","备份","secondary","documents","download"):"",
      btn("ws-restore-papers","恢复备份","secondary","","versions"))}</div>
    ${current?`<form id="papers-form" class="query-tools">
      <div class="query-line papers-line"><label>检索方式<select id="paper-mode">${options([["text","关键词"],...(model?[["semantic","本机语义 · 前 25 条"]]:[])],work.paperArgs?.semantic?"semantic":"text")}</select></label>
      <label>文件名或原文<input id="paper-term" type="search" maxlength="512" autocomplete="off" value="${esc(work.paperArgs?.term||"")}" placeholder="在已提取的文字中搜索"></label>
      <button type="submit" class="primary">${icon("queries")}检索</button>${btn("ws-semantic","模型设置","secondary","","settings")}</div>
      <p class="footnote" id="model-consent" hidden>语义查询会把检索词发送给你配置的本机模型。相似度只用于定位原文。</p></form>`:""}
    <div id="papers-list">${current?staging():`<div class="paper-intro"><div>${icon("book")}<h3>可导入 PDF、TXT、MD、CSV、TSV 和 XLSX</h3></div>
      <p>每份最多 32 MiB。按 PDF 页码、原文行号或工作表位置查看文字。扫描件不执行 OCR。</p></div>`}</div>
    ${legacy?`<div class="inset">${section("已核验的旧版文献",legacy.label,actions(btn("ws-index","提取原文","secondary","","book"),btn("ws-legacy","原件清单","link")))}
    <p>旧版 PDF、HTML 和 XML 的原件继续保留。提取文字后可与个人文档一起检索。</p></div>`:""}`;
  if(current){
    $("#paper-mode").onchange=()=>{$("#model-consent").hidden=$("#paper-mode").value!=="semantic"};
    $("#paper-mode").onchange();
    if(work.paperResult&&work.paperArgs?.generation===current.id)paperResults(work.paperResult);
    else await searchPapers()
  }
}
async function searchPapers(offset=0){
  const w=work,dst=$("#papers-list");
  if(!dst)return;
  const term=$("#paper-term").value.trim(),semantic=$("#paper-mode").value==="semantic";
  if(semantic&&!term)throw new Error("请先输入语义检索词。");
  const args={generation:active("personal").id,term,offset,semantic,
    ...(semantic?{port:state.semantic.port,model:state.semantic.model,local_consent:true}:{})};
  const ticket=dst.dataset.ticket=crypto.randomUUID();
  dst.innerHTML=staging("正在查找原文…");
  try{
    const r=await api("papers",{args});
    if(work!==w||!dst.isConnected||ticket!==dst.dataset.ticket)return;
    w.paperArgs=args;w.paperResult=r;paperResults(r)
  }catch(e){if(dst.isConnected&&ticket===dst.dataset.ticket)dst.innerHTML=detail(e)}
}
function paperResults(r){
  const list=r.rows.map((row,i)=>{
    const name=row.title,key=row.document_id;
    const description=row.location?row.location+"　·　"+(row.similarity!=null?"相似度 "+row.similarity+"　·　":""):row.passages?nfmt(row.passages)+" 个片段　·　":"未提取到文字　·　";
    let text="";
    if(row.text){
      const pos=Math.max(0,row.text.toLowerCase().indexOf(r.term.toLowerCase())-55);
      text=`<p class="passage-excerpt">${pos?"…":""}${esc(row.text.slice(pos,pos+190))}${row.text.length>pos+190?"…":""}</p>`
    }
    return `<li class="item"><span class="format">${esc(row.format.toUpperCase())}</span>
      <div class="copy">${btn("ws-paper-hit",name,"link",i)}
        <small>${esc(description)}${bytes(row.bytes)}</small>${text}</div>
      ${actions(btn("ws-original","另存副本","link",key,"download"))}</li>`
  }).join("");
  $("#papers-list").innerHTML=r.rows.length?`<ul class="paper-list">${list}</ul>
    <div class="result-foot">${paginator(r.offset,25,r.more,"ws-papers-page")}</div>`:
    empty("queries","未找到匹配的原文","未收录的资料、扫描页或未提取的表格和脚注也可能导致没有结果。",false)
}
function paperImport(restore){
  const picker=restore?pathField("paper-path","文档备份","请选择文档备份 ZIP","restore"):
    `<label class="pathfield">文档路径<span><textarea rows="3" id="paper-path" placeholder="浏览选择，或每行粘贴一个文件路径"></textarea>${btn("pick","浏览","secondary","paper-path:papers","library")}</span></label>`;
  show(restore?"恢复个人文档备份":"导入个人文档",`<p>${restore?"接受新版和 .21 版个人文档备份 ZIP。先核验全部成员，再从原件重建文字索引。旧模型、向量和外部路径不导入。":"支持 PDF、TXT、MD、CSV、TSV 和 XLSX。单文件最多 32 MiB，每批最多 64 份。扫描页仅保留原件，工作簿保留公式与已有缓存值，不重新计算。"}</p>
    ${picker}<p>按原件摘要去重，保存到当前个人资料库。已有版本保留。新增文档后，语义索引需按需重建。</p>`,
    btn("close","取消")+btn(restore?"ws-confirm-restore":"ws-confirm-import",restore?"核对并恢复":"导入并提取","primary"))
}
async function reader(id,offset=0,highlight=null){
  const w=work,args={id,offset,generation:active("personal").id};
  const info=await api("reader",{args});
  if(w!==work)return;
  work.reader={...info,highlight};
  const rows=info.rows.map(row=>`<article ${row.ordinal===highlight?'class="match"':""}><small>${row.ordinal===highlight?"检索命中　·　":""}<span>${esc(row.location)}</span></small><p>${esc(row.text)}</p></article>`).join("");
  show(info.title,`<div class="paper-info"><span>${esc(info.format.toUpperCase())}　·　${bytes(info.size)}　·　${nfmt(info.total)} 个片段</span>
    <span title="${esc(id)}">SHA-256　${esc(id.slice(0,12))}…</span></div>
    <div class="paper-reader">${rows||'<p>未提取到可检索文字。扫描页不执行 OCR，请另存副本后查看原件。</p>'}</div>`,
    paginator(info.offset,20,info.offset+20<info.total,"ws-read-page",info.total)+btn("ws-original","另存副本","secondary",id,"download")+btn("close","关闭"),true);
  $(".d-body",modal).scrollTop=0;
  $(".match",modal)?.scrollIntoView({block:"center"})
}
async function personalAction(a,id){
  if(a==="import-papers"||a==="restore-papers")return paperImport(a==="restore-papers");
  if(a==="confirm-restore"||a==="confirm-import"){
    const paths=$("#paper-path").value.split(/\r?\n/).map(x=>x.trim().replace(/^"(.*)"$/,"$1")).filter(Boolean);
    if(!paths.length)throw new Error("请先选择文件。");
    if(a==="confirm-restore")return task("personal_restore",{path:paths[0]});
    return task("personal_import",{paths})
  }
  if(a==="index"){
    show("提取旧版文献原文","<p>核对原件并提取文字到个人文档。PDF 保留页码，HTML 与 XML 仅提取文本。此操作不会联网。原件相同的文档不会重复登记。</p>",
      btn("close","取消")+btn("ws-index-go","开始提取","primary",active("documents").id));return
  }
  if(a==="index-go")return task("personal_index",{generation:id});
  if(a==="legacy"){
    show("旧版文献原件",`<p>下载原件供本机核对，请勿公开分发。网页原件会以纯文本附件保存。</p><ul class="picker">
      ${state.documents.map(d=>`<li><span>${esc(d.name)}<small>${esc(d.kind.toUpperCase())}</small></span>${btn("ws-old-original","另存副本","secondary",d.id,"download")}</li>`).join("")}</ul>`,btn("close","关闭"),true);return
  }
  if(a==="original"||a==="old-original"){
    const legacy=a==="old-original";
    const doc=legacy?state.documents.find(d=>d.id===id):work.reader?.id===id?work.reader:work.paperResult?.rows.find(r=>r.document_id===id);
    const generation=active(legacy?"documents":"personal").id;
    const raw=await api("original",{args:{id,legacy,generation}},true);
    let name=(doc?.name||doc?.title||"original").replace(/[\\/:*?"<>|\u0000-\u001f]/g,"_");
    if(!/\.(pdf|txt|csv|tsv|md|xlsx)$/i.test(name))name+=".txt";
    file(raw,name);return
  }
  if(a==="papers-page"){
    if(work.paperArgs.term!==$("#paper-term").value.trim()||work.paperArgs.semantic!==($("#paper-mode").value==="semantic"))return searchPapers();
    return searchPapers(Number(id))
  }
  if(a==="paper-hit"){
    const r=work.paperResult.rows[Number(id)];
    return reader(r.document_id,Math.floor(((r.ordinal||1)-1)/20)*20,r.ordinal)
  }
  if(a==="read")return reader(id);
  if(a==="read-page")return reader(work.reader.id,Number(id),work.reader.highlight);
  if(a==="semantic"){
    const config=state.semantic;
    show("本机语义索引",`<p>仅连接本机 127.0.0.1 的 /v1/embeddings 接口。软件不附带模型，不会自动下载。请确认所选服务可信，并已配置为离线运行。</p>
      <label>模型名<input id="model-name" maxlength="160" placeholder="本机服务中的模型名称" value="${esc(config?.model||"")}"></label>
      <label>端口<input type="number" id="model-port" min="1024" max="65535" value="${esc(config?.port||8778)}"></label>
      <label class="check"><input id="consent" type="checkbox">我同意将个人文档片段发送给此本机服务建立索引。</label>
      <p>更换模型或增加文档后需要重新建立索引，旧版本继续保留。关键词检索不受影响。</p>`,
      btn("close","取消")+btn("ws-model-go","建立索引","primary",active("personal").id));return
  }
  if(a==="model-go"){
    const model=$("#model-name").value.trim();
    if(!model||!$("#model-port").reportValidity()||!$("#consent").checked)throw new Error("请填写可信本机模型并确认文字处理范围。");
    return task("personal_embed",{generation:id,port:Number($("#model-port").value),model,local_consent:true})
  }
  throw new Error("当前操作不可用，请刷新后再试。")
}

// Historic notes stay in this dialog, separate from the active catalogue.
function openHistoricNotes(data){
  const kinds={study:"研究记录",gap:"待补证据",mechanism:"机制记录"};
  const fields={evidence_kind:"证据类型",conditions:"适用条件",source:"出处",locator:"原文位置",
    reviewed_access:"查阅范围",subject:"主体",predicate:"关系",object:"对象",direction:"方向"};
  show("项目研究笔记 · 历史资料",`<p>${esc(data.version)}　·　${nfmt(data.items.length)} 条　·　只读查阅，结论请以当前课题复核为准。</p>
    <details class="notes-scope"><summary>收录范围与署名</summary><p>${esc(data.scope)}</p><p>${esc(data.credits)}</p></details>
    <div class="notes-bar"><label>类别<select id="notes-kind">${options([["","全部类型"],...Object.entries(kinds)],"")}</select></label>
    <label>检索<input id="notes-term" type="search" maxlength="400" placeholder="标题、条件、出处或正文" autocomplete="off"></label></div>
    <div id="notes-results"></div>`,btn("close","关闭"),true);
  const panel=$("#notes-results"),kind=$("#notes-kind"),term=$("#notes-term");
  function draw(offset=0){
    const query=term.value.trim().toLowerCase();
    const found=data.items.filter(row=>(!kind.value||kind.value===row.kind)&&
      (!query||Object.values(row).some(v=>String(v).toLowerCase().includes(query))));
    panel.innerHTML=`<div class="notes-nav"><span>${found.length?nfmt(offset+1)+" – "+nfmt(Math.min(offset+20,found.length))+" / ":""}${nfmt(found.length)} 条</span>
      <div class="actions">${offset?'<button type="button" class="link" id="notes-prev">上一页</button>':""}
      ${offset+20<found.length?'<button type="button" class="link" id="notes-next">下一页</button>':""}</div></div>
      ${found.slice(offset,offset+20).map(row=>`<details class="historic-note"><summary>${badge(kinds[row.kind])}　${esc(row.title||row.id)}</summary>
        <p>${esc(row.note)}</p><dl class="record-fields">${Object.entries(fields).filter(([k])=>row[k]).map(([k,title])=>`<dt>${title}</dt><dd>${esc(row[k])}</dd>`).join("")}</dl></details>`).join("")}`;
    if($("#notes-prev"))$("#notes-prev").onclick=()=>draw(offset-20);
    if($("#notes-next"))$("#notes-next").onclick=()=>draw(offset+20)
  }
  term.oninput=kind.onchange=()=>draw();draw()
}
