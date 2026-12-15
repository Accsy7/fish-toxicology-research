// A row ID is scoped to its component and table by the reader. Never merge by label.
const classes={taxon:"organism",species:"organism",taxid:"organism",pathway:"role",category:"family",aid:"assay",target:"mechanism",pmid:"study",doi:"study"};
const recordKinds={observations:"observation",chemicals:"chemical",sources:"source",taxa:"organism",genes:"gene",proteins:"protein",pathways:"role",activities:"assay",result:"observation"};
import {labels as names} from "../evidence.mjs";
import {provenanceFields,fileName} from "../provenance.mjs";
export {names};
export const titles={toxicity:"毒性实验关系",properties:"理化性质关系",environment:"环境与体内过程关系",bioactivity:"生物作用关系",observations:"观测与实验关系",chemicals:"物质与实验关系",sources:"文献与实验关系",taxa:"物种与实验关系",endpoints:"指标与实验关系",pathways:"通路与成员关系",pathway_members:"通路成员关系",genes:"基因与通路关系",proteins:"蛋白与通路关系"};
export function createStore(tables){
  const tablesById=new Map(tables.map(t=>[t.id,t]));
  const nodes=new Map(),edges=new Map(),records=new Map();
  let loaded=0;
  function append(page){
    loaded+=page.count;
    for(const node of page.nodes){
      const table=tablesById.get(node.table);
      const kind=node.kind==="record"?(recordKinds[table?.name]||"record"):(classes[node.kind]||node.kind);
      const support_type=names[node.row?.support_type]||node.row?.support_type;
      const obj={...node,kind,original_kind:node.kind,record:node.row,support_type};
      delete obj.row;
      nodes.set(node.id,obj);
      if(node.kind==="record")records.set(node.id,node.row);
    }
    for(const e of page.edges){
      const n=nodes.get(e.source);
      const id=[e.source,e.target,e.relation,e.table].join("|");
      if(!n||!nodes.has(e.target))throw new Error("关系索引缺少相应的节点。");
      edges.set(id,{...e,id,record_key:n.id,record_id:n.record?.record_id??n.id,support_code:n.record?.support_type,review_status:n.record?.review_status??n.record?.manual_review_status,
        source_title:tablesById.get(e.table)?.title,support_type:n.support_type,basis:"source",records:1,measurement_ids:[n.id]});
    }
  }
  function snapshot(){
    return {nodes:[...nodes.values()],edges:[...edges.values()],nodeById:nodes,edgeById:edges,recordById:records,loaded};
  }
  return {append,snapshot,get size(){return nodes.size}};
}

function download(name,content,type){
  const url=URL.createObjectURL(new Blob([content],{type}));
  const link=document.createElement("a");
  link.href=url;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(url),10000);
}
export function downloadJSON(name,value){
  download(name,JSON.stringify(value,null,2),"application/json");
}
export function saveCsv(name,edges,nodes,meta,selected){
  const trace=provenanceFields(meta);
  const fields=["source","source_name","target","target_name","relation","table","source_title","support_type","support_code","review_status","record_id","selected_source","selected_target",...Object.keys(trace)];
  const quote=value=>{
    let s=String(value??"");
    if(/^(?:\s*[+=@-]|[\t\r\n])/.test(s))s="'"+s;
    return '"'+s.replaceAll('"','""')+'"';
  };
  const lines=edges.map(e=>{
    const item={...e,...trace,selected_source:selected.has(e.source),selected_target:selected.has(e.target),source_name:nodes.get(e.source)?.label,target_name:nodes.get(e.target)?.label};
    return fields.map(k=>quote(item[k])).join(",");
  });
  download(fileName(name,meta),"\ufeff"+[fields.join(","),...lines].join("\r\n"),"text/csv;charset=utf-8");
}
