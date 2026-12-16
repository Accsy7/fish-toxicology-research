import React,{useMemo,useState} from "react";
import {noFilters} from "./exploration.mjs";

const fields=[["species","物种"],["endpoint","实验指标"],["support","证据类型"]];
const nf=value=>value.toLocaleString("zh-CN");

export function RelationScope({index,filters,change,scope,choose,preview}){
  const [open,setOpen]=useState(!!scope),[more,setMore]=useState(8);
  const chemicals=useMemo(()=>open?[...index.nodes.values()].filter(n=>n.kind==="chemical")
    .sort((a,b)=>a.label.localeCompare(b.label,"zh-CN")):[],[open,index]);
  if(!index.records.size)return null;
  const update=values=>{setMore(8);change({...filters,...values})};
  return <details className="graph-facets" open={open} onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>筛选关系{scope?<span>{nf(scope.records)} 条观测{scope.joined?" · "+nf(scope.common.length)+" 个共同对象":""}</span>:null}</summary>
    {open&&<>
      <p className="subtle">只看已加载的观测。其他对象淡显，展开关系后按当前条件更新。</p>
      {fields.map(([key,label])=><label key={key}>{label}
        <select aria-label={"按"+label+"筛选关系"} value={filters[key]} onChange={e=>update({[key]:e.target.value})}>
          <option value="">全部</option>
          {index.options[key].map(n=><option key={n.id} value={n.id}>{n.label}</option>)}
        </select></label>)}
      <label>共同关联<select aria-label="加入物质查看共同关联" value="" disabled={filters.chemicals.length>=6}
        onChange={e=>e.target.value&&update({chemicals:[...filters.chemicals,e.target.value]})}>
        <option value="">选取 2–6 种物质</option>
        {chemicals.map(n=><option key={n.id} value={n.id} disabled={filters.chemicals.includes(n.id)}>{n.label} · {n.key}</option>)}
      </select></label>
      {filters.chemicals.map(id=><div key={id} className="graph-chip">
        <button onClick={()=>choose(index.nodes.get(id))}>{index.nodes.get(id)?.label}</button>
        <button aria-label={"移除 "+index.nodes.get(id)?.label} onClick={()=>update({chemicals:filters.chemicals.filter(x=>x!==id)})}>移除</button>
      </div>)}
      {scope&&<>
        <div className="section-title"><span role="status">{nf(scope.records)} 条观测 · {nf(scope.edges.size)} 条关系</span>
          <button onClick={()=>change(noFilters)}>清除筛选</button></div>
        {scope.joined?<p className="subtle">共同对象包括各物质的观测均连接的物种、指标或来源。实验条件仍须逐条核对。</p>:null}
        {!scope.records?<p className="subtle">当前切片没有匹配记录。可先展开物质的关系，或放宽条件。</p>:null}
        {scope.common.slice(0,more).map(n=><div className="graph-chip" key={n.id}>
          <button onClick={()=>choose(n)}>{n.label}</button>
          <button aria-label={"预览来源 "+n.key} onClick={()=>preview(n)}>预览</button></div>)}
        {scope.common.length>more&&<button className="more" onClick={()=>setMore(v=>v+20)}>更多共同对象</button>}
      </>}
    </>}
  </details>
}
