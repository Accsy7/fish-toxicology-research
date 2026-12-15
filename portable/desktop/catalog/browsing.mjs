export const browseKinds = {chemical:'物质', organism:'物种', endpoint:'指标'};

export function searchableText(row) {
  return [row.label,row.name_en,row.preferred_name,row.name_zh,row.aliases,row.cas,row.id].filter(Boolean).join(' ').toLocaleLowerCase();
}

export function familyMemberIds(edges, familyId) {
  return new Set(edges.filter(e=>e.source===familyId && e.basis==='classification').map(e=>e.target));
}

export function browseOptions(nodes, edges, kind, familyId='', domainId='') {
  const members=familyId ? familyMemberIds(edges,familyId) : null;
  return nodes.filter(n=>n.kind===kind && (kind!=='chemical'||!members||members.has(n.id)) && (kind!=='endpoint'||!domainId||n.domain===domainId.replace(/^domain:/,'')))
    .sort((a,b)=>a.label.localeCompare(b.label,'zh-CN')||a.id.localeCompare(b.id));
}

export function filterChemicals(rows, memberships, {familyId='',search='',coverage='all'}={}) {
  const ids=familyId ? new Set(memberships.filter(m=>m.category_id===familyId).map(m=>m.chemical_id)) : null;
  const term=search.trim().toLocaleLowerCase();
  return rows.filter(r=>(!ids||ids.has(r.chemical_id)) && (!term||searchableText(r).includes(term)) && (coverage!=='measured'||r.curated_results+r.provider_results>0) && (coverage!=='unmeasured'||r.curated_results+r.provider_results===0));
}
