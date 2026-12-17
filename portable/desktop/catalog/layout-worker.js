import {layoutCatalog} from './layout-engine.mjs';
import {edgeLayout} from './graph-style.mjs';
// Only the newest queued request is laid out; the page discards older seq values anyway.
// A failed layout replies with its seq, so the page can stop waiting for it.
let latest=null;
self.onmessage=({data})=>{
 const idle=!latest;latest=data;
 if(idle)setTimeout(()=>{
  const job=latest;latest=null;
  try{
   const result=layoutCatalog(job.nodes,job.edges),{overview,edgeStyle}=edgeLayout(job.nodes,job.edges,result);
   self.postMessage({...result,overview,edgeStyle,seq:job.seq},[result.positions.buffer,result.degree.buffer,result.groups.buffer,result.neighborhoods.buffer,overview.buffer,edgeStyle.buffer]);
  }catch(e){self.postMessage({seq:job.seq,error:String(e?.message||e)});}
 },0);
};
