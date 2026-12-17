import {draw2d} from "./canvas2d.js";
import {cameraTransition,cameraViewport,centeredCamera} from './camera.mjs';
import {hash} from './layout-engine.mjs';
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const rgb=c=>[1,3,5].map(i=>parseInt(c.slice(i,i+2),16)/255);
// Same displacement as move() in the shaders, so labels, picking and pinning use drawn positions.
const drift=(x,y,t,level)=>[Math.sin(y*.023+t*.7)*level*2,Math.cos(x*.021+t*.5)*level*2];
export class CatalogRenderer{
 constructor(canvas,overlay,{onSelect,onStats,onMove,onExpand}){
  Object.assign(this,{canvas,overlay,onSelect,onStats,onMove,onExpand});this.ctx=overlay.getContext('2d');this.gl=canvas.getContext('webgl2',{alpha:true,antialias:true,preserveDrawingBuffer:true});
  this.nodes=[];this.edges=[];this.camera={x:0,y:0,z:1};this.baseZoom=1;this.paddingRight=370;this.selected=new Set();this.near=new Set();this.labels=true;this.motion=false;this.motionLevel=0;this.frameTime=0;this.edgeOpacity=.085;this.nodeScale=1;this.labelsList=[];this.durations=[];this.frameIntervals=[];this.cameraMs=0;this.lastStats=0;
  // Wheel, pan, drag and zoom gestures bump userCameraVersion, so a layout reply never moves a camera
  // the user moved meanwhile. manualCamera marks a user-set view that resizes keep instead of refitting.
  this.userCameraVersion=0;this.manualCamera=false;
  this.reducedQuery=matchMedia('(prefers-reduced-motion: reduce)');this.reduced=this.reducedQuery.matches;this.onReduced=e=>{this.reduced=e.matches;};this.reducedQuery.addEventListener?.('change',this.onReduced);this.animateCamera=!this.reduced;
  this.focusLevel=0;this.focusTarget=0;this.curveSegments=20;this.focusReturnView=null;this.restoreTarget=null;
  if(this.gl){try{this.initGL()}catch{this.gl=null}}
  this.canvas.dataset.engine=this.gl?'webgl2':'canvas2d';
  this.bind();this.resizeObserver=new ResizeObserver(()=>this.resize());this.resizeObserver.observe(canvas.parentElement);this.resize();
 }
 initGL(){const gl=this.gl;
  const compile=(type,src)=>{const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));return s;};
  const program=(vs,fs)=>{const p=gl.createProgram();gl.attachShader(p,compile(gl.VERTEX_SHADER,vs));gl.attachShader(p,compile(gl.FRAGMENT_SHADER,fs));gl.linkProgram(p);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));return p;};
  const common=`precision highp float;uniform vec2 uViewport;uniform vec3 uCamera;uniform float uTime;uniform float uMotion;uniform float uFocus;vec2 move(vec2 p){return p+vec2(sin(p.y*.023+uTime*.7),cos(p.x*.021+uTime*.5))*uMotion*2.;}vec4 project(vec2 p){vec2 s=(p-uCamera.xy)*uCamera.z+uViewport*.5;return vec4(s.x/uViewport.x*2.-1.,1.-s.y/uViewport.y*2.,0.,1.);}`;
  this.pointProgram=program(`#version 300 es\n${common}
   in vec2 aPos;in vec3 aColor;in float aSize;in float aFlag;in float aKind;in float aAlpha;
   uniform float uDpr;uniform float uScale;out vec4 vColor;out float vKind;out float vFlag;out float vHub;
   void main(){
    float f=mod(aFlag,10.);gl_Position=project(aFlag>=10.?aPos:move(aPos));
    float size=aSize*clamp(pow(uCamera.z,.22),.65,1.8);
    if(f>.5)size=mix(size,max(size,5.5),uFocus);
    if(f>1.5)size=mix(size,max(size,13.),uFocus);
    gl_PointSize=size*uDpr*uScale;
    // Preserve a quiet map of the other clusters while making paths readable.
    float alpha=mix(aAlpha,f>1.5?1.:f>.5?.96:aAlpha*.32,uFocus);
    vColor=vec4(aColor,alpha);vKind=mod(aKind,4.);vHub=floor(aKind/4.);vFlag=f;
   }`, `#version 300 es
   precision mediump float;in vec4 vColor;in float vKind;in float vFlag;in float vHub;out vec4 outColor;
   void main(){
    vec2 p=gl_PointCoord-.5;float d=length(p);if(vKind>1.5)d=max(abs(p.x),abs(p.y));if(d>.5)discard;
    float a=smoothstep(.5,.38,d);if(vKind>.5&&vKind<1.5&&vFlag<1.5)a*=smoothstep(.13,.24,d);
    vec3 c=vColor.rgb;
    if(vFlag>1.5&&d>.28)c=d>.39?vec3(1.,1.,.867):vec3(.12,.29,.35);
    if(vHub>.5&&vFlag<1.5)c=mix(c,vec3(.97,.99,1.),smoothstep(.22,.3,d)*(1.-smoothstep(.34,.43,d))*.85);
    outColor=vec4(c,vColor.a*a);
   }`);
  this.lineProgram=program(`#version 300 es\n${common}
   in vec2 aFrom;in vec2 aTo;in vec3 aColorFrom;in vec3 aColorTo;in float aFlag;in float aBend;in float aWeight;
   uniform float uOpacity;uniform float uSegments;uniform float uStrokeWidth;out vec4 vColor;out float vSide;
   void main(){
    bool stroke=uStrokeWidth>0.;
    float t=(stroke?floor(float(gl_VertexID)*.5):float(gl_VertexID))/uSegments;
    vSide=stroke?mod(float(gl_VertexID),2.)*2.-1.:0.;
    vec2 a=mod(floor(aFlag/2.),2.)>.5?aFrom:move(aFrom),b=aFlag>=4.?aTo:move(aTo),d=b-a;
    float len=max(length(d),.001);
    vec2 control=(a+b)*.5+vec2(-d.y,d.x)/len*min(560.,len*abs(aBend))*sign(aBend);
    vec2 pos=(1.-t)*(1.-t)*a+2.*(1.-t)*t*control+t*t*b;
    if(stroke){vec2 tangent=(1.-t)*(control-a)+t*(b-control);vec2 normal=vec2(-tangent.y,tangent.x)/max(length(tangent),.001);pos+=normal*vSide*uStrokeWidth*.5/uCamera.z;}
    gl_Position=project(pos);
    bool selected=mod(aFlag,2.)>.5;
    float base=uOpacity*aWeight;
    // Background links dim during a focus but stay faintly visible.
    float alpha=mix(base,selected?max(.82,min(.94,uOpacity*10.)):base*.3,uFocus);
    // A continuous endpoint-color blend helps follow links between categories.
    vec3 c=mix(aColorFrom,aColorTo,t);
    if(selected)c=mix(c,vec3(.12,.24,.29),uFocus*.45);
    vColor=vec4(c,alpha);
   }`, `#version 300 es\nprecision mediump float;uniform highp float uStrokeWidth;in vec4 vColor;in float vSide;out vec4 outColor;void main(){float coverage=uStrokeWidth>0.?1.-smoothstep(1.-fwidth(vSide),1.,abs(vSide)):1.;outColor=vec4(vColor.rgb,vColor.a*coverage);}`);
  const locations=new Map();this.uniform=(p,name)=>{let map=locations.get(p);if(!map)locations.set(p,map=new Map());if(!map.has(name))map.set(name,gl.getUniformLocation(p,name));return map.get(name);};
  const setup=(program,fields,stride,divisor)=>{const vao=gl.createVertexArray();gl.bindVertexArray(vao);const buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);let offset=0;for(const [name,size]of fields){const at=gl.getAttribLocation(program,name);gl.enableVertexAttribArray(at);gl.vertexAttribPointer(at,size,gl.FLOAT,false,stride*4,offset*4);gl.vertexAttribDivisor(at,divisor);offset+=size;}return {vao,buffer};};
  const lineFields=[['aFrom',2],['aTo',2],['aColorFrom',3],['aColorTo',3],['aFlag',1],['aBend',1],['aWeight',1]];
  this.points=setup(this.pointProgram,[['aPos',2],['aColor',3],['aSize',1],['aFlag',1],['aKind',1],['aAlpha',1]],9,0);this.lines=setup(this.lineProgram,lineFields,13,1);this.focusLines=setup(this.lineProgram,lineFields,13,1);gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
 }
 setData(nodes,edges,positions,degree,modules,anchors,groups,regions,layoutMs,neighborhoods,overview,edgeStyle,{reset=false}={}){
  // The user can drag, pin or import positions while the Worker runs. Objects already
  // drawn keep their latest coordinates rather than the copy sent with the request.
  if(!reset&&this.index&&this.positions)for(let i=0;i<nodes.length;i++){const previous=this.index.get(nodes[i].id);if(previous!==undefined){positions[2*i]=this.positions[2*previous];positions[2*i+1]=this.positions[2*previous+1];}}
  Object.assign(this,{nodes,edges,positions,degree,modules,anchors,groups,regions,layoutMs,neighborhoods,overview,edgeStyle});this.index=new Map(nodes.map((n,i)=>[n.id,i]));this.colors=Object.fromEntries(modules.map(m=>[m.id,rgb(m.color)]));
  // A drag in progress continues on the same object, found again by id.
  if(this.pointer?.id!==undefined){const i=this.index.get(this.pointer.id);if(i===undefined)this.pointer=null;else this.pointer.i=i;}
  this.scope=this.nextScope?.owner===edges?this.nextScope:null;
  this.prepare();this.updateNeighbors();this.upload();this.request();
 }
 prepare(){
  // Everything here depends on the layout only, so selection reuses it.
  const n=this.nodes.length,e=this.edges.length,degree=this.degree,look=new Float32Array(n*6);
  for(let i=0;i<n;i++){
   const node=this.nodes[i],c=this.colors[node.kind],d=degree[i],variation=.65+(hash(node.id)%100)/155;
   const hub=d>=35||(node.kind==='chemical'&&d>=8),size=(hub?Math.min(9,5.5+Math.log2(d)*.23):['observation','activity'].includes(node.kind)?2.65:2.65+Math.log2(1+d)*.46)*variation,depth=hub?.86:1;
   look[i*6]=c[0]*depth;look[i*6+1]=c[1]*depth;look[i*6+2]=c[2]*depth;look[i*6+3]=size;look[i*6+4]=(['taxa','species'].includes(node.kind)?1:['endpoint','source','assay'].includes(node.kind)?2:0)+(hub?4:0);look[i*6+5]=hub?.96:.75+Math.min(.20,Math.log2(1+d)*.07);
  }
  // Incident edges per node (compressed rows): selection touches only its own edges.
  const ends=new Int32Array(e*2),start=new Int32Array(n+1);
  for(let k=0;k<e;k++){const a=this.index.get(this.edges[k].source)??-1,b=this.index.get(this.edges[k].target)??-1;ends[2*k]=a;ends[2*k+1]=b;if(a>=0&&b>=0){start[a+1]++;start[b+1]++;}}
  for(let i=0;i<n;i++)start[i+1]+=start[i];
  const fill=start.slice(0,n),incident=new Int32Array(start[n]);
  for(let k=0;k<e;k++){const a=ends[2*k],b=ends[2*k+1];if(a>=0&&b>=0){incident[fill[a]++]=k;incident[fill[b]++]=k;}}
  const byDegree=Int32Array.from({length:n},(_,i)=>i).sort((a,b)=>degree[b]-degree[a]||a-b);
  Object.assign(this,{look,edgeEnds:ends,incidentStart:start,incidentEdges:incident,degreeOrder:byDegree});
 }
 setScope(scope){
  this.nextScope=scope;
  if(!this.positions||scope&&scope.owner!==this.edges||scope===this.scope)return;
  this.scope=scope;this.updateNeighbors();this.upload();this.request();
 }
 updateNeighbors(){
  this.pendingClear=false;this.fadingSelected=null;this.near=new Set(this.selected);if(!this.incidentStart)return;
  const n=this.nodes.length,state=new Uint8Array(n),seen=new Uint8Array(this.edges.length),focus=[];
  for(const id of this.selected){const i=this.index.get(id);if(i!==undefined)state[i]=2;}
  for(const id of this.selected){const i=this.index.get(id);if(i===undefined)continue;
   for(let s=this.incidentStart[i];s<this.incidentStart[i+1];s++){const k=this.incidentEdges[s];if(seen[k]||this.scope&&!this.scope.edges.has(k))continue;seen[k]=1;focus.push(k);
    for(const j of [this.edgeEnds[2*k],this.edgeEnds[2*k+1]]){this.near.add(this.nodes[j].id);if(!state[j])state[j]=1;}}
  }
  this.jointLabels=null;
  if(this.scope?.joined){
   // Label the chosen substances before their shared objects. A row's short
   // endpoint name is often repeated on many observations in a cluster.
   const priority=new Set([...this.scope.chemicals,...this.selected,...this.scope.shared]);
   this.jointLabels=[];
   for(const id of priority){
    if(!this.scope.nodes.has(id))continue;
    const i=this.index.get(id);if(i===undefined)continue;
    this.jointLabels.push(i);
    this.near.add(id);if(!state[i])state[i]=1;
   }
  }
  // Labels: selected, then neighbors, then the rest, each by degree. Points: selected drawn last.
  const labels=new Int32Array(n),points=new Int32Array(n);let at=0;
  for(let i=0;i<n;i++)if(state[i]===2)labels[at++]=i;
  for(const level of [1,0])for(const i of this.degreeOrder)if(state[i]===level)labels[at++]=i;
  at=0;for(const level of [0,1,2])for(let i=0;i<n;i++)if(state[i]===level)points[at++]=i;
  this.contextPointCount=state.reduce((sum,s)=>sum+(s?0:1),0);
  Object.assign(this,{nodeState:state,focusEdges:focus.sort((a,b)=>a-b),labelOrder:labels,pointOrder:points});
 }
 upload(){
  const gl=this.gl;if(!this.positions||!this.look)return;
  const n=this.nodes.length,pos=this.positions,look=this.look,state=this.nodeState,order=this.pointOrder,ends=this.edgeEnds;
  const points=this.pointData?.length===n*9?this.pointData:new Float32Array(n*9);this.pointSlots=this.pointSlots?.length===n?this.pointSlots:new Int32Array(n);
  // Draw selected objects last, without sorting/rebuilding layers while dragging.
  for(let slot=0;slot<n;slot++){
   const i=order[slot],o=slot*9,s=i*6;this.pointSlots[i]=slot;
   points[o]=pos[2*i];points[o+1]=pos[2*i+1];points[o+2]=look[s];points[o+3]=look[s+1];points[o+4]=look[s+2];points[o+5]=look[s+3];points[o+6]=state[i]+(this.nodes[i].pinned?10:0);points[o+7]=look[s+4];points[o+8]=look[s+5];
   if(this.scope){
    const id=this.nodes[i].id;
    if(!this.scope.nodes.has(id))points[o+8]=.05;
    else if(this.scope.joined){
     const size=this.scope.chemicals.has(id)?15:this.scope.shared.has(id)?11:5;
     points[o+5]=Math.max(size,points[o+5]);points[o+8]=1;
    }
   }
  }
  // The Worker keeps rare bridges and short actual neighborhoods and limits hub
  // spokes. Selection always restores every loaded incident edge, so sampling
  // never hides the inspected relation.
  const list=[];
  const eligible=this.scope?this.scope.edges:this.overview;
  for(const k of eligible){
   const a=ends[2*k],b=ends[2*k+1];
   if(a>=0&&b>=0&&state[a]!==2&&state[b]!==2)list.push(k);
   if(this.scope&&list.length>=10500)break;
  }
  const contextCount=list.length;for(const k of this.focusEdges)list.push(k);
  const lines=new Float32Array(list.length*13),start=new Int32Array(n+1);
  for(let line=0;line<list.length;line++){
   const k=list[line],a=ends[2*k],b=ends[2*k+1],ca=this.colors[this.nodes[a].kind],cb=this.colors[this.nodes[b].kind],cross=this.groups[a]!==this.groups[b],o=line*13;
   const repeats=Math.max(this.degree[a],this.degree[b]),weight=this.scope?(this.scope.joined&&this.scope.edges.size<350?5:3.4):this.edgeStyle[2*k+1]*(cross?clamp(6/Math.sqrt(Math.max(1,repeats)),.18,.55):1);
   lines[o]=pos[2*a];lines[o+1]=pos[2*a+1];lines[o+2]=pos[2*b];lines[o+3]=pos[2*b+1];lines[o+4]=ca[0];lines[o+5]=ca[1];lines[o+6]=ca[2];lines[o+7]=cb[0];lines[o+8]=cb[1];lines[o+9]=cb[2];
   lines[o+10]=(line>=contextCount?1:0)+(this.nodes[a].pinned?2:0)+(this.nodes[b].pinned?4:0);lines[o+11]=this.edgeStyle[2*k];lines[o+12]=weight;
   start[a+1]++;start[b+1]++;
  }
  // Line endpoints per node (line*2+end), used to move only a dragged node's edges.
  for(let i=0;i<n;i++)start[i+1]+=start[i];
  const fill=start.slice(0,n),slots=new Int32Array(list.length*2);
  for(let line=0;line<list.length;line++){const k=list[line];slots[fill[ends[2*k]]++]=line*2;slots[fill[ends[2*k+1]]++]=line*2+1;}
  this.lineSlotStart=start;this.lineSlots=slots;this.focusEdgeCount=list.length-contextCount;this.contextEdgeCount=contextCount;
  const focusLines=lines.subarray(contextCount*13);
  this.drawnIndices=list;this.pointData=points;this.lineData=lines;this.focusLineData=focusLines;
  if(gl){  gl.bindBuffer(gl.ARRAY_BUFFER,this.points.buffer);gl.bufferData(gl.ARRAY_BUFFER,points,gl.DYNAMIC_DRAW);gl.bindBuffer(gl.ARRAY_BUFFER,this.lines.buffer);gl.bufferData(gl.ARRAY_BUFFER,lines,gl.DYNAMIC_DRAW);gl.bindBuffer(gl.ARRAY_BUFFER,this.focusLines.buffer);gl.bufferData(gl.ARRAY_BUFFER,focusLines,gl.DYNAMIC_DRAW);}
  this.stats={nodes:n,edges:this.edges.length,drawnEdges:list.length,highlightedEdges:this.focusEdgeCount,bufferMB:(points.byteLength+lines.byteLength+focusLines.byteLength)/1048576,layoutMs:this.layoutMs};this.emitStats(true);
 }
 updateNode(index){
  // Dragging changes coordinates and pin flags only. Reuse the sampled graph,
  // colors, routing and typed buffers rather than rebuilding them on every move.
  const started=performance.now(),gl=this.gl,offset=this.pointSlots[index]*9,pinned=Boolean(this.nodes[index].pinned),x=this.positions[2*index],y=this.positions[2*index+1];
  this.pointData[offset]=x;this.pointData[offset+1]=y;this.pointData[offset+6]=this.pointData[offset+6]%10+(pinned?10:0);
  if(gl){  gl.bindBuffer(gl.ARRAY_BUFFER,this.points.buffer);gl.bufferSubData(gl.ARRAY_BUFFER,offset*4,this.pointData.subarray(offset,offset+9));}
  const from=this.lineSlotStart[index],to=this.lineSlotStart[index+1];let focusChanged=false,low=Infinity,high=-1;
  for(let s=from;s<to;s++){const code=this.lineSlots[s],line=code>>1,end=code&1,k=line*13,bit=end?4:2;
   this.lineData[k+end*2]=x;this.lineData[k+end*2+1]=y;
   this.lineData[k+10]=pinned?this.lineData[k+10]|bit:this.lineData[k+10]&~bit;focusChanged||=line>=this.contextEdgeCount;low=Math.min(low,line);high=Math.max(high,line);
  }
  if(gl&&to>from){gl.bindBuffer(gl.ARRAY_BUFFER,this.lines.buffer);
   // Hubs upload one contiguous span of their lines instead of the whole buffer.
   if(to-from>24)gl.bufferSubData(gl.ARRAY_BUFFER,low*13*4,this.lineData.subarray(low*13,(high+1)*13));
   else for(let s=from;s<to;s++){const k=(this.lineSlots[s]>>1)*13;gl.bufferSubData(gl.ARRAY_BUFFER,k*4,this.lineData.subarray(k,k+13));}
  }
  if(gl&&focusChanged){gl.bindBuffer(gl.ARRAY_BUFFER,this.focusLines.buffer);gl.bufferSubData(gl.ARRAY_BUFFER,0,this.focusLineData);}
  this.dragDurations||=[];this.dragDurations.push(performance.now()-started);if(this.dragDurations.length>240)this.dragDurations.shift();
 }
 setPinned(index,on){
  // Fold the current drift into the position, so pinning or releasing during motion keeps the node where it is drawn.
  const node=this.nodes[index];if(!node||Boolean(node.pinned)===on)return;
  if(this.motionLevel){const x=this.positions[2*index],y=this.positions[2*index+1],[dx,dy]=drift(x,y,this.frameTime/1000,this.motionLevel),sign=on?1:-1;this.positions[2*index]=x+dx*sign;this.positions[2*index+1]=y+dy*sign;}
  node.pinned=on;this.updateNode(index);this.request();
 }
 setMotion(on){on=Boolean(on);if(on===this.motion)return;this.motion=on;this.motionRamp={from:this.motionLevel,to:on?1:0,start:performance.now(),duration:on?900:650};this.request();}
 noteUserCamera(){this.userCameraVersion++;}
 resize(){
  const r=this.canvas.parentElement.getBoundingClientRect(),dpr=Math.min(2,devicePixelRatio||1),padding=r.width<700?40:this.panelClosed?74:r.width<850?315:r.width<1100?345:380;
  const sized=r.width!==this.width||r.height!==this.height||dpr!==this.dpr;if(!sized&&padding===this.paddingRight){this.request();return;}
  // An untouched overview refits; any other view keeps the world point at the centre of the usable area.
  const overview=this.positions?.length&&!this.selected.size&&!this.manualCamera&&Math.abs((this.transition?.target?.z??this.camera.z)/this.baseZoom-1)<.03;
  const before=this.width?{view:this.viewport(),width:this.width,height:this.height}:null;
  this.paddingRight=padding;
  if(sized){this.width=r.width;this.height=r.height;this.dpr=dpr;for(const c of [this.canvas,this.overlay]){c.width=r.width*dpr;c.height=r.height*dpr;}this.ctx.setTransform(dpr,0,0,dpr,0,0);}
  if(overview)this.fit(false);
  else if(before&&this.positions?.length){
   const after=this.viewport(),dx=before.view.centerX-before.width/2-(after.centerX-this.width/2),dy=before.view.centerY-before.height/2-(after.centerY-this.height/2),shift=v=>v&&{x:v.x+dx/v.z,y:v.y+dy/v.z,z:v.z};
   if(this.transition){this.camera=this.transition.target;this.transition=null;this.restoreTarget=null;}
   this.camera=shift(this.camera);this.focusReturnView=shift(this.focusReturnView);
  }
  this.request();
 }
 viewport(){
  const narrow=this.width<=700;
  return cameraViewport(this.width,this.height,narrow?{
   left:18,right:18,top:Math.min(170,this.height*.31),bottom:Math.min(187,this.height*.33)
  }:{left:28,right:this.paddingRight,top:140,bottom:105});
 }
 fit(animate=true){if(!this.positions?.length)return;this.manualCamera=false;let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;for(let i=0;i<this.positions.length;i+=2){minX=Math.min(minX,this.positions[i]);maxX=Math.max(maxX,this.positions[i]);minY=Math.min(minY,this.positions[i+1]);maxY=Math.max(maxY,this.positions[i+1]);}const v=this.viewport();const z=Math.min(v.width/(maxX-minX+50),v.height/(maxY-minY+50));this.baseZoom=z;const target=centeredCamera({x:(minX+maxX)/2,y:(minY+maxY)/2},z,v,this.width,this.height);if(this.selected.size)this.focusReturnView={...target};this.to(target,animate);}
 fitScope(animate=true){
  const scope=this.scope;
  if(!scope?.joined||!scope.nodes.size||!this.positions)return false;
  let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
  for(const id of scope.nodes){
   const i=this.index.get(id);if(i===undefined)continue;
   const x=this.positions[i*2],y=this.positions[i*2+1];
   left=Math.min(x,left);right=Math.max(x,right);top=Math.min(y,top);bottom=Math.max(y,bottom);
  }
  if(!Number.isFinite(left))return false;
  // Reserve screen space for the labels, separate from the panel and toolbar.
  // This moves the camera only. Dragged positions and pins remain untouched.
  const v=this.viewport(),w=v.width-Math.min(185,v.width*.28),h=v.height-Math.min(98,v.height*.24);
  const z=Math.min(12,w/Math.max(1,right-left),h/Math.max(1,bottom-top));
  this.manualCamera=true;
  this.to(centeredCamera({x:(left+right)/2,y:(top+bottom)/2},z,v,this.width,this.height),animate,{duration:360,pullback:false});
  return true;
 }
 to(target,animate=true,extra={}){this.restoreTarget=null;this.transition=cameraTransition(this.camera,target,{width:this.width,height:this.height,animate:animate&&this.animateCamera,...extra});this.transitionStart=performance.now();this.cameraMs=this.transition.duration;if(!this.transition.duration){this.camera={...target};this.transition=null;}this.request();}
 focus(id,animate=true){const i=this.index?.get(id);if(i===undefined)return;const target=centeredCamera({x:this.positions[2*i],y:this.positions[2*i+1]},Math.max(this.baseZoom*2.4,this.camera.z),this.viewport(),this.width,this.height);this.to(target,animate);}
 focusKind(kind){const c=this.anchors?.[kind];if(c)this.to(centeredCamera({x:c[0],y:c[1]},this.baseZoom*1.8,this.viewport(),this.width,this.height));}
 focusNeighborhood(id){const indices=[...this.near].map(key=>this.index.get(key)).filter(i=>i!==undefined);if(indices.length<2){this.focus(id);return;}let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;for(const i of indices){minX=Math.min(minX,this.positions[2*i]);maxX=Math.max(maxX,this.positions[2*i]);minY=Math.min(minY,this.positions[2*i+1]);maxY=Math.max(maxY,this.positions[2*i+1]);}const v=this.viewport(),z=Math.min(v.width/(maxX-minX+140),v.height/(maxY-minY+140),this.baseZoom*5);this.to(centeredCamera({x:(minX+maxX)/2,y:(minY+maxY)/2},z,v,this.width,this.height));}
 zoom(factor){this.manualCamera=true;this.userCameraVersion++;const v=this.viewport();const offset={x:v.centerX-this.width/2,y:v.centerY-this.height/2},world={x:this.camera.x+offset.x/this.camera.z,y:this.camera.y+offset.y/this.camera.z};const z=clamp(this.camera.z*factor,this.baseZoom*.35,12);this.to({x:world.x-offset.x/z,y:world.y-offset.y/z,z},true,{anchor:{world,offset},duration:240,pullback:false,responsive:true});}
 select(ids,{focus=false,restoreCamera=true}={}){
  // One return view per exploration, including A -> B -> expanded neighbors.
  // Re-entering while the return animation runs retains its original destination.
  if(ids.length&&!this.selected.size){this.focusReturnView={...(this.restoreTarget||this.camera)};this.restoreTarget=null;}
  const returnView=!ids.length?(this.focusReturnView||this.restoreTarget):null;
  if(!ids.length)this.focusReturnView=null;
  const same=ids.length===this.selected.size&&ids.every(id=>this.selected.has(id)),previous=this.selected;
  this.selected=new Set(ids);const target=ids.length?1:0;if(target!==this.focusTarget){this.focusTarget=target;const animateFocus=!this.reduced||this.animateCamera||this.motion;this.focusTransition=animateFocus?{from:this.focusLevel,to:target,start:performance.now(),duration:220}:null;if(!animateFocus)this.focusLevel=target;}
  // Clearing keeps the drawn relations and their labels until they have faded out; draw() rebuilds afterwards.
  if(!same){if(!ids.length&&this.focusTransition){this.pendingClear=true;this.fadingSelected=previous;}else{this.updateNeighbors();this.upload();}}
  if(focus&&ids.length)this.focus(ids[0]);
  else if(returnView&&restoreCamera){this.to(returnView);if(this.transition)this.restoreTarget=returnView;}
  this.request();
 }
 screen(i){let x=this.positions[2*i],y=this.positions[2*i+1];if(this.motionLevel&&!this.nodes[i].pinned){const [dx,dy]=drift(x,y,this.frameTime/1000,this.motionLevel);x+=dx;y+=dy;}return{x:(x-this.camera.x)*this.camera.z+this.width/2,y:(y-this.camera.y)*this.camera.z+this.height/2};}
 pick(x,y){let best=-1,dist=100;for(let i=0;i<this.nodes.length;i++){if(this.scope&&!this.scope.nodes.has(this.nodes[i].id))continue;const p=this.screen(i),d=(p.x-x)**2+(p.y-y)**2;if(d<dist){dist=d;best=i;}}return best;}
 request(){if(!this.frame)this.frame=requestAnimationFrame(t=>this.draw(t));}
 emitStats(force=false){
  // React only needs readable numbers; at most four updates per second plus a final one.
  const now=performance.now();
  if(force||now-this.lastStats>=250){clearTimeout(this.statsTimer);this.statsTimer=0;this.lastStats=now;this.onStats?.(this.telemetry());}
  else if(!this.statsTimer)this.statsTimer=setTimeout(()=>{this.statsTimer=0;this.emitStats(true);},250-(now-this.lastStats));
 }
 draw(time){
  this.frame=0;this.frameTime=time;let settled=false;const started=performance.now();if(this.lastFrame&&time-this.lastFrame<150)this.frameIntervals.push(time-this.lastFrame);this.lastFrame=time;if(this.frameIntervals.length>240)this.frameIntervals.shift();
  if(this.transition){const p=(time-this.transitionStart)/this.transition.duration;this.camera=this.transition.at(p);if(p>=1){this.transition=null;this.restoreTarget=null;settled=true;}}
  if(this.focusTransition){const f=this.focusTransition,p=clamp((time-f.start)/f.duration,0,1),ease=p*p*(3-2*p);this.focusLevel=f.from+(f.to-f.from)*ease;if(p>=1){this.focusTransition=null;settled=true;if(this.pendingClear){this.updateNeighbors();this.upload();}}}
  // Drift amplitude eases in and out; the phase keeps running, so starting or stopping never jumps.
  if(this.motionRamp){const m=this.motionRamp,p=clamp((time-m.start)/m.duration,0,1),ease=p*p*(3-2*p);this.motionLevel=m.from+(m.to-m.from)*ease;if(p>=1){this.motionRamp=null;settled=true;}}
  const gl=this.gl;if(gl){gl.viewport(0,0,this.canvas.width,this.canvas.height);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
  const u=(p,name)=>this.uniform(p,name);
  const common=p=>{gl.useProgram(p);gl.uniform2f(u(p,'uViewport'),this.width,this.height);gl.uniform3f(u(p,'uCamera'),this.camera.x,this.camera.y,this.camera.z);gl.uniform1f(u(p,'uTime'),time/1000);gl.uniform1f(u(p,'uMotion'),this.motionLevel);gl.uniform1f(u(p,'uFocus'),this.focusLevel);};
  if(this.nodes.length&&this.lineData){
   const lines=(vao,width)=>{common(this.lineProgram);
    if(!width&&this.scope?.joined)gl.uniform1f(u(this.lineProgram,'uFocus'),0);
    gl.uniform1f(u(this.lineProgram,'uOpacity'),this.edgeOpacity);gl.uniform1f(u(this.lineProgram,'uSegments'),this.curveSegments);gl.uniform1f(u(this.lineProgram,'uStrokeWidth'),width);gl.bindVertexArray(vao);};
   const points=()=>{common(this.pointProgram);gl.uniform1f(u(this.pointProgram,'uDpr'),this.dpr);gl.uniform1f(u(this.pointProgram,'uScale'),this.nodeScale*(this.width<700?.7:1));gl.bindVertexArray(this.points.vao);};
   lines(this.lines.vao,0);gl.drawArraysInstanced(gl.LINE_STRIP,0,this.curveSegments+1,this.contextEdgeCount);
   points();gl.drawArrays(gl.POINTS,0,this.contextPointCount);
   // Real incident paths sit above the background cloud; their endpoints are
   // drawn last. Screen-space triangles avoid platform-dependent GL line widths.
   if(this.focusEdgeCount){lines(this.focusLines.vao,1.+this.focusLevel*1.2);gl.drawArraysInstanced(gl.TRIANGLE_STRIP,0,(this.curveSegments+1)*2,this.focusEdgeCount);}
   if(this.contextPointCount<this.nodes.length){points();gl.drawArrays(gl.POINTS,this.contextPointCount,this.nodes.length-this.contextPointCount);}
  }
  }
  this.drawLabels();this.durations.push(performance.now()-started);if(this.durations.length>240)this.durations.shift();
  const animating=this.motionLevel>0||this.motionRamp||this.transition||this.focusTransition;
  this.emitStats(settled&&!animating);
  if(animating)this.request();
 }
 drawLabels(){const ctx=this.ctx;ctx.clearRect(0,0,this.width,this.height);if(!this.gl)draw2d(this,ctx);this.regionLabels=[];this.labelsList=[];if(!this.labels&&!this.box)return;
  // A cleared focus keeps its own labels while its relations fade out, and they fade with them.
  const selected=this.pendingClear?this.fadingSelected:this.selected,fading=this.pendingClear&&selected.size>0;
  const regionBoxes=[];ctx.font='600 12px Arial, Microsoft YaHei, sans-serif';ctx.globalAlpha=1-this.focusLevel*.22;for(const region of this.scope?.joined?[]:this.regions||[]){
  if(this.width<700&&!['records','molecules','organisms','assays'].includes(region.id))continue;
  const x=(region.x-this.camera.x)*this.camera.z+this.width/2,y=(region.y-this.camera.y)*this.camera.z+this.height/2;
  const text=this.width<700?({records:'物质与观测',molecules:'分子资料',organisms:'物种',assays:'BioAssay'}[region.id]||region.label):region.label,w=ctx.measureText(text).width+16;
  if(x<5||x+w>this.width-this.paddingRight||y<135||y>this.height-75)continue;
  // Keep group context, but give a selected object's nearby label priority.
  if([...selected].some(id=>{const i=this.index.get(id);if(i===undefined)return false;const p=this.screen(i);return p.y>y-25&&p.y<y+25&&p.x<x+w&&p.x+220>x;}))continue;
  ctx.fillStyle='#f6f9fbe8';ctx.fillRect(x-5,y-13,w,22);ctx.fillStyle=region.color;ctx.fillRect(x-7,y-13,3,22);ctx.fillStyle='#274451';ctx.fillText(text,x+2,y+2);
  this.regionLabels.push({id:region.id,label:text,x,y,w,color:region.color});
  regionBoxes.push({x:x-7,y:y-13,w:w+2,h:22});
 }ctx.globalAlpha=1;
 // Ordered selected -> neighbors -> by degree, so the walk can stop at the first ineligible label.
 const focused=selected.size>0||!!this.scope?.shared.size,detailed=this.camera.z/this.baseZoom>1.7,limit=detailed||this.jointLabels?18:8,boxes=[...regionBoxes];let shown=0;
 if(focused||detailed){
  ctx.font='12px Arial, Microsoft YaHei, sans-serif';
  if(fading)ctx.globalAlpha=this.focusLevel;
  const right=this.width-this.paddingRight-8;
  const priority=this.jointLabels;
  if(priority){
   for(const i of priority.slice(0,limit)){
    const p=this.screen(i);boxes.push({x:p.x-6,y:p.y-6,w:12,h:12});
   }
  }
  for(const i of priority||(focused?this.labelOrder:this.degreeOrder)||[]){
   const n=this.nodes[i],isSelected=selected.has(n.id);
   if(shown>=limit||(!isSelected&&focused&&!this.near.has(n.id)))break;
   if(this.scope&&!isSelected&&!this.scope.nodes.has(n.id))continue;
   const p=this.screen(i);
   if(p.x<0||p.y<130||p.x>right+8||p.y>this.height-60)continue;
   const caption=priority&&n.kind==="observation"?String(n.key||n.id):n.label;
   const chars=Array.from(caption),max=Math.max(64,Math.min(right-20,isSelected?245:175));
   let length=Math.min(chars.length,45),text;
   do{text=chars.slice(0,length).join("")+(length<chars.length?"…":"");length--}while(length>0&&ctx.measureText(text).width>max);
   const w=ctx.measureText(text).width+12,h=19;
   const offset=priority?13:9;
   const positions=[[p.x+offset,p.y-9],[p.x-w-offset,p.y-9],[p.x-w/2,p.y-20-offset],[p.x-w/2,p.y+offset]];
   if(priority)positions.push([p.x+offset,p.y-27],[p.x-w-offset,p.y-27],[p.x+offset,p.y+8],[p.x-w-offset,p.y+8]);
   const slot=positions.find(([x,y])=>x>=8&&x+w<=right&&y>=113&&y+h<=this.height-43&&
     !boxes.some(b=>b.x<x+w+3&&b.x+b.w+3>x&&b.y<y+h+2&&b.y+b.h+2>y));
   if(!slot)continue;
   const [x,y]=slot;boxes.push({x,y,w,h});
   ctx.fillStyle=isSelected?'#ffffdd':'#f7fbfde8';ctx.fillRect(x,y,w,h);
   ctx.fillStyle='#274451';ctx.fillText(text,x+6,y+14);
   this.labelsList.push({id:n.id,label:n.label,x:p.x,y:p.y,text,box:{x,y,w,h},isSelected});shown++;
  }
  ctx.globalAlpha=1;
 }
 if(this.box){ctx.strokeStyle='#167d9b';ctx.setLineDash([4,3]);ctx.strokeRect(this.box.x,this.box.y,this.box.w,this.box.h);ctx.setLineDash([]);}
 }
 bind(){const c=this.canvas;this.handlers={};const bind=(type,f)=>{this.handlers[type]=f;c.addEventListener(type,f,{passive:false});};bind('webglcontextlost',e=>{e.preventDefault();this.lostGL=this.gl;this.gl=null;c.dataset.engine="canvas2d";this.request()});
  bind('webglcontextrestored',()=>{try{this.gl=this.lostGL;this.initGL();this.upload();c.dataset.engine="webgl2"}catch{this.gl=null}this.request()});
  bind('wheel',e=>{e.preventDefault();this.transition=null;this.manualCamera=true;this.userCameraVersion++;const r=c.getBoundingClientRect(),offset={x:e.clientX-r.left-this.width/2,y:e.clientY-r.top-this.height/2},world={x:this.camera.x+offset.x/this.camera.z,y:this.camera.y+offset.y/this.camera.z},z=clamp(this.camera.z*Math.exp(-e.deltaY*.0012),this.baseZoom*.35,12);this.to({x:world.x-offset.x/z,y:world.y-offset.y/z,z},true,{anchor:{world,offset},duration:180,responsive:true,pullback:false});});bind('pointerdown',e=>{const r=c.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;c.setPointerCapture(e.pointerId);this.transition=null;const i=this.pick(x,y);this.pointer={x,y,lastX:x,lastY:y,kind:e.shiftKey?'box':i>=0?'node':'pan',i,id:this.nodes[i]?.id,moved:false};if(i>=0&&!e.shiftKey){this.select([this.nodes[i].id]);this.onSelect(this.nodes[i]);}});bind('pointermove',e=>{const r=c.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top,p=this.pointer;if(!p){c.style.cursor=this.pick(x,y)>=0?'pointer':'grab';return;}const dx=x-p.lastX,dy=y-p.lastY;p.moved ||=Math.hypot(x-p.x,y-p.y)>3;if(p.kind==='node'&&p.moved){const node=this.nodes[p.i];if(!node.pinned)this.setPinned(p.i,true);this.positions[2*p.i]+=dx/this.camera.z;this.positions[2*p.i+1]+=dy/this.camera.z;this.userCameraVersion++;this.onMove?.(node,this.positions[2*p.i],this.positions[2*p.i+1]);this.updateNode(p.i);}else if(p.kind==='pan'){if(p.moved){this.restoreTarget=null;this.manualCamera=true;this.userCameraVersion++;}this.camera.x-=dx/this.camera.z;this.camera.y-=dy/this.camera.z;}else if(p.kind==='box'){this.box={x:Math.min(x,p.x),y:Math.min(y,p.y),w:Math.abs(x-p.x),h:Math.abs(y-p.y)};}p.lastX=x;p.lastY=y;this.request();});bind('pointerup',()=>{const p=this.pointer;if(!p)return;if(p.kind==='box'&&this.box){const b=this.box,ids=[];this.nodes.forEach((n,i)=>{if(this.scope&&!this.scope.nodes.has(n.id))return;const s=this.screen(i);if(s.x>=b.x&&s.x<=b.x+b.w&&s.y>=b.y&&s.y<=b.y+b.h)ids.push(n.id);});this.select(ids);this.onSelect(ids.length===1?this.nodes[this.index.get(ids[0])]:null,ids.length);}else if(p.kind==='pan'&&!p.moved){this.select([]);this.onSelect(null);}this.pointer=null;this.box=null;this.request();});bind('pointercancel',()=>{this.pointer=null;this.box=null;this.request();});bind('dblclick',e=>{const r=c.getBoundingClientRect(),i=this.pick(e.clientX-r.left,e.clientY-r.top);if(i>=0)this.onExpand?.(this.nodes[i]);});bind('keydown',e=>{if(e.key==='Escape'){this.select([]);this.onSelect(null);}if(e.key==='+'||e.key==='=')this.zoom(1.25);if(e.key==='-')this.zoom(.8);});}
 telemetry(){const percentile=(a,p)=>a.length?[...a].sort((x,y)=>x-y)[Math.floor((a.length-1)*p)]:0;return {...this.stats,zoom:Math.round(this.camera.z/this.baseZoom*100),drawP95:percentile(this.durations,.95),frameP95:percentile(this.frameIntervals,.95),cameraMs:this.cameraMs,transitioning:!!this.transition,dragP95:percentile(this.dragDurations||[],.95),camera:{...this.camera},selected:this.selected.size,focusLevel:this.focusLevel,motionLevel:this.motionLevel,regions:this.regionLabels,labels:this.labelsList};}
 // The drawn layout and view, kept by the page when it unmounts so a remount redraws without another layout.
 snapshot(){return {nodes:this.nodes,edges:this.edges,positions:this.positions,degree:this.degree,modules:this.modules,anchors:this.anchors,groups:this.groups,regions:this.regions,layoutMs:this.layoutMs,neighborhoods:this.neighborhoods,overview:this.overview,edgeStyle:this.edgeStyle,view:{camera:{...(this.transition?.target||this.camera)},baseZoom:this.baseZoom,manualCamera:this.manualCamera,userCameraVersion:this.userCameraVersion,selected:[...this.selected],focusReturnView:this.focusReturnView&&{...this.focusReturnView}}};}
 restoreView(view){
  Object.assign(this,{camera:{...view.camera},baseZoom:view.baseZoom,manualCamera:Boolean(view.manualCamera),userCameraVersion:view.userCameraVersion||0,transition:null,restoreTarget:null,focusTransition:null});
  this.selected=new Set(view.selected.filter(id=>this.index?.has(id)));this.focusTarget=this.focusLevel=this.selected.size?1:0;this.focusReturnView=this.selected.size&&view.focusReturnView?{...view.focusReturnView}:null;
  this.updateNeighbors();this.upload();this.request();
 }
 destroy(){cancelAnimationFrame(this.frame);clearTimeout(this.statsTimer);this.statsTimer=0;this.onStats=null;this.reducedQuery.removeEventListener?.('change',this.onReduced);this.resizeObserver.disconnect();for(const [name,f]of Object.entries(this.handlers))this.canvas.removeEventListener(name,f);this.gl?.getExtension('WEBGL_lose_context')?.loseContext();}
}
