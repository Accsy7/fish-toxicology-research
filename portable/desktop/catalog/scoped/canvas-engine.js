import {DataSet,Network} from '../../vis-network.js';
const vis={DataSet,Network};

// Deterministic, linear-space display layout. Grouping here never changes the data scope.
function planNetworkLayout(records){
 const started=performance.now(),large=records.nodes.length>250;
 // Full graphs keep the familiar round silhouette. Layout is computed once,
 // then cached; node count, edges and filtering are unchanged.
 if(large){
  const anchorKinds=new Set(['root','hub','chemical_group','family','generation','domain','role']);
  const anchors=records.nodes.filter(n=>n.isGroup||anchorKinds.has(n.kind)).sort((a,b)=>a.kind.localeCompare(b.kind)||a.id.localeCompare(b.id));
  const members=records.nodes.filter(n=>!n.isGroup&&!anchorKinds.has(n.kind));
  const degree=new Map();for(const e of records.edges){degree.set(e.source,(degree.get(e.source)||0)+1);degree.set(e.target,(degree.get(e.target)||0)+1);}
  const hash=s=>{let v=2166136261;for(let i=0;i<s.length;i++){v^=s.charCodeAt(i);v=Math.imul(v,16777619);}return v>>>0;};
  members.sort((a,b)=>(degree.get(b.id)||0)-(degree.get(a.id)||0)||hash(a.id)-hash(b.id)||a.id.localeCompare(b.id));
  const radius=Math.max(260,Math.sqrt(records.nodes.length)*18),positions={};
  members.forEach((n,i)=>{const r=radius*.94*Math.sqrt((i+.5)/members.length),angle=i*2.3999632297;positions[n.id]={x:Math.cos(angle)*r,y:Math.sin(angle)*r};});
  anchors.forEach((n,i)=>{const angle=i*Math.PI*2/anchors.length-Math.PI/2,r=radius*(1.03+.015*Math.sin(i*2.4));positions[n.id]={x:Math.cos(angle)*r,y:Math.sin(angle)*r};});
  return {positions,zones:[],style:'sphere',ms:performance.now()-started};
 }
 // A single source with direct attachments has one unambiguous hub.
 const [hub,...leaves]=[...records.nodes].sort((a,b)=>Number(b.kind==="observation")-Number(a.kind==="observation")||a.kind.localeCompare(b.kind));
 if(leaves.length>=3&&leaves.length<=8&&hub.kind==="observation"&&!hub.isGroup&&
    records.edges.length===leaves.length&&records.edges.every(e=>e.source===hub.id)&&
    new Set(records.edges.map(e=>e.target)).size===leaves.length){
   const positions={[hub.id]:{x:0,y:0}};
   leaves.forEach((n,i)=>{
     const angle=(i+.5)*2*Math.PI/leaves.length-Math.PI;
     positions[n.id]={x:Math.cos(angle)*320,y:Math.sin(angle)*180}
   });
   return {positions,zones:[],style:"observation",ms:performance.now()-started}
 }
 const names={chemical:'物质',family:'物质家族',study:'研究',organism:'物种与实验体系',endpoint:'效应指标',gene:'通路基因',protein:'参考蛋白',role:'通路功能组',generation:'喹诺酮代际',chemical_group:'物质大类',domain:'指标类别',assay:'活性检测',docking:'对接计算',mechanism:'机制记录'};
 const byId=new Map(records.nodes.map(n=>[n.id,n])),parents=new Map();
 if(large)for(const e of records.edges){
  if(e.basis==='classification'&&byId.get(e.source)?.kind==='family'&&byId.get(e.target)?.kind==='chemical'){
   if(!parents.has(e.target)||String(e.source)<parents.get(e.target))parents.set(e.target,e.source);
  }
 }
 const groups=new Map();
 for(const n of records.nodes){
  const parent=parents.get(n.id);
  const k=large&&(parent||n.kind==='family')?'family:'+(parent||n.id):n.kind;
  if(!groups.has(k))groups.set(k,{key:k,kind:n.kind,label:parent?byId.get(parent).label:n.kind==='family'&&large?(n.display_name||n.label):(names[n.kind]||n.kind),nodes:[]});
  groups.get(k).nodes.push(n);
 }
 const sorted=[...groups.values()].sort((a,b)=>b.nodes.length-a.nodes.length||a.key.localeCompare(b.key));
 const cells=sorted.map(g=>{
  g.nodes.sort((a,b)=>Number(b.kind==='family')-Number(a.kind==='family')||a.id.localeCompare(b.id));
  const radius=large?Math.max(34,Math.sqrt(g.nodes.length)*16):Math.max(22,Math.sqrt(g.nodes.length)*32);
  return {...g,radius,width:Math.max(large?180:190,radius*2+70),height:Math.max(large?145:125,radius*2+100)};
 });
 const area=cells.reduce((a,c)=>a+c.width*c.height,0),rowWidth=Math.max(...cells.map(c=>c.width),Math.sqrt(area)*1.5);
 let x=0,y=0,rowH=0;const positions={},zones=[];
 for(const c of cells){
  if(x+c.width>rowWidth&&x){x=0;y+=rowH+28;rowH=0;}
  const cx=x+c.width/2,cy=y+c.height/2+10,n=c.nodes.length;
  c.nodes.forEach((node,i)=>{
   const angle=i*2.3999632297,r=n===1?0:Math.sqrt((i+.35)/n)*c.radius;
   positions[node.id]={x:cx+Math.cos(angle)*r,y:cy+Math.sin(angle)*r};
  });
  const chemicalCount=c.nodes.filter(n=>n.kind==='chemical').length;
  zones.push({key:c.key,label:c.label,count:c.key.startsWith('family:')?chemicalCount:n,kind:c.key.startsWith('family:')?'chemical':c.kind,x:x+5,y:y+5,w:c.width-10,h:c.height-10});
  x+=c.width+28;rowH=Math.max(rowH,c.height);
 }
 const maxX=Math.max(0,...Object.values(positions).map(p=>p.x)),maxY=y+rowH;
 for(const p of Object.values(positions)){p.x-=maxX/2;p.y-=maxY/2;}
 for(const z of zones){z.x-=maxX/2;z.y-=maxY/2;}
 if(records.nodes.length<=80&&records.nodes.length>1){
  const ns=records.nodes,velocity=Object.fromEntries(ns.map(n=>[n.id,{x:0,y:0}]));
  // A bounded relaxation makes small relationship maps organic without a live solver.
  for(let tick=0;tick<140;tick++){
   const force=Object.fromEntries(ns.map(n=>[n.id,{x:-positions[n.id].x*.001,y:-positions[n.id].y*.001}]));
   for(let i=0;i<ns.length;i++)for(let j=i+1;j<ns.length;j++){
    const a=positions[ns[i].id],b=positions[ns[j].id],dx=a.x-b.x||.01,dy=a.y-b.y||.01,d2=Math.max(400,dx*dx+dy*dy),d=Math.sqrt(d2),f=10000/d2;
    force[ns[i].id].x+=dx/d*f;force[ns[i].id].y+=dy/d*f;force[ns[j].id].x-=dx/d*f;force[ns[j].id].y-=dy/d*f;
   }
   for(const e of records.edges){
    const a=positions[e.source],b=positions[e.target];if(!a||!b)continue;
    const dx=b.x-a.x,dy=b.y-a.y,d=Math.max(1,Math.hypot(dx,dy)),f=(d-170)*.008;
    force[e.source].x+=dx/d*f;force[e.source].y+=dy/d*f;force[e.target].x-=dx/d*f;force[e.target].y-=dy/d*f;
   }
   for(const n of ns){const v=velocity[n.id],f=force[n.id],p=positions[n.id];v.x=(v.x+f.x)*.7;v.y=(v.y+f.y)*.7;p.x+=Math.max(-8,Math.min(8,v.x));p.y+=Math.max(-8,Math.min(8,v.y));}
  }
 }
 return {positions,zones:large?zones:[],ms:performance.now()-started};
}

// Pinned vis-network owns spring/repulsion simulation. Camera transitions have a
// separate cancellable owner; stabilization never schedules another automatic fit.
// Each view owns its camera, simulation and subscriptions. No iframe or page-wide message bus.
export function createNetworkCanvas(element,send){
const listeners=new AbortController();
const palette={observation:"#285f79",source:"#8978a1",root:'#294c60',hub:'#34596c',chemical_group:'#6c87a0',family:'#6685a0',generation:'#87a1b4',chemical:'#3b8d9b',organism:'#58907b',domain:'#b39067',endpoint:'#b39067',study:'#8f84a8',assay:'#8f84a8',role:'#718e75',gene:'#718e75',protein:'#6c9387',mechanism:'#b48967',docking:'#9692a5'};
const major=n=>['root','hub','chemical_group','family','generation','domain','role'].includes(n.kind)||n.isGroup;
const trim=(s,n=22)=>s?.length>n?s.slice(0,n-1)+'…':s||'';
const fullLabel=n=>trim(n.display_name||n.label||n.name_en||n.id,n.kind==='study'?28:22)+(n.isGroup?'\n'+n.count+' 个成员':n.caption?'\n'+trim(n.caption,22):'');
const safeText=s=>String(s||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let records={nodes:[],edges:[]},positions={},zones=[],selected=null,labelsVisible=true,hovered=null,dragging=[],key='',layoutCacheKey='',large=false,layoutMs=0,updateMs=0;
let labelCandidates=[],neighbors=new Map(),connectedEdges=new Map(),activeSet=new Set(),textCache=new Map(),labelsDirty=true,lastLabelView='',labelPlacements=[];
const reduced=window.matchMedia("(prefers-reduced-motion: reduce)");
let drawStart=0,frameMs=[],metricTimer,requestId=0,motionEnabled=!reduced.matches,viewTransition=null,viewportRight=0;
let physicsFrames=0,lastPhysicsStats=0,interacting=false,restPositions={},dragTrace=null;
let cameraFrame=0,cameraId=0,dataFrame=0,viewportTimer=0,cameraTouched=false,lastScaleSent=null;
let streaming=false,motionChosen=false,initialFit=false;
const nodeRecords=new Map(),edgeRecords=new Map(),nodeIndex=new Map(),edgeIndex=new Map(),majorNodes=new Map(),neighborCounts=new Map();
let viewportWidth=0,viewportHeight=0,fitCount=0,cameraMoves=0,layoutKey='',layoutStyle='';
const cache=new Map(),nodes=new vis.DataSet([]),edges=new vis.DataSet([]);
const graph=new vis.Network(element,{nodes,edges},{
 autoResize:true,layout:{improvedLayout:false},nodes:{chosen:false},
 edges:{arrows:{to:false},smooth:false},
 interaction:{hover:true,hoverConnectedEdges:false,tooltipDelay:350,dragNodes:true,dragView:true,zoomView:true,zoomSpeed:.7,keyboard:{enabled:true,bindToWindow:false,autoFocus:false},selectConnectedEdges:false},
 physics:{enabled:false},manipulation:false
});
function nodeRadius(n){return n.isGroup?22:large?5.5:layoutStyle==="observation"?n.kind==="observation"?18:13:major(n)?14:9}
function toNode(n,p){return {id:n.id,label:'',title:safeText(n.label||n.name_en||n.id),shape:n.kind==='root'?'diamond':'dot',size:nodeRadius(n),borderWidth:n.isGroup?2:0,borderWidthSelected:2,color:{background:palette[n.kind]||'#648598',border:'#fff',highlight:{background:palette[n.kind]||'#648598',border:'#1c576f'},hover:{background:palette[n.kind]||'#648598',border:'#a0c8d6'}},shadow:false,physics:true,x:p.x,y:p.y};}
function toEdge(e){const a=restPositions[e.source],b=restPositions[e.target];return {id:e.id,from:e.source,to:e.target,length:a&&b?Math.max(24,Math.hypot(a.x-b.x,a.y-b.y)):170,title:safeText(e.relation||'关联'),width:large?.55:layoutStyle==="observation"?1.6:1.15,color:{color:large?'rgba(122,150,166,.19)':layoutStyle==="observation"?"rgba(91,134,153,.63)":"rgba(125,155,170,.48)",highlight:'#397c91',hover:'#649bae',inherit:false},dashes:['calculation','similarity','inference'].includes(e.basis),smooth:false,selectionWidth:2,hoverWidth:1};}
function adjacency(){
 neighbors=new Map();connectedEdges=new Map();
 for(const e of records.edges){for(const [a,b] of [[e.source,e.target],[e.target,e.source]]){if(!neighbors.has(a))neighbors.set(a,new Set());neighbors.get(a).add(b);if(!connectedEdges.has(a))connectedEdges.set(a,[]);connectedEdges.get(a).push(e.id);}}
 labelCandidates=[...records.nodes].sort((a,b)=>Number(major(b))-Number(major(a))||(neighbors.get(b.id)?.size||0)-(neighbors.get(a.id)?.size||0)||a.id.localeCompare(b.id));
}
function highlight(){
 activeSet=new Set(selected?[selected,...neighbors.get(selected)||[]]:[]);
 if(selected&&nodes.get(selected))graph.selectNodes([selected],false);else graph.unselectAll();
 labelsDirty=true;graph.redraw();
}
function stats(){
 const sorted=[...frameMs].sort((a,b)=>a-b),p95=sorted.length?sorted[Math.floor((sorted.length-1)*.95)]:0;
 const sample=records.nodes[0]?.id,p=sample&&positions[sample],screen=p&&screenPoint(p);
 send('metrics',{value:{nodes:records.nodes.length,edges:records.edges.length,layout_key:layoutKey,layout_style:layoutStyle,data_revision:requestId,fit_count:fitCount,camera_moves:cameraMoves,camera:{...graph.getViewPosition(),scale:graph.getScale()},layout_ms:+layoutMs.toFixed(2),update_ms:+updateMs.toFixed(2),draw_ms_p95:+p95.toFixed(2),frames:sorted.length,cache_entries:cache.size,view_transition:viewTransition,viewport_right:viewportRight,motion_enabled:motionEnabled,motion_engine:'vis-network/barnesHut',physics_running:!!graph.physics.viewFunction,physics_frames:physicsFrames,drag_release:dragTrace,labels_visible:labelsVisible,labels_drawn:labelsVisible?labelPlacements.length:0,node_captions:records.nodes.slice(0,16).map(fullLabel),position_sample:p?{id:sample,x:+p.x.toFixed(3),y:+p.y.toFixed(3),screen_x:screen.x,screen_y:screen.y}:null,position_samples:records.nodes.slice(0,16).map(n=>{const p=positions[n.id],s=p&&screenPoint(p);return p?{id:n.id,x:p.x,y:p.y,screen_x:s.x,screen_y:s.y}:null;}).filter(Boolean)}});
}
function queueStats(){clearTimeout(metricTimer);metricTimer=setTimeout(stats,250);}
function screenPoint(p){return graph.canvasToDOM(p);}
function labelSize(ctx,text,weight=400){
 const k=weight+':'+text;if(textCache.has(k))return textCache.get(k);
 const lines=text.split('\n');ctx.font=weight+' 12px "Segoe UI","Microsoft YaHei UI","Microsoft YaHei",Arial,sans-serif';
 const v={lines,w:Math.max(...lines.map(l=>ctx.measureText(l).width))+12,h:lines.length*17+6};textCache.set(k,v);return v;
}
function drawZones(ctx){
 if(!large)return;
 for(const z of zones){ctx.fillStyle=(palette[z.kind]||'#7996a6')+'06';ctx.strokeStyle=(palette[z.kind]||'#7996a6')+'19';ctx.lineWidth=1/graph.getScale();ctx.beginPath();ctx.roundRect(z.x,z.y,z.w,z.h,22);ctx.fill();ctx.stroke();}
}
function drawLabels(ctx){
 if(!labelsVisible)return;
 const scale=graph.getScale(),tr=ctx.getTransform(),w=ctx.canvas.clientWidth,h=ctx.canvas.clientHeight,center=graph.getViewPosition();
 for(const id of dragging){positions[id]=graph.getPosition(id);labelsDirty=true;}
 const view=[scale.toFixed(4),center.x.toFixed(1),center.y.toFixed(1),w,h,selected,hovered].join('|');
 ctx.save();ctx.setTransform(tr.a/scale,0,0,tr.d/scale,0,0);ctx.textBaseline='top';
 if(labelsDirty||lastLabelView!==view){
  labelsDirty=false;lastLabelView=view;labelPlacements=[];
  const occupied=new Map(),step=55;
  const compact=element.closest(".graph-workspace")?.querySelector(".graph-toolbar")?.offsetHeight===0;
  const top=compact?4:56,bottom=compact?5:62;
  function reserve(box,force=false){
   if(box.x<3||box.y<top||box.x+box.w>w-3||box.y+box.h>h-bottom)return false;
   const cells=[];for(let x=Math.floor(box.x/step);x<=Math.floor((box.x+box.w)/step);x++)for(let y=Math.floor(box.y/step);y<=Math.floor((box.y+box.h)/step);y++)cells.push(x+','+y);
   if(!force&&cells.some(k=>(occupied.get(k)||[]).some(c=>box.x<c.x+c.w+5&&box.x+box.w>c.x-5&&box.y<c.y+c.h+3&&box.y+box.h>c.y-3)))return false;
   for(const k of cells){if(!occupied.has(k))occupied.set(k,[]);occupied.get(k).push(box);}return true;
  }
  const focused=new Set([selected,hovered,...activeSet].filter(Boolean));
  function* priorityLabels(){
   for(const id of focused){const n=nodeRecords.get(id);if(n)yield n;}
   for(const n of majorNodes.values())if(!focused.has(n.id))yield n;
   if(!large||scale>=.75)for(const n of records.nodes)if(!focused.has(n.id)&&!majorNodes.has(n.id))yield n;
  }
  const prioritized=priorityLabels();
  if(large&&scale<.75&&!selected&&!hovered){
   for(const z of zones){const p=screenPoint({x:z.x+z.w/2,y:z.y}),s=labelSize(ctx,trim(z.label,18),600),box={x:p.x-s.w/2,y:p.y-2,w:s.w,h:s.h};if(reserve(box))labelPlacements.push({...box,...s,weight:600,color:palette[z.kind]||'#54768a',zone:true});}
  }
  for(const n of prioritized){
   const isFocus=n.id===selected||n.id===hovered||activeSet.has(n.id);
   if(large&&!isFocus&&scale<.75&&!major(n))continue;
   if(!large&&!major(n)&&records.nodes.length>85&&!isFocus)continue;
   if(!positions[n.id])continue;
   const p=screenPoint(positions[n.id]);if(p.x<0||p.y<0||p.x>w||p.y>h)continue;
   // On a short canvas keep the names of the surrounding objects visible.
   // The selected observation retains its measurement and stable source ID.
   const shortLeaf=layoutStyle==="observation"&&compact&&h<245&&n.kind!=="observation";
   const text=shortLeaf?fullLabel(n).split("\n")[0]:fullLabel(n);
   const s=labelSize(ctx,text,isFocus?600:400),r=nodeRadius(n)*scale+5;
   const x=Math.max(4,Math.min(p.x-s.w/2,w-s.w-4));
   const choices=[{x,y:p.y+r},{x,y:p.y-r-s.h},{x:p.x+r,y:p.y-s.h/2},{x:p.x-r-s.w,y:p.y-s.h/2}];
   if(layoutStyle==="observation"&&p.y<h*.42)[choices[0],choices[1]]=[choices[1],choices[0]];
   if(shortLeaf){
     const edgeX=p.x<w/2?Math.min(x,8):Math.max(x,w-s.w-8);
     choices.splice(1,0,{x:edgeX,y:choices[0].y});
   }
   let box=choices.map(c=>({...c,w:s.w,h:s.h})).find(c=>reserve(c,n.id===selected||n.id===hovered));
   if(box)labelPlacements.push({...box,...s,weight:isFocus?600:400,color:'#2e5163',dim:!!selected&&!isFocus});
  }
 }
 for(const p of labelPlacements){
  ctx.globalAlpha=p.dim?.4:1;ctx.fillStyle=p.zone?'rgba(247,251,253,.93)':'rgba(255,255,255,.92)';ctx.beginPath();ctx.roundRect(p.x,p.y,p.w,p.h,5);ctx.fill();
  ctx.fillStyle=p.color;ctx.font=p.weight+' 12px "Segoe UI","Microsoft YaHei UI","Microsoft YaHei",Arial,sans-serif';p.lines.forEach((l,i)=>ctx.fillText(l,p.x+6,p.y+3+i*17));
 }
 ctx.restore();
}
graph.on('beforeDrawing',ctx=>{drawStart=performance.now();if(graph.physics.viewFunction||dragging.length){positions=graph.getPositions();labelsDirty=true;if(graph.physics.viewFunction)physicsFrames++;}if(viewTransition?.active){viewTransition.frames++;const s=graph.getScale();if(Math.abs(s-viewTransition.from_scale)>.0001&&Math.abs(s-viewTransition.to_scale)>.0001)viewTransition.intermediate_frames++;}drawZones(ctx);});
graph.on('afterDrawing',ctx=>{
 if(selected&&activeSet.size){ctx.save();ctx.strokeStyle='#40879c';ctx.lineWidth=1.7/graph.getScale();for(const id of connectedEdges.get(selected)||[]){const e=edgeRecords.get(id);if(!e)continue;const a=positions[e.source],b=positions[e.target];if(!a||!b)continue;ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();}ctx.restore();}
 if(dragTrace&&dragTrace.samples.length<180){const ms=performance.now()-dragTrace.started,last=dragTrace.samples.at(-1);if(ms-last.ms>=32&&positions[dragTrace.id])dragTrace.samples.push({ms:+ms.toFixed(1),...positions[dragTrace.id]});}
 drawLabels(ctx);frameMs.push(performance.now()-drawStart);if(frameMs.length>120)frameMs.shift();
 if(motionEnabled&&performance.now()-lastPhysicsStats>1000){lastPhysicsStats=performance.now();queueStats();}
});
function updateScale(){const value=Math.round(graph.getScale()*100);if(value!==lastScaleSent){lastScaleSent=value;send('scale',{value});}labelsDirty=true;}
function cancelCamera(){
 cameraId++;cancelAnimationFrame(cameraFrame);cameraFrame=0;
 if(viewTransition?.active){viewTransition.active=false;viewTransition.cancelled=true;}
}
function interruptCamera(){cameraTouched=true;clearTimeout(viewportTimer);cancelCamera();}
function moveCamera(position,scale,duration=650,reason='fit'){
 cancelCamera();const token=cameraId,revision=requestId,from=graph.getViewPosition(),fromScale=graph.getScale();
 // The explicit in-app motion switch owns animation, including when the OS
 // prefers reduced motion. Start the clock on the first rendered frame.
 duration=motionEnabled?duration:0;
 let previous=0,elapsed=0;
 if(duration)stopMotion();
 const transition=viewTransition={active:duration>0,reason,revision,duration_ms:duration,from_scale:fromScale,to_scale:scale,frames:0,intermediate_frames:0,cancelled:false};
 cameraMoves++;
 function step(now){
  if(token!==cameraId)return;
  if(previous)elapsed+=Math.min(48,Math.max(0,now-previous));previous=now;
  const t=duration?Math.min(1,elapsed/duration):1,ease=t<.5?2*t*t:1-Math.pow(-2*t+2,2)/2;
  graph.moveTo({position:{x:from.x+(position.x-from.x)*ease,y:from.y+(position.y-from.y)*ease},scale:Math.exp(Math.log(fromScale)+(Math.log(scale)-Math.log(fromScale))*ease),animation:false});
  updateScale();
  if(t<1)cameraFrame=requestAnimationFrame(step);
  else{cameraFrame=0;transition.active=false;if(motionEnabled)startMotion();queueStats();}
 }
 if(duration)cameraFrame=requestAnimationFrame(step);else step(performance.now());
 queueStats();
}
function fit(animated=true,reason='fit'){
 const ps=Object.values(positions);if(!ps.length)return;
 const el=element;
 let minX=Infinity,maxX=-Infinity,minY=Infinity,maxY=-Infinity;
 for(const p of ps){minX=Math.min(minX,p.x);maxX=Math.max(maxX,p.x);minY=Math.min(minY,p.y);maxY=Math.max(maxY,p.y);}
 if(large)for(const z of zones){minX=Math.min(minX,z.x);maxX=Math.max(maxX,z.x+z.w);minY=Math.min(minY,z.y);maxY=Math.max(maxY,z.y+z.h);}
 const compact=element.closest(".graph-workspace")?.querySelector(".graph-toolbar")?.offsetHeight===0;
 const paddingY=compact?42:layoutStyle==="observation"?184:145;
 const scale=Math.max(.02,Math.min(1.35,(el.clientWidth-viewportRight-90)/(maxX-minX+70),(el.clientHeight-paddingY)/(maxY-minY+70)));
 fitCount++;
 // Express the inset as a world-space center, so an interrupted transition resumes
 // from the actual camera, rather than reapplying vis-network's previous offset.
 moveCamera({x:(minX+maxX)/2+viewportRight/(2*scale),y:(minY+maxY)/2-4/scale},scale,animated?650:0,reason);
}
function receiveViewport(v){
 if(!v||!Number.isFinite(v.right))return false;
 const width=Number.isFinite(v.width)?v.width:viewportWidth,height=Number.isFinite(v.height)?v.height:viewportHeight;
 const changed=Math.abs(v.right-viewportRight)>1||Math.abs(width-viewportWidth)>1||Math.abs(height-viewportHeight)>1;
 viewportRight=Math.max(0,v.right);viewportWidth=width;viewportHeight=height;return changed;
}
graph.on('click',p=>{if(p.nodes.length)send('node',{id:p.nodes[0]});else if(p.edges.length)send('edge',{id:p.edges[0]});});
graph.on('doubleClick',p=>{if(p.nodes.length)send('expand',{id:p.nodes[0]});});
graph.on('hoverNode',p=>{hovered=p.node;labelsDirty=true;graph.redraw();});
graph.on('blurNode',()=>{hovered=null;labelsDirty=true;graph.redraw();});
graph.on('zoom',()=>{interruptCamera();if(motionEnabled)startMotion();updateScale();queueStats();});
graph.on('dragStart',p=>{interruptCamera();interacting=true;dragging=p.nodes;frameMs=[];if(motionEnabled)startMotion();});
graph.on('dragEnd',p=>{
 positions=graph.getPositions();
 if(dragging.length){
  // Relocate only the dragged node's weak framing anchor. Keep every link's
  // original rest length, so release retains tension and native damped recoil.
  for(const id of dragging)restPositions[id]={...positions[id]};
  dragTrace={id:dragging[0],started:performance.now(),samples:[{ms:0,...positions[dragging[0]]}]};
 }
 savePositions();dragging=[];interacting=false;labelsDirty=true;if(motionEnabled)startMotion();queueStats();
});
graph.on('startStabilizing',()=>{send('running',{value:motionEnabled});queueStats();});
graph.on('stabilized',()=>{if(graph.physics.viewFunction)return;positions=graph.getPositions();savePositions();labelsDirty=true;send('running',{value:false});graph.redraw();queueStats();});
function savePositions(){if(!large&&cache.has(layoutCacheKey)&&records.nodes.length)cache.get(layoutCacheKey).positions=structuredClone(positions);}
function physicsOptions(){
 return {enabled:false,solver:'barnesHut',stabilization:{enabled:false,fit:false},timestep:.5,adaptiveTimestep:false,maxVelocity:large?12:20,minVelocity:large?.12:.08,
  barnesHut:{theta:large?.9:.5,gravitationalConstant:large?-180:-1600,centralGravity:0,springLength:170,springConstant:large?.008:.035,damping:large?.22:.12,avoidOverlap:large?0:.25},
  // Weak native forces retain each view's initial framing and the large sphere.
  // Positions are integrated only by vis-network; links remain real springs.
  wind:id=>{const p=graph.getPosition(id),r=restPositions[id],k=large?.015:.02;return r?{x:(r.x-p.x)*k,y:(r.y-p.y)*k}:{x:0,y:0};}};
}
function stopMotion(){
 graph.setOptions({physics:{enabled:false}});graph.stopSimulation();positions=graph.getPositions();
 labelsDirty=true;send('running',{value:false});graph.redraw();queueStats();
}
function startMotion(){
 if(!motionEnabled||document.hidden||!records.nodes.length||viewTransition?.active)return;
 graph.setOptions({physics:{enabled:true}});graph.startSimulation();queueStats();
}
function toggleMotion(){
 motionChosen=true;motionEnabled=!motionEnabled;
 send('motion',{enabled:motionEnabled});
 if(motionEnabled)startMotion();else{cancelCamera();stopMotion();savePositions();}
 queueStats();
}
reduced.addEventListener("change",event=>{
 if(motionChosen)return;
 motionEnabled=!event.matches&&!large;
 if(motionEnabled)startMotion();else{cancelCamera();stopMotion();savePositions()}
 send("motion",{enabled:motionEnabled})
},{signal:listeners.signal});
document.addEventListener('visibilitychange',()=>{if(document.hidden){cancelCamera();stopMotion();}else if(motionEnabled)startMotion();},{signal:listeners.signal});

// Apply only changed canvas records. Source records and group membership remain
// in the parent; existing nodes retain their position and camera throughout a stream.
function putRecord(map,index,list,value){
 const at=index.get(value.id);
 if(at===undefined){index.set(value.id,list.length);list.push(value);}else list[at]=value;
 map.set(value.id,value);
}
function removeRecord(map,index,list,id){
 const at=index.get(id);if(at===undefined)return;
 const tail=list.pop();if(at<list.length){list[at]=tail;index.set(tail.id,at);}
 map.delete(id);index.delete(id);
}
function linkAdjacency(edge,delta){
 for(const [a,b] of [[edge.source,edge.target],[edge.target,edge.source]]){
  if(!neighborCounts.has(a))neighborCounts.set(a,new Map());
  const counts=neighborCounts.get(a),count=(counts.get(b)||0)+delta;
  if(!neighbors.has(a))neighbors.set(a,new Set());
  if(count>0){counts.set(b,count);neighbors.get(a).add(b);}else{counts.delete(b);neighbors.get(a).delete(b);}
  if(!connectedEdges.has(a))connectedEdges.set(a,new Set());
  if(delta>0)connectedEdges.get(a).add(edge.id);else connectedEdges.get(a).delete(edge.id);
 }
}
function newPosition(node,index){
 const cached=cache.get(layoutKey)?.positions?.[node.id];if(cached)return {...cached};
 const angle=index*2.3999632297,r=large?Math.sqrt(index+.5)*18:Math.max(100,Math.sqrt(index+.5)*85);
 return {x:Math.cos(angle)*r,y:Math.sin(angle)*r};
}
function applyPatch(message){
 const begin=performance.now(),reset=!!message.reset||layoutKey!==message.layoutKey;
 if(reset){
  stopMotion();savePositions();cancelCamera();clearTimeout(viewportTimer);cancelAnimationFrame(dataFrame);
  records={nodes:[],edges:[]};nodeRecords.clear();edgeRecords.clear();nodeIndex.clear();edgeIndex.clear();majorNodes.clear();neighborCounts.clear();neighbors.clear();connectedEdges.clear();
  edges.clear();nodes.clear();positions={};restPositions={};zones=[];textCache.clear();layoutKey=message.layoutKey;layoutCacheKey=layoutKey;cameraTouched=false;initialFit=false;viewTransition=null;hovered=null;dragging=[];interacting=false;large=false;
  if(!motionChosen){motionEnabled=!reduced.matches;send('motion',{enabled:motionEnabled});}
 }
 requestId++;selected=message.selected;labelsVisible=message.labelsVisible!==false;receiveViewport(message.viewport);
 const removeEdges=message.removeEdges||[],removeNodes=message.removeNodes||[];
 for(const id of removeEdges){const old=edgeRecords.get(id);if(old)linkAdjacency(old,-1);removeRecord(edgeRecords,edgeIndex,records.edges,id);}
 if(removeEdges.length)edges.remove(removeEdges);
 for(const id of removeNodes){removeRecord(nodeRecords,nodeIndex,records.nodes,id);majorNodes.delete(id);delete positions[id];delete restPositions[id];}
 if(removeNodes.length)nodes.remove(removeNodes);
 const incomingNodes=message.nodes||[],incomingEdges=message.edges||[],wasLarge=large,wasEmpty=!records.nodes.length;
 const additions=incomingNodes.filter(n=>!nodeRecords.has(n.id));large=records.nodes.length+additions.length>250;
 if(large&&!motionChosen&&motionEnabled){motionEnabled=false;stopMotion();send('motion',{enabled:false});}
 let initial=null;
 if(wasEmpty&&additions.length){
  initial=planNetworkLayout({nodes:additions,edges:incomingEdges});layoutMs=initial.ms;layoutStyle=initial.style||'grouped';zones=initial.zones;
  if(!large&&!cache.has(layoutKey)){cache.set(layoutKey,initial);if(cache.size>8)cache.delete(cache.keys().next().value);}
 }
 const nodeUpdates=[];
 for(const n of incomingNodes){
  const old=nodeRecords.get(n.id),p=old?graph.getPosition(n.id):(cache.get(layoutKey)?.positions?.[n.id]||initial?.positions[n.id]||newPosition(n,records.nodes.length));
  positions[n.id]=p;if(!old)restPositions[n.id]={...p};
  putRecord(nodeRecords,nodeIndex,records.nodes,n);if(major(n))majorNodes.set(n.id,n);else majorNodes.delete(n.id);
  nodeUpdates.push(toNode(n,p));
 }
 if(nodeUpdates.length)nodes.update(nodeUpdates);
 if(reset||large!==wasLarge)graph.setOptions({physics:physicsOptions(),interaction:{hideEdgesOnDrag:large,hideEdgesOnZoom:large},edges:{smooth:false}});
 const edgeUpdates=[];
 for(const edge of incomingEdges){
  const old=edgeRecords.get(edge.id);if(old)linkAdjacency(old,-1);
  putRecord(edgeRecords,edgeIndex,records.edges,edge);linkAdjacency(edge,1);edgeUpdates.push(toEdge(edge));
 }
 if(edgeUpdates.length)edges.update(edgeUpdates);
 labelCandidates=records.nodes;labelsDirty=true;
 if(selected)activeSet=new Set([selected,...neighbors.get(selected)||[]]);else activeSet.clear();
 if(selected&&nodes.get(selected))graph.selectNodes([selected],false);
 updateMs=performance.now()-begin;
 if(!initialFit&&records.nodes.length){
  initialFit=true;dataFrame=requestAnimationFrame(()=>{dataFrame=0;if(!cameraTouched)fit(false,'initial');if(motionEnabled)startMotion();queueStats();});
 }else if(motionEnabled&&!graph.physics.viewFunction&&!viewTransition?.active)startMotion();
 graph.redraw();queueStats();
 send('applied',{sequence:message.sequence});
}
function receive(m){
 if(listeners.signal.aborted)return;
 if(m.type==='hello'){send('ready');send('motion',{enabled:motionEnabled});return;}
 if(m.type==='patch'){applyPatch(m);return;
 }else if(m.type==='stream'){streaming=!!m.streaming;queueStats();
 }else if(m.type==='selection'){selected=m.selected;labelsVisible=m.labelsVisible!==false;highlight();queueStats();}
 else if(m.type==='fit'){interruptCamera();fit(true,'fit-button');}
 else if(m.type==='viewport'&&receiveViewport(m)){
  // Drawer CSS resizing emits many observations. Fit once at the final dimensions.
  clearTimeout(viewportTimer);
  viewportTimer=setTimeout(()=>{if(!interacting)fit(true,'viewport');},150);
 }
 else if(m.type==='zoom'){
  const base=viewTransition?.active&&viewTransition.reason==='zoom'?viewTransition.to_scale:graph.getScale();
  interruptCamera();frameMs=[];moveCamera(graph.getViewPosition(),Math.max(.02,Math.min(6,base*m.factor)),200,'zoom');
 }
 else if(m.type==='physics')toggleMotion();
 else if(m.type==='export'){graph.redraw();send('png',{value:element.querySelector('canvas').toDataURL('image/png')});}
}
// Let layout measure the mounted surface before sending the first patch.
return {receive,destroy(){
 listeners.abort();cancelCamera();cancelAnimationFrame(dataFrame);
 clearTimeout(metricTimer);clearTimeout(viewportTimer);
 graph.destroy();
}};
}
