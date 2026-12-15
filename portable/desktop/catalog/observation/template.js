import {icons} from './icons.js';
import fish from "../assets/medaka-loading.svg";
const loadingFishSvg='<img alt="" src="'+fish+'" width="160" height="48">';
export const naturalNetworkTemplate = `<section id="workbench" aria-label="完整观测关系网络">
<section class="canvas-area" aria-label="资料关系画布">
<div class="canvas-heading"><h1>资料关系网络</h1><p id="scope-description">正在读取完整观测关系…</p><div id="graph-counts" aria-live="polite">准备资料索引</div></div>
<div class="canvas-toolbar glass" role="toolbar" aria-label="画布操作">
<button id="motion" type="button" aria-pressed="false" disabled><img src="${icons["play"]}" alt=""><span>启用动效</span></button>
<button id="labels" type="button" aria-pressed="true" disabled><img src="${icons["type"]}" alt=""><span>标签</span></button>
<button id="export-png" type="button" disabled><img src="${icons["download"]}" alt=""><span>导出 PNG</span></button>
<button id="fullscreen" type="button"><img src="${icons["maximize"]}" alt=""><span>全屏</span></button></div>
<div id="stage" tabindex="0" role="application" aria-busy="true" aria-label="关系图。拖动节点或空白处，滚轮缩放；Shift 加拖动框选，双击节点展开关系。">
<canvas id="points" aria-hidden="true"></canvas><canvas id="overlay" aria-hidden="true"></canvas>
<div id="loading" role="status" aria-live="polite" aria-atomic="true"><div id="load-fish" aria-hidden="true">${loadingFishSvg}</div><strong id="load-title">准备完整关系图</strong><p id="load-detail">只读取关系索引，资料正文按需打开。</p></div></div>
<div class="legend" aria-label="资料类别颜色"><span class="chemical">毒性</span><span class="record">理化性质</span><span class="species">环境与体内过程</span><span class="endpoint">生物作用</span></div><div id="view-caption" class="view-caption"></div>
<div class="camera-controls glass"><button id="zoom-out" type="button" aria-label="缩小" disabled><img src="${icons["minus"]}" alt=""></button><output id="zoom-value">100%</output><button id="zoom-in" type="button" aria-label="放大" disabled><img src="${icons["plus"]}" alt=""></button></div>
<button id="fit" class="fit-control glass" type="button" title="将关系图完整放入可见区域" disabled><img src="${icons["maximize"]}" alt="">适应画布</button>
<p class="canvas-hint">拖动节点自由布局 · 拖动空白平移 · Shift 框选 · 双击展开</p></section>
<aside id="drawer" class="glass" aria-label="网络工具">
<header class="drawer-header"><h2>网络工具</h2><button id="drawer-toggle" type="button" aria-expanded="true" aria-label="收起工具栏"><img src="${icons["chevron-right"]}" alt=""></button></header>
<section class="drawer-quick-controls" aria-label="检索与显示范围">
<div class="field natural-search-field"><label for="search">查找对象</label><input id="search" type="search" placeholder="名称、CAS、物种或指标" autocomplete="off" aria-controls="search-results" disabled><div id="search-results" role="list" aria-live="polite"></div></div>
<div class="field layout-field"><label for="layout">显示范围</label><select id="layout" aria-describedby="layout-note" disabled><option value="overview">总览 · 分层显示</option><option value="expanded">全量 · 全部观测对象</option></select></div>
</section>
<div class="drawer-content">
<div id="current-query-entry" class="current-query-entry" hidden><p id="current-query-summary"></p><button id="current-query" class="text-button" type="button">查看当前检索关系</button></div><p id="focus-message" class="help" hidden></p>
<section class="selection-panel" aria-labelledby="selection-title">
<div class="section-heading"><h3 id="selection-title">当前对象</h3><button id="clear-selection" class="text-button" type="button" disabled>清除</button></div>
<div id="selection-detail"><p class="empty-note">点击或搜索一个节点，查看它的真实联系与来源。</p></div>
<div class="selection-actions"><button id="expand-one" type="button" disabled>展开关系</button><button id="collapse" type="button" disabled hidden>收起关系</button></div>
<div id="expansion-status" class="relationship-hint" aria-live="polite"></div>
<div class="button-row" id="expansion-actions" hidden><button id="expand-more" type="button">继续展开</button><button id="expand-all" type="button">展开全部关联</button></div>
<div class="object-secondary-actions"><button id="open-record" class="text-button" type="button" hidden>打开资料详情</button><details class="object-actions"><summary>更多操作</summary><div class="button-row"><button id="expand-two" type="button" disabled>再展开一层</button></div><div class="button-row"><button id="pin" type="button" disabled>固定位置</button><button id="unpin" type="button" disabled>解除固定</button></div></details></div>
<div id="relation-detail"></div></section>
<div class="drawer-settings">
<details class="settings" id="canvas-settings"><summary>画布设置</summary>
<div class="display-setting"><label class="camera-motion-toggle" for="camera-motion"><input id="camera-motion" type="checkbox" disabled>平滑镜头</label><p class="help">定位时平滑移动与缩放，拖动或滚轮可随时接管。加载鱼的动画也遵循此选项。</p></div>
<div class="display-setting"><label class="range-row" for="node-scale">节点大小 <output id="node-scale-value">100%</output></label><input id="node-scale" type="range" min="50" max="220" value="100" disabled></div>
<div class="display-setting"><label class="range-row" for="edge-opacity">连线强度 <output id="edge-opacity-value">100%</output></label><input id="edge-opacity" type="range" min="0" max="220" value="100" disabled></div>
<div class="display-setting"><label class="range-row" for="motion-strength">弹性强度 <output id="strength-value">50%</output></label><input id="motion-strength" type="range" min="0" max="100" value="50" disabled><p class="help">选中节点后启用动效，可拖动并观察邻域的弹性变化。</p></div>
<div class="button-row"><button id="undo" type="button" disabled>撤销移动</button><button id="reset-layout" type="button" disabled>恢复布局</button></div>
<details class="performance" id="performance"><summary>本机性能记录</summary><p class="help">测试当前视图的连续平移与缩放。结果受窗口前后台及硬件影响。</p><button id="benchmark" type="button" disabled>运行 6 秒交互测试</button><div id="performance-result" role="status"></div></details></details>
<details class="settings" id="layout-settings"><summary>布局保存</summary>
<div class="button-row"><button id="save-view" type="button" disabled>保存当前视图</button><button id="restore-view" type="button" disabled>恢复已存视图</button></div><p class="help" id="saved-state">视图只保存在本机浏览器。</p>
<div class="layout-files"><p class="help">布局文件包含镜头、移动位置和固定状态。</p><button id="download-view" type="button" disabled>下载布局 JSON</button><label class="upload-label" for="import-view">导入布局 JSON<input id="import-view" type="file" accept="application/json,.json" disabled></label></div></details>
<details class="coverage" id="coverage"><summary>资料范围说明</summary><p id="layout-note" class="help"></p><div id="scope-domains"></div><div id="coverage-detail"><p class="help">正在读取范围说明…</p></div><p class="help">颜色按资料类别区分；跨类对象按关联记录最多的类别着色。圆点为物质或观测，空心点为物种，菱形为指标。布局根据类别、来源及共享对象组织阅读；空间距离、大小和动效不表示风险或因果。</p></details>
</div>
</div></aside><div id="notice" role="status" aria-live="polite" hidden></div></section>`;
