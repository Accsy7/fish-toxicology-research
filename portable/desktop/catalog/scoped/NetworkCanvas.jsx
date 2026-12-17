import React,{useEffect,useRef,useState} from 'react';
import {createNetworkCanvas} from './canvas-engine.js';
const displayName=node=>node.display_name||node.label||node.id;
import {canvasNode,canvasEdge,sameCanvasNode,sameCanvasEdge} from './model.mjs';

function Icon({name}){
 const paths={play:<path d="m8 5 11 7-11 7Z"/>,pause:<><path d="M8 5v14M16 5v14" strokeWidth="3"/></>,layout:<><circle cx="5" cy="5" r="2"/><circle cx="19" cy="6" r="2"/><circle cx="12" cy="19" r="2"/><path d="m7 5 10 1M6 7l5 10m7-9-5 9"/></>,labels:<><path d="M4 5h16M12 5v14M8 19h8"/></>,download:<><path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4"/></>,full:<><path d="M4 9V4h5m6 0h5v5m0 6v5h-5M9 20H4v-5"/></>,fit:<><path d="M8 3H3v5m13-5h5v5M3 16v5h5m8 0h5v-5"/><rect x="8" y="8" width="8" height="8" rx="2"/></>};
 return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}
export function NetworkCanvas({nodes,edges,selected,onNode,onEdge,onExpand,label='研究关系画布',layoutKey='network',emptyContent,streaming=false}){
 const surface=useRef(null),controller=useRef(null),wrap=useRef(null),callbacks=useRef({}),sent=useRef({key:null,nodes:new Map(),edges:new Map()}),acks=useRef(new Map()),sequence=useRef(0);
 const [ready,setReady]=useState(false),[motionPaused,setMotionPaused]=useState(false),[scale,setScale]=useState(100),[fullscreen,setFullscreen]=useState(false),[labelsVisible,setLabelsVisible]=useState(true),[metrics,setMetrics]=useState(null);
 callbacks.current={onNode,onEdge,onExpand,selected,labelsVisible};
 function send(type,extra={}){controller.current?.receive({type,...extra});}
 function viewport(){
  const canvas=surface.current?.getBoundingClientRect(),panel=wrap.current?.closest('.sn-workbench')?.querySelector('.sn-drawer')?.getBoundingClientRect();
  if(!canvas)return {};
  const overlap=wrap.current?.getRootNode().fullscreenElement!==wrap.current&&panel&&panel.top<canvas.bottom-1&&panel.bottom>canvas.top+1?
     Math.max(0,canvas.right-panel.left):0;
  return {width:canvas.width,height:canvas.height,right:Math.min(overlap,canvas.width*.48)};
 }
 useEffect(()=>{
  const receive=(type,value={})=>{
   const m={type,...value};
   if(m.type==='ready')setReady(true);
   else if(m.type==='applied'){acks.current.get(m.sequence)?.();acks.current.delete(m.sequence);}
   else if(m.type==='scale')setScale(m.value);
   else if(m.type==='motion')setMotionPaused(!m.enabled);
   else if(m.type==='metrics')setMetrics(m.value);
   else if(m.type==='node')callbacks.current.onNode?.(m.id);
   else if(m.type==='edge')callbacks.current.onEdge?.(m.id);
   else if(m.type==='expand')callbacks.current.onExpand?.(m.id);
   else if(m.type==='png'&&typeof m.value==='string'&&m.value.startsWith('data:image/png;base64,')){
    const raw=atob(m.value.split(',')[1]),bytes=Uint8Array.from(raw,c=>c.charCodeAt(0)),url=URL.createObjectURL(new Blob([bytes],{type:'image/png'}));
    const a=document.createElement('a');a.download='关系网络.png';a.href=url;a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);
   }
  };
  const onFull=()=>setFullscreen(wrap.current?.getRootNode().fullscreenElement===wrap.current);
  controller.current=createNetworkCanvas(surface.current,receive);send('hello');document.addEventListener('fullscreenchange',onFull);
  return()=>{controller.current.destroy();controller.current=null;document.removeEventListener('fullscreenchange',onFull);for(const resolve of acks.current.values())resolve();acks.current.clear();};
 },[]);
 useEffect(()=>{
  if(!ready)return;
  let alive=true,waiting;
  const model=sent.current;
  async function patch(value){
   if(!alive)return;
   const id=++sequence.current;
   await new Promise(resolve=>{waiting=id;acks.current.set(id,resolve);send('patch',{...value,sequence:id,layoutKey,selected:callbacks.current.selected,labelsVisible:callbacks.current.labelsVisible,viewport:viewport()});});
   waiting=null;
   // Let pointer/keyboard events and the canvas paint between transport chunks.
   if(alive)await new Promise(resolve=>setTimeout(resolve,0));
  }
  async function update(){
   if(model.key!==layoutKey){
    model.key=layoutKey;model.nodes.clear();model.edges.clear();
    await patch({reset:true,nodes:[],edges:[]});if(!alive)return;
   }
   // Small diagrams need their edges on the first layout pass. Waiting until
   // after the nodes are positioned loses the topology of a single record.
   if(!model.nodes.size&&nodes.length&&nodes.length<=80&&edges.length<=400){
     for(const n of nodes)model.nodes.set(n.id,n);
     for(const e of edges)model.edges.set(e.id,e);
     await patch({nodes:nodes.map(n=>canvasNode(n,displayName)),edges:edges.map(canvasEdge)});
     return
   }
   const nodeIds=new Set(),edgeIds=new Set();let nodeBatch=[],edgeBatch=[],started=performance.now();
   async function flushNodes(){if(!nodeBatch.length)return;const batch=nodeBatch;nodeBatch=[];for(const n of batch)model.nodes.set(n.id,n);await patch({nodes:batch.map(n=>canvasNode(n,displayName)),edges:[]});}
   async function flushEdges(){if(!edgeBatch.length)return;const batch=edgeBatch;edgeBatch=[];for(const e of batch)model.edges.set(e.id,e);await patch({nodes:[],edges:batch.map(canvasEdge)});}
   for(const source of nodes){
    if(!alive)return;nodeIds.add(source.id);
    if(!sameCanvasNode(model.nodes.get(source.id),source))nodeBatch.push(source);
    if(nodeBatch.length>=750){await flushNodes();started=performance.now();}
    else if(performance.now()-started>20){await new Promise(resolve=>setTimeout(resolve,0));started=performance.now();}
   }
   await flushNodes();if(!alive)return;
   for(const source of edges){
    if(!alive)return;edgeIds.add(source.id);
    if(!sameCanvasEdge(model.edges.get(source.id),source))edgeBatch.push(source);
    if(edgeBatch.length>=1500){await flushEdges();started=performance.now();}
    else if(performance.now()-started>20){await new Promise(resolve=>setTimeout(resolve,0));started=performance.now();}
   }
   await flushEdges();if(!alive)return;
   const removeEdges=[...model.edges.keys()].filter(id=>!edgeIds.has(id)),removeNodes=[...model.nodes.keys()].filter(id=>!nodeIds.has(id));
   for(let i=0;i<Math.max(removeEdges.length,removeNodes.length);i+=1500){
    if(!alive)return;const re=removeEdges.slice(i,i+1500),rn=removeNodes.slice(i,i+1500);
    for(const id of re)model.edges.delete(id);for(const id of rn)model.nodes.delete(id);
    await patch({nodes:[],edges:[],removeEdges:re,removeNodes:rn});
   }
  }
  update();
  return()=>{alive=false;if(waiting){acks.current.get(waiting)?.();acks.current.delete(waiting);}};
 },[nodes,edges,layoutKey,ready]);
 useEffect(()=>{if(ready)send('stream',{streaming});},[ready,streaming]);
 useEffect(()=>{if(ready)send('selection',{selected,labelsVisible});},[selected,labelsVisible,ready]);
 useEffect(()=>{
  if(!ready)return;
  const drawer=wrap.current?.closest('.sn-workbench')?.querySelector('.sn-drawer');
  let scheduled=0;
  const measure=()=>{cancelAnimationFrame(scheduled);scheduled=requestAnimationFrame(()=>{
   if(!wrap.current||!surface.current)return;
   send('viewport',viewport());
  });};
  const observer=new ResizeObserver(measure);observer.observe(wrap.current);if(drawer)observer.observe(drawer);measure();
  return()=>{observer.disconnect();cancelAnimationFrame(scheduled);};
 },[ready,fullscreen]);
 async function full(){if(wrap.current?.getRootNode().fullscreenElement===wrap.current)await document.exitFullscreen();else if(wrap.current?.requestFullscreen)await wrap.current.requestFullscreen();}
 return <div ref={wrap} className="graph-workspace" data-motion-paused={motionPaused} data-network-metrics={metrics?JSON.stringify(metrics):undefined}>
  <div className="graph-toolbar"><div className="graph-tools" role="toolbar" aria-label="画布工具">
   <button onClick={()=>send('physics')} aria-pressed={!motionPaused} title={motionPaused?'启用物理弹性':'暂停并固定节点位置'} aria-label={motionPaused?'启用动效':'暂停动效'}><Icon name={motionPaused?'play':'pause'}/><span className="graph-tool-text">{motionPaused?'启用动效':'暂停动效'}</span></button>
   <button onClick={()=>setLabelsVisible(v=>!v)} aria-pressed={!labelsVisible} aria-label="隐藏节点标签" title={labelsVisible?'隐藏标签':'恢复标签'}><Icon name="labels"/><span className="graph-tool-text">标签</span></button>
   <button onClick={()=>send('export')} aria-label="导出 PNG" title="导出当前画布图片"><Icon name="download"/><span className="graph-tool-text">导出 PNG</span></button>
   <button onClick={full} aria-label={fullscreen?'退出全屏':'全屏画布'} title={fullscreen?'退出全屏':'全屏画布'}><Icon name="full"/><span className="graph-tool-text">{fullscreen?'退出全屏':'全屏'}</span></button>
  </div></div>
  <div ref={surface} className="graph-canvas" tabIndex={0} aria-label={label} role="region"/>
  {!nodes.length&&emptyContent&&<div className="graph-empty">{emptyContent}</div>}
  <div className="graph-bottom">
   <div className="graph-view-tools"><div className="graph-zoom" role="toolbar" aria-label="画布缩放">
    <button aria-label="缩小画布" onClick={()=>send('zoom',{factor:.8})}>−</button><span>{scale}%</span><button aria-label="放大画布" onClick={()=>send('zoom',{factor:1.25})}>＋</button>
   </div><button className="graph-fit" onClick={()=>send('fit')}><Icon name="fit"/>适应画布</button></div>
   <details className="graph-help"><summary aria-label="画布操作说明" title="画布操作说明">?</summary><div><p>拖动节点：调整位置</p><p>拖动空白：平移画布</p><p>滚轮：缩放</p><p>双击分组：展开成员</p><p>点击节点或连线：查看依据</p></div></details>
  </div>
 </div>;
}
