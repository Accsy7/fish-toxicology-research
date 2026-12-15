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
