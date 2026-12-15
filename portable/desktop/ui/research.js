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
    if(target==="pathway_members"&&row[field]!=null){
      const same=c.tables.filter(v=>v.component===t.component&&v.source===t.source&&!v.derived);
      const pairs=same.filter(v=>v.name==="pathway_member_links"&&["pathway_id","entity_id","entity_type"].every(name=>v.columns.includes(name)));
      if(pairs.length===1){
        const filters=t.name==="pathways"?[{field,op:"eq",value:String(row[field])}]:
          [{field:"entity_id",op:"eq",value:String(row[field])},{field:"entity_type",op:"eq",value:t.name.slice(0,-1)}];
        return graph({table:pairs[0].id,filters})
      }
      const members=same.filter(v=>v.name==="pathway_source_members"&&v.columns.includes(field));
      if(members.length===1)return graph({table:members[0].id,filters:[{field,op:"eq",value:String(row[field])}]})
    }
    const options=c.tables.filter(v=>v.name===target&&v.component===t.component&&v.columns.includes(field)&&!v.derived);
    if(options.length!==1||row[field]==null)return fallback();
    const table=options[0],filters=[{field,op:"eq",value:String(row[field])}];
    if(t.name==="endpoints"&&row.domain&&table.columns.includes("domain"))
      filters.push({field:"domain",op:"eq",value:String(row.domain)});
    graph({table:table.id,filters})
  }
  const dispose=CatalogWorkbench.search(panel.firstElementChild,{
    tables:c.tables,components:c.components,software:state.version,example:c.example,memory,chosen:w.chosen,select:items=>{w.chosen=items},
    go:navigate,hasNames:!!active("names"),
    async lookupNames(term){
      if(!activeVersion()||!active("names"))return;
      selectedKind="names";queryResult=null;
      await go("queries");
      if(w!==work||view!=="queries"||selectedKind!=="names"||!$("#term"))return;
      $("#term").value=term;
      if(term)await search();else $("#term").focus()
    },
    scan:term=>{if(activeVersion())showScan(term).catch(failure)},
    identity:chemicalRow,network:graph,related,structure:sourceStructure,draw:drawStructure,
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
