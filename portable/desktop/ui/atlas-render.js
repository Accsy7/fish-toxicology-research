"use strict";
// Accumulate every visible link into a screen-space density image on large
// networks. Rasterise along the longer axis, clipping before stepping so the
// work per edge is bounded by the viewport even at 120x zoom. Pixel counts are
// separate from the immutable index used for selection and source inspection.
function atlasDensity(ctx,data,bw,bh,ox,oy,dpi,weight=1){
  const {n,N,off,rel,x,y,restricted,relevant}=data;
  const w=ctx.canvas.width,h=ctx.canvas.height;
  const density=new Uint32Array(w*h),xs=new Int32Array(N),ys=new Int32Array(N);
  for(let i=0;i<N;i++){
    xs[i]=Math.floor((x[i]*bw+ox)*dpi);ys[i]=Math.floor((y[i]*bh+oy)*dpi)
  }
  let lines=0;
  for(let i=0;i<n;i++){
    if(restricted&&!relevant[i])continue;
    const ax=xs[i],ay=ys[i];
    for(let j=off[i];j<off[i+1];j++){
      const b=n+rel[j];
      if(restricted&&!relevant[b])continue;
      const bx=xs[b],by=ys[b];
      if((ax<0&&bx<0)||(ay<0&&by<0)||(ax>=w&&bx>=w)||(ay>=h&&by>=h))continue;
      const dx=bx-ax,dy=by-ay;
      let hit=false;
      if(!dx&&!dy){density[ay*w+ax]++;hit=true}
      else if(Math.abs(dx)>=Math.abs(dy)){
        const start=Math.max(0,Math.min(ax,bx)),end=Math.min(w-1,Math.max(ax,bx)),slope=dy/dx;
        let v=ay+.5+(start-ax)*slope;
        if(ay>=0&&ay<h&&by>=0&&by<h){
          for(let u=start;u<=end;u++,v+=slope)density[(v|0)*w+u]++;
          hit=true
        }else{
          for(let u=start;u<=end;u++,v+=slope)if(v>=0&&v<h){density[(v|0)*w+u]++;hit=true}
        }
      }else{
        const start=Math.max(0,Math.min(ay,by)),end=Math.min(h-1,Math.max(ay,by)),slope=dx/dy;
        let u=ax+.5+(start-ay)*slope;
        if(ax>=0&&ax<w&&bx>=0&&bx<w){
          for(let v=start;v<=end;v++,u+=slope)density[v*w+(u|0)]++;
          hit=true
        }else{
          for(let v=start;v<=end;v++,u+=slope)if(u>=0&&u<w){density[v*w+(u|0)]++;hit=true}
        }
      }
      if(hit)lines++
    }
  }
  const img=ctx.createImageData(w,h),rgb=img.data;
  for(let i=0;i<density.length;i++){
    const ink=Math.min(.67,Math.log1p(density[i])*.035*weight);
    rgb[4*i]=249-130*ink;rgb[4*i+1]=252-100*ink;rgb[4*i+2]=253-81*ink;rgb[4*i+3]=255
  }
  ctx.putImageData(img,0,0);
  return lines
}

// Shared drawing code for the UI fallback and the isolated full graph worker.
function paintAtlas(ctx,data,view){
  const {n,e,off,rel,kind,N,areas,degree,x,y,colors,focus,relevant,restricted,visibleCount}=data;
  const {width,height,dx,dy,k,all,nodeSize=1,edgeWeight=1}=view;
  const dpi=ctx.canvas.width/width;
  ctx.setTransform(dpi,0,0,dpi,0,0);
  ctx.fillStyle="#f9fcfd";ctx.fillRect(0,0,width,height);
  const bw=width*k,bh=height*k,ox=(width-bw)/2+dx,oy=(height-bh)/2+dy;
  const xx=i=>x[i]*bw+ox,yy=i=>y[i]*bh+oy;
  const inFrame=i=>xx(i)>-5&&xx(i)<width+5&&yy(i)>-5&&yy(i)<height+5;
  // All nodes are kept for hit-testing. Edges are thinned only for the
  // overview, never when counting or selecting a neighbourhood.
  const stride=all||restricted?1:Math.max(1,Math.floor(e/(16000*Math.sqrt(k))));
  let lines=0;
  const density=stride===1&&e>100000&&(!restricted||visibleCount>50000);
  if(density)lines=atlasDensity(ctx,data,bw,bh,ox,oy,dpi,edgeWeight);
  else{
    ctx.lineWidth=(N>2000?.55:1)*edgeWeight;
    ctx.strokeStyle=N>2000?"#7798ac0d":"#7798ac64";
    ctx.beginPath();
    for(let i=0;i<n;i++){
      if(restricted&&!relevant[i])continue;
      for(let j=off[i];j<off[i+1];j+=stride){
        const b=n+rel[j];
        if(restricted&&!relevant[b])continue;
        if((xx(i)<0&&xx(b)<0)||(yy(i)<0&&yy(b)<0)||(xx(i)>width&&xx(b)>width)||(yy(i)>height&&yy(b)>height))continue;
        ctx.moveTo(xx(i),yy(i));ctx.lineTo(xx(b),yy(b));
        if(++lines%4096===0){ctx.stroke();ctx.beginPath()}
      }
    }
    ctx.stroke();
  }
  let nodes=0;
  const step=all||restricted?1:Math.max(1,Math.floor(visibleCount/(35000*Math.sqrt(k))));
  const crowd=restricted?1:Math.min(1,Math.sqrt(width*height/(n*180))*Math.pow(k,.8));
  const dot=nodeSize*Math.min(3.8,N>2000?Math.sqrt(k)*.72:3.4);
  const opacity=N>2000?Math.min(1,(all?.23:.46)*Math.sqrt(k)):1;
  ctx.globalAlpha=opacity;
  for(let i=N-1;i>=0;i-=(i<=n||restricted?1:Math.min(step,i-n))){
    if(i===n-1)ctx.globalAlpha=.58+.42*crowd;
    if((restricted&&!relevant[i])||!inFrame(i))continue;
    nodes++;
    const px=xx(i),py=yy(i),c=colors[areas[i]];
    const r=i<n?nodeSize*Math.max(.76,crowd*Math.min(N>2000?5:11,2+Math.log2(1+degree[i])*1.14)):dot;
    ctx.fillStyle=c;
    if(r<=1.32)ctx.fillRect(px-r*.5,py-r*.5,r,r);
    else{
      ctx.beginPath();
      if(i<n&&kind[i]===2){
        ctx.moveTo(px,py-r*1.2);ctx.lineTo(px+r*1.2,py);ctx.lineTo(px,py+r*1.2);ctx.lineTo(px-r*1.2,py);ctx.closePath()
      }else ctx.arc(px,py,r,0,Math.PI*2);
      if(i<n&&kind[i]===1){
        ctx.lineWidth=Math.min(2,r*.49);ctx.strokeStyle=c;ctx.fillStyle="#f9fcfd";ctx.fill();ctx.stroke()
      }else{
        ctx.fill();
        if(r>=2.65){ctx.lineWidth=.9;ctx.strokeStyle="#ffffffc0";ctx.stroke()}
      }
    }
  }
  ctx.globalAlpha=1;
  if(restricted){
    ctx.beginPath();ctx.arc(xx(focus),yy(focus),13,0,Math.PI*2);ctx.strokeStyle="#10354d";ctx.lineWidth=2;ctx.stroke()
  }
  return {nodes,lines,density}
}

if(typeof document==="undefined"){
  let source;
  self.onmessage=({data})=>{
    if(data.source){source=data.source;return}
    const {view,id}=data;
    try{
      const start=performance.now();
      const out=new OffscreenCanvas(view.pw,view.ph);
      const ctx=out.getContext("2d",{alpha:false,willReadFrequently:true});
      const counts=paintAtlas(ctx,source,view);
      const bitmap=out.transferToImageBitmap();
      self.postMessage({bitmap,id,view,counts,elapsed:Math.round(performance.now()-start)},[bitmap])
    }catch{
      self.postMessage({id,error:"当前画布无法绘制，请缩小窗口后重试。"})
    }
  }
}
