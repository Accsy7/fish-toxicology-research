// Render the very same worker output on machines without a WebGL 2 context.
// The transparent label layer stays usable even after a graphics driver reset.
export function draw2d(r,ctx,vector=null){
  if(!r.lineData||!r.nodes.length)return;
  const clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
  const mix=(a,b)=>a+(b-a)*r.focusLevel;
  const scale=clamp(r.camera.z**.22,.65,1.8),factor=r.nodeScale*(r.width<700?.7:1);
  const points=r.nodes.map((_,i)=>r.screen(i));
  const lines=r.lineData,look=r.look;
  const color=(v,i)=>`rgb(${Math.round(v[i]*255)},${Math.round(v[i+1]*255)},${Math.round(v[i+2]*255)})`;
  ctx?.save();
  function links(begin,end,focus){
    const width=focus?1+1.2*r.focusLevel:1;
    if(ctx)ctx.lineWidth=width;
    for(let i=begin;i<end;i++){
      const o=13*i,k=r.drawnIndices[i];
      const a=points[r.edgeEnds[k*2]],b=points[r.edgeEnds[k*2+1]];
      const dx=b.x-a.x,dy=b.y-a.y,length=Math.max(.001,Math.hypot(dx,dy));
      const bend=clamp(lines[o+11],-560*r.camera.z/length,560*r.camera.z/length);
      const alpha=r.edgeOpacity*lines[o+12];
      const opacity=clamp(!focus&&r.scope?.joined?alpha:mix(alpha,focus?clamp(r.edgeOpacity*10,.82,.94):alpha*.3),0,1);
      const cx=(a.x+b.x)/2-dy*bend,cy=(a.y+b.y)/2+dx*bend;
      if(vector){
        vector.edge(a,b,cx,cy,color(lines,o+4),focus?color(lines,o+7):null,width,opacity);
        continue;
      }
      ctx.globalAlpha=opacity;
      if(focus){
        const gradient=ctx.createLinearGradient(a.x,a.y,b.x,b.y);
        gradient.addColorStop(0,color(lines,o+4));gradient.addColorStop(1,color(lines,o+7));
        ctx.strokeStyle=gradient;
      }else ctx.strokeStyle=color(lines,o+4);
      ctx.beginPath();ctx.moveTo(a.x,a.y);
      ctx.quadraticCurveTo(cx,cy,b.x,b.y);
      ctx.stroke();
    }
  }
  function nodes(begin,end){
    for(let slot=begin;slot<end;slot++){
      const i=r.pointOrder[slot],{x,y}=points[i];
      if(x< -18||y< -18||x>r.width+18||y>r.height+18)continue;
      const k=6*i,state=r.nodeState[i],base=r.pointData[9*slot+5]*scale,alpha=r.pointData[9*slot+8];
      const size=mix(base,Math.max(base,state===2?13:state?5.5:0))*factor;
      const type=look[k+4]%4;
      const opacity=mix(alpha,state===2?1:state?.96:alpha*.32);
      if(vector){
        vector.node(x,y,size,type,color(look,k),state===2,look[k+4]>=4,opacity);
        continue;
      }
      ctx.globalAlpha=opacity;
      ctx.fillStyle=color(look,k);
      ctx.beginPath();
      if(type===2)ctx.rect(x-size/2,y-size/2,size,size);
      else ctx.arc(x,y,size/2,0,2*Math.PI);
      if(type===1&&state!==2){ctx.moveTo(x+size*.2,y);ctx.arc(x,y,size*.2,0,2*Math.PI,true)}
      ctx.fill("evenodd");
      if(state===2||look[k+4]>=4){
        ctx.strokeStyle=state===2?"#214958":"#e8f6ff";
        ctx.lineWidth=Math.max(.6,size*.1);ctx.beginPath();ctx.arc(x,y,size*.33,0,Math.PI*2);ctx.stroke();
      }
    }
  }
  links(0,r.contextEdgeCount,false);
  nodes(0,r.contextPointCount);
  links(r.contextEdgeCount,r.drawnIndices.length,true);
  nodes(r.contextPointCount,r.nodes.length);
  ctx?.restore();
}
