const clamp=(value,min,max)=>Math.max(min,Math.min(max,value));
const smooth=value=>value*value*value*(value*(value*6-15)+10);

export function cameraViewport(width,height,insets={}){
  const w=Math.max(2,width),h=Math.max(2,height),side=value=>Number.isFinite(Number(value))?Math.max(0,Number(value)):0;
  const left=clamp(side(insets.left),0,w-2),right=clamp(side(insets.right),0,w-left-2);
  const top=clamp(side(insets.top),0,h-2),bottom=clamp(side(insets.bottom),0,h-top-2);
  return {left,right,top,bottom,width:w-left-right,height:h-top-bottom,centerX:(left+w-right)/2,centerY:(top+h-bottom)/2};
}
export function centeredCamera(point,z,viewport,width,height){return {x:point.x-(viewport.centerX-width/2)/z,y:point.y-(viewport.centerY-height/2)/z,z};}

/** Camera-only path; node positions and graph membership never enter it. */
export function cameraTransition(from,to,{width=900,height=650,animate=true,reducedMotion=false,duration,anchor,pullback=true,responsive=false}={}){
  if(!['x','y','z'].every(key=>Number.isFinite(from[key])&&Number.isFinite(to[key]))||from.z<=0||to.z<=0)throw TypeError('Camera coordinates and positive zoom must be finite.');
  const start={...from},target={...to},dx=target.x-start.x,dy=target.y-start.y;
  const distance=Math.hypot(dx,dy),span=Math.max(1,Math.min(width,height));
  const screens=distance*Math.min(start.z,target.z)/span;
  const logStart=Math.log(start.z),logEnd=Math.log(target.z);
  // Only long transfers pull back. The smooth arch has zero endpoint velocity,
  // so a nearby click or a small zoom does not first travel away from its target.
  const retreats=Boolean(pullback&&!anchor&&screens>.85);
  const cruise=retreats?Math.min(start.z,target.z,span/(distance*1.25)):Math.min(start.z,target.z);
  const depth=retreats?Math.max(0,(logStart+logEnd)/2-Math.log(cruise)):0;
  const changed=distance*Math.max(start.z,target.z)>.01||Math.abs(logEnd-logStart)>.00001;
  const ms=animate&&!reducedMotion&&changed?clamp(duration??(420+150*Math.log2(1+screens)+100*Math.abs(logEnd-logStart)),140,1100):0;
  const policy=!animate?'instant-request':reducedMotion?'reduced-motion':!changed?'unchanged':'animated';
  return {duration:ms,from:start,target,policy,reducedMotionRequested:Boolean(reducedMotion),animationRequested:Boolean(animate),kind:retreats?'pullback':'direct',at(progress){
    const t=clamp(progress,0,1);if(t===0)return {...start};if(t===1)return {...target};
    const eased=responsive?1-(1-t)**3:smooth(t),z=Math.exp(logStart+(logEnd-logStart)*eased-depth*Math.sin(Math.PI*t)**2);
    if(anchor)return {x:anchor.world.x-anchor.offset.x/z,y:anchor.world.y-anchor.offset.y/z,z};
    return {x:start.x+dx*eased,y:start.y+dy*eased,z};
  }};
}
