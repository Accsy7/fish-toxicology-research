import {support} from "./evidence.mjs";

export const noFilters=Object.freeze({species:"",endpoint:"",support:"",chemicals:[]});
const order=(a,b)=>a.label.localeCompare(b.label,"zh-CN")||a.id.localeCompare(b.id);
const choice=(id,label)=>({id,label});
const roles={species:"物种",endpoint:"指标",support:"证据"};
const isSpecies=n=>n.kind==="species"||n.kind==="taxa";

// Index the loaded observation slice only once per topology change. Explicit
// record-to-object links are the only evidence used to join two chemicals.
export function observationIndex(graph){
  const nodes=new Map(graph.nodes.map(n=>[n.id,n])),records=new Map();
  const choices={species:new Map(),endpoint:new Map(),support:new Map()};
  for(const n of nodes.values()){
    if(n.kind!=="observation")continue;
    const evidence=support(n.detail||{});
    choices.support.set(evidence,choice(evidence,evidence));
    records.set(n.id,{id:n.id,evidence,objects:[],chemicals:[],related:[]});
  }
  graph.edges.forEach(({source,target},index)=>{
    const row=records.get(source)||records.get(target);
    if(!row)return;
    const n=nodes.get(source===row.id?target:source);
    if(!n||n.kind==="observation")return;
    row.related.push(index);
    if(n.kind==="chemical"){row.chemicals.push({n,index});return}
    if(isSpecies(n))choices.species.set(n.id,n);
    if(n.kind==="endpoint")choices.endpoint.set(n.id,n);
    if(isSpecies(n)||["endpoint","source"].includes(n.kind))row.objects.push({n,index});
  });
  const options={};
  for(const [key,map] of Object.entries(choices)){
    const labels=new Map();
    for(const n of map.values())labels.set(n.label,(labels.get(n.label)||0)+1);
    options[key]=[...map.values()].sort(order).map(n=>choice(n.id,labels.get(n.label)>1?n.label+" · "+n.key:n.label));
  }
  return {records,nodes,options,edges:graph.edges};
}

export function observationScope(index,filters){
  const chemicals=new Set(filters.chemicals),descriptions=[];
  const rows=[],byObject=new Map(),edges=new Set(),nodes=new Set(),common=[];
  for(const [key,title] of Object.entries(roles)){
    if(!filters[key])continue;
    const item=index.options[key].find(option=>option.id===filters[key]);
    descriptions.push(title+" "+(item?.label||"已不在范围内"));
  }
  if(!descriptions.length&&!chemicals.size)return null;
  const joined=chemicals.size>1;
  if(chemicals.size)descriptions.push((joined?"共同关联 ":"物质 ")+[...chemicals].map(id=>index.nodes.get(id)?.label||"未定位").join("、"));
  for(const row of index.records.values()){
    if(filters.support&&row.evidence!==filters.support)continue;
    if(filters.species&&!row.objects.some(x=>x.n.id===filters.species))continue;
    if(filters.endpoint&&!row.objects.some(x=>x.n.id===filters.endpoint))continue;
    const matches=row.chemicals.filter(x=>chemicals.has(x.n.id));
    if(chemicals.size&&!matches.length)continue;
    rows.push({row,matches});
    if(joined)for(const {n} of row.objects){
      if(!byObject.has(n.id))byObject.set(n.id,new Set());
      for(const x of matches)byObject.get(n.id).add(x.n.id);
    }
  }
  if(joined)for(const [id,ids] of byObject)if(ids.size===chemicals.size)common.push(index.nodes.get(id));
  const shared=new Set(common.map(n=>n.id)),recordIds=new Set();
  for(const {row,matches} of rows){
    if(!joined){for(const k of row.related)edges.add(k)}
    else{
      const links=row.objects.filter(({n})=>shared.has(n.id));
      if(!links.length)continue;
      for(const x of [...matches,...links])edges.add(x.index);
    }
    recordIds.add(row.id);
  }
  for(const k of edges){nodes.add(index.edges[k].source);nodes.add(index.edges[k].target)}
  return {owner:index.edges,edges,nodes,records:recordIds.size,common:common.sort(order),shared,chemicals,descriptions,joined};
}

function knownId(value,types){
  return typeof value==="string"&&value.length<=4096&&value.indexOf(":")>0&&types.has(value.slice(0,value.indexOf(":")));
}

export function validateLayout(data,meta){
  if(!["catalog-layout-v1","catalog-exploration-v1"].includes(data?.format)||data.catalog!==meta.catalogVersion||
    !Array.isArray(data.positions)||!data.positions.length||data.positions.length>50000)
    throw Error("布局文件与当前资料版本不匹配");
  const ids=new Set(),types=new Set(meta.modules.map(m=>m.id));
  for(const row of data.positions){
    if(!Array.isArray(row)||row.length!==4||!knownId(row[0],types)||ids.has(row[0])||typeof row[3]!=="boolean"||
      !row.slice(1,3).every(v=>Number.isFinite(v)&&Math.abs(v)<1e7))throw Error("布局文件有无效或重复的位置。");
    ids.add(row[0]);
  }
  if(!data.camera||!["x","y","z"].every(k=>Number.isFinite(data.camera[k])&&Math.abs(data.camera[k])<1e7)||
     data.camera.z<=0||data.camera.z>12)throw Error("请使用有效的镜头位置。");
  if(data.format==="catalog-layout-v1")return;
  const f=data.filters,bad=()=>{throw Error("探索记录与当前画布不匹配，请重新导出。")};
  if(!Array.isArray(data.selected)||data.selected.some(id=>!ids.has(id))||new Set(data.selected).size!==data.selected.length||
    typeof data.labels!=="boolean"||typeof data.query!=="string"||data.query.length>512||
    data.kind!=="all"&&!types.has(data.kind)||!Number.isInteger(data.edges)||data.edges<0||data.edges>160000||
    !Number.isFinite(data.scale)||data.scale<.7||data.scale>2||!Number.isFinite(data.opacity)||data.opacity<.005||data.opacity>.12||
    !f||Object.keys(roles).some(k=>typeof f[k]!=="string"||f[k].length>4096)||!Array.isArray(f.chemicals)||
    f.chemicals.length>6||new Set(f.chemicals).size!==f.chemicals.length||
    !f.chemicals.every(id=>ids.has(id)&&id.startsWith("chemical:"))||!Array.isArray(data.expanded))bad();
  const visited=new Set();let requests=0;
  for(const pair of data.expanded){
    if(!Array.isArray(pair)||pair.length!==2||!ids.has(pair[0])||visited.has(pair[0])||!Number.isInteger(pair[1])||
      pair[1]<100||pair[1]%100!==0)bad();
    visited.add(pair[0]);requests+=pair[1]/100;
  }
  if(requests>100)throw Error("探索记录超过 100 页展开范围，请分段保存或仅导出布局。");
}

// Never load edges or source fields from a user file. Replay against the
// active version, then replace the current graph only if every part matches.
export async function replay(data,request){
  const overview=await request("overview"),nodes=new Map(),edges=new Map(),expanded=new Map();
  const bad=()=>{throw Error("未能从当前资料完整还原探索记录，原画布已保留。")};
  if(overview.catalogVersion!==data.catalog)bad();
  function add(value){
    for(const node of value.nodes){
      const old=nodes.get(node.id);
      if(!old||Object.keys(node.detail||{}).length)
        nodes.set(node.id,{...old,...node,detail:{...old?.detail,...node.detail}});
    }
    for(const e of value.edges)edges.set(JSON.stringify([e.source,e.target,e.relation]),e);
    if(nodes.size>data.positions.length||edges.size>data.edges)bad();
  }
  add(overview);
  for(const [id,next] of data.expanded){
    for(let offset=0;offset<next;offset+=100){
      const value=await request("expand",{id,offset});
      if(value.nextOffset!==offset+100||value.nextOffset<next&&!value.hasMore)bad();
      add(value);
      expanded.set(id,{offset:value.nextOffset,more:Boolean(value.hasMore),count:value.nodes.length,scopeNotice:value.scopeNotice});
    }
  }
  const missing=data.positions.filter(([id])=>!nodes.has(id));
  if(missing.length>48)bad();
  for(const [id] of missing){
    const record=await request("record",{id});
    if(!record.fields)bad();
    const kind=id.split(":")[0],key=id.slice(kind.length+1),row=record.fields;
    nodes.set(id,{id,kind,key,label:String(row.label||row.name||row.scientific_name||row.property_name||key),detail:row});
  }
  if(nodes.size!==data.positions.length||edges.size!==data.edges)bad();
  const graph={nodes:data.positions.map(([id,x,y,pinned])=>({...nodes.get(id),position:[x,y],pinned})),edges:[...edges.values()]};
  const index=observationIndex(graph);
  for(const key of Object.keys(roles))if(data.filters[key]&&!index.options[key].some(n=>n.id===data.filters[key]))bad();
  return {graph,expanded};
}
