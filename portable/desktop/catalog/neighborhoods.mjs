// Reading neighborhoods derived from existing adjacency. These are display
// anchors, not inferred biological communities, and never create graph edges.
const role = {endpoint:3,pathway:3,assay:3,taxa:2,species:1.5,identity:1.5,chemical:1,gene:1,protein:.5,observation:.08,activity:.08,source:0};
const landmarkKinds = new Set(['endpoint','pathway','assay','taxa']);

export function buildNeighborhoods(nodes,neighbors,groups,degree,hash){
 const ids=new Int32Array(nodes.length).fill(-1),cells=[];
 const local=neighbors.map((list,i)=>list.filter(j=>groups[i]===groups[j]&&nodes[i].kind!=='source'&&nodes[j].kind!=='source'));
 const add=(root,group)=>{const id=cells.length;cells.push({id,root,group,members:[],key:nodes[root].id});return id;};
 for(let group=0;group<6;group++){
  const members=nodes.map((_,i)=>i).filter(i=>groups[i]===group);
  const ranked=members.filter(i=>local[i].length>=3&&role[nodes[i].kind]>0).sort((a,b)=>(role[nodes[b].kind]||.1)*Math.sqrt(local[b].length)-(role[nodes[a].kind]||.1)*Math.sqrt(local[a].length)||hash(nodes[a].id)-hash(nodes[b].id));
  const seeds=ranked.slice(0,Math.min(24,Math.max(3,Math.round(Math.sqrt(members.length)/4))));
  const queue=[];
  for(const i of seeds){ids[i]=add(i,group);queue.push(i);}
  // A multi-source graph walk keeps actual adjacent members around a real seed.
  for(let head=0;head<queue.length;head++){const i=queue[head];for(const j of local[i])if(ids[j]<0){ids[j]=ids[i];queue.push(j);}}
  const shared=new Map(),seen=new Set();
  for(const start of members){
   if(ids[start]>=0||seen.has(start)||nodes[start].kind==='source')continue;
   const component=[start];seen.add(start);
   for(let head=0;head<component.length;head++)for(const j of local[component[head]])if(ids[j]<0&&!seen.has(j)){seen.add(j);component.push(j);}
   const root=component.reduce((a,b)=>degree[b]>degree[a]||degree[b]===degree[a]&&hash(nodes[b].id)<hash(nodes[a].id)?b:a);
   // Disconnected local pairs can share a real taxon, assay or endpoint outside
   // this reading region. Use that documented two-hop neighbor, not hash buckets.
   const votes=new Map();
   for(const i of component)for(const j of neighbors[i]){
    const vote=k=>{if(landmarkKinds.has(nodes[k].kind))votes.set(k,(votes.get(k)||0)+1/Math.sqrt(Math.max(1,degree[k])));};
    vote(j);if(!landmarkKinds.has(nodes[j].kind)&&nodes[j].kind!=='source')for(const k of neighbors[j])vote(k);
   }
   let anchor=-1,best=0;for(const [k,score]of votes)if(score>best||(score===best&&(anchor<0||hash(nodes[k].id)<hash(nodes[anchor].id)))){anchor=k;best=score;}
   const key=anchor<0?nodes[root].id:nodes[anchor].id;
   if(!shared.has(key))shared.set(key,add(root,group));
   for(const i of component)ids[i]=shared.get(key);
  }
 }
 // Provenance follows the neighborhood most represented by its real members.
 for(let i=0;i<nodes.length;i++)if(ids[i]<0){
  const votes=new Map();for(const j of neighbors[i])if(ids[j]>=0&&groups[j]===groups[i])votes.set(ids[j],(votes.get(ids[j])||0)+1);
  let winner=-1,best=0;for(const [id,n]of votes)if(n>best){winner=id;best=n;}
  ids[i]=winner<0?add(i,groups[i]):winner;
 }
 for(let i=0;i<nodes.length;i++)cells[ids[i]].members.push(i);
 return {ids,cells};
}

// Bounded spatial separation: only close grid neighbors are checked. The grid
// is rebuilt in the Worker, never on a camera frame. Existing positions are fixed.
export function relaxNeighborhoods(nodes,pairs,positions,degree,groups,ids){
 const home=positions.slice(),delta=new Float32Array(positions.length),cellSize=12;
 // Numeric cell keys (injective while |y| < 12M world units) replace per-lookup strings; results are unchanged.
 const source=Uint8Array.from(nodes,n=>n.kind==='source'?1:0),fixed=Uint8Array.from(nodes,n=>n.position?1:0),cell=(x,y)=>x*2097152+y;
 for(let tick=0;tick<16;tick++){
  delta.fill(0);
  for(let k=0;k<pairs.length;k+=2){
   const a=pairs[k],b=pairs[k+1],dx=positions[2*b]-positions[2*a],dy=positions[2*b+1]-positions[2*a+1],length=Math.max(.01,Math.hypot(dx,dy));
   const local=ids[a]===ids[b],cross=groups[a]!==groups[b];
   const provenance=source[a]||source[b];
   const strength=provenance?.0005:local?.037:cross?.0003:.0015;
   const f=Math.max(-.04,Math.min(.04,(length-(local?23:90))/length*strength));
   const fa=f/Math.sqrt(degree[a]||1),fb=f/Math.sqrt(degree[b]||1);
   delta[2*a]+=dx*fa;delta[2*a+1]+=dy*fa;delta[2*b]-=dx*fb;delta[2*b+1]-=dy*fb;
  }
  const grid=new Map();
  for(let i=0;i<nodes.length;i++){
   const x=positions[2*i],y=positions[2*i+1],gx=Math.floor(x/cellSize),gy=Math.floor(y/cellSize);let checked=0;
   for(let ox=-1;ox<=1&&checked<28;ox++)for(let oy=-1;oy<=1&&checked<28;oy++)for(const j of grid.get(cell(gx+ox,gy+oy))||[]){
    if(checked++>=28)break;
    let dx=x-positions[2*j],dy=y-positions[2*j+1],d=Math.hypot(dx,dy),min=2.1+Math.min(2.2,Math.log2(1+Math.max(degree[i],degree[j]))*.22);
    if(d>=min)continue;if(d<.001){dx=.3;dy=.2;d=Math.hypot(dx,dy);}
    const f=(min-d)/d*.24;delta[2*i]+=dx*f;delta[2*i+1]+=dy*f;delta[2*j]-=dx*f;delta[2*j+1]-=dy*f;
   }
   const key=cell(gx,gy);if(!grid.has(key))grid.set(key,[]);grid.get(key).push(i);
  }
  for(let i=0;i<nodes.length;i++)if(!fixed[i])for(let j=0;j<2;j++){const k=2*i+j;positions[k]+=Math.max(-8,Math.min(8,delta[k]+(home[k]-positions[k])*.09));}
 }
}
