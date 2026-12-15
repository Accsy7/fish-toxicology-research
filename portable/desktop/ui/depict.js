"use strict";
// This worker only receives a source structure string. It has no catalogue or file handles.
importScripts("/RDKit_minimal.js");
let runtime;
self.onmessage=async ({data:{id,source}})=>{
  let mol;
  try{
    if(typeof source!=="string"||!source.trim()||source.length>65536)throw new Error();
    const lib=await(runtime??=initRDKitModule({locateFile:()=>"/RDKit_minimal.wasm"}));
    mol=lib.get_mol(source);
    if(!mol||!mol.is_valid())throw new Error();
    const svg=mol.get_svg(320,158);
    if(!svg.includes("<svg"))throw new Error();
    self.postMessage({id,svg})
  }catch{
    self.postMessage({id,error:"来源结构无法绘制，请核对原始字段。"})
  }finally{mol?.delete()}
};
