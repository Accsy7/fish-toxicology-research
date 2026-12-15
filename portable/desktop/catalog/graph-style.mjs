import {hash,regions} from './layout-engine.mjs';
const strength={ 'exact-id':4,'exact-species':4,'protein-gene':3.4,'observation-chemical':2.8,'activity-assay':2.5,'pathway-gene':1.7,'pathway-protein':1.7,'activity-cid':1.35,'observation-endpoint':1.2,'source':.24 };

// Returns the sampled edges as indices into `edges`, in the same order as before.
export function selectOverviewEdges(nodes,edges,degree,groups,neighborhoods,budget=10500){
 const index=new Map(nodes.map((n,i)=>[n.id,i]));
 const candidates=edges.flatMap((edge,i)=>{
  const a=index.get(edge.source),b=index.get(edge.target);if(a===undefined||b===undefined)return [];
  const ca=neighborhoods?.[a]??groups[a],cb=neighborhoods?.[b]??groups[b];
  const cross=groups[a]!==groups[b],local=ca===cb,key=edge.source+'|'+edge.target+'|'+edge.relation;
  const rare=Math.min(degree[a],degree[b])<=2?1.6:1;
  const weight=(strength[edge.relation]||1)*(cross?1.15:local?1.2:1)*rare;
  const rank=-Math.log((hash(key)+.5)/4294967296)/weight;
  return [{edge,i,a,b,ca,cb,cross,rank,pair:[Math.min(groups[a],groups[b]),Math.max(groups[a],groups[b])].join(':')}];
 }).sort((a,b)=>a.rank-b.rank||a.i-b.i);
 const selected=[],used=new Set(),hubUse=new Uint32Array(nodes.length),pairUse=new Map();
 const add=c=>{if(used.has(c.i)||selected.length>=budget)return;used.add(c.i);selected.push(c.i);hubUse[c.a]++;hubUse[c.b]++;if(c.cross)pairUse.set(c.pair,(pairUse.get(c.pair)||0)+1);};
 // Retain a spanning backbone of actual neighborhood links before allocating
 // the remaining visual budget. Selection still restores all incident edges.
 const parent=new Map(),root=x=>{if(!parent.has(x))parent.set(x,x);let r=x;while(parent.get(r)!==r)r=parent.get(r);while(parent.get(x)!==x){const next=parent.get(x);parent.set(x,r);x=next;}return r;};
 for(const c of candidates)if(c.ca!==c.cb){const a=root(c.ca),b=root(c.cb);if(a!==b){parent.set(a,b);add(c);}}
 // Each represented region pair gets a real bridge, even when its relation type
 // has low weight; this is visibility, not a claim of scientific significance.
 const represented=new Set();for(const c of candidates)if(c.cross&&!represented.has(c.pair)){represented.add(c.pair);add(c);}
 for(const c of candidates){
  if(selected.length>=budget)break;
  const limitA=degree[c.a]>250?(c.cross?32:125):degree[c.a]>80?(c.cross?28:80):Infinity,limitB=degree[c.b]>250?(c.cross?32:125):degree[c.b]>80?(c.cross?28:80):Infinity;
  if(hubUse[c.a]>=limitA||hubUse[c.b]>=limitB||(c.cross&&(pairUse.get(c.pair)||0)>=140))continue;
  add(c);
 }
 return Int32Array.from(selected);
}

// Sampling and curve routing depend only on the finished layout. They run once
// in the Worker per layout, so selecting objects never re-hashes edge ids.
export function edgeLayout(nodes,edges,{positions,degree,groups,neighborhoods}){
 const index=new Map(nodes.map((n,i)=>[n.id,i])),style=new Float32Array(edges.length*2);
 edges.forEach((e,k)=>{const a=index.get(e.source),b=index.get(e.target);if(a===undefined||b===undefined)return;const {bend,weight}=edgeAppearance(a,b,groups,neighborhoods,positions,e.source,e.target,e.relation);style[2*k]=bend;style[2*k+1]=weight;});
 return {overview:selectOverviewEdges(nodes,edges,degree,groups,neighborhoods),edgeStyle:style};
}

export function edgeAppearance(a,b,groups,neighborhoods,positions,sourceId,targetId,relation){
 const ga=groups[a],gb=groups[b],cross=ga!==gb,local=neighborhoods?.[a]===neighborhoods?.[b];
 const h=hash([sourceId,targetId].sort().join('|')),v=(h%1000)/999;
 const r1=regions[ga],r2=regions[gb],dx=positions[b*2]-positions[a*2],dy=positions[b*2+1]-positions[a*2+1];
 // The requested identity--assay bow stays directed inward. Other bridges are
 // shallower and vary with their actual neighborhood, avoiding parallel ribbons.
 const identityAssay=(ga===0&&gb===4)||(ga===4&&gb===0);
 const inward=Math.sign(-(r2.y-r1.y)*(-100-(r1.x+r2.x)/2)+(r2.x-r1.x)*(80-(r1.y+r2.y)/2))||(ga<gb?1:-1);
 const sign=identityAssay?inward:((h&1)?1:-1)*(sourceId<targetId?1:-1);
 const bend=sign*(identityAssay?.32+.15*v:cross?.055+.16*v:local?.025+.105*v:.06+.18*v);
 const length=Math.hypot(dx,dy),weight=relation==='source'?.42:identityAssay?.95:cross?.9:local?1.25:length<220?1:.72;
 return {bend,weight};
}
