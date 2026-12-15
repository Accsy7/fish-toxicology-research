// Carry only source identifiers and versions, never local paths or session tokens.
export function provenance(ctx,scope,query={},complete=true){
  const ids=[...new Set([query.table,...(query.tables||[])].filter(Boolean))];
  const sources=ids.map(id=>{
    const table=ctx.tables?.find(t=>t.id===id);
    return {id,component:table?.component,table:table?.name,file:table?.source,
      revision:ctx.components?.find(c=>c.key===table?.component)?.revision}
  });
  return {software:ctx.software,example:!!ctx.example,exported_utc:new Date().toISOString(),scope,complete,sources,query}
}
export function provenanceFields(meta){
  return {export_library:meta.example?"example":"library",export_version:meta.software,export_utc:meta.exported_utc,
    export_scope:meta.scope,export_complete:meta.complete,export_sources:JSON.stringify(meta.sources),export_query:JSON.stringify(meta.query)}
}
export function fileName(name,meta){return (meta.example?"Sample-":"")+name}
