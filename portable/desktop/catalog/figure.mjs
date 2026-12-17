import {draw2d} from "./canvas2d.js";

const num=v=>Number(v.toFixed(2));
const nf=v=>v.toLocaleString("en-US");
const plain=value=>String(value??"").replace(/[\u0000-\u001f\u007f\ufffe\uffff]/g," ")
  .replace(/(?:[a-z]:[\\/]|\\\\|file:\/\/|\/(?:home|Users|mnt)\/)\S+/gi,"[路径已省略]");
const xml=value=>plain(value).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
const ink="#254754",sub="#526f7d",background="#f6f9fb";
const family="Arial, Microsoft YaHei, sans-serif";
const colors=[["物质与观测","chemical"],["分子资料","gene"],["物种","species"],["指标与测定","endpoint"],["来源","source"]];

// A figure is a snapshot of the active viewport. No search terms, raw
// records, source paths or local library identifiers enter its metadata.
function figure(r,{meta,version,palette,filters}){
  const crop=Math.round(r.width>=700?r.width-r.paddingRight+28:r.width);
  const width=Math.max(752,crop),height=Math.round(r.height),dx=Math.round((width-crop)/2);
  const stamp=new Date().toISOString();
  const data={
    format:"FishToxicology.network.v1",created:stamp,software:version,example:!!meta.example,
    scope:"active-source-slice",versions:meta.revisions||{},view:"viewport-clipped",
    loadedObjects:r.nodes.length,loadedEdges:r.edges.length,matchingEdges:r.scope?.edges.size??r.edges.length,
    drawnEdges:r.drawnIndices.length,selected:r.selected.size,filters:filters.map(plain),
    legend:colors.map(([label,key])=>({label,color:palette[key]}))
  };
  const lines=[],ctx=document.createElement("canvas").getContext("2d");
  ctx.font="13px "+family;
  let current="";
  for(const ch of Array.from(data.filters.join("　·　")||"全部已加载类别")){
    if(ctx.measureText(current+ch).width>width-54){lines.push(current);current=""}
    current+=ch;
  }
  lines.push(current);
  const top=76+lines.length*19,H=height+top+74;
  const texts=[],rects=[];
  function text(x,y,value,size=13,color=sub,bold=false){texts.push({x,y,value:plain(value),size,color,bold})}
  function rect(x,y,w,h,color){rects.push({x,y,w,h,color})}
  const heading="全库资料关系　·　"+(data.example?"示例库　·　":"")+"来源切片";
  const counts=`已加载 ${nf(data.loadedObjects)} 个对象、${nf(data.loadedEdges)} 条关系${r.scope?"　·　符合 "+nf(data.matchingEdges)+" 条":""}　·　绘制 ${nf(data.drawnEdges)} 条　·　按当前视口裁切`;
  text(26,31,heading,19,ink,true);
  text(26,56,counts);
  lines.forEach((line,i)=>text(26,78+19*i,line));
  rect(26,top-1,width-52,1,"#d3e3e9");
  rect(26,top+height,width-52,1,"#d3e3e9");
  data.legend.forEach(({label,color},i)=>{
    const x=26+i*128;rect(x,top+height+21,8,8,color);text(x+14,top+height+29,label,13,ink);
  });
  const rev=String(data.versions.base||Object.values(data.versions)[0]||"").slice(0,12);
  text(26,H-17,`FishToxicology ${version}　·　${rev?"资料 "+rev:"当前资料版本"}　·　${stamp.slice(0,16).replace("T"," ")} UTC　·　位置与连线不表示因果`,12);
  const labels=[];
  if(r.labels){
    for(const {x,y,w,label,color} of r.regionLabels||[])
      labels.push({x:x-5,y:y-13,w,h:22,label:plain(label),color,fill:"#f6f9fb",bold:true});
    for(const {box,text,isSelected} of r.labelsList||[])
      if(box)labels.push({...box,label:plain(text),fill:isSelected?"#ffffdd":"#f7fbfd"});
  }
  return {data,width,H,crop,height,dx,top,texts,rects,labels,heading,counts};
}

// PNG iTXt is standard UTF-8 metadata. Insert it before the mandatory IEND.
async function marked(png,data){
  const bytes=new TextEncoder().encode("FishToxicology\0\0\0\0\0"+JSON.stringify(data));
  const chunk=new Uint8Array(12+bytes.length),view=new DataView(chunk.buffer);
  view.setUint32(0,bytes.length);
  chunk.set([105,84,88,116],4);chunk.set(bytes,8);
  let crc=0xffffffff;
  for(const b of chunk.subarray(4,chunk.length-4)){
    crc^=b;
    for(let i=0;i<8;i++)crc=crc&1?0xedb88320^(crc>>>1):crc>>>1;
  }
  view.setUint32(chunk.length-4,(crc^0xffffffff)>>>0);
  return new Blob([png.slice(0,-12),chunk,png.slice(-12)],{type:"image/png"});
}

function renderPNG(r,f){
  const {width,H,top,dx,crop,height,labels,rects,texts}=f;
  const scale=Math.min(2,8192/width,8192/H,Math.sqrt(24000000/(width*H)));
  const out=document.createElement("canvas");
  out.width=Math.round(width*scale);out.height=Math.round(H*scale);
  const ctx=out.getContext("2d");
  if(!ctx)throw Error("当前画布过大，请减小窗口后再试。");
  ctx.scale(out.width/width,out.height/H);
  const rect=(x,y,w,h,fill)=>{ctx.fillStyle=fill;ctx.fillRect(x,y,w,h)};
  function text(x,y,value,size,color,bold){
    ctx.font=(bold?"600 ":"")+size+"px "+family;ctx.fillStyle=color;ctx.fillText(value,x,y);
  }
  rect(0,0,width,H,background);
  ctx.save();ctx.translate(dx,top);ctx.beginPath();ctx.rect(0,0,crop,height);ctx.clip();
  draw2d(r,ctx);
  for(const {x,y,w,h,label,color,fill,bold} of labels){
    rect(x,y,w,h,fill);if(color)rect(x-2,y,3,h,color);
    text(x+6,y+14,label,12,ink,bold);
  }
  ctx.restore();
  for(const b of rects)rect(b.x,b.y,b.w,b.h,b.color);
  for(const t of texts)text(t.x,t.y,t.value,t.size,t.color,t.bold);
  return new Promise((resolve,reject)=>out.toBlob(blob=>blob?resolve(marked(blob,f.data)):reject(Error("无法生成 PNG，请缩小窗口后重试。")),"image/png"));
}

// draw2d supplies the same point coordinates, curves, ordering and styles as
// the software renderer. SVG text stays editable. No scripts or external links.
function renderSVG(r,f){
  const {width,H,top,dx,crop,height,labels,rects,texts}=f;
  const parts=[`<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${H}" viewBox="0 0 ${width} ${H}" font-family="${family}">
<title>${xml(f.heading)}</title><desc>${xml(f.counts)}</desc><metadata>${xml(JSON.stringify(f.data))}</metadata>
<defs><clipPath id="viewport"><rect width="${crop}" height="${height}"/></clipPath></defs>`];
  const rect=(x,y,w,h,c)=>parts.push(`<rect x="${num(x)}" y="${num(y)}" width="${num(w)}" height="${num(h)}" fill="${xml(c)}"/>`);
  const text=(x,y,t,size,c,bold)=>parts.push(`<text x="${num(x)}" y="${num(y)}" font-size="${size}" fill="${c}"${bold?' font-weight="600"':""}>${xml(t)}</text>`);
  rect(0,0,width,H,background);
  parts.push(`<g transform="translate(${dx} ${top})" clip-path="url(#viewport)">`);
  let count=0;
  draw2d(r,null,{
    edge(a,b,cx,cy,from,to,w,alpha){
      let stroke=from;
      if(to&&to!==from){
        const id="e"+count;
        parts.push(`<linearGradient id="${id}" gradientUnits="userSpaceOnUse" x1="${num(a.x)}" y1="${num(a.y)}" x2="${num(b.x)}" y2="${num(b.y)}"><stop stop-color="${from}"/><stop offset="1" stop-color="${to}"/></linearGradient>`);
        stroke=`url(#${id})`;
      }
      count++;
      parts.push(`<path class="edge" d="M${num(a.x)} ${num(a.y)}Q${num(cx)} ${num(cy)} ${num(b.x)} ${num(b.y)}" stroke="${stroke}" stroke-width="${num(w)}" stroke-opacity="${Number(alpha.toFixed(5))}" fill="none"/>`);
    },
    node(x,y,d,type,fill,selected,hub,alpha){
      const cx=num(x),cy=num(y),radius=num(d/2);
      parts.push(`<g opacity="${num(alpha)}">`);
      if(type===2)rect(x-d/2,y-d/2,d,d,fill);
      else if(type===1&&!selected)parts.push(`<circle cx="${cx}" cy="${cy}" r="${num(d*.35)}" stroke="${fill}" stroke-width="${num(d*.3)}" fill="none"/>`);
      else parts.push(`<circle cx="${cx}" cy="${cy}" r="${radius}" fill="${fill}"/>`);
      if(selected||hub)parts.push(`<circle cx="${cx}" cy="${cy}" r="${num(d*.33)}" fill="none" stroke="${selected?"#214958":"#e8f6ff"}" stroke-width="${num(Math.max(.6,d*.1))}"/>`);
      parts.push("</g>");
    }
  });
  if(count!==f.data.drawnEdges)throw Error("图件关系数量与画布不一致。");
  for(const {x,y,w,h,label,color,fill,bold} of labels){
    rect(x,y,w,h,fill);if(color)rect(x-2,y,3,h,color);
    text(x+6,y+14,label,12,ink,bold);
  }
  parts.push("</g>");
  for(const b of rects)rect(b.x,b.y,b.w,b.h,b.color);
  for(const t of texts)text(t.x,t.y,t.value,t.size,t.color,t.bold);
  parts.push("</svg>");
  return new Blob([parts.join("")],{type:"image/svg+xml;charset=utf-8"});
}

export async function networkFigure(r,options,format){
  if(!r?.nodes.length||!r.drawnIndices)throw Error("请先载入关系图。");
  r.drawLabels();
  const f=figure(r,options);
  return format==="svg"?renderSVG(r,f):renderPNG(r,f);
}
