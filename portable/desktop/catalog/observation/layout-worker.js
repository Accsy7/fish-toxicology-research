/* Numeric graph worker. All source relations stay in typed arrays; no per-edge objects. */
const MISSING = 0xffffffff;
let graph = null;
const now = () => performance.now();
const frac = n => n - Math.floor(n);
const numeric = v => Number(v) || 0;
const random = value => {let x=(value+0x9e3779b9)|0;x=Math.imul(x^(x>>>16),0x21f0aaad);x=Math.imul(x^(x>>>15),0x735a2d97);return ((x^(x>>>15))>>>0)/4294967296;};
const normal = (id,salt=0) => Math.max(-3,Math.min(3,Math.sqrt(-2*Math.log(Math.max(1e-8,random(id*2+salt))))*Math.cos(Math.PI*2*random(id*2+salt+1))));

function arrangeRegions(groups,links){
  // Four source domain classes are the visual hierarchy. A large toxicity
  // source becomes a subordinate lobe. Neither lobe nor position is a claim
  // about biological community, similarity, or risk.
  const toxicityProviders=new Map();for(const g of groups)if(g.domain===0)toxicityProviders.set(g.provider,(toxicityProviders.get(g.provider)||0)+g.count);
  const dominantToxicity=[...toxicityProviders].sort((a,b)=>b[1]-a[1])[0]?.[0],splitToxicity=toxicityProviders.size>1;
  const macros=[],lookup=new Map(),G=groups.length;
  const seed={0:[-350,100],1:[1050,20],2:[180,-860],3:[-900,650],4:[650,850]};
  for(const g of groups){const key=g.domain===0&&splitToxicity&&g.provider===dominantToxicity?4:g.domain;let m=lookup.get(key);if(!m){m={id:macros.length,key,domain:g.domain,count:0,members:[]};lookup.set(key,m);macros.push(m);}m.count+=g.count;m.members.push(g);g.macroGroup=m.id;}
  const P=macros.length,maxCount=Math.max(1,...macros.map(m=>m.count)),macroLinks=new Float64Array(P*P);
  for(let a=0;a<G;a++)for(let b=a+1;b<G;b++){const ma=groups[a].macroGroup,mb=groups[b].macroGroup;if(ma!==mb){macroLinks[ma*P+mb]+=links[a*G+b];macroLinks[mb*P+ma]+=links[a*G+b];}}
  let maxLink=0;for(const value of macroLinks)maxLink=Math.max(maxLink,value);
  for(const m of macros){m.radius=280+420*Math.pow(m.count/maxCount,.28);if(m.key===4)m.radius*=.76;const pos=seed[m.key];m.seedX=pos[0];m.seedY=pos[1];m.x=m.seedX;m.y=m.seedY;m.vx=m.vy=0;}
  const force=new Float64Array(P*2);
  for(let step=0;step<300;step++){
    force.fill(0);
    for(let a=0;a<P;a++)for(let b=a+1;b<P;b++){const ma=macros[a],mb=macros[b],dx=mb.x-ma.x,dy=mb.y-ma.y,d=Math.max(1,Math.hypot(dx,dy)),rest=(ma.radius+mb.radius)*.92+60,weight=macroLinks[a*P+b],repel=4000/(d+100)+Math.max(0,rest-d)*.5,attract=weight?Math.log1p(weight)/Math.max(1,Math.log1p(maxLink))*.018*Math.max(0,d-rest):0,f=repel-attract;force[a*2]-=dx/d*f;force[a*2+1]-=dy/d*f;force[b*2]+=dx/d*f;force[b*2+1]+=dy/d*f;}
    for(const m of macros){m.vx=(m.vx+(force[m.id*2]+(m.seedX-m.x)*.06)*.15)*.72;m.vy=(m.vy+(force[m.id*2+1]+(m.seedY-m.y)*.06)*.15)*.72;m.x+=Math.max(-18,Math.min(18,m.vx));m.y+=Math.max(-18,Math.min(18,m.vy));}
  }
  for(const m of macros){
    const members=m.members.filter(g=>g.count),maxLocal=Math.max(1,...members.map(g=>g.count));
    for(const g of m.members){g.sigma=m.radius*(.12+.17*Math.pow(g.count/maxLocal,.35));g.lx=normal(g.id,41)*m.radius*.33;g.ly=normal(g.id,111)*m.radius*.3;g.vx=g.vy=0;}
    for(let step=0;step<140;step++){
      for(const g of members){g.fx=-g.lx*.065;g.fy=-g.ly*.065;}
      for(let a=0;a<members.length;a++)for(let b=a+1;b<members.length;b++){const ga=members[a],gb=members[b],dx=gb.lx-ga.lx,dy=gb.ly-ga.ly,d=Math.max(1,Math.hypot(dx,dy)),rest=(ga.sigma+gb.sigma)*1.05,shared=links[ga.id*G+gb.id],f=3000/(d+60)+Math.max(0,rest-d)*.2-(shared?Math.log1p(shared)*.003*Math.max(0,d-rest):0);ga.fx-=dx/d*f;ga.fy-=dy/d*f;gb.fx+=dx/d*f;gb.fy+=dy/d*f;}
      for(const g of members){g.vx=(g.vx+g.fx*.18)*.7;g.vy=(g.vy+g.fy*.18)*.7;g.lx+=g.vx;g.ly+=g.vy;}
    }
    let cx=0,cy=0;for(const g of members){cx+=g.lx*g.count;cy+=g.ly*g.count;}cx/=Math.max(1,m.count);cy/=Math.max(1,m.count);
    for(const g of m.members){const dx=g.lx-cx,dy=g.ly-cy,d=Math.max(1,Math.hypot(dx,dy)),cap=Math.min(1,m.radius*.75/d);g.x=1700+m.x+dx*cap;g.y=1200+m.y+dy*cap;g.width=g.height=g.sigma*5;}
  }
}

function progress(phase, value) { postMessage({event: 'progress', phase, progress: value}); }
function asArray(value, Type) {
  if (value instanceof Type) return value;
  if (value instanceof ArrayBuffer) return new Type(value);
  if (ArrayBuffer.isView(value)) return new Type(value.buffer, value.byteOffset, value.byteLength / Type.BYTES_PER_ELEMENT);
  return new Type(value || 0);
}

function build(manifest, input) {
  const started = now();
  const b = {};
  for (const key of ['entityKind','domain','support','provider']) b[key] = asArray(input[key], Uint8Array);
  for (const key of ['entityDegree','chemical','species','endpoint','target','extraChemicalRecord','extraChemicalNode']) b[key] = asArray(input[key], Uint32Array);
  const E = numeric(manifest.entityCount ?? manifest.counts?.entities ?? b.entityKind.length);
  const R = numeric(manifest.recordCount ?? manifest.observationCount ?? manifest.counts?.records ?? b.chemical.length);
  const start = numeric(manifest.observationNodeStart ?? E), N = start + R;
  if (start !== E || b.entityKind.length !== E) throw Error('实体和观测节点必须为连续且互不重叠的 ID 区间。');
  for (const key of ['chemical','species','endpoint','target']) if (b[key].length !== R) throw Error(key + ' 关系列长度与 recordCount 不符。');
  if (b.domain.length !== R) throw Error('domain 长度与 recordCount 不符。');
  if (b.extraChemicalRecord.length !== b.extraChemicalNode.length) throw Error('额外化学标识两列长度不同。');
  progress('构建关系索引', .1);
  const degree = new Uint32Array(E), domainCounts = new Uint32Array(4), endpointCount = new Uint32Array(E);
  let edgeCount = 0;
  for (let r=0; r<R; r++) {
    domainCounts[Math.min(3,b.domain[r])]++;
    for (const key of ['chemical','species','endpoint','target']) { const id=b[key][r]; if (id!==MISSING) { if(id>=E) throw Error(key+' 含越界实体 ID'); degree[id]++; edgeCount++; } }
    const ep=b.endpoint[r]; if(ep!==MISSING) endpointCount[ep]++;
  }
  for (let i=0; i<b.extraChemicalRecord.length; i++) {
    if (b.extraChemicalRecord[i]>=R || b.extraChemicalNode[i]>=E) throw Error('额外化学标识含越界 ID');
    degree[b.extraChemicalNode[i]]++; edgeCount++;
  }
  const offsets = new Uint32Array(E+1);
  for (let i=0;i<E;i++) offsets[i+1]=offsets[i]+degree[i];
  const records = new Uint32Array(edgeCount), cursor=offsets.slice(0,E);
  for (let r=0;r<R;r++) for(const key of ['chemical','species','endpoint','target']) {const id=b[key][r];if(id!==MISSING)records[cursor[id]++]=r;}
  for(let i=0;i<b.extraChemicalRecord.length;i++) records[cursor[b.extraChemicalNode[i]]++]=b.extraChemicalRecord[i];
  // A second compact index retains every additional source identity on a record.
  const extraOffsets = new Uint32Array(R+1);
  for(const r of b.extraChemicalRecord) extraOffsets[r+1]++;
  for(let r=0;r<R;r++) extraOffsets[r+1]+=extraOffsets[r];
  const extraIds=new Uint32Array(b.extraChemicalNode.length), extraCursor=extraOffsets.slice(0,R);
  for(let i=0;i<b.extraChemicalRecord.length;i++) extraIds[extraCursor[b.extraChemicalRecord[i]]++]=b.extraChemicalNode[i];
  progress('按来源和实际共享对象组织布局', .3);
  // Regions are documented source partitions, NOT inferred scientific communities.
  // Their force links count shared source entities; no coarse links are rendered.
  const sourceBuckets=new Map(),domainNames=['毒性','理化性质','环境与体内过程','生物作用'];
  for(let r=0;r<R;r++){const key=Math.min(3,b.domain[r])*256+(b.provider[r]||0);let bucket=sourceBuckets.get(key);if(!bucket){bucket={key,domain:Math.min(3,b.domain[r]),provider:b.provider[r]||0,count:0,endpoints:new Map()};sourceBuckets.set(key,bucket);}bucket.count++;const ep=b.endpoint[r];if(ep!==MISSING)bucket.endpoints.set(ep,(bucket.endpoints.get(ep)||0)+1);}
  const groups=[],groupMaps=new Map();
  for(const bucket of [...sourceBuckets.values()].sort((a,c)=>a.key-c.key)){
    const split=bucket.count>100000?4:bucket.count>20000?2:0,top=[...bucket.endpoints].sort((a,c)=>c[1]-a[1]||a[0]-c[0]).slice(0,split),map=new Map();
    const providerLabel=manifest.dictionaries?.provider?.[bucket.provider]||'来源 '+bucket.provider;
    for(const [ep]of top){map.set(ep,groups.length);groups.push({id:groups.length,domain:bucket.domain,provider:bucket.provider,endpointId:ep,label:providerLabel+' · 指标 '+ep,count:0});}
    const fallback=groups.length;groups.push({id:fallback,domain:bucket.domain,provider:bucket.provider,endpointId:null,label:providerLabel+' · '+domainNames[bucket.domain],count:0});groupMaps.set(bucket.key,{map,fallback});
  }
  const G=groups.length,rowGroup=new Uint16Array(R);
  for(let r=0;r<R;r++){const lookup=groupMaps.get(Math.min(3,b.domain[r])*256+(b.provider[r]||0)),id=lookup.map.get(b.endpoint[r])??lookup.fallback;rowGroup[r]=id;groups[id].count++;}
  const coarseLinks=new Float64Array(G*G),counts=new Uint32Array(G),stamps=new Uint32Array(G),touched=new Uint16Array(G),entityHome=new Uint16Array(E),groupAnchors=new Int32Array(G).fill(-1),colorCategory=new Uint8Array(N+G),categoryCounts=new Uint32Array(4);
  for(let r=0;r<R;r++)colorCategory[start+r]=Math.min(3,b.domain[r]);for(const g of groups)colorCategory[N+g.id]=g.domain;
  for(let e=0;e<E;e++){
    let size=0,best=-1,bestCount=0;const tag=e+1,total=offsets[e+1]-offsets[e];
    for(let p=offsets[e];p<offsets[e+1];p++){const gi=rowGroup[records[p]];if(stamps[gi]!==tag){stamps[gi]=tag;counts[gi]=0;touched[size++]=gi;}counts[gi]++;if(counts[gi]>bestCount||counts[gi]===bestCount&&random(e*97+gi)>random(e*97+best)){best=gi;bestCount=counts[gi];}}
    categoryCounts.fill(0);for(let i=0;i<size;i++)categoryCounts[groups[touched[i]].domain]+=counts[touched[i]];let category=0;for(let d=1;d<4;d++)if(categoryCounts[d]>categoryCounts[category])category=d;colorCategory[e]=total?category:255;
    best=-1;bestCount=0;for(let i=0;i<size;i++){const gi=touched[i];if(groups[gi].domain===category&&(counts[gi]>bestCount||counts[gi]===bestCount&&random(e*97+gi)>random(e*97+best))){best=gi;bestCount=counts[gi];}}
    entityHome[e]=Math.max(0,best);if(best>=0&&(groupAnchors[best]<0||degree[e]>degree[groupAnchors[best]]))groupAnchors[best]=e;
    const typeWeight=[1,.35,.12,.7][b.entityKind[e]];
    for(let a=0;a<size;a++)for(let c=a+1;c<size;c++){const ga=touched[a],gb=touched[c],value=counts[ga]*counts[gb]/Math.max(1,total*total)*typeWeight;coarseLinks[ga*G+gb]+=value;coarseLinks[gb*G+ga]+=value;}
  }
  arrangeRegions(groups,coarseLinks);
  progress('将完整节点放回真实关联邻域', .52);
  const positions=new Float32Array((N+G)*2),kinds=new Uint8Array(N+G);kinds.set(b.entityKind);kinds.fill(4,start,N);kinds.fill(5,N);
  for(const g of groups){g.nodeId=N+g.id;g.labelNodeId=groupAnchors[g.id]>=0?groupAnchors[g.id]:null;positions[g.nodeId*2]=g.x;positions[g.nodeId*2+1]=g.y;}
  for(let e=0;e<E;e++){
    let x=0,y=0,weight=0;const home=groups[entityHome[e]];
    for(let p=offsets[e];p<offsets[e+1];p++){const g=groups[rowGroup[records[p]]];x+=g.x;y+=g.y;weight++;}
    const hub=weight>500&&b.entityKind[e]!==0,spread=hub?0:(home?.sigma||100)*(.18+.62/(1+Math.log1p(weight)*.25)),homeWeight=hub?.05:.82;
    positions[e*2]=(weight?x/weight:1700)*(1-homeWeight)+(home?.x||1700)*homeWeight+normal(e,207)*spread;
    positions[e*2+1]=(weight?y/weight:1200)*(1-homeWeight)+(home?.y||1200)*homeWeight+normal(e,519)*spread;
  }
  for(let r=0;r<R;r++){
    const g=groups[rowGroup[r]],id=start+r;let x=g.x*.84,y=g.y*.84,weight=.84;
    for(const [key,w]of [['chemical',.12],['species',.02],['endpoint',.02],['target',.04]]){const e=b[key][r];if(e!==MISSING){x+=positions[e*2]*w;y+=positions[e*2+1]*w;weight+=w;}}
    const spread=g.sigma*(.32+.24*random(r+77)),warp=.22*Math.sin((r%4093)/4093*Math.PI*2);positions[id*2]=x/weight+normal(r,913)*spread*(1+warp);positions[id*2+1]=y/weight+normal(r,1217)*spread*(1-warp);
  }
  // High-degree species/endpoints occupy their actual observation barycenter.
  // They get no random offset that could turn a hub into a detached visual spike.
  for(let e=0;e<E;e++)if(degree[e]>500&&b.entityKind[e]!==0){let x=0,y=0;for(let p=offsets[e];p<offsets[e+1];p++){const id=start+records[p];x+=positions[id*2];y+=positions[id*2+1];}positions[e*2]=x/degree[e];positions[e*2+1]=y/degree[e];}
  // Every overview vertex/edge below is an original source node/relation.
  // Sampling is stable and stratified across all nonempty source partitions.
  const sampleWeight=new Float64Array(4),categoryBudget=[6500,5200,1200,1100];for(const g of groups)sampleWeight[g.domain]+=Math.pow(g.count,.8);const quotas=groups.map(g=>Math.min(g.count,Math.max(25,Math.round(categoryBudget[g.domain]*Math.pow(g.count,.8)/Math.max(1,sampleWeight[g.domain]))))),visits=new Uint32Array(G),overviewSet=new Uint8Array(N),edgeList=[];
  const addOverviewRecord=r=>{const obs=start+r;overviewSet[obs]=1;const add=e=>{if(e!==MISSING){overviewSet[e]=1;edgeList.push(e,obs);}};for(const key of ['chemical','species','endpoint','target'])add(b[key][r]);for(let p=extraOffsets[r];p<extraOffsets[r+1];p++)add(extraIds[p]);};
  for(let r=0;r<R;r++){const gi=rowGroup[r],j=visits[gi]++,stride=Math.max(1,Math.ceil(groups[gi].count/Math.max(1,quotas[gi])));if(j%stride===0)addOverviewRecord(r);}
  const labelCandidates=Uint32Array.from([...new Set(Array.from(groupAnchors).filter(id=>id>=0&&overviewSet[id]))].sort((a,c)=>degree[c]-degree[a]).slice(0,24));
  let overviewCount=0,overviewEntities=0,overviewRecords=0;for(let i=0;i<N;i++)if(overviewSet[i]){overviewCount++;if(i<E)overviewEntities++;else overviewRecords++;}
  const overviewIndices=new Uint32Array(overviewCount),already=new Set(labelCandidates);overviewIndices.set(labelCandidates);let op=labelCandidates.length;for(let i=0;i<N;i++)if(overviewSet[i]&&!already.has(i))overviewIndices[op++]=i;
  // Thin repetitive hub spokes in the distant overview, keeping only real edges.
  // Complete source topology is unaffected and available to focus/exports.
  const priorityList=[];for(let i=0;i<edgeList.length;i+=2){const a=colorCategory[edgeList[i]],c=colorCategory[edgeList[i+1]];if(a<4&&c<4&&a!==c)priorityList.push(edgeList[i],edgeList[i+1]);}const overviewPriorityEdges=Uint32Array.from(priorityList);
  const sampledDegree=new Uint32Array(E),edgeVisits=new Uint32Array(E);for(let i=0;i<edgeList.length;i+=2)sampledDegree[edgeList[i]]++;
  let kept=0;for(let i=0;i<edgeList.length;i+=2){const e=edgeList[i],cap=b.entityKind[e]===0?320:96,stride=Math.max(1,Math.ceil(sampledDegree[e]/cap));if(edgeVisits[e]++%stride===0){edgeList[kept++]=e;edgeList[kept++]=edgeList[i+1];}}
  const bridgeCounts=new Uint32Array(16),bridgeVisits=new Uint32Array(16);for(let i=0;i<kept;i+=2){const a=colorCategory[edgeList[i]],c=colorCategory[edgeList[i+1]];if(a<4&&c<4&&a!==c)bridgeCounts[a*4+c]++;}let compacted=0;for(let i=0;i<kept;i+=2){const a=colorCategory[edgeList[i]],c=colorCategory[edgeList[i+1]],key=a*4+c,cross=a<4&&c<4&&a!==c,stride=cross?Math.max(1,Math.ceil(bridgeCounts[key]/140)):1;if(!cross||bridgeVisits[key]++%stride===0){edgeList[compacted++]=edgeList[i];edgeList[compacted++]=edgeList[i+1];}}kept=compacted;
  const overviewEdges=Uint32Array.from(edgeList.slice(0,kept)),overviewPositions=positions.slice(),overviewCoordinates=new Float32Array(overviewIndices.length*2);
  for(let i=0;i<overviewIndices.length;i++){const id=overviewIndices[i];overviewCoordinates[i*2]=positions[id*2];overviewCoordinates[i*2+1]=positions[id*2+1];}
  let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;for(let id=0;id<N;id++){minX=Math.min(minX,positions[id*2]);maxX=Math.max(maxX,positions[id*2]);minY=Math.min(minY,positions[id*2+1]);maxY=Math.max(maxY,positions[id*2+1]);}
  const bounds={minX:minX-35,minY:minY-35,maxX:maxX+35,maxY:maxY+35};
  const xs=[],ys=[];for(const id of overviewIndices){xs.push(positions[id*2]);ys.push(positions[id*2+1]);}xs.sort((a,c)=>a-c);ys.sort((a,c)=>a-c);const lo=Math.floor(xs.length*.005),hi=Math.min(xs.length-1,Math.ceil(xs.length*.995)),padX=(xs[hi]-xs[lo])*.06+30,padY=(ys[hi]-ys[lo])*.06+30,overviewBounds={minX:xs[lo]-padX,minY:ys[lo]-padY,maxX:xs[hi]+padX,maxY:ys[hi]+padY};
  const layoutBasis='按毒性、理化性质、环境与体内过程、生物作用四类资料组织；类内按真实来源和指标分支，共享实体形成跨区联系。实体颜色取关联观测最多的资料类，形状保留对象类型。位置不代表科学社区、相似性或风险。远景分层抽样提高小类可见度，点密度不代表全库占比；枢纽与跨区连线按预算显示。';
  const categoryLabels=[];for(let d=0;d<4;d++){const members=groups.filter(g=>g.domain===d&&g.count);if(!members.length)continue;const count=members.reduce((sum,g)=>sum+g.count,0);let x=members.reduce((sum,g)=>sum+g.x*g.count,0)/count,y=Math.min(...members.map(g=>g.y-g.sigma*2))-40;if(d===0){const totals=new Map();for(const g of members)totals.set(g.macroGroup,(totals.get(g.macroGroup)||0)+g.count);const main=[...totals].sort((a,b)=>b[1]-a[1])[0][0],mainMembers=members.filter(g=>g.macroGroup===main),max=Math.max(...mainMembers.map(g=>g.count)),body=mainMembers.filter(g=>g.count>=max*.1),mass=body.reduce((sum,g)=>sum+g.count,0);x=Math.min(...body.map(g=>g.x-g.sigma*2))-30;y=body.reduce((sum,g)=>sum+(g.y-g.sigma*1.3)*g.count,0)/mass;}categoryLabels.push({id:d,label:domainNames[d],x,y,count});}
  graph={b,E,R,N,start,G,groups,positions,overviewPositions,kinds,entityCategory:colorCategory.slice(0,E),degree,offsets,records,extraOffsets,extraIds,rowGroup,overviewIndices,overviewSet,overviewEdges,overviewBundleCount:0,edgeCount,bounds,modified:new Set(),overviewModified:new Set(),focusVisible:null};
  buildGrid();progress('准备原始节点与关系的 GPU 数据', .92);
  const outputPositions=positions.slice(),outputKinds=kinds.slice(),outputOverview=overviewIndices.slice(),outputEdges=overviewEdges.slice(),outputDegree=degree.slice();
  return {payload:{positions:outputPositions,kinds:outputKinds,colorCategory,entityDegree:outputDegree,overviewIndices:outputOverview,overviewCoordinates,overviewEdges:outputEdges,overviewPriorityEdges,labelCandidates,categoryLabels,groups,entityCount:E,recordCount:R,totalNodes:N,totalEdges:edgeCount,overviewBundleCount:0,overviewEntities,overviewRecords,overviewOriginalNodes:overviewCount,overviewOriginalEdges:overviewEdges.length/2,domainCounts:Array.from(domainCounts),bounds,overviewBounds,layoutBasis,coarseGroupCount:G,layoutMs:now()-started},transfer:[outputPositions.buffer,outputKinds.buffer,colorCategory.buffer,outputOverview.buffer,overviewCoordinates.buffer,outputEdges.buffer,overviewPriorityEdges.buffer,outputDegree.buffer,labelCandidates.buffer]};
}

function buildGrid(){
  const g=graph;let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;for(let i=0;i<g.N;i++){minX=Math.min(minX,g.positions[i*2]);maxX=Math.max(maxX,g.positions[i*2]);minY=Math.min(minY,g.positions[i*2+1]);maxY=Math.max(maxY,g.positions[i*2+1]);}
  minX-=30;minY-=30;const cell=Math.max(24,Math.max(maxX-minX,maxY-minY)/128),cols=Math.ceil((maxX-minX+30)/cell)+1,rows=Math.ceil((maxY-minY+30)/cell)+1,count=cols*rows;
  const bucket=new Uint32Array(count),cellFor=id=>{const x=Math.max(0,Math.min(cols-1,Math.floor((g.positions[id*2]-minX)/cell))),y=Math.max(0,Math.min(rows-1,Math.floor((g.positions[id*2+1]-minY)/cell)));return y*cols+x;};
  for(let i=0;i<g.N;i++)bucket[cellFor(i)]++;
  const offsets=new Uint32Array(count+1);for(let i=0;i<count;i++)offsets[i+1]=offsets[i]+bucket[i];
  const ids=new Uint32Array(g.N),cursor=offsets.slice(0,count);for(let i=0;i<g.N;i++)ids[cursor[cellFor(i)]++]=i;
  g.grid={cell,minX,minY,cols,rows,offsets,ids};g.modified.clear();
}
function candidates(rect, callback){
  const g=graph,s=g.grid;
  const x0=Math.max(0,Math.floor((rect.minX-s.minX)/s.cell)),x1=Math.min(s.cols-1,Math.floor((rect.maxX-s.minX)/s.cell)),y0=Math.max(0,Math.floor((rect.minY-s.minY)/s.cell)),y1=Math.min(s.rows-1,Math.floor((rect.maxY-s.minY)/s.cell));
  for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){let cell=y*s.cols+x;for(let p=s.offsets[cell];p<s.offsets[cell+1];p++){const id=s.ids[p];if(!g.modified.has(id))callback(id);}}
  for(const id of g.modified)callback(id);
}
function pick({x,y,radius,mode}){
  const start=now(),g=graph,positions=mode==='overview'?g.overviewPositions:g.positions;let best=-1,bestDistance=radius*radius;
  const test=id=>{if(id>=g.N)return;if(mode==='overview'&&!g.focusVisible?.[id]&&!g.selectionMask?.[id]&&!g.selectionContext?.has(id)&&!g.overviewSet[id])return;const dx=positions[id*2]-x,dy=positions[id*2+1]-y,d=dx*dx+dy*dy;if(d<bestDistance){best=id;bestDistance=d;}};
  if(mode==='overview'){for(const id of g.overviewIndices)test(id);for(const id of g.overviewModified)test(id);for(const id of g.selectedIds||[])test(id);for(const id of g.selectionContext||[])test(id);}
  candidates({minX:x-radius,minY:y-radius,maxX:x+radius,maxY:y+radius},test);
  return {id:best,elapsedMs:now()-start};
}
function box({rect,mode,limit=100000}){
  const ids=[],g=graph,positions=mode==='overview'?g.overviewPositions:g.positions,seen=new Uint8Array(g.N);let matched=0;
  const test=id=>{if(id>=g.N||seen[id]||mode==='overview'&&!g.focusVisible?.[id]&&!g.selectionMask?.[id]&&!g.selectionContext?.has(id)&&!g.overviewSet[id])return;const x=positions[id*2],y=positions[id*2+1];if(x>=rect.minX&&x<=rect.maxX&&y>=rect.minY&&y<=rect.maxY){seen[id]=1;matched++;if(ids.length<limit)ids.push(id);}};
  if(mode==='overview'){for(const id of g.overviewIndices)test(id);for(const id of g.overviewModified)test(id);for(const id of g.selectedIds||[])test(id);for(const id of g.selectionContext||[])test(id);}candidates(rect,test);
  const selected=Uint32Array.from(ids);return {payload:{ids:selected,matched,truncated:matched>limit},transfer:[selected.buffer]};
}
function recordEntities(r,callback){const g=graph;for(const key of ['chemical','species','endpoint','target']){const e=g.b[key][r];if(e!==MISSING)callback(e);}for(let i=g.extraOffsets[r];i<g.extraOffsets[r+1];i++)callback(g.extraIds[i]);}
function incident({ids,budget=8000}){
  const g=graph,limit=Math.max(1,Math.min(20000,budget)),selected=new Set(Array.from(ids||[]).filter(id=>Number.isInteger(id)&&id>=0&&id<g.N)),cross=new Uint32Array(limit*2),inside=new Uint32Array(limit*2);let crossCount=0,insideCount=0;
  const add=(e,r)=>{const isCross=g.entityCategory[e]!==g.b.domain[r],index=isCross?crossCount++:insideCount++,target=isCross?cross:inside,pick=index<limit?index:Math.floor(random(e*97+r*13+index)*(index+1));if(pick<limit){target[pick*2]=e;target[pick*2+1]=g.start+r;}};
  for(const id of selected)if(id<g.E){for(let p=g.offsets[id];p<g.offsets[id+1];p++)add(id,g.records[p]);}else {const r=id-g.start;recordEntities(r,e=>{if(!selected.has(e))add(e,r);});}
  const totalEdges=crossCount+insideCount,n=Math.min(limit,totalEdges),edges=new Uint32Array(n*2),crossShown=Math.min(n,crossCount);edges.set(cross.subarray(0,crossShown*2));if(crossShown<n)edges.set(inside.subarray(0,(n-crossShown)*2),crossShown*2);
  return {payload:{edges,totalEdges,shownEdges:n,crossTotalEdges:crossCount,crossShownEdges:crossShown,truncated:n<totalEdges,rootCount:selected.size},transfer:[edges.buffer]};
}
function localNeighborhood(id,nodes,edges,mode,lockedIds){
  const g=graph,source=mode==='expanded'?g.positions:g.overviewPositions,n=nodes.length,index=new Map(Array.from(nodes,(value,i)=>[value,i])),fixed=new Set(lockedIds||[]),xy=new Float64Array(n*2),velocity=new Float64Array(n*2),force=new Float64Array(n*2),cx=source[id*2],cy=source[id*2+1];fixed.add(id);
  let extent=1;for(const node of nodes)extent=Math.max(extent,Math.abs(source[node*2]-cx),Math.abs(source[node*2+1]-cy));const scale=Math.min(1,350/extent);
  for(let i=0;i<n;i++){const node=nodes[i],factor=fixed.has(node)?1:scale;xy[i*2]=(source[node*2]-cx)*factor;xy[i*2+1]=(source[node*2+1]-cy)*factor;if(!fixed.has(node)){xy[i*2]+=normal(node,77)*16;xy[i*2+1]+=normal(node,179)*16;}}
  const localEdges=new Uint32Array(edges.length);for(let i=0;i<edges.length;i++)localEdges[i]=index.get(edges[i]);
  for(let step=0;step<120;step++){
    force.fill(0);
    for(let a=0;a<n;a++)for(let b=a+1;b<n;b++){let dx=xy[b*2]-xy[a*2],dy=xy[b*2+1]-xy[a*2+1];const d=Math.max(1,Math.hypot(dx,dy)),f=750/(d*d+60);force[a*2]-=dx/d*f;force[a*2+1]-=dy/d*f;force[b*2]+=dx/d*f;force[b*2+1]+=dy/d*f;}
    for(let i=0;i<localEdges.length;i+=2){const a=localEdges[i],b=localEdges[i+1],dx=xy[b*2]-xy[a*2],dy=xy[b*2+1]-xy[a*2+1],d=Math.max(1,Math.hypot(dx,dy)),rest=55+random(nodes[b]+nodes[a])*75,f=(d-rest)*.038;force[a*2]+=dx/d*f;force[a*2+1]+=dy/d*f;force[b*2]-=dx/d*f;force[b*2+1]-=dy/d*f;}
    for(let i=0;i<n;i++){if(fixed.has(nodes[i]))continue;velocity[i*2]=(velocity[i*2]+force[i*2]*.32)*.75;velocity[i*2+1]=(velocity[i*2+1]+force[i*2+1]*.32)*.75;xy[i*2]+=Math.max(-10,Math.min(10,velocity[i*2]));xy[i*2+1]+=Math.max(-10,Math.min(10,velocity[i*2+1]));}
  }
  const coordinates=new Float32Array(n*2);let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;for(let i=0;i<n;i++){coordinates[i*2]=cx+xy[i*2];coordinates[i*2+1]=cy+xy[i*2+1];minX=Math.min(minX,coordinates[i*2]);maxX=Math.max(maxX,coordinates[i*2]);minY=Math.min(minY,coordinates[i*2+1]);maxY=Math.max(maxY,coordinates[i*2+1]);}
  return {coordinates,bounds:{minX,minY,maxX,maxY}};
}
function expand({id,depth=1,recordLimit=240,edgeLimit=24000,preserveFocus=false,makeLayout=false,mode='overview',lockedIds=[]}){
  const g=graph;if(id<0||id>=g.N+g.G)throw Error('无法展开未知节点');
  const limit=recordLimit==='all'?g.R:Math.min(g.R,Math.max(1,recordLimit)),seenRecords=new Uint8Array(g.R),selected=new Uint32Array(limit);
  let totalRecords=0,shownRecords=0,totalEdges=0;
  const addRecord=r=>{if(seenRecords[r])return;seenRecords[r]=1;totalRecords++;if(id<g.E&&depth===1)totalEdges++;else {for(const key of ['chemical','species','endpoint','target'])if(g.b[key][r]!==MISSING)totalEdges++;totalEdges+=g.extraOffsets[r+1]-g.extraOffsets[r];}if(shownRecords<limit)selected[shownRecords++]=r;};
  if(id>=g.N){const gi=id-g.N;for(let r=0;r<g.R;r++)if(g.rowGroup[r]===gi)addRecord(r);}
  else if(id<g.E){for(let p=g.offsets[id];p<g.offsets[id+1];p++)addRecord(g.records[p]);}
  else {const record=id-g.start;addRecord(record);if(depth>1)recordEntities(record,e=>{for(let p=g.offsets[e];p<g.offsets[e+1];p++)addRecord(g.records[p]);});}
  // Count source paths first, then allocate tightly. All-expansion stays numeric.
  let selectedEdges=0;for(let i=0;i<shownRecords;i++){const r=selected[i];if(id<g.E&&depth===1)selectedEdges++;else recordEntities(r,()=>selectedEdges++);}
  const edgeCap=edgeLimit==='all'?selectedEdges:Math.max(0,edgeLimit),edgeCount=Math.min(edgeCap,selectedEdges),edges=new Uint32Array(edgeCount*2),visible=new Uint8Array(g.N+g.G);visible[id]=1;
  let ep=0;for(let i=0;i<shownRecords;i++){const r=selected[i],obs=g.start+r;visible[obs]=1;const add=e=>{visible[e]=1;if(ep<edges.length){edges[ep++]=e;edges[ep++]=obs;}};if(id<g.E&&depth===1)add(id);else recordEntities(r,add);}
  let nodeCount=0;for(const value of visible)nodeCount+=value;const nodes=new Uint32Array(nodeCount);let np=0;for(let i=0;i<visible.length;i++)if(visible[i])nodes[np++]=i;
  const records=selected.slice(0,shownRecords),truncated=shownRecords<totalRecords||edgeCount<totalEdges;
  if(!preserveFocus)g.focusVisible=visible;
  const local=makeLayout&&shownRecords<=500&&nodes.length<=1400?localNeighborhood(id,nodes,edges,mode,lockedIds):null;
  return {payload:{rootId:id,depth,edges,nodes,records,totalRecords,shownRecords,totalEdges,shownEdges:edgeCount,truncated,recordTruncated:shownRecords<totalRecords,edgeTruncated:edgeCount<totalEdges,recordLimit,remainingRecords:totalRecords-shownRecords,displayKind:'focused-original',focusLayoutKind:local?'local-source-neighborhood':'global-source-context',layoutCoordinates:local?.coordinates||null,layoutBounds:local?.bounds||null,group:id>=g.N?g.groups[id-g.N]:null},transfer:[edges.buffer,nodes.buffer,records.buffer,...(local?[local.coordinates.buffer]:[])]};
}
function members({id}){const g=graph;if(id<g.N||id>=g.N+g.G)return {payload:{ids:Uint32Array.of(id)},transfer:[]};const group=g.groups[id-g.N],ids=new Uint32Array(group.count+1);ids[0]=id;let p=1;for(let r=0;r<g.R;r++)if(g.rowGroup[r]===group.id)ids[p++]=g.start+r;return {payload:{ids},transfer:[ids.buffer]};}
function edgeView({bounds,budget=40000}){
  const g=graph,out=[],limit=Math.max(0,Math.min(300000,budget)),inView=(id)=>{const x=g.positions[id*2],y=g.positions[id*2+1];return x>=bounds.minX&&x<=bounds.maxX&&y>=bounds.minY&&y<=bounds.maxY;};
  if(!limit)return {payload:{edges:new Uint32Array(0),displayKind:'hidden'},transfer:[]};
  const push=r=>{const obs=g.start+r;recordEntities(r,e=>{if(out.length/2<limit&&(inView(obs)||inView(e)))out.push(e,obs);});};
  const coverage=(bounds.maxX-bounds.minX)*(bounds.maxY-bounds.minY)/Math.max(1,(g.bounds.maxX-g.bounds.minX)*(g.bounds.maxY-g.bounds.minY));
  if(coverage>.25){const stride=Math.max(1,Math.ceil(g.R/(limit/4)));for(let r=0;r<g.R&&out.length/2<limit;r+=stride)push(r);}
  else {
    const recordCandidates=[];candidates(bounds,id=>{if(id>=g.start&&recordCandidates.length<250000&&inView(id))recordCandidates.push(id-g.start);});
    const stride=Math.max(1,Math.ceil(recordCandidates.length/(limit/4)));for(let i=0;i<recordCandidates.length&&out.length/2<limit;i+=stride)push(recordCandidates[i]);
  }
  const edges=Uint32Array.from(out);return {payload:{edges,displayKind:'lod',limit,rawRelationsPreserved:g.edgeCount},transfer:[edges.buffer]};
}
function updatePositions({ids,xy,mode}){const g=graph,positions=mode==='overview'?g.overviewPositions:g.positions;for(let i=0;i<ids.length;i++){const id=ids[i];if(id>=g.N+g.G)continue;positions[id*2]=xy[i*2];positions[id*2+1]=xy[i*2+1];if(mode==='overview')g.overviewModified.add(id);else if(id<g.N)g.modified.add(id);}if(g.modified.size>10000)buildGrid();return {updated:ids.length};}

self.onmessage=event=>{const {id,method,payload}=event.data;try{
  let result;
  if(method==='load')result=build(payload.manifest,payload.buffers);
  else if(!graph)throw Error('图数据尚未载入');
  else if(method==='pick')result=pick(payload);
  else if(method==='box')result=box(payload);
  else if(method==='expand')result=expand(payload);
  else if(method==='incident')result=incident(payload);
  else if(method==='selectionContext'){graph.selectionContext=new Set(Array.from(payload.ids||[]).filter(id=>Number.isInteger(id)&&id>=0&&id<graph.N));result={ok:true};}
  else if(method==='members')result=members(payload);
  else if(method==='clearFocus'){graph.focusVisible=null;result={ok:true};}
  else if(method==='selection'){graph.selectedIds=payload.ids;graph.selectionMask||=new Uint8Array(graph.N+graph.G);graph.selectionMask.fill(0);for(const id of payload.ids)graph.selectionMask[id]=1;result={ok:true};}
  else if(method==='edges')result=edgeView(payload);
  else if(method==='positions')result=updatePositions(payload);
  else if(method==='reindex'){buildGrid();result={ok:true};}
  else throw Error('未知图任务 '+method);
  if(result?.payload)postMessage({id,result:result.payload},result.transfer||[]);else postMessage({id,result});
}catch(error){postMessage({id,error:String(error?.message||error),stack:error?.stack});}};
