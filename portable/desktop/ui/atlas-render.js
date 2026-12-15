"use strict";
// Shared drawing code for the UI fallback and the isolated full graph worker.
function paintAtlas(ctx,data,view){
  const {n,e,off,rel,kind,N,areas,degree,x,y,colors,focus,relevant,restricted,visibleCount}=data;
  const {width,height,dx,dy,k,all}=view;
  const dpi=ctx.canvas.width/width;
  ctx.setTransform(dpi,0,0,dpi,0,0);
  ctx.fillStyle="#f9fcfd";ctx.fillRect(0,0,width,height);
  const bw=width*k,bh=height*k,ox=(width-bw)/2+dx,oy=(height-bh)/2+dy;
  const xx=i=>x[i]*bw+ox,yy=i=>y[i]*bh+oy;
  const inFrame=i=>xx(i)>-5&&xx(i)<width+5&&yy(i)>-5&&yy(i)<height+5;
  // All nodes are kept for hit-testing. Edges are thinned only for the
  // overview, never when counting or selecting a neighbourhood.
  const stride=all||restricted?1:Math.max(1,Math.floor(e/(16000*Math.sqrt(k))));
  ctx.lineWidth=N>2000?.55:1;
  ctx.strokeStyle=N>2000?"#7798ac0d":"#7798ac52";
  let lines=0;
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
  let nodes=0;
  const step=all?1:Math.max(1,Math.floor(visibleCount/(35000*Math.sqrt(k))));
  for(let i=N-1;i>=0;i-=(i<=n||restricted?1:Math.min(step,i-n))){
    if((restricted&&!relevant[i])||!inFrame(i))continue;
    nodes++;
    const px=xx(i),py=yy(i),c=colors[areas[i]],r=i<n?Math.min(N>2000?4:11,1.5+Math.log2(1+degree[i])*.9):Math.min(3.8,N>2000?Math.sqrt(k)*.65:3.8);
    ctx.fillStyle=c;
    if(i>=n&&r<=1.3)ctx.fillRect(px,py,r,r);
    else{
      ctx.beginPath();ctx.arc(px,py,r,0,Math.PI*2);
      if(i<n&&kind[i]===1){ctx.lineWidth=1.6;ctx.strokeStyle=c;ctx.fillStyle="#fff";ctx.fill();ctx.stroke()}
      else ctx.fill();
    }
  }
  if(restricted){
    ctx.beginPath();ctx.arc(xx(focus),yy(focus),13,0,Math.PI*2);ctx.strokeStyle="#10354d";ctx.lineWidth=2;ctx.stroke()
  }
  return {nodes,lines}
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
