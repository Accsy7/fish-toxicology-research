// A support code describes the evidence. It does not say who reviewed it.
export const labels=Object.freeze(Object.assign(Object.create(null),{
  experimental:"实验结果",experimental_result:"实验结果",inferred_annotation:"推定注释",
  predicted:"模型预测",model_prediction:"模型预测",pending_verification:"待核对记录"
}));
export const present=v=>v!=null&&v!=="";
export const first=(...values)=>values.find(present);
export const join=(...values)=>values.filter(present).join(" · ");
const display=v=>typeof v==="object"?JSON.stringify(v):String(v);
export function support(row){
  const code=first(row.support_type,row.support_label);
  return labels[code]||(present(code)?display(code):"类型未标注")
}
export function review(row){
  const status=first(row.review_status,row.manual_review_status);
  if(!present(status))return "未标注";
  switch(status){
    case "pending":case "pending_verification":return "待核对";
    case "reviewed":return "已复核";
    case "unreviewed":return "尚未复核";
    case "verified":return "已核对";
    default:return display(status)
  }
}
export function evidenceGroup(row){
  switch(row.support_type){
    case "experimental":case "experimental_result":return "experiment";
    case "predicted":case "model_prediction":return "predictions";
    case "inferred_annotation":return "inferred";
    case "pending_verification":return "pending";
    default:return "other";
  }
}
export function conditions(row){
  const value=row.exposure_conditions;
  try{
    const fields=typeof value==="string"?JSON.parse(value):value;
    return fields&&typeof fields==="object"&&!Array.isArray(fields)?fields:{}
  }catch{return {}}
}
export function withUnit(value,unit){
  if(!present(value))return;
  return display(value)+(present(unit)&&/^[<>~≤≥±]?\s*[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?$/i.test(String(value))?" "+unit:"")
}
export function exposure(row){
  const source=conditions(row);
  const field=k=>first(row[k],source[k]);
  return {
    species:first(row.species,row.scientific_name,row.species_name,row.taxon_id,source.species),
    medium:field("medium"),stage:field("life_stage"),
    duration:withUnit(field("duration"),field("duration_unit")),
    temperature:withUnit(field("temperature_c"),"°C"),ph:first(field("ph"),field("pH")),
    concentration:withUnit(field("concentration"),field("concentration_unit")),
    treatment:field("exposure")
  }
}
export function exposureText(row,includeTime=true){
  const v=exposure(row);
  return join(v.medium,v.stage,v.treatment,v.concentration,v.temperature,present(v.ph)?"pH "+v.ph:null,includeTime?v.duration:null)
}
// Compare reported fields conservatively. Case matters for unit symbols.
// Missing values never certify comparability or turn zero into an unknown.
export function comparisonFields(rows){
  const fields=[
    ["endpoint","指标",r=>first(r.property_name,r.endpoint)],
    ["unit","结果单位",r=>first(r.unit,r.result_unit)],
    ["species","物种",(_,c)=>c.species],["duration","时长",(_,c)=>c.duration],
    ["stage","发育阶段",(_,c)=>c.stage],["medium","介质",(_,c)=>c.medium],
    ["treatment","暴露方式",(_,c)=>c.treatment],["concentration","浓度",(_,c)=>c.concentration],
    ["temperature","温度",(_,c)=>c.temperature],["ph","pH",(_,c)=>c.ph],
    ["qualifier","限定符",r=>r.qualifier],["support","资料类型",r=>support(r)],
    ["review","复核状态",r=>review(r)]
  ];
  const values=new Map(fields.map(([key])=>[key,new Set()]));
  const blanks=new Set();
  for(const row of rows){
    const c=exposure(row);
    for(const [key,,get] of fields){
      const value=get(row,c);
      if(!present(value)||String(value).trim()===""){blanks.add(key);continue}
      values.get(key).add(String(value).trim());
    }
  }
  const changed=fields.filter(([key])=>values.get(key).size>1);
  const missing=fields.filter(([key])=>blanks.has(key)&&
    (["unit","species","endpoint","duration","stage","medium"].includes(key)||values.get(key).size));
  const different=changed.map(([,label])=>label),unknown=missing.map(([,label])=>label);
  const units=[...values.get("unit")],keys=changed.map(([key])=>key);
  const caution=units.length>1?"结果单位不同，请分开核对":blanks.has("unit")?"部分记录未报告结果单位":
    keys.some(k=>!["review","support"].includes(k))?"实验指标或条件有差异":
    keys.includes("support")?"资料类型不同":unknown.length?"实验条件有缺项":"仍需核对实验设计";
  return {keys,different,unknown,units,caution};
}
export function evidenceCounts(rows){
  const counts=new Map();
  for(const row of rows){
    const label=support(row);
    counts.set(label,(counts.get(label)||0)+1)
  }
  return [...counts].map(([label,n])=>label+" "+n).join(" · ")
}
export function recordSummary(row,citation={}){
  if(!row)return [];
  const columns=[
    ["物质",join(first(row.chemical_name,row.preferred_name),row.chemical_id)],
    ["物种",exposure(row).species],["指标",first(row.property_name,row.endpoint)],
    ["原始值",[row.qualifier,first(row.value,row.value_text,row.result,row.activity_value),row.unit].filter(present).join(" ")],
    ["条件",exposureText(row)],["资料类型",support(row)],["复核状态",review(row)],
    ["出处",first(row.source_title,citation.title,citation.name,row.reference,row.citation)],
    ["来源编号",row.source_id],["来源行号",row.source_row],["DOI",first(row.doi,citation.doi)]
  ];
  return columns.filter(([,v])=>present(v)).map(([key,v])=>[key,display(v)])
}
const facetNames={chemical:"物质",class:"类别",species:"物种",support:"资料类型",stage:"发育阶段",domains:"领域",assertion:"判断范围",endpoint:"指标"};
const fieldNames={record_id:"记录编号",value:"原始值",chemical_id:"物质编号",name:"名称",species:"物种",source_id:"来源编号",scientific_name:"学名",property_name:"指标",support_type:"资料类型",taxon_id:"物种编号"};
const operators={eq:"=",ne:"≠",lt:"<",le:"≤",lte:"≤",gt:">",ge:"≥",gte:"≥",contains:"包含",prefix:"开头为",empty:"为空",not_empty:"非空"};
const domains={toxicity:"毒性",properties:"理化性质",environment:"环境与体内过程",bioactivity:"生物作用"};
export function describeQuery(q){
  const tokens=[];
  if(q.term?.trim())tokens.push("关键词 “"+q.term.trim()+"”");
  if(q.focus?.value!=null)tokens.push("对象 "+q.focus.value);
  for(const [k,v] of Object.entries(q.facets||{})){
    const values=(Array.isArray(v)?v:[v]).map(x=>k==="support"?x==="all"?"全部非预测资料":labels[x]||x:
      k==="domains"&&Object.hasOwn(domains,x)?domains[x]:x);
    tokens.push((facetNames[k]||k)+" "+values.join("、"))
  }
  for(const f of q.filters||[]){
    tokens.push([fieldNames[f.field]||f.field,operators[f.op]||f.op||"=",f.value].filter(present).join(" "))
  }
  if(q.sort)tokens.push((fieldNames[q.sort]||q.sort)+(q.desc?" 降序":" 升序"));
  return tokens.join(" · ")
}
