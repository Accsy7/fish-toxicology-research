import React,{useEffect,useState} from "react";
import {SearchPicker} from "../SearchPicker.jsx";
export function ResultPager({kind,result,settings,onChange,loading=false}){
 const {offset=0,limit=25}=settings||{},page=Math.floor(offset/limit)+1,total=result?.total;
 const last=total!=null?Math.max(1,Math.ceil(total/limit)):null;
 const [draft,setDraft]=useState(String(page));useEffect(()=>setDraft(String(page)),[page]);
 const go=n=>{if(!Number.isFinite(n)||n<1)return;const next=Math.max(1,Math.min(last||Math.floor(1e12/limit),Math.trunc(n)));setDraft(String(next));onChange({offset:(next-1)*limit,limit});};
 const start=last?Math.max(1,Math.min(page-2,last-4)):Math.max(1,page-2);
 const nearby=Array.from({length:5},(_,i)=>start+i).filter(n=>(last?n<=last:n<=page+(result?.has_more?1:0)));
 const pageButton=n=><button type="button" className="result-page-button" key={n} aria-label={'第 '+n+' 页'} aria-current={n===page?'page':undefined} disabled={loading} onClick={()=>go(n)}>{n.toLocaleString()}</button>;
 return <nav className="result-pagination" aria-label={kind+' 结果分页'}>
  <span className="result-page-status" role="status">{loading?'查询中…':result?.error?'查询未完成':result?.returned?`${(offset+1).toLocaleString()}–${(offset+result.returned).toLocaleString()}${total!=null?' / '+total.toLocaleString():''} 条`:'暂无匹配记录'}</span>
  <div className="result-page-actions">
   <div className="result-page-size"><SearchPicker label="每页" ariaLabel={kind+' 每页条数'} options={[25,50,100].map(n=>({id:String(n),label:String(n)}))} selected={[String(limit)]} onChange={ids=>onChange({offset:0,limit:Number(ids[0])})} multiple={false} searchable={false} clearable={false} menuMinWidth={96} disabled={loading}/><span>条</span></div>
   <div className="result-page-navigation"><button type="button" className="result-page-button is-direction" disabled={loading||page===1} onClick={()=>go(page-1)}>上一页</button><div className="result-page-numbers">
    {start>1&&<>{pageButton(1)}{start>2&&<span className="result-page-ellipsis" aria-hidden="true">…</span>}</>}
    {nearby.map(pageButton)}
    {last&&nearby.at(-1)<last&&<>{nearby.at(-1)<last-1&&<span className="result-page-ellipsis" aria-hidden="true">…</span>}{pageButton(last)}</>}
   </div><button type="button" className="result-page-button is-direction" disabled={loading||!result?.has_more} onClick={()=>go(page+1)}>下一页</button></div>
   <form className="result-page-jump" onSubmit={e=>{e.preventDefault();go(Number(draft));}}><label>前往 <input aria-label={kind+' 页码'} inputMode="numeric" pattern="[0-9]+" value={draft} onChange={e=>setDraft(e.target.value)} disabled={loading}/><span>页</span></label><button className="result-page-button" disabled={loading||!/^\d+$/.test(draft)||Number(draft)<1}>跳转</button></form>
  </div>
 </nav>;
}

export function SortableTable({rows,columns,title,sort,onSortChange,onOpen,stale=false}){
 return <table className="live-sortable-table" aria-label={title} data-reviewed-rows><thead><tr>{columns.map(column=>{
  const active=column.field===sort?.field,next=active&&sort.direction==='asc'?'desc':'asc';
  const order=column.sortType==='number'?(next==='asc'?'从小到大':'从大到小'):(next==='asc'?'A–Z':'Z–A');
  return <th key={column.field} scope="col" data-field={column.field} data-numeric={column.sortType==='number'||undefined} aria-sort={column.sortable?(active?(sort.direction==='asc'?'ascending':'descending'):'none'):undefined}>{column.sortable?<button type="button" className="file-sort-button" aria-label={column.label+'按'+order+'排序'} title={column.label+' · '+order+' · 当前条件下全部匹配记录'} onClick={()=>onSortChange({field:column.field,direction:next})}><span>{column.label}</span><span className="file-sort-mark" aria-hidden="true">{active?(sort.direction==='asc'?'↑':'↓'):'↕'}</span></button>:column.label}</th>;
 })}</tr></thead><tbody>{rows.length?rows.map((row,index)=><tr key={index}>{columns.map((column,columnIndex)=><td key={column.field} data-field={column.field} data-numeric={column.sortType==='number'||undefined}>{columnIndex===0&&onOpen&&!column.renderCell?<button type="button" className="data-text-action" onClick={()=>onOpen(row)} aria-label={'Open '+index}>{column.renderCell?column.renderCell(row[column.field],row):row[column.field]??'—'}</button>:column.renderCell?column.renderCell(row[column.field],row):row[column.field]??'—'}</td>)}</tr>):<tr><td colSpan={columns.length} className="file-table-empty">{stale?'':'暂无匹配记录'}</td></tr>}</tbody></table>;
}
