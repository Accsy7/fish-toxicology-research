import {buildNeighborhoods,relaxNeighborhoods} from './neighborhoods.mjs';
// The broad regions are reading guides. Their internal shape comes from real
// adjacency neighborhoods; no displayed proximity is a biological prediction.
export const regions = [
 {id:'identity',label:'身份与结构',color:'#6b91b0',x:-780,y:-340,r:215},
 {id:'records',label:'物质与观测',color:'#3c8e9b',x:-245,y:110,r:440},
 {id:'organisms',label:'物种与目录',color:'#599780',x:200,y:-370,r:165},
 {id:'molecules',label:'基因 · 蛋白 · 通路',color:'#9386ad',x:690,y:25,r:330},
 {id:'assays',label:'BioAssay 测定',color:'#b48e60',x:-770,y:535,r:215},
 {id:'bioactivity',label:'生物作用观测',color:'#3c8e9b',x:580,y:565,r:230},
];
export function hash(s){let h=2166136261;for(let i=0;i<s.length;i++)h=Math.imul(h^s.charCodeAt(i),16777619);return h>>>0;}
function rng(seed){return()=>{seed|=0;seed=seed+0x6D2B79F5|0;let t=Math.imul(seed^seed>>>15,1|seed);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;};}

export function layoutCatalog(nodes,edges){
 const start=performance.now(),index=new Map(nodes.map((n,i)=>[n.id,i]));
 const count=nodes.length,degree=new Uint32Array(count),neighbors=Array.from({length:count},()=>[]),pairs=[];
 for(const e of edges){const a=index.get(e.source),b=index.get(e.target);if(a===undefined||b===undefined)continue;pairs.push(a,b);neighbors[a].push(b);neighbors[b].push(a);degree[a]++;degree[b]++;}
 // Assign a source-defined reading region. A substance enters the identity region
 // only when an explicit identity edge exists. Bioactivity membership uses its
 // actual observation domain; no targets or mechanistic links are inferred.
 const groups=new Uint8Array(count);
 for(let i=0;i<count;i++){
  const n=nodes[i],kind=n.kind;
  groups[i]=kind==='identity'?0:['species','taxa'].includes(kind)?2:['gene','protein','pathway'].includes(kind)?3:['assay','activity'].includes(kind)?4:1;
  if(kind==='observation'&&(n.domain||n.detail?.domain)==='bioactivity')groups[i]=5;
  if(kind==='endpoint'&&(n.key||n.id).includes(':bioactivity:'))groups[i]=5;
 }
 for(let i=0;i<count;i++)if(nodes[i].kind==='chemical'){
  const linked=neighbors[i];
  if(linked.some(j=>nodes[j].kind==='identity'))groups[i]=0;
  else {const records=linked.filter(j=>nodes[j].kind==='observation');if(records.length&&records.filter(j=>groups[j]===5).length>records.length/2)groups[i]=5;}
 }
 for(let i=0;i<count;i++)if(nodes[i].kind==='source'){
  const votes=new Uint32Array(6);for(const j of neighbors[i])votes[groups[j]]++;
  groups[i]=votes.indexOf(Math.max(...votes));
 }
 const {ids:neighborhoods,cells}=buildNeighborhoods(nodes,neighbors,groups,degree,hash);
 for(let group=0;group<regions.length;group++){
  const region=regions[group],ranked=cells.filter(c=>c.group===group&&c.members.length).sort((a,b)=>b.members.length-a.members.length||hash(a.key)-hash(b.key));
  const biggest=ranked[0]?.members.length||1;
  ranked.forEach((cell,rank)=>{
   const random=rng(hash(cell.key+'anchor')),theta=rank*2.399963+group*.73+(random()-.5)*.9;
   // Overlapping primary neighborhoods form a dense nucleus. Smaller genuine
   // neighborhoods occupy staggered branches, leaving channels between them.
   const core=[[-.10,.08],[.22,-.12],[-.17,-.23]];
   const radial=region.r*(.49+random()*.47);
   cell.x=region.x+(rank<3?core[rank][0]*region.r:Math.cos(theta)*radial);
   cell.y=region.y+(rank<3?core[rank][1]*region.r:Math.sin(theta)*radial*.88);
   cell.spread=Math.max(16,region.r*.60*Math.pow(cell.members.length/biggest,.38));
   cell.angle=theta;cell.elongation=1.02+random()*.30;
  });
 }
 const positions=new Float32Array(count*2),initial=new Float32Array(count*2);
 const randomPoint=(n,i)=>{
  const r=rng(hash(n.id)),cell=cells[neighborhoods[i]],theta=r()*Math.PI*2;
  if(cell.root===i)return [cell.x,cell.y];
  const gaussian=Math.min(2.6,Math.sqrt(-2*Math.log(Math.max(.006,r()))));
  const radius=cell.spread*gaussian*.51*(.82+.18*Math.sin(theta*3));
  const dx=Math.cos(theta)*radius*cell.elongation,dy=Math.sin(theta)*radius*.72;
  return [cell.x+dx*Math.cos(cell.angle)-dy*Math.sin(cell.angle),cell.y+dx*Math.sin(cell.angle)+dy*Math.cos(cell.angle)];
 };
 for(let i=0;i<count;i++){const p=nodes[i].position||randomPoint(nodes[i],i);positions.set(p,i*2);initial.set(p,i*2);}
 const fresh=i=>!nodes[i].position;
 // Roots stay distributed. Their actual children form small neighborhoods, which
 // gives the cloud internal texture rather than converging on one common center.
 const parentKinds={observation:['chemical'],protein:['gene'],activity:['assay'],identity:['chemical'],species:['taxa']};
 for(const kind of ['identity','observation','protein','activity','species'])for(let i=0;i<count;i++){
  if(nodes[i].kind!==kind||!fresh(i))continue;
  const candidates=neighbors[i].filter(j=>groups[j]===groups[i]&&parentKinds[kind].includes(nodes[j].kind));
  if(!candidates.length)continue;
  const same=candidates.filter(j=>neighborhoods[i]===neighborhoods[j]),choices=same.length?same:candidates;
  const parent=choices.reduce((a,b)=>hash(nodes[a].id)<hash(nodes[b].id)?a:b),r=rng(hash(nodes[i].id+'local'));
  const angle=r()*Math.PI*2,spread=kind==='activity'?46:kind==='observation'?35:28;
  const distance=9+Math.sqrt(r())*spread,blend=same.length?.91:.58;
  positions[i*2]=positions[parent*2]*blend+initial[i*2]*(1-blend)+Math.cos(angle)*distance;
  positions[i*2+1]=positions[parent*2+1]*blend+initial[i*2+1]*(1-blend)+Math.sin(angle)*distance;
 }
 // Local source hubs are situated among their actual members, with a bounded
 // offset for readability. Cross-region hubs stay in their source-defined region.
 for(let i=0;i<count;i++)if(['endpoint','source','pathway'].includes(nodes[i].kind)&&fresh(i)){
  const members=neighbors[i].filter(j=>groups[j]===groups[i]);if(!members.length)continue;
  let x=0,y=0;for(const j of members){x+=positions[j*2];y+=positions[j*2+1];}
  const weight=nodes[i].kind==='pathway'?.4:nodes[i].kind==='endpoint'?.16:.65;
  positions[i*2]=positions[i*2]*(1-weight)+x/members.length*weight;
  positions[i*2+1]=positions[i*2+1]*(1-weight)+y/members.length*weight;
 }
 // A few highly connected taxa/species sit on the real neighborhoods they
 // connect. Their semantic color stays green; the regional label is only a
 // reading guide, not a requirement to put every green node in one island.
 for(let i=0;i<count;i++)if(fresh(i)&&['taxa','species'].includes(nodes[i].kind)&&degree[i]>55){
  const members=neighbors[i].filter(j=>groups[j]!==groups[i]&&nodes[j].kind!=='source');
  if(members.length<degree[i]*.65)continue;
  let x=0,y=0;for(const j of members){x+=positions[2*j];y+=positions[2*j+1];}
  positions[2*i]=positions[2*i]*.35+x/members.length*.65;
  positions[2*i+1]=positions[2*i+1]*.35+y/members.length*.65;
 }
 // Relaxation moves only unplaced objects; with none (only new relations) it would change nothing.
 if(nodes.some(n=>!n.position))relaxNeighborhoods(nodes,pairs,positions,degree,groups,neighborhoods);
 // Incremental expansion must never rearrange manually placed or existing nodes.
 for(let i=0;i<count;i++)if(nodes[i].position)positions.set(nodes[i].position,i*2);
 const anchors={},counts={};for(let i=0;i<count;i++){const kind=nodes[i].kind;counts[kind]=(counts[kind]||0)+1;if(!anchors[kind])anchors[kind]=[0,0];anchors[kind][0]+=positions[i*2];anchors[kind][1]+=positions[i*2+1];}
 for(const k in anchors){anchors[k][0]/=counts[k];anchors[k][1]/=counts[k];}
 const regionCounts=new Uint32Array(6);for(const group of groups)regionCounts[group]++;
 return {positions,degree,anchors,groups,neighborhoods,regions:regions.filter((r,i)=>regionCounts[i]).map((r)=>({...r,count:regionCounts[regions.indexOf(r)]})),layoutMs:performance.now()-start};
}
