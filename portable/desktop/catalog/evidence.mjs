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
