import {NetworkRenderer} from './renderer.js';
import './style.css';
import {NetworkLifetime} from './lifetime.mjs';
import {icons} from './icons.js';

export function mountNaturalNetwork(root, {transport,version,apiBase='/api/network', initialFocus=null, context=null, onCurrentScope=()=>{}, onOpenRecord=()=>{}}={}) {
const lifetime = new NetworkLifetime({fetchImpl:transport,onError:error=>notice(error.message)});
const listen = (...args) => lifetime.listen(...args);
const alive = () => lifetime.assertActive();
const apiPath = path => path.startsWith(apiBase+'/') ? path : path.startsWith('/api/') ? apiBase+path.slice(4) : path.startsWith('/data/') ? apiBase+path : path;
let currentContext=context, requestedFocus=initialFocus, appliedFocusKey='', focusSequence=0, selectedRecord=null;


const $ = selector => root.querySelector(selector);
// Keep the graph beneath the glass drawer, but aim the camera at unobscured space.
function getViewportInsets() {
  if (window.matchMedia('(max-width:740px)').matches || $('#drawer').classList.contains('collapsed')) return {};
  const stage = $('#stage').getBoundingClientRect();
  const drawer = $('#drawer').getBoundingClientRect();
  return {right: Math.max(0, stage.right - drawer.left + 16)};
}
const number = value => Number(value || 0).toLocaleString('en-US');
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const kinds = {chemical:'物质标识',species:'物种',endpoint:'测量指标',target:'原记录靶点',observation:'观测记录'};
const domains = {toxicity:'毒性',properties:'理化性质',environment:'环境与体内过程',bioactivity:'生物作用'};
const supports = {experimental:'实验结果',experimental_result:'实验结果',inferred_annotation:'推定注释',predicted:'模型预测',pending_verification:'尚待核对'};
let manifest = null, renderer = null, ready = false, selected = [], lastState = {}, latestSelection = 0, searchSequence = 0, searchTimer, searchAbort, noticeTimer;
let labelsVisible = true, started = performance.now(), fetchMs = 0, readyMs = 0, fileBytes = 0;
const labelCache = new Map(), requestedLabels = new Set();
const viewStorageKey = 'fish-network-native-v3-view:'+version;
const cameraMotionStorageKey = 'fish-network-camera-motion-v1';
let cameraMotionPreference = null;
try {
  const saved = localStorage.getItem(cameraMotionStorageKey);
  if (saved === 'true' || saved === 'false') cameraMotionPreference = saved === 'true';
} catch { /* Private browsing can disable persistence; the setting still works in this view. */ }
function syncLoadingMotion() {
  const fish = $('#load-fish :is(svg,img)');
  if (!fish) return;
  if (cameraMotionPreference === null) fish.removeAttribute('data-animate');
  else fish.setAttribute('data-animate',String(cameraMotionPreference));
}
syncLoadingMotion();

function notice(message) {
  if (lifetime.disposed) return;
  clearTimeout(noticeTimer); $('#notice').textContent = message; $('#notice').hidden = false;
  noticeTimer = lifetime.timeout(() => { $('#notice').hidden = true; }, 3600);
}
async function json(url, options) {
  const response = await lifetime.fetch(apiPath(url), options);
  const body = await response.text(); alive();
  let value;
  try { value = JSON.parse(body); } catch { throw Error('资料接口暂不可用，请稍后重试。'); }
  if (!response.ok) throw Error(value.error || value.message || `读取失败 (${response.status})`);
  return value;
}
function buttonState() {
  const has = ready && selected.length > 0;
  for (const id of ['clear-selection','expand-one','expand-two','pin','unpin']) $('#'+id).disabled = !has;
  $('#collapse').disabled = !ready || lastState.focusId == null;
  $('#collapse').hidden = lastState.focusId == null;
  $('#restore-view').disabled = !ready || !localStorage.getItem(viewStorageKey);
}
function fail(error) {
  if (lifetime.disposed || error?.name === 'AbortError') return;
  console.error(error); $('#loading').hidden = false; $('#load-title').textContent = '关系图暂未完成';
  $('#load-detail').textContent = error?.message || String(error);
  $('#loading').classList.add('has-error'); $('#stage').setAttribute('aria-busy','false');
}
function stateChanged(state) {
  if (lifetime.disposed) return;
  lastState = {...lastState, ...state};
  const s = lastState;
  if (s.loading && !ready) {
    $('#load-detail').textContent = s.layoutPhase || s.phase || s.message || '正在生成完整范围的布局…';
  }
  $('#motion').setAttribute('aria-pressed', String(Boolean(s.motion ?? s.dynamics)));
  $('#motion span').textContent = (s.motion ?? s.dynamics) ? '暂停动效' : '启用动效';
  $('#motion img').src = (s.motion ?? s.dynamics) ? icons.pause : icons.play;
  if (typeof s.effectiveCameraMotion === 'boolean') $('#camera-motion').checked = s.effectiveCameraMotion;
  if (s.mode) $('#layout').value = s.mode;
  if (Number.isFinite(s.zoom)) $('#zoom-value').textContent = `${Math.round(s.zoom * 100)}%`;
  if (manifest) {
    $('#graph-counts').textContent = `${number(manifest.nodeCount)} 个对象 · ${number(manifest.edgeCount)} 条来源关系`;
    const nodeDescription = s.mode === 'overview' ? '总览显示' : '全量布局';
    const edgeLabel = ['aggregate','summary'].includes(s.edgeDisplayKind) ? '汇总关系' : s.edgeDisplayKind === 'lod' ? '关系按视图显示' : '来源关系';
    $('#view-caption').textContent = `${nodeDescription} ${number(s.visibleNodes ?? s.drawnNodes)} 个节点 · ${number(s.visibleEdges ?? s.drawnEdges)} 条${edgeLabel}`;
    $('#layout-note').textContent = s.mode === 'expanded'
      ? '全部观测对象进入布局；缩放查看细节，选中对象展开真实关系。'
      : '分层显示真实节点与关系，放大查看细节；远景点密度不代表类别占比。';
  }
  if (s.focusId != null && s.focusTotalRecords != null && s.focusTotalRecords > 0) {
    $('#expansion-status').textContent = `已展开 ${number(s.focusShownRecords)} / ${number(s.focusTotalRecords)} 条记录${Number.isFinite(s.focusShownEdges) ? ` · 显示 ${number(s.focusShownEdges)} 条来源关系` : ''}。${s.focusTruncated && s.focusShownRecords >= s.focusTotalRecords ? '密集连线按当前视图显示。' : ''}`;
    $('#expansion-actions').hidden = !(s.focusShownRecords < s.focusTotalRecords);
  } else { $('#expansion-status').textContent='';$('#expansion-actions').hidden=true; }
  if (Array.isArray(s.labelRequests)) requestLabels(s.labelRequests);
  if (Array.isArray(s.selection)) { selected = s.selection; buttonState(); }
  const telemetry = root.querySelector('#interaction-state');
  if (telemetry) telemetry.textContent = JSON.stringify({...s, ready, readyMs, fetchMs, fileBytes, sidebarOrganization:'search-object-settings'});
}
function normalizeNode(node) {
  const id = Number(node.node_id ?? node.nodeId ?? node.index ?? node.id);
  return {...node, id, label:node.label ?? node.name ?? node.entity_key ?? node.record_id ?? String(id), kind:typeof node.kind === 'number' ? manifest?.dictionaries?.nodeKind?.[node.kind] : node.kind};
}
function responseNodes(result) { return (Array.isArray(result) ? result : result.nodes ?? result.matches ?? result.results ?? []).map(normalizeNode); }
async function requestLabels(ids) {
  if (!manifest || !renderer) return;
  const wanted = [...new Set(ids)].filter(id => id >= 0 && id < manifest.nodeCount && !labelCache.has(id) && !requestedLabels.has(id)).slice(0,100);
  if (!wanted.length) return;
  wanted.forEach(id => requestedLabels.add(id));
  try {
    const result = await json('/api/nodes?ids=' + wanted.join(','));
    for (const node of responseNodes(result)) labelCache.set(node.id, node.label);
    renderer.setLabels(labelCache);
  } catch (error) { if (!lifetime.disposed && error.name !== 'AbortError') console.warn(error.message); }
  finally { wanted.forEach(id => requestedLabels.delete(id)); }
}
function safeSource(url) { try { const parsed = new URL(url); return ['http:','https:'].includes(parsed.protocol) ? parsed.href : null; } catch { return null; } }
function nodeHeading(name) {
  return `<div class="node-name-block"><h4 id="selected-name" class="node-title">${escape(name)}</h4><div class="name-actions"><button type="button" class="text-button" data-name-action="toggle" aria-controls="selected-name" aria-expanded="false" hidden>展开全名</button><button type="button" class="text-button" data-name-action="copy">复制名称</button></div></div>`;
}
function updateNameControls() {
  const name = $('#selected-name'), toggle = $('[data-name-action="toggle"]');
  if (!name || !toggle) return;
  toggle.hidden = !name.classList.contains('is-expanded') && name.scrollHeight <= name.clientHeight + 1;
}
listen($('#selection-detail'), 'click', async event => {
  const action = event.target.closest('[data-name-action]'), name = $('#selected-name');
  if (!action || !name) return;
  if (action.dataset.nameAction === 'toggle') {
    const expanded = name.classList.toggle('is-expanded');
    action.setAttribute('aria-expanded',String(expanded)); action.textContent=expanded?'收起全名':'展开全名';
  } else if (action.dataset.nameAction === 'copy') {
    try { await navigator.clipboard.writeText(name.textContent); notice('已复制完整名称'); }
    catch { notice('复制未完成，可展开全名后选中文字复制。'); }
  }
});
listen(window, 'resize', updateNameControls);
function recordFields(record) {
  const fields = [
    ['物质', record.chemical_name || record.chemical || record.identifier],
    ['物种', record.species || record.taxon_id],
    ['指标', record.property_name],
    ['结果', [record.value ?? record.value_text,record.unit].filter(v => v != null && v !== '').join(' ')],
    ['条件', record.exposure_conditions == null || record.exposure_conditions === '' ? '未提供' : typeof record.exposure_conditions === 'object' ? JSON.stringify(record.exposure_conditions) : record.exposure_conditions],
    ['介质', record.medium], ['方法',record.method], ['来源',record.provider], ['引用',record.reference]
  ].filter(([,value]) => value != null && value !== '');
  const source = safeSource(record.source_url);
  return `<span class="support-tag">${escape(supports[record.support_type] || record.support_type || '尚待核对')}</span><dl class="field-list">${fields.map(([label,value]) => `<dt>${escape(label)}</dt><dd>${escape(value)}</dd>`).join('')}</dl><p class="source-note">${escape(record.record_id || '')}</p>${source ? `<p class="source-note"><a href="${escape(source)}" target="_blank" rel="noopener noreferrer">查看原始来源</a></p>` : ''}`;
}
async function showRelations(id, sequence) {
  try {
    if (id >= manifest.observationNodeStart && id < manifest.nodeCount) {
      const result = await json('/api/record?index='+(id-manifest.observationNodeStart));
      if (lifetime.disposed || sequence !== latestSelection) return;
      const record = result.record || result;
      selectedRecord={kind:record.domain || record.data_domain || result.domain || selectedRecord?.kind || 'toxicity', id:result.recordId || record.record_id}; $('#open-record').hidden=!selectedRecord.id;
      $('#relation-detail').innerHTML = recordFields(record);
      return;
    }
    const result = await json('/api/neighbors?node='+id+'&offset=0&limit=8');
    if (lifetime.disposed || sequence !== latestSelection) return;
    let rows = result.neighbors ?? result.records ?? result.matches ?? result.nodes ?? [];
    const neighborIds = rows.map(row => row.node ?? row.node_id ?? row.nodeId).filter(Number.isFinite);
    if (neighborIds.length) {
      const descriptions = responseNodes(await json('/api/nodes?ids='+neighborIds.join(',')));
      const byId = new Map(descriptions.map(node => [node.id,node]));
      rows = rows.map(row => ({...row,...byId.get(row.node ?? row.node_id ?? row.nodeId)}));
      for (const node of descriptions) labelCache.set(node.id,node.label);
      renderer.setLabels(labelCache);
    }
    if (lifetime.disposed || sequence !== latestSelection) return;
    const total = result.total ?? result.totalRecords ?? result.total_records ?? result.degree ?? rows.length;
    $('#relation-detail').innerHTML = `<p class="relationship-hint">来源记录中的明确关联 · 摘要 ${number(rows.length)} / ${number(total)} 条</p><ul class="relation-list">${rows.map(row => {
      const record = row.record || row;
      const nodeId = record.node ?? record.node_id ?? record.nodeId ?? record.id ?? (Number.isFinite(record.recordIndex ?? record.record_index) ? manifest.observationNodeStart+(record.recordIndex ?? record.record_index) : null);
      const description = record.property_name || record.label || record.record_id || '来源记录';
      return `<li>${nodeId != null ? `<button type="button" data-record-node="${Number(nodeId)}">${escape(description)}</button>` : escape(description)}<small>${escape([record.species,record.provider,record.support_type && (supports[record.support_type] || record.support_type)].filter(Boolean).join(' · '))}</small><small>${escape(record.record_id || record.recordId || '')}</small></li>`;
    }).join('')}</ul>`;
    $('#relation-detail').querySelectorAll('[data-record-node]').forEach(button => listen(button, 'click', () => selectAndShow(Number(button.dataset.recordNode))));
  } catch (error) { if (!lifetime.disposed && sequence === latestSelection) $('#relation-detail').textContent = error.message; }
}
async function selectedChanged(ids) {
  if (lifetime.disposed) return;
  selectedRecord=null; $('#open-record').hidden=true;
  selected = [...ids]; const sequence = ++latestSelection; buttonState();
  if (selected.length) { $('.drawer-content').scrollTop = 0; dismissSearchResults(); }
  $('#relation-detail').replaceChildren();
  if (!selected.length) { $('#selection-detail').innerHTML = '<p class="empty-note">点击节点查看真实联系与来源；也可以搜索定位。</p>'; return; }
  const first = selected[0];
  if (first >= manifest.nodeCount) {
    const group = lastState.groups?.find(group => group.nodeId === first);
    $('#selection-detail').innerHTML = `${nodeHeading(group?.label || '观测分区')}<p class="node-count">${group ? number(group.count)+' 条来源记录' : '选中后展开这个分区的来源记录'}</p>`;
    updateNameControls();
    return;
  }
  $('#selection-detail').innerHTML = '<p class="empty-note">正在读取对象资料…</p>';
  try {
    const result = await json('/api/nodes?ids='+selected.slice(0,20).join(','));
    if (lifetime.disposed || sequence !== latestSelection) return;
    const nodes = responseNodes(result); nodes.forEach(node => labelCache.set(node.id,node.label)); renderer.setLabels(labelCache);
    const firstNode = nodes.find(node => node.id === first) || nodes[0];
    if (!firstNode) throw Error('未找到对应对象。');
    if(firstNode.kind==='observation') selectedRecord={kind:firstNode.domain,id:firstNode.recordId || firstNode.record_id};
    if(firstNode.kind==='chemical' && (firstNode.key || firstNode.entity_key)?.startsWith('chemical:')) { selectedRecord={kind:'chemicals',id:(firstNode.key || firstNode.entity_key).slice(9)}; $('#open-record').hidden=false; }
    $('#selection-detail').innerHTML = `${selected.length > 1 ? `<p class="node-kind">已选 ${number(selected.length)} 个对象 · 可一起拖动</p>` : ''}${nodeHeading(firstNode.label)}<p class="node-kind">${escape(kinds[firstNode.kind] || firstNode.kind || '资料对象')}</p><p class="node-id">${escape(firstNode.entity_key || firstNode.key || firstNode.record_id || firstNode.recordId || '')}</p>${Number.isFinite(firstNode.degree) ? `<p class="node-count">${number(firstNode.degree)} 条来源关联</p>` : ''}`;
    updateNameControls();
    await showRelations(first, sequence);
  } catch (error) { if (!lifetime.disposed && sequence === latestSelection) $('#selection-detail').textContent = error.message; }
}
function selectAndShow(id) {
  dismissSearchResults();
  renderer.setSelection([id]);
  renderer.focus?.(id);
}
function dismissSearchResults() {
  clearTimeout(searchTimer); searchAbort?.abort(); searchSequence++;
  $('#search-results').replaceChildren();
}
listen(root, 'pointerdown', event => { if (!event.target.closest('.natural-search-field')) dismissSearchResults(); });
listen($('.natural-search-field'), 'keydown', event => {
  if (event.key === 'Escape') { event.preventDefault(); dismissSearchResults(); $('#search').focus(); }
});
function highlight(text, term) {
  const at = String(text).toLocaleLowerCase().indexOf(term.toLocaleLowerCase());
  return at < 0 ? escape(text) : escape(text.slice(0,at))+'<mark>'+escape(text.slice(at,at+term.length))+'</mark>'+escape(text.slice(at+term.length));
}
listen($('#search'), 'input', () => {
  dismissSearchResults(); const term = $('#search').value.trim(), sequence = searchSequence;
  if (!term) return;
  searchTimer = lifetime.timeout(async () => {
    searchAbort = new AbortController();
    try {
      const result = await json('/api/search?q='+encodeURIComponent(term)+'&limit=10', {signal:searchAbort.signal});
      if (lifetime.disposed || sequence !== searchSequence) return;
      const nodes = responseNodes(result);
      $('#search-results').innerHTML = nodes.length ? nodes.map(node => `<button type="button" role="listitem" data-node="${node.id}" title="${escape(node.label)}"><span class="search-result-name">${highlight(node.label,term)}</span><small>${escape(kinds[node.kind] || node.kind || '资料对象')} · ${number(node.degree)} 条关联</small></button>`).join('') : '<p class="help">当前完整观测图中没有匹配对象。</p>';
      for (const node of nodes) labelCache.set(node.id,node.label);
      renderer.setLabels(labelCache);
      $('#search-results').querySelectorAll('[data-node]').forEach(button => listen(button, 'click', () => selectAndShow(Number(button.dataset.node))));
    } catch (error) { if (!lifetime.disposed && sequence === searchSequence && error.name !== 'AbortError') $('#search-results').textContent = error.message; }
  }, 180);
});

listen($('#layout'), 'change', async () => { try { await renderer.setMode($('#layout').value); } catch(error) { notice(error.message); } });
listen($('#camera-motion'), 'change', () => {
  cameraMotionPreference = $('#camera-motion').checked;
  syncLoadingMotion();
  renderer.setCameraMotionPreference(cameraMotionPreference);
  try { localStorage.setItem(cameraMotionStorageKey, String(cameraMotionPreference)); }
  catch { notice('已应用镜头设置，本次浏览结束后不会保存。'); }
});
listen($('#motion'), 'click', () => {
  if (!(lastState.motion ?? lastState.dynamics) && !selected.length) {
    notice('先点选或框选节点，再启用局部弹性动效。'); return;
  }
  Promise.resolve(renderer.setDynamics(!Boolean(lastState.motion ?? lastState.dynamics))).catch(error=>notice(error.message));
});
listen($('#labels'), 'click', () => { labelsVisible = !labelsVisible; renderer.setLabelsVisible(labelsVisible); $('#labels').setAttribute('aria-pressed',String(labelsVisible)); });
listen($('#fit'), 'click', () => renderer.fit());
listen($('#zoom-in'), 'click', () => renderer.zoomBy(1.25));
listen($('#zoom-out'), 'click', () => renderer.zoomBy(.8));
listen($('#clear-selection'), 'click', () => renderer.clearSelection());
async function expand(depth) { if (!selected.length) return; try { await renderer.expand(selected[0], {depth}); } catch(error) { notice(error.message); } }
listen($('#expand-one'), 'click', () => expand(1));
listen($('#expand-two'), 'click', () => expand(2));
listen($('#expand-more'), 'click', async () => {
  const id=lastState.focusId; if (id == null) return;
  try { await renderer.expand(id,{depth:lastState.focusDepth || 2,recordLimit:Math.min(lastState.focusTotalRecords,(lastState.focusShownRecords || 0)+2000)}); }
  catch(error) { notice(error.message); }
});
listen($('#expand-all'), 'click', async () => {
  const id=lastState.focusId; if (id == null) return;
  $('#expand-all').disabled=true;
  try { await renderer.expand(id,{depth:lastState.focusDepth || 2,recordLimit:'all'}); }
  catch(error) { notice(error.message); }
  finally { if(!lifetime.disposed)$('#expand-all').disabled=false; }
});
listen($('#collapse'), 'click', () => renderer.collapse());
listen($('#pin'), 'click', () => { renderer.pinSelection(true); notice('已固定选中对象的位置'); });
listen($('#unpin'), 'click', () => { renderer.pinSelection(false); notice('已解除固定，可以继续拖动或弹性布局'); });
listen($('#motion-strength'), 'input', () => { const value = Number($('#motion-strength').value); $('#strength-value').textContent = value+'%'; renderer.setMotionStrength(value/100); });
function appearanceChanged() {
  const nodeScale=Number($('#node-scale').value),edgeOpacity=Number($('#edge-opacity').value);
  $('#node-scale-value').textContent=nodeScale+'%';$('#edge-opacity-value').textContent=edgeOpacity+'%';
  renderer.setAppearance({nodeScale:nodeScale/100,edgeOpacity:0.03*edgeOpacity/100});
}
listen($('#node-scale'), 'input',appearanceChanged);
listen($('#edge-opacity'), 'input',appearanceChanged);
listen($('#undo'), 'click', () => renderer.undo());
listen($('#reset-layout'), 'click', async () => { await renderer.resetLayout(); alive(); notice('已恢复默认位置'); });
listen($('#save-view'), 'click', () => {
  try { localStorage.setItem(viewStorageKey, JSON.stringify({version:manifest.scope.sourceRecordIdSha256,view:renderer.exportView(),savedAt:new Date().toISOString()})); $('#saved-state').textContent='已保存镜头、移动位置和固定状态。'; buttonState(); notice('当前视图已保存在本机'); }
  catch(error) { notice('视图未保存：'+error.message); }
});
listen($('#restore-view'), 'click', () => {
  try { const saved = JSON.parse(localStorage.getItem(viewStorageKey)); if (saved.version !== manifest.scope.sourceRecordIdSha256) throw Error('已存视图对应另一份资料索引。'); Promise.resolve(renderer.restoreView(saved.view)).then(()=>notice('已恢复保存的视图')).catch(error=>notice(error.message)); }
  catch(error) { notice(error.message); }
});
listen($('#drawer-toggle'), 'click', () => { const collapsed = $('#drawer').classList.toggle('collapsed'); $('#drawer-toggle').setAttribute('aria-expanded',String(!collapsed)); $('#drawer-toggle').setAttribute('aria-label', collapsed ? '展开网络工具' : '收起工具栏'); $('#drawer-toggle').title = collapsed ? '展开网络工具' : '收起工具栏'; renderer?.resize(); if(!collapsed)updateNameControls(); });
listen($('#fullscreen'), 'click', async () => {
  try { if (document.fullscreenElement === $('#workbench')) await document.exitFullscreen(); else await $('#workbench').requestFullscreen(); }
  catch { notice('当前浏览器不支持全屏，可先收起右侧工具栏。'); }
});
listen(document, 'fullscreenchange', () => { $('#fullscreen span').textContent = document.fullscreenElement === $('#workbench') ? '退出全屏' : '全屏'; $('#fullscreen img').src=document.fullscreenElement === $('#workbench')?icons.minimize:icons.maximize; renderer?.resize(); });

function download(blob,name) {
  const url=lifetime.objectURL(blob),anchor=document.createElement('a');anchor.href=url;anchor.download=name;
  root.append(anchor);anchor.click();anchor.remove();lifetime.timeout(()=>lifetime.revokeURL(url),10000);
}
function exportPng() {
  if(!ready)return;
  try {
    renderer.draw();
    const points=$('#points'),overlay=$('#overlay'),dpr=points.width/points.clientWidth;
    const header=Math.round(72*dpr),footer=Math.round(38*dpr),canvas=document.createElement('canvas');
    canvas.width=points.width;canvas.height=points.height+header+footer;
    const ctx=canvas.getContext('2d');ctx.fillStyle='#f6f9fb';ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(points,0,header);ctx.drawImage(overlay,0,header);
    ctx.scale(dpr,dpr);ctx.fillStyle='#274451';ctx.font='600 18px Arial,"Microsoft YaHei",sans-serif';ctx.fillText('资料关系网络',22,28);
    ctx.fillStyle='#688393';ctx.font='11px Arial,"Microsoft YaHei",sans-serif';ctx.fillText($('#scope-description').textContent,22,49);
    ctx.fillText($('#view-caption').textContent,22,canvas.height/dpr-14);
    canvas.toBlob(blob=>{if(lifetime.disposed)return;if(blob){download(blob,'fish-network-view.png');notice('已导出当前画布');}else notice('画布图片未能生成');},'image/png');
  } catch(error){notice('导出失败：'+error.message);}
}
listen($('#export-png'), 'click',exportPng);
listen($('#download-view'), 'click',()=>{
  const snapshot={version:manifest.scope.sourceRecordIdSha256,view:renderer.exportView(),savedAt:new Date().toISOString()};
  download(new Blob([JSON.stringify(snapshot,null,2)],{type:'application/json'}),'fish-network-layout.json');
});
listen($('#import-view'), 'change',async event=>{
  const file=event.target.files[0];if(!file)return;
  try{if(file.size>8*1024*1024)throw Error('布局文件超过8 MB');const saved=JSON.parse(await file.text());alive();
    if(saved.version!==manifest.scope.sourceRecordIdSha256)throw Error('布局对应另一份资料索引');
    await renderer.restoreView(saved.view);notice('已恢复文件中的布局');
  }catch(error){notice('布局未导入：'+error.message);}finally{if(!lifetime.disposed)event.target.value='';}
});

listen($('#benchmark'), 'click', async () => {
  if (!ready) return;
  $('#benchmark').disabled = true; $('#performance-result').textContent = '正在测试 6 秒连续平移与缩放…';
  try {
    const result = await renderer.benchmark({durationMs:6000});
    if(lifetime.disposed)return;
    const receipt = {...result,uiReadyMs:readyMs,bufferFetchMs:fetchMs,bufferBytes:fileBytes,recordCount:manifest.recordCount,nodeCount:manifest.nodeCount,edgeCount:manifest.edgeCount,scope:manifest.scope.sourceRecordIdSha256,measuredAt:new Date().toISOString()};
    $('#performance-result').innerHTML = `<pre class="benchmark-json">${escape(JSON.stringify(receipt,null,2))}</pre>`;
  } catch(error) { if(!lifetime.disposed && error.name!=='AbortError') $('#performance-result').textContent = error.message; }
  finally { if(!lifetime.disposed) $('#benchmark').disabled = false; }
});

function showCoverage() {
  const overview = manifest.overview || {}, support = overview.recordsBySupport || {};
  $('#scope-description').textContent = `完整观测关系 · ${number(manifest.recordCount)} 条来源记录`;
  $('#scope-domains').innerHTML=Object.entries(overview.recordsByDomain||{}).map(([key,value])=>`<div class="scope-row"><span>${escape(domains[key]||key)}</span><strong>${number(value)}</strong></div>`).join('');
  $('#coverage-detail').innerHTML = `<p><strong>当前关系图</strong>：${number(manifest.recordCount)} 条完整观测，资料版本 ${escape(manifest.catalogVersion)}。</p><p>${Object.entries(support).map(([key,value])=>`${escape(supports[key]||key)} ${number(value)}`).join(' · ')}</p><p class="help">额外来源标识单独保留关联，不凭名称合并身份。仅有身份的目录条目、外置 BioAssay 和完整分子注释图不等于本张观测图。</p><div id="catalog-coverage"></div>`;
  json('/api/overview').then(overview => {
    const collections = overview.catalog_collections ?? overview.catalogCollections;
    if (collections) $('#catalog-coverage').innerHTML = `<p><strong>全库资料目录</strong></p><ul>${(Array.isArray(collections) ? collections : Object.entries(collections).map(([name,count])=>({name,count}))).map(item=>`<li>${escape(item.label || item.name || item.kind)}：${number(item.count ?? item.records ?? item.total)}</li>`).join('')}</ul><p class="help">目录数量按各自计数单位保留，不合计为实验数量。</p>`;
  }).catch(error => { if (!lifetime.disposed && error.name !== 'AbortError') console.warn(error.message); });
}
async function start() {
  started = performance.now();
  const telemetry = document.createElement('output'); telemetry.hidden=true; telemetry.id='interaction-state'; root.append(telemetry);
  manifest = await json('/api/manifest'); showCoverage();
  if(manifest.example)$('#scope-description').textContent+=' · 示例库';
  const entries = Object.entries(manifest.buffers).filter(([,descriptor]) => !descriptor.optional);
  const totalBytes = entries.reduce((sum,[,descriptor]) => sum+descriptor.bytes,0), buffers = {};
  let fetchedBytes=0;
  $('#load-title').textContent = '读取完整观测关系';
  const fetchStart = performance.now();
  const queue = [...entries];
  const read = async () => {
    while (queue.length) {
      const [key,descriptor] = queue.shift();
      alive();
      const resource=new URL(apiPath(descriptor.url),location.href);
      if(resource.origin!==location.origin || !resource.pathname.startsWith(apiBase+'/data/')) throw Error('关系索引路径不属于当前资料服务');
      const response = await lifetime.fetch(resource.href);
      if (!response.ok) throw Error('关系索引读取失败：'+key);
      const buffer = await response.arrayBuffer(); alive();
      if (buffer.byteLength !== descriptor.bytes) throw Error('关系索引长度不一致：'+key);
      buffers[key] = descriptor.dtype === 'uint8' ? new Uint8Array(buffer) : descriptor.dtype === 'float32' ? new Float32Array(buffer) : new Uint32Array(buffer);
      fetchedBytes+=buffer.byteLength;
      $('#load-detail').textContent=`${number(manifest.recordCount)} 条记录 · 已读取 ${(fetchedBytes/1048576).toFixed(1)} / ${(totalBytes/1048576).toFixed(1)} MB`;
    }
  };
  await Promise.all([read(),read(),read()]); alive();
  fileBytes=fetchedBytes;fetchMs=performance.now()-fetchStart;
  $('#load-title').textContent='生成完整关系布局';$('#load-detail').textContent='正在后台整理关系索引，页面仍可操作。';
  renderer = new NetworkRenderer({canvas:$('#points'),overlayCanvas:$('#overlay'),onState:stateChanged,onSelect:selectedChanged,onError:fail,getViewportInsets,cameraMotionPreference,workerFactory:()=>new Worker('/observation-worker.js')});
  await renderer.loadGraph({manifest,buffers}); alive();
  ready=true;readyMs=performance.now()-started;$('#loading').hidden=true;$('#stage').setAttribute('aria-busy','false');
  for (const id of ['motion','labels','search','layout','zoom-out','zoom-in','fit','motion-strength','camera-motion','undo','reset-layout','save-view','benchmark','node-scale','edge-opacity','export-png','download-view','import-view']) $('#'+id).disabled=false;
  buttonState();stateChanged({ready:true});
  await applyFocus();
}

function updateContext(next) {
  currentContext=next;
  $('#current-query-entry').hidden=!next?.available;
  $('#current-query-summary').textContent=next?.summary || '';
}
async function applyFocus() {
  if(!ready || !requestedFocus?.id || lifetime.disposed) return;
  const key=requestedFocus.kind+':'+requestedFocus.id;
  if(appliedFocusKey===key) return;
  const sequence=++focusSequence;
  const params=new URLSearchParams({exact:'1',kind:requestedFocus.kind,id:String(requestedFocus.id)});
  try {
    const result=await json('/api/search?'+params);
    if(sequence!==focusSequence || lifetime.disposed) return;
    const nodes=responseNodes(result);
    if(!result.exact || !nodes.length) {
      $('#focus-message').hidden=false;
      $('#focus-message').textContent='这个条目未出现在完整观测图中，可查看当前检索关系。';
      return;
    }
    appliedFocusKey=key; $('#focus-message').hidden=true;
    nodes.forEach(node=>labelCache.set(node.id,node.label)); renderer.setLabels(labelCache);
    renderer.setSelection(nodes.map(node=>node.id)); renderer.focus(nodes[0].id);
  } catch(error) { if(!lifetime.disposed && error.name!=='AbortError') notice(error.message); }
}
listen($('#current-query'),'click',()=>onCurrentScope());
listen($('#open-record'),'click',()=>{if(selectedRecord) onOpenRecord(selectedRecord);});
updateContext(currentContext);
const readyPromise=start().catch(fail);
return {
  ready:readyPromise,
  setContext:updateContext,
  focus(value){focusSequence++;requestedFocus=value; return applyFocus();},
  getState(){return {...lastState,ready};},
  dispose(){
    if(lifetime.disposed)return;
    latestSelection++;focusSequence++;searchAbort?.abort();
    clearTimeout(searchTimer);clearTimeout(noticeTimer);
    lifetime.dispose();renderer?.destroy();renderer=null;
    root.querySelector('#interaction-state')?.remove();
    labelCache.clear();requestedLabels.clear();
    if(document.fullscreenElement?.id==='workbench' && root.contains(document.fullscreenElement)) document.exitFullscreen().catch(()=>{});
  }
};
}
