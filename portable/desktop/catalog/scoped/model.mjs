export const kindLabels={observation:'观测记录',record:'来源记录',source:'来源',chemical:'物质',family:'物质家族',chemical_group:'物质大类',organism:'物种与实验体系',study:'研究',endpoint:'效应指标',domain:'指标类别',gene:'通路基因',protein:'蛋白',role:'通路',assay:'活性检测',mechanism:'机制记录',docking:'对接计算',generation:'喹诺酮代际'};
const labels={};
// These are display groups only. Neither collapse nor expansion changes exports.
export function groupNetwork(model,mode='overview',expanded=new Set()){
 const groups=new Map(),projection=new Map();
 for(const n of model.nodes){
  const promoted=(mode==='families'&&n.kind==='family')||(mode==='organisms'&&n.kind==='organism')||(mode==='endpoints'&&n.kind==='domain');
  const bucket=mode==='endpoints'&&n.kind==='endpoint'?'group:domain:'+n.domain:'group:kind:'+n.kind;
  if(mode==='all'||expanded.has(n.id)||expanded.has(bucket)||promoted){projection.set(n.id,n.id);continue;}
  if(!groups.has(bucket))groups.set(bucket,{id:bucket,kind:n.kind,label:mode==='endpoints'&&n.kind==='endpoint'?(labels[n.domain]||n.domain||'其他指标'):(kindLabels[n.kind]||n.kind),isGroup:true,member_ids:[]});
  groups.get(bucket).member_ids.push(n.id);projection.set(n.id,bucket);
 }
 // A single item is already at the leaf of the projection. Preserve its real
 // identity for selection, keyboard navigation, source links and labels.
 const visible=[];
 for(const group of groups.values()){
   if(group.member_ids.length===1){
     const [id]=group.member_ids;
     projection.set(id,id)
   }else visible.push({...group,count:group.member_ids.length})
 }
 for(const n of model.nodes)if(projection.get(n.id)===n.id)visible.push(n);
 const collapsed=new Map();
 for(const e of model.edges){
  const source=projection.get(e.source),target=projection.get(e.target);if(!source||!target||source===target)continue;
  const key=JSON.stringify([source,target,e.basis,e.relation]);
  if(!collapsed.has(key))collapsed.set(key,{id:'view:'+collapsed.size,source,target,relation:e.relation,basis:e.basis,edge_ids:[],measurement_ids:new Set()});
  const v=collapsed.get(key);v.edge_ids.push(e.id);for(const id of e.measurement_ids||[])v.measurement_ids.add(id);
 }
 return {nodes:visible,edges:[...collapsed.values()].map(e=>({...e,records:e.measurement_ids.size,measurement_ids:[...e.measurement_ids]})),projection};
}


export function canvasNode(node,displayName){
 const row=node.record;
 const id=node.value??row?.record_id??row?.chemical_id??row?.source_id??row?.taxon_id;
 const value=row?.value??row?.value_text??row?.result;
 const result=value!=null&&value!==""?[row?.qualifier,value,row?.unit].filter(v=>v!=null&&v!=="").join(" "):null;
 const main=String(node.kind==="observation"&&row?(result||row.property_name||displayName(node)):displayName(node));
 const kind=({chemical:"物质",organism:"物种",source:"来源",observation:"观测",endpoint:"指标"})[node.kind];
 const caption=node.isGroup?"":[kind,id!=null&&String(id)!==main?id:null].filter(v=>v!=null&&v!=="").join(" · ");
 return {id:node.id,kind:node.kind,label:node.label||node.id,display_name:main,caption,isGroup:!!node.isGroup,count:node.count||0};
}
export function canvasEdge(edge){
 return {id:edge.id,source:edge.source,target:edge.target,basis:edge.basis,relation:edge.relation,records:edge.records||0};
}
export function sameCanvasNode(a,b){return a&&a.id===b.id&&a.kind===b.kind&&a.label===b.label&&a.display_name===b.display_name&&a.value===b.value&&a.record===b.record&&a.isGroup===b.isGroup&&a.count===b.count;}
export function sameCanvasEdge(a,b){return a&&a.id===b.id&&a.source===b.source&&a.target===b.target&&a.basis===b.basis&&a.relation===b.relation&&a.records===b.records;}
