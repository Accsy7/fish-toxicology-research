/* Bounded readback of this installation's exports. No external requests. */
async function fishReadBytes(stream, limit) {
  const reader=stream.getReader(), chunks=[];
  let size=0;
  try {
    for (;;) {
      const {done,value}=await reader.read();
      if(done)break;
      size+=value.length;
      if(size>limit)throw Error('回读内容超过范围');
      chunks.push(value);
    }
  } finally {await reader.cancel().catch(()=>{});}
  const result=new Uint8Array(size);
  let pos=0;
  for(const part of chunks){result.set(part,pos);pos+=part.length}
  return result;
}

async function fishExportBytes(path) {
  const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),90000);
  try {
    const response=await fetch(path,{cache:'no-store',credentials:'same-origin',
      signal:controller.signal,redirect:'error'});
    if(!response.ok||!response.body)throw Error('请求未完成');
    return await fishReadBytes(response.body,8*1024*1024);
  } finally {clearTimeout(timer)}
}

// The bundled writer produces a small, unencrypted worksheet of inline strings.
// Read the central directory, never extract a path or execute spreadsheet formulas.
async function fishWorksheet(data) {
  const view=new DataView(data.buffer,data.byteOffset,data.length);
  const u32=i=>view.getUint32(i,true), u16=i=>view.getUint16(i,true);
  const end=data.length-22;
  if(end<0||u32(end)!==0x06054b50||u16(end+20)!==0||u16(end+10)>128)throw Error('工作簿格式不符');
  let offset=u32(end+16);
  for(let idx=0;idx<u16(end+10);idx++){
    if(u32(offset)!==0x02014b50)throw Error('工作簿目录不完整');
    const size=u32(offset+20), length=u32(offset+24), method=u16(offset+10);
    const nameLen=u16(offset+28), header=u32(offset+42);
    const name=new TextDecoder().decode(data.subarray(offset+46,offset+46+nameLen));
    offset+=46+nameLen+u16(offset+30)+u16(offset+32);
    if(name!=='xl/worksheets/sheet1.xml')continue;
    if(u32(header)!==0x04034b50||length>4*1024*1024||![0,8].includes(method))break;
    const start=header+30+u16(header+26)+u16(header+28);
    if(start+size>end)break;
    let content=data.subarray(start,start+size);
    if(method===8){
      const stream=new Blob([content]).stream().pipeThrough(new DecompressionStream('deflate-raw'));
      content=await fishReadBytes(stream,length);
    }
    if(content.length!==length)break;
    const doc=new DOMParser().parseFromString(new TextDecoder().decode(content),'application/xml');
    if(doc.querySelector('parsererror'))break;
    return Array.from(doc.getElementsByTagNameNS('*','t'),node=>node.textContent);
  }
  throw Error('无法读取结果工作表');
}

async function fishReadback(ready) {
  const species='Oryzias melastigma', common='/api/workspace/';
  const filter='kind=species&term='+encodeURIComponent(species);
  const synonym='/api/synonyms/v1/', query='?term=Norfloxacin&limit=100';
  const read=async path=>new TextDecoder().decode(await fishExportBytes(path));
  const results={species:'unavailable',xlsx:'skipped',sql:'skipped',synonyms:'unavailable',csv:'unavailable'};
  let found;
  if(!ready.base)results.species='skipped';
  else try {
    const page=JSON.parse(await read(common+'search?'+filter+'&limit=5'));
    found=page.matches.find(row=>row.scientific_name===species&&row.taxon_id!=null);
    results.species=found?'pass':'mismatch';
  } catch {}
  if(found) {
    const match=row=>row.scientific_name===species&&row.taxon_id===found.taxon_id;
    try {
      const cells=await fishWorksheet(await fishExportBytes(common+'export.xlsx?'+filter+'&take=5'));
      results.xlsx=cells.some(cell=>{try{return match(JSON.parse(cell))}catch{return false}})?'pass':'mismatch';
    } catch {results.xlsx='unavailable'}
    try {
      const sql=await read(common+'export.sql?'+filter+'&take=5');
      const same=sql.trimEnd().endsWith('COMMIT;')&&sql.split(/\r?\n/).some(line=>{
        const m=/^INSERT INTO catalog_records VALUES \('species','(.*)'\);$/.exec(line);
        return m&&match(JSON.parse(m[1].replace(/''/g,"'")));
      });
      results.sql=same?'pass':'mismatch';
    } catch {results.sql='unavailable'}
  }
  if(!ready.synonyms){
    results.synonyms=results.csv='skipped';
    return results;
  }
  try {
    const page=JSON.parse(await read(synonym+'query'+query));
    results.synonyms=page.matches.some(row=>String(row.cid)==='4539'&&
      String(row.synonym).toLowerCase()==='norfloxacin')?'pass':'mismatch';
  } catch {}
  try {
    const csv=await read(synonym+'lookup.csv'+query);
    results.csv=/^cid,synonym,lookup_key,/.test(csv)&&/^4539,norfloxacin,norfloxacin,/im.test(csv)?'pass':'mismatch';
  } catch {}
  return results;
}

function fishSummary(job, checks) {
  // Serialize only enumerated statuses and counts. Paths, errors and labels stay local.
  const groups={};
  for(const row of job.result?.groups||[]){
    if(!['base','sources','inputs','binding'].includes(row.group))continue;
    const counts={};
    for(const key of ['verified','blocked','failed','optional','excluded']){
      const value=row.counts?.[key];
      if(Number.isSafeInteger(value)&&value>=0)counts[key]=value;
    }
    groups[row.group]=counts;
  }
  const readback={};
  for(const key of ['species','xlsx','sql','synonyms','csv']){
    const value=checks?.[key];
    readback[key]=['pass','mismatch','unavailable','skipped'].includes(value)?value:'not_run';
  }
  const components={};
  for(const key of ['base','synonyms','pathways','pubchem','bioassay','ecotox']){
    const state=job.result?.component_status?.[key];
    components[key]=['verified','blocked','failed'].includes(state)?state:'not_checked';
  }
  return {schema:'fish-repair-summary-v1',version:'20261214.21',groups,components,readback,
    restart_requested:job.result?.restart_required===true,whole_library_accepted:false};
}

function fishSaveSummary(job,checks) {
  const blob=new Blob([JSON.stringify(fishSummary(job,checks),null,2)],{type:'application/json'});
  const link=document.createElement('a');
  link.href=URL.createObjectURL(blob);
  link.download='FishToxicology-check.json';
  document.body.appendChild(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(link.href),10000);
}

function FishReadbackPanel({job,defaults}) {
  const h=LTh, [busy,setBusy]=v.useState(false), [checks,setChecks]=v.useState(null);
  const labels={species:'物种查询',xlsx:'Excel',sql:'SQL',synonyms:'同义词查询',csv:'CSV'};
  const statuses={pass:'一致',mismatch:'记录不匹配',unavailable:'未能读取',skipped:'未执行'};
  const normalize=value=>String(value||'').replace(/\\/g,'/').replace(/\/+$/,'').toLowerCase();
  const target=normalize(job.intent?.target?.effective_path);
  const status=job.result?.component_status||{};
  // The base reader changes at boot, while a newly installed synonym index is live.
  // A successful request to the old library cannot verify the new selection.
  const ready={
    base:!!target&&status.base==='verified'&&!!defaults.discovery?.base_id&&
         normalize(defaults.discovery?.directory)===target,
    synonyms:!!target&&status.synonyms==='verified'&&defaults.current_synonyms_installed===true&&
             normalize(defaults.synonyms_directory)===target
  };
  const run=async()=>{
    setBusy(true);setChecks(null);
    try{setChecks(await fishReadback(ready))}finally{setBusy(false)}
  };
  return h('section',{className:'wl-checks','aria-label':'查询和导出核对'},
    h('p',{},'核对海水青鳉记录和 Norfloxacin 名称记录。只读取本机结果，不上传资料。'),
    !ready.base&&h('small',{},status.base==='verified'?'请先完全退出并重启软件，接入本次选定的基础库后再核对物种和导出。':'基础库未通过检查，本次跳过物种及 Excel、SQL 核对。'),
    !ready.synonyms&&h('small',{},'本次资料库的同义词索引尚未接入，跳过同义词和 CSV 核对。'),
    h('div',{className:'wl-repair-actions'},
      h('button',{type:'button',disabled:busy||(!ready.base&&!ready.synonyms),onClick:run},busy?'正在回读…':'核对查询和导出'),
      h('button',{type:'button',disabled:busy,onClick:()=>fishSaveSummary(job,checks)},'保存检查摘要')),
    checks&&h('dl',{'aria-live':'polite'},Object.entries(checks).map(([key,value])=>
      h('div',{key,'data-result':value},h('dt',{},labels[key]),h('dd',{},statuses[value])))),
    h('small',{},'摘要仅含版本、状态和数量。核对结果仅覆盖上述示例。'));
}
