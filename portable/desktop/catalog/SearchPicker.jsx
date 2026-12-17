import React,{useEffect,useId,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {matchingOptions,addMatching,removeMatching,displayName,casNumber} from './selection.mjs';

// One control for short single-choice menus and large searchable multi-choice lists.
export function SearchPicker({label,options=[],selected=[],onChange,multiple=true,emptyLabel='全部',suffix,query:externalQuery,onQueryChange,triggerText,inline=false,searchable,clearable=true,ariaLabel,english=false,maxVisible=Infinity,menuMinWidth=280,disabled=false}){
 const t=(en,zh)=>english?en:zh;
 const [open,setOpen]=useState(false),[localQuery,setLocalQuery]=useState(''),[placement,setPlacement]=useState({}),[inDrawer,setInDrawer]=useState(false);
 const root=useRef(null),trigger=useRef(null),panel=useRef(null),panelId=useId();
 const query=externalQuery??localQuery,setQuery=onQueryChange||setLocalQuery,inlinePanel=inline||inDrawer;
 const showSearch=searchable??(multiple||options.length>8);
 const matches=useMemo(()=>matchingOptions(options,query),[options,query]);
 const ids=new Set(selected),current=options.find(n=>ids.has(n.id));
 function close(restore=true){setOpen(false);if(restore)trigger.current?.focus({preventScroll:true});}
 function choose(id){if(disabled)return;onChange(multiple?(ids.has(id)?selected.filter(v=>v!==id):[...selected,id]):[id]);if(!multiple)close();}
 // A glass drawer creates a containing block for fixed elements. Its menus
 // belong in the drawer's scroll flow so viewport coordinates cannot be clipped.
 useLayoutEffect(()=>{setInDrawer(!!root.current?.closest('.sn-drawer-content'));},[]);
 useEffect(()=>{if(disabled)setOpen(false);},[disabled]);
 useEffect(()=>{
  if(!open)return;
  const outside=e=>{if(!e.composedPath().includes(root.current))close(false);};
  document.addEventListener('pointerdown',outside);
  return()=>document.removeEventListener('pointerdown',outside);
 },[open]);
 useLayoutEffect(()=>{
  if(!open)return;
  function position(){
   const rect=trigger.current.getBoundingClientRect(),vh=window.innerHeight,vw=window.innerWidth;
   if(inlinePanel){const viewport=root.current.closest('.sn-drawer-content');setPlacement({position:'static',inset:'auto',width:'100%',maxHeight:Math.min(360,Math.max(200,(viewport?.clientHeight||460)-95))});return;}
   const width=Math.min(Math.max(rect.width,Number(menuMinWidth)||280),vw-24),below=vh-rect.bottom-12,above=rect.top-12;
   const upward=below<240&&above>below;
   setPlacement({position:'fixed',width,left:Math.min(Math.max(12,rect.left),vw-width-12),right:'auto',maxHeight:Math.max(160,Math.min(400,upward?above:below)),top:upward?'auto':rect.bottom+6,bottom:upward?vh-rect.top+6:'auto'});
  }
  position();window.addEventListener('resize',position);if(!inlinePanel)window.addEventListener('scroll',position,true);
  const first=showSearch?panel.current?.querySelector('input[type=search]'):(panel.current?.querySelector('[aria-selected=true]')||panel.current?.querySelector('[data-picker-choice]'));
  first?.focus({preventScroll:true});
  const frame=inlinePanel?requestAnimationFrame(()=>{const viewport=root.current?.closest('.sn-drawer-content');if(viewport&&panel.current){const v=viewport.getBoundingClientRect(),p=panel.current.getBoundingClientRect();if(p.bottom>v.bottom-12)viewport.scrollTop+=p.bottom-v.bottom+12;}}):null;
  return()=>{if(frame!==null)cancelAnimationFrame(frame);window.removeEventListener('resize',position);window.removeEventListener('scroll',position,true);};
 },[open,inlinePanel,showSearch,menuMinWidth]);
 function keydown(e){
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();return;}
  if(!['ArrowDown','ArrowUp','Home','End'].includes(e.key))return;
  if(['Home','End'].includes(e.key)&&e.target.type==='search')return;
  const items=[...(panel.current?.querySelectorAll('[data-picker-choice]:not(:disabled)')||[])],at=items.indexOf(root.current.getRootNode().activeElement);
  if(!items.length)return;e.preventDefault();
  const next=e.key==='Home'?0:e.key==='End'?items.length-1:e.key==='ArrowDown'?Math.min(items.length-1,at+1):Math.max(0,at-1);
  items[next].focus({preventScroll:true});items[next].scrollIntoView({block:'nearest'});
 }
 return <div ref={root} className={'search-picker'+(inlinePanel?' is-inline':'')+(open?' is-open':'')+(disabled?' is-disabled':'')} onKeyDown={open?keydown:undefined} onBlur={e=>{if(open&&e.relatedTarget&&!e.currentTarget.contains(e.relatedTarget))close(false);}}>
  <span className="picker-label">{label}</span>
  <button type="button" ref={trigger} className="picker-toggle" disabled={disabled} aria-label={ariaLabel||(english?'Choose ':'选择')+label} aria-haspopup={multiple?'dialog':'listbox'} aria-expanded={open} aria-controls={open?panelId:undefined} onKeyDown={e=>{if(!disabled&&!open&&['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();setOpen(true);}}} onClick={()=>{if(!open)setQuery('');setOpen(v=>!v);}}>
   <span className="picker-value">{triggerText||(multiple?(selected.length?english?selected.length+' selected':'已选 '+selected.length+' 项':english?'Search and select '+label:'搜索'+label.split(' · ').at(-1)):current?displayName(current):emptyLabel)}</span>
   <svg className="picker-chevron" width="16" height="16" viewBox="0 0 20 20" aria-hidden="true"><path d="m5 7.5 5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/></svg>
  </button>
  {open&&<div ref={panel} id={panelId} className={'picker-panel'+(!multiple?' is-single':'')} style={placement} role={multiple?'dialog':undefined} aria-label={multiple?label:undefined}>
   {showSearch&&<input type="search" aria-label={(english?'Search ':'搜索')+label} placeholder={t("Name, synonym or ID","搜索名称、别名或编号")} value={query} onChange={e=>setQuery(e.target.value)}/>}
   {multiple&&<div className="picker-actions"><button type="button" onClick={()=>onChange(addMatching(selected,matches))}>{t('Select results','全选结果')} ({matches.length})</button><button type="button" onClick={()=>onChange(removeMatching(selected,matches))}>{t('Deselect matches','取消勾选匹配项')}</button><button type="button" onClick={()=>onChange([])}>{t('Clear','清空')}</button></div>}
   <div className="picker-options" role={multiple?'group':'listbox'} aria-label={label+(english?' options':'选项')}>
    {!multiple&&clearable&&<button type="button" role="option" aria-selected={!selected.length} className="picker-option picker-all" data-picker-choice onClick={()=>{onChange([]);close();}}><span>{emptyLabel}</span><span className="picker-tick" aria-hidden="true">{!selected.length?'✓':''}</span></button>}
    {matches.slice(0,maxVisible).map(n=>multiple?<label key={n.id} className="picker-option" title={n.label||n.preferred_name}>
     <input type="checkbox" data-picker-choice checked={ids.has(n.id)} onChange={()=>choose(n.id)}/><span><strong>{displayName(n)}</strong><small>{[n.name_en&&n.name_en!==(n.label||n.preferred_name)&&n.name_en.length<70?n.name_en:'',casNumber(n),suffix?.(n)].filter(Boolean).join(' · ')}</small></span>
    </label>:<button type="button" key={n.id} role="option" aria-selected={ids.has(n.id)} className="picker-option" data-picker-choice title={n.label||n.preferred_name} onClick={()=>choose(n.id)}><span><strong>{displayName(n)}</strong>{suffix&&<small>{suffix(n)}</small>}</span><span className="picker-tick" aria-hidden="true">{ids.has(n.id)?'✓':''}</span></button>)}
    {!matches.length&&<p className="picker-empty">{t('No matches','没有匹配结果')}</p>}
    {matches.length>maxVisible&&<p className="picker-empty">{t('Type a name to narrow these results.','输入名称可继续缩小范围。')}</p>}
   </div>
   {(multiple||showSearch)&&<footer><span>{matches.length} {t('matches','项')}{multiple?' · '+selected.length+' '+t('selected','项已选'):''}</span>{multiple&&<button type="button" onClick={()=>close()}>{t('Done','完成')}</button>}</footer>}
  </div>}
 </div>;
}
