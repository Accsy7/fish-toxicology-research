"use strict";
function researchView(){return targetView("research","尚无资料目录","请接入已有资料或打开示例库。")}
function showResearch(panel){
  const w=work,c=w.cat,version=c.token;
  const memory=w.research??={};
  w.scopeFromReader=true;w.readerScope=null;
  panel.innerHTML='<div class="research-host"></div>';
  const activeVersion=()=>w===work&&w.cat.token===version&&panel.isConnected;
  function navigate(next){
    if(!activeVersion())return;
    if(next==="inventory"){w.copy=undefined;w.fileQuery=null;w.selection.clear()}
    go(next)
  }
  function graph(q){
    if(!activeVersion())return;
    w.returnToReader=true;
    graphHref(q)
  }
  function related(t,row,fallback){
    const links={
      sources:["observations","source_id"],taxa:["observations","taxon_id"],
      pathways:["pathway_members","pathway_id"],proteins:["pathway_members","protein_id"],
      genes:["pathway_members","gene_id"],endpoints:["observations","property_name"]
    };
    const [target,field]=links[t.name]||[];
    const options=c.tables.filter(v=>v.name===target&&v.component===t.component&&v.columns.includes(field)&&!v.derived);
    if(options.length!==1||row[field]==null)return fallback();
    const table=options[0],filters=[{field,op:"eq",value:String(row[field])}];
    if(t.name==="endpoints"&&row.domain&&table.columns.includes("domain"))
      filters.push({field:"domain",op:"eq",value:String(row.domain)});
    graph({table:table.id,filters})
  }
  const dispose=CatalogWorkbench.search(panel.firstElementChild,{
    tables:c.tables,memory,chosen:w.chosen,select:items=>{w.chosen=items},
    go:navigate,identity:chemicalRow,network:graph,related,structure:sourceStructure,draw:drawStructure,
    currentScope:q=>{w.readerScope=q},
    exportData:(q,scope,format)=>exportPlan(exportArgs(format,scope,q)).catch(failure),
    advanced:items=>openComparison(items).catch(failure),
    async read(action,args,signal){
      const owner={},abort=()=>stopReading(owner);
      if(!activeVersion()||signal.aborted)throw new DOMException("Closed","AbortError");
      signal.addEventListener("abort",abort,{once:true});
      try{
        const data=await readData(owner,action,{...args,token:version});
        if(!activeVersion()||signal.aborted)throw new DOMException("Closed","AbortError");
        return data
      }catch(e){
        if(e?.title)throw new Error([e.title,e.detail,e.action].filter(Boolean).join(" "));
        throw e
      }finally{signal.removeEventListener("abort",abort)}
    },
    async sdf(cid){
      try{
        const data=await api("sdf",{args:{generation:active("pubchem").id,term:cid}},true);
        if(activeVersion())file(data,"PubChem-"+cid+".sdf")
      }catch(e){if(activeVersion())failure(e)}
    },
    async attachment(t,id){
      try{
        const data=await api("attachment",{args:{token:version,table:t.id,key:String(id)}},true);
        if(activeVersion())file(data,String(id).replace(/[^\w.-]/g,"_")+(t.name==="proteins"?".fasta":".kgml"))
      }catch(e){if(activeVersion())failure(e)}
    }
  });
  w.disposeCatalog=()=>{delete w.disposeCatalog;dispose()}
}
