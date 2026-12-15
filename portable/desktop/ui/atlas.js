"use strict";
// Compact all-observation view. The adjacency lists are already verified locally.
// Labels and row bodies stay in SQLite until the user opens an object.
function decodeAtlas(raw){
  if(raw.byteLength<16)throw new Error("索引头不完整。");
  const [magic,n,m,e]=new Uint32Array(raw,0,4);
  if(magic!==0x31475446||!n||!m||raw.byteLength!==20+4*(n+e)+n+m)throw new Error("关系索引格式不匹配。");
  const off=new Uint32Array(raw,16,n+1),rel=new Uint32Array(raw,20+n*4,e);
  const kind=new Uint8Array(raw,20+4*(n+e),n),domain=new Uint8Array(raw,20+4*(n+e)+n,m);
  const N=n+m,areas=new Uint8Array(N),degree=new Uint32Array(N);
  const x=new Float32Array(N),y=new Float32Array(N);
  const colors=Object.keys(domains).map(k=>graphColors[k]),counts=[0,0,0,0];
  for(let i=0;i<m;i++){
    if(domain[i]>3)throw new Error("未识别的资料类别。");
    areas[n+i]=domain[i];counts[domain[i]]++
  }
  const rank=counts.map((c,i)=>[i,c]).filter(a=>a[1]).sort((a,b)=>b[1]-a[1]).map(pair=>pair[0]);
  const centers=rank.length>1?[[.26,.49],[.715,.28],[.715,.73],[.48,.8]]:[[.5,.5]];
  // Split by record domain, then put each observation near its strongest shared
  // object. Deterministic jitter separates coincident observations for picking.
  function seed(i){let r=Math.imul(i+29,2654435761);r^=r>>>16;r=Math.imul(r,2246822519);return (r>>>0)/4294967296}
  function place(i,d,rad){
    const j=Math.max(0,rank.indexOf(d)),a=seed(i)*Math.PI*2,r=Math.sqrt(seed(i+N))*rad;
    const [cx,cy]=centers[j];
    x[i]=cx+Math.cos(a)*r*(rank.length===1?.41:j===0?.218:.16);
    y[i]=cy+Math.sin(a)*r*(rank.length===1?.39:j===0?.37:.177)
  }
  if(off[0]||off[n]!==e)throw new Error("关系索引不完整。");
  const hist=new Uint32Array(4);
  for(let i=0;i<n;i++){
    if(off[i+1]<off[i]||off[i+1]>e||kind[i]>3)throw new Error("对象索引异常。");
    degree[i]=off[i+1]-off[i];
    hist.fill(0);
    for(let j=off[i];j<off[i+1];j++){
      const idx=rel[j];
      if(idx>=m)throw new Error("关系记录越界。");
      hist[domain[idx]]++;degree[n+idx]++
    }
    areas[i]=hist.indexOf(Math.max(...hist));
    place(i,areas[i],.64+.09*kind[i])
  }
  for(let i=n;i<N;i++)place(i,areas[i],1);
  if(N>400){
    for(let i=0;i<n;i++){
      const gain=.75/Math.max(1,Math.sqrt(degree[i]/180));
      for(let j=off[i];j<off[i+1];j++){
        const b=n+rel[j];
        if(areas[i]===areas[b]){
          const w=gain/Math.max(1,degree[b]);
          x[b]+=(x[i]-x[b])*w;y[b]+=(y[i]-y[b])*w
        }
      }
    }
  }
  return {n,m,e,off,rel,kind,domain,N,areas,degree,x,y,colors,counts}
}
async function showAtlas(t,focus=null){
  const w=work,dst=$("#graph-content"),ticket=dst.dataset.run=crypto.randomUUID();
  w.destroyAtlas?.();
  if(!t?.complete){
    dst.innerHTML=detail(new Error("原始关系索引尚未接入完整。请重新核验基础库。"));
    return
  }
  dst.innerHTML=staging("正在核对关系索引…");
  try{
    const blob=await readData(w.graphRead,"atlas",{table:t.id,token:w.cat.token},true);
    if(!dst.isConnected||dst.dataset.run!==ticket||w!==work)return;
    const a=decodeAtlas(await blob.arrayBuffer());
    if(!dst.isConnected||dst.dataset.run!==ticket||w!==work)return;
    w.atlas=true;
    $("#graph-table").value=t.id;
    $("#graph-term").value="";
    const {n,m,e,off,rel,kind,N,areas,degree,x,y,colors,counts}=a;
    const restricted=Number.isInteger(focus);
    if(restricted&&(focus<0||focus>=n))throw new Error("关系对象不在当前索引中。");
    const relevant=restricted?new Uint8Array(N):null;
    if(restricted){
      relevant[focus]=1;
      for(let j=off[focus];j<off[focus+1];j++)relevant[n+rel[j]]=1;
      for(let i=0;i<n;i++)for(let j=off[i];j<off[i+1];j++)if(relevant[n+rel[j]]){relevant[i]=1;break}
    }
    const visibleCount=restricted?relevant.reduce((a,b)=>a+b,0):N;
    const domainsList=Object.entries(domains).map(([k,title],i)=>`<li><span><i class="swatch ${k}"></i>${title}</span><small>${nfmt(counts[i])}</small></li>`).join("");
    dst.innerHTML=`<div class="graph-box" id="graph-box"><div class="graph-head">
        <div><h2>${restricted?"全部关联":"完整观测网络"} ${sample()?badge("示例","amber"):""}</h2>
        <small>${nfmt(visibleCount)} 个节点　·　${restricted?nfmt(degree[focus])+" 条直接关联":nfmt(e)+" 条联系"}</small></div>
        ${actions(w.graph?btn("ws-graph-return","回到局部图","link","","back"):"",btn("ws-graph-png","导出 PNG","link","","download"),graphTool("fullscreen","全屏","expand"))}</div>
      <div class="graph-workspace">
        <div class="canvas-column"><div class="canvas-viewport"><canvas id="atlas-canvas" aria-label="完整观测图，点击节点查看详情，滚轮缩放" tabindex="0"></canvas>
          <div class="graph-tools">${graphTool("down","缩小","minus")}<output id="graph-zoom">100%</output>${graphTool("up","放大","plus")}${graphTool("fit","适应画布","fit")}</div>
        </div><div class="canvas-caption">点击查看对象　·　拖动平移　·　滚轮缩放</div></div>
        <aside class="graph-inspector">
          <label>显示范围<select id="atlas-mode"><option value="layer">总览 · 分层显示</option><option value="all">全量 · 全部观测对象</option></select></label>
          <h3>观测资料</h3><p>共 ${nfmt(m)} 条观测、${nfmt(n)} 个对象</p><ul class="atlas-domains">${domainsList}</ul>
          <div id="atlas-info"></div>
          <p>颜色按资料类别区分。位置仅为阅读布局。分层时抽取部分点和线，全量大图中连线越密，底色越深。</p>
        </aside></div></div>
      <p class="graph-note">仅包括当前观测索引覆盖的资料。其他组件可从「来源与筛选」单独打开。联系不代表因果。</p>`;
    const canvas=$("#atlas-canvas"),viewport=canvas.parentElement;
    let width,height,k=1,dx=0,dy=0,drag=null,all=false,queued=false;
    const source={...a,restricted,relevant,focus,visibleCount};
    const ctx=canvas.getContext("2d");
    const info=$("#atlas-info");
    let worker=null,frame=null,serial=0,rendering=false,next=null,exporting=null,delay,closed=false;
    function current(pw=canvas.width,ph=canvas.height){
      return {width,height,dx,dy,k,all,pw,ph}
    }
    function preview(){
      if(!frame?.bitmap)return;
      const old=frame.view,dpi=canvas.width/width;
      ctx.setTransform(dpi,0,0,dpi,0,0);
      ctx.fillStyle="#f9fcfd";ctx.fillRect(0,0,width,height);
      const sx=width*k/(old.width*old.k),sy=height*k/(old.height*old.k);
      ctx.drawImage(frame.bitmap,width/2+dx-sx*(old.width/2+old.dx),height/2+dy-sy*(old.height/2+old.dy),
        old.width*sx,old.height*sy)
    }
    function pump(){
      if(!worker||rendering||!next||closed)return;
      rendering=true;
      worker.postMessage(next);
      next=null
    }
    function status(counts){
      info.textContent=(counts.density?"全量密度图":all||restricted?"全量":"分层")+" · "+nfmt(counts.nodes)+" 个节点 · "+nfmt(counts.lines)+" 条线";
      canvas.dataset.ready=all?"all":"layer"
    }
    function dispose(){
      closed=true;clearTimeout(delay);
      frame?.bitmap.close();frame=null;
      worker?.terminate();worker=null;
      exporting?.reject(new Error("已离开关系图。"));exporting=null;
      if(w.destroyAtlas===dispose)delete w.destroyAtlas
    }
    w.destroyAtlas=dispose;
    if(typeof OffscreenCanvas!=="undefined"&&typeof Worker!=="undefined"){
      try{
        worker=new Worker("/atlas-render.js");
        worker.onmessage=({data})=>{
          if(closed||!canvas.isConnected){data.bitmap?.close();dispose();return}
          if(exporting?.id===data.id){
            if(data.error)exporting.reject(new Error(data.error));
            else exporting.resolve(data.bitmap);
            exporting=null;return
          }
          rendering=false;
          if(data.error){info.textContent=data.error}
          else{
            frame?.bitmap.close();frame=data;
            preview();
            if(serial===data.id)status(data.counts)
          }
          pump()
        };
        worker.onerror=e=>{
          e.preventDefault();
          worker?.terminate();worker=null;
          exporting?.reject(new Error("无法生成关系图，请重试。"));exporting=null;
          if(!closed&&canvas.isConnected)drawFrame()
        };
        worker.postMessage({source})
      }catch{worker?.terminate();worker=null}
    }
    function drawFrame(){
      if(!canvas.isConnected||!width||!height||closed)return;
      delete canvas.dataset.ready;
      if(!worker){status(paintAtlas(ctx,source,current()));return}
      info.textContent=all?"正在绘制全部可见联系…":"正在更新总览…";
      next={id:++serial,view:current()};pump()
    }
    async function capture(out){
      if(exporting)throw new Error("正在生成关系图，请稍候。");
      const v=current(out.canvas.width,out.canvas.height);
      if(worker){
        const bitmap=await new Promise((resolve,reject)=>{
          const id=crypto.randomUUID();
          exporting={id,resolve,reject};
          worker.postMessage({id,view:v})
        });
        out.drawImage(bitmap,0,0);bitmap.close()
      }else paintAtlas(out,source,v);
      const dpi=out.canvas.width/v.width;
      out.setTransform(dpi,0,0,dpi,0,0);
      graphWatermark(out,v.width,v.height,sample(),nfmt(visibleCount)+" nodes · "+(v.all||restricted?"All":"Overview"))
    }
    function redraw(moving=false){
      if(closed)return;
      $("#graph-zoom").value=Math.round(k*100)+"%";
      clearTimeout(delay);
      if(moving&&frame&&N>2000){
        if(!queued){
          queued=true;requestAnimationFrame(()=>{queued=false;if(!closed)preview()})
        }
        delay=setTimeout(drawFrame,140)
      }else drawFrame()
    }
    const resize=()=>{
      width=viewport.clientWidth;height=viewport.clientHeight;
      const dpr=Math.min(2,devicePixelRatio||1);
      canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);redraw()
    };
    const observer=new ResizeObserver(()=>{if(!canvas.isConnected){observer.disconnect();dispose()}else resize()});
    observer.observe(viewport);resize();
    function zoom(scale,px=width/2,py=height/2){
      const nk=Math.max(.6,Math.min(120,k*scale));
      dx=dx*nk/k+(px-width/2)*(1-nk/k);dy=dy*nk/k+(py-height/2)*(1-nk/k);
      k=nk;redraw(true)
    }
    canvas.addEventListener("wheel",e=>{e.preventDefault();zoom(e.deltaY<0?1.22:1/1.22,e.offsetX,e.offsetY)},{passive:false});
    canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag={px:e.offsetX,py:e.offsetY,dx,dy}};
    canvas.onpointermove=e=>{if(drag){dx=drag.dx+e.offsetX-drag.px;dy=drag.dy+e.offsetY-drag.py;redraw(true)}};
    canvas.onpointercancel=()=>{drag=null};
    canvas.onpointerup=e=>{
      if(!drag)return;
      const click=Math.hypot(e.offsetX-drag.px,e.offsetY-drag.py)<4;
      drag=null;
      if(!click)return;
      let nearest=-1,d2=196;
      const px=e.offsetX-width/2-dx,py=e.offsetY-height/2-dy;
      for(let i=0;i<N;i++){
        if(restricted&&!relevant[i])continue;
        const ax=(x[i]-.5)*width*k-px,ay=(y[i]-.5)*height*k-py,d=ax*ax+ay*ay;
        if(d<d2){d2=d;nearest=i}
      }
      if(nearest<0){message("请点击一个节点，或放大画布后重试。");return}
      const options=nearest<n?{focus:{kind:"indexed",value:nearest}}:{record:nearest-n};
      fetchGraph({table:t.id,token:w.cat.token,limit:Number($("#graph-limit").value),offset:0,...options},"focus").catch(failure)
    };
    $("#atlas-mode").onchange=ev=>{all=ev.target.value==="all";redraw()};
    w.graphControls=(a)=>{
      if(a==="up")zoom(1.3);
      if(a==="down")zoom(1/1.3);
      if(a==="fit"){dx=dy=0;k=1;redraw()}
      if(a==="png")return graphPng(width,height,capture)
    }
  }catch(err){if(dst.isConnected&&dst.dataset.run===ticket)dst.innerHTML=detail(err)+(work.graph?btn("ws-graph-return","回到局部图","secondary"):"")}
}
