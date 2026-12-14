function libraryDependencyMessage(errors) {
  const missingBase=errors.some(error=>String(error||'').includes('尚未接入基础资料库'));
  if(missingBase)return '尚未接入基础资料库。安装或接入后可导出记录、浏览资料分包。';
  for(const error of errors){
    const match=String(error||'').match(/已声明的数据组件缺失[：:]\s*([^。\n]+)/);
    if(match)return '本机资料库缺少 '+match[1]+'。请检查资料目录或恢复基础库，再导出记录。';
  }
  return '';
}
function releaseDownloadItem(item) {
  if(item.exportFormat)return {...item,exportFormat:null,onScope:null,needsLibrary:true};
  const references={
    '/api/workspace/dictionary.csv':['data-dictionary.csv','本版字段说明'],
    '/api/workspace/schema.sql':['schema.sql','本版空库结构模板'],
    '/api/workspace/files':['base-files.json','个人历史版基础文件清单']
  };
  const ref=references[item.path];
  return ref?{...item,path:'/api/release-reference/'+ref[0],filename:ref[0],zh:ref[1]}:item;
}
function WholeLibraryDownload() {
  const h=LTh, base='/api/data-preparation/v1';
  const [dest,setDest]=v.useState(''), [media,setMedia]=v.useState(''), [online,setOnline]=v.useState(true);
  const [keggAccess,setKeggAccess]=v.useState(false);
  const [defaults,setDefaults]=v.useState({}), [opened,setOpened]=v.useState(false);

  const [scope,setScope]=v.useState('whole');
  const [libraryChoice,setLibraryChoice]=v.useState(''), [pickLibrary,setPickLibrary]=v.useState(false);
  const [newLibrary,setNewLibrary]=v.useState(false);
  const bundledDocs=scope==='documents'&&defaults.bundled_documents;
  const [availableScope,setAvailableScope]=v.useState('public'), [librarySource,setLibrarySource]=v.useState('');
  const publicTitles={public:'全部可单独安装的资料',documents:'文献与报告',synonyms:'PubChem 同义词','synonyms-local':'复测已下载的 PubChem 同义词',ecotox:'ECOTOX 鱼类毒性数据',bioassay:'PubChem 生物活性',pubchem:'PubChem 分子资料',pathways:'Reactome 与 GOA'};
  const publicQueries={
    synonyms:['/api/synonyms/v1/lookup','查询同义词'],pubchem:['/api/pubchem-current/','查询本次安装的 PubChem 分子资料'],
    bioassay:['/api/pubchem-bioassay/','查询生物活性'],ecotox:['/api/ecotox-current/','查询鱼类毒性数据'],pathways:['/api/pathways-current/','查询通路和 GO 注释']};
  const dialog=v.useRef(null), opener=v.useRef(null), edited=v.useRef(false);
  const [job,setJob]=v.useState(null), [plan,setPlan]=v.useState(null), [rows,setRows]=v.useState([]);
  const [error,setError]=v.useState(''), [busy,setBusy]=v.useState(false), [filter,setFilter]=v.useState('');
  const [limit,setLimit]=v.useState(40), token=v.useRef(''), lock=v.useRef(false);
  const [reports,setReports]=v.useState(null), [query,setQuery]=v.useState('');
  const [details,setDetails]=v.useState(false);
  const [events,setEvents]=v.useState([]), logBox=v.useRef(null), follow=v.useRef(true);
  const active=job && ['queued','running','cancel-requested'].includes(job.status);
  const labels={checked:'本次检查已通过',complete:'已完成',blocked:'有待补项目',failed:'执行失败',interrupted:'任务中断',cancelled:'已停止',
    'cancel-requested':'正在停止',queued:'排队中',running:'正在取得资料','awaiting-restart':'重新启动后核对',
    stage:'开始处理',retry:'等待重试',available:'已定位，待核验',verified:'已核验',optional:'可选',excluded:'审计排除',partial:'已取得部分资料，仍有缺项','awaiting-use-acceptance':'材料已核验，待 B 机使用验收'};
  async function request(path,body,extra={}) {
    const init={credentials:'same-origin',cache:'no-store'};
    if(body!==undefined) Object.assign(init,{method:'POST',headers:{'Content-Type':'application/json','X-Package-CSRF':token.current,...extra},body:JSON.stringify(body)});
    const response=await fetch(base+path,init), result=await response.json();
    if(!response.ok) throw Error(result.error||'整库任务服务暂时不可用');
    return result;
  }
  v.useEffect(()=>{
    let mounted=true;
    request('/capabilities').then(c=>{
      if(!mounted)return;
      token.current=c.csrf_token;
      const values=c.adapters?.['whole-library']||{};
      setDefaults(values);

      const last=c.jobs.find(j=>j.adapter==='whole-library');
      if(last){setJob(last);setScope(last.intent?.source?.scope||'whole')}
      if(!edited.current){
        const previousLibrary=last?.intent?.target?.effective_path;
        setDest(previousLibrary?.replace(/[\\/]FishToxicology-Library$/i,'')||last?.intent?.target?.requested_path||(values.nearby_libraries?.length===1?values.nearby_libraries[0]:values.default_target)||'');
        if(last?.intent?.source?.source_dir)setMedia(last.intent.source.source_dir);
        if(typeof last?.intent?.source?.allow_network==='boolean')setOnline(last.intent.source.allow_network);
      }
    }).catch(e=>{if(mounted)setError(e.message)});
    return ()=>{mounted=false};
  },[]);
  v.useEffect(()=>{
    if(!opened)return;
    const modal=dialog.current;
    const trigger=document.activeElement;
    modal.showModal();
    return ()=>{if(modal.open)modal.close();(trigger?.isConnected?trigger:opener.current)?.focus()};
  },[opened]);
  v.useEffect(()=>{
    if(!job?.job_id)return;
    let mounted=true,timer;
    async function update() {
      try {
        const current=await request('/jobs/'+job.job_id);
        if(!mounted)return;
        setJob(current);
        if(opened){
          const log=await request('/jobs/'+job.job_id+'/log');
          if(!mounted)return;
          setEvents(log.items);
        }
        let offset=0, items=[];
        while(opened && details && !['queued','running','cancel-requested'].includes(current.status)){
          const data=await request('/jobs/'+job.job_id+'/items?offset='+offset+'&limit=300');
          items.push(...data.items);offset+=data.items.length;
          if(!mounted||!data.items.length||offset>=data.total)break;
        }
        if(!mounted)return;
        setRows(items);
        if(['queued','running','cancel-requested'].includes(current.status))timer=setTimeout(update,2000);
        else {
          const c=await request('/capabilities');
          if(mounted)setDefaults(c.adapters?.['whole-library']||{});
        }
      } catch(e) {
        if(mounted){setError(e.message);timer=setTimeout(update,5000)}
      }
    }
    update();
    return ()=>{mounted=false;clearTimeout(timer)};
  },[job?.job_id,opened,details]);
  v.useLayoutEffect(()=>{
    if(follow.current&&logBox.current)logBox.current.scrollTop=logBox.current.scrollHeight;
  },[events,opened]);
  function showTask(next){
    if(!active&&bundledDocs&&next==='whole'){setOnline(true);setMedia('')}
    if(!active&&next==='documents'&&defaults.bundled_documents){
      const nearby=defaults.nearby_libraries||[];
      const recent=job?.result?.receipt&&job?.intent?.target?.effective_path;
      const suggested=recent||(nearby.length===1?nearby[0]:'');
      setLibraryChoice(suggested);setPickLibrary(!suggested);setNewLibrary(false);
    }
    if(!active && (next!==scope||next==='repair')){setScope(next);if(publicTitles[next]){setOnline(true);setMedia('')}setKeggAccess(false);setJob(null);setPlan(null);setEvents([]);setRows([]);setError('');setDetails(false)}
    setOpened(true)
  }
  v.useEffect(()=>{const openBase=()=>showTask('base');window.addEventListener('fish-open-base',openBase);
    return ()=>window.removeEventListener('fish-open-base',openBase)},[active,scope]);
  async function prepare(start,repair=false,choice=null) {
    if(lock.current||active)return;
    lock.current=true;setBusy(true);setError('');
    try {
      const c=await request('/capabilities');token.current=c.csrf_token;
      const p=await request('/plans',{adapter:'whole-library',request:repair?{scope:'repair',target:choice}:{target:scope==='reconnect'?librarySource.trim():bundledDocs?libraryChoice.trim():dest.trim(),source_dir:bundledDocs?null:media.trim()||null,allow_network:bundledDocs?false:online,scope,
        ...(bundledDocs?{existing_library:!newLibrary}:{}),
        kegg_personal_access:online&&scope==='whole'&&keggAccess}});
      setPlan(p);
      if(!start||!p.ready)return;
      const result=await request('/plans/'+p.plan_id+'/execute',
        {plan_digest:p.plan_digest,confirmation_token:p.confirmation_token},{'Idempotency-Key':crypto.randomUUID()});
      setDetails(false);setRows([]);setEvents([]);follow.current=true;setReports(null);setJob(result.job);
      const actual=result.job?.intent?.target?.effective_path;
      if(repair&&actual)setDest(actual);
    } catch(e) {setError(e.message)}
    finally {lock.current=false;setBusy(false)}
  }
  async function stop(){
    try {const r=await request('/jobs/'+job.job_id+'/cancel',{job_revision:job.job_revision});setJob(r.job)}
    catch(e){setError(e.message)}
  }
  function change(setter,value){edited.current=true;setter(value);setPlan(null);setError('')}
  async function browseArchive(offset){
    try{setReports(await request('/jobs/'+job.job_id+'/archive-documents?q='+encodeURIComponent(query)+'&offset='+offset))}
    catch(e){setError(e.message)}
  }
  const groups=(job?.result?.groups||plan?.spec?.preview?.groups||[]).filter(g=>Object.keys(g.counts||{}).length);
  const shown=rows.filter(r=>(r.label+' '+r.reason+' '+r.id+' '+(labels[r.status]||r.status)).toLowerCase().includes(filter.toLowerCase()));
  const progress=job?.progress||{};
  const phases={'download':'正在下载文件','archive-download':'正在读取归档','local-copy':'正在复制本地文件',
    verify:'正在核验文件',build:'正在建立查询索引',restore:'正在恢复归档',retry:'等待网络重试'};
  const meter=progress.meter;
  const measurable=meter && Number.isFinite(meter.done) && Number.isFinite(meter.total) && meter.total>0;
  const units=n=>meter.unit==='bytes'?E9(n):n.toLocaleString()+' 项';
  function closeDialog(){follow.current=true;setOpened(false);setDetails(false)}
  const finalPath=defaults.nearby_libraries?.includes(dest.trim())?dest.trim():
    dest.trim()===defaults.default_target&&defaults.default_library_path?defaults.default_library_path:
    /[\\/]FishToxicology-Library[\\/]*$/i.test(dest.trim())?dest.trim():
    dest.trim()?dest.trim().replace(/[\\/]+$/,'')+'\\FishToxicology-Library':'';
  return h(v.Fragment,null,
    h('div',{className:'wl-install-actions',role:'group','aria-label':'资料安装'},
    h('button',{type:'button',id:'whole-library-open',className:'wl-action wl-action-primary',ref:opener,'aria-haspopup':'dialog',onClick:()=>showTask('whole')},
      h(I7,{name:'download'}),active?'查看下载进度':job&&scope==='whole'?'查看全量库任务':'下载全量库'),
    !active&&h('button',{type:'button',className:'wl-action wl-action-secondary',disabled:busy||!defaults.default_target,'aria-haspopup':'dialog',onClick:()=>{showTask('repair');prepare(true,true)}},'检查并补齐已有资料')),
    !active&&job&&scope!=='whole'&&h('button',{type:'button',className:'wl-last-result',onClick:()=>setOpened(true)},'查看上次任务结果'),
    Object.keys(publicQueries).some(key=>defaults['current_'+key+'_installed'])&&h('nav',{className:'wl-readers','aria-label':'已安装资料查询'},
      Object.entries(publicQueries).map(([key,[href,label]])=>defaults['current_'+key+'_installed']&&
        h('a',{key,href,target:'_blank',rel:'noopener'},label))),
    opened&&h('dialog',{id:'whole-library-intake',ref:dialog,className:'cm-dialog wl-dialog'+(active?' wl-running':''),'aria-labelledby':'wl-dialog-title',
      onCancel:event=>{event.preventDefault();closeDialog()}},h('div',{className:'cm'},
      h('header',{className:'wl-head'},h('h2',{id:'wl-dialog-title'},scope==='repair'?'检查并补齐已有资料':scope==='reconnect'?'接入已有资料库':scope==='base'?'导入基础分发库':publicTitles[scope]?'安装 '+publicTitles[scope]:'安装全量库')),
    h('div',{className:'wl-body'},!active&&bundledDocs&&h('section',{className:'wl-doc-target'},
      h('p',{className:'wl-caption'},'随包安装 66 份文献，已存在的文件会自动复用。'),
      pickLibrary?h(v.Fragment,null,
        (defaults.nearby_libraries||[]).length>1&&h('label',{},'附近的资料库',h('select',{value:defaults.nearby_libraries.includes(libraryChoice)?libraryChoice:'',onChange:e=>{setLibraryChoice(e.target.value);setNewLibrary(false);setError('');setPlan(null)}},
          h('option',{value:''},'选择资料库'),defaults.nearby_libraries.map(path=>h('option',{key:path,value:path},path)))),
        h(LTFolderField,{en:'',zh:'资料库文件夹',value:libraryChoice,onChange:x=>{change(setLibraryChoice,x);setNewLibrary(false)},placeholder:'选择已有的 FishToxicology-Library'}),
        !libraryChoice&&h('button',{type:'button',className:'data-text-action',onClick:()=>{setLibraryChoice(defaults.default_library_path);setNewLibrary(true);setPickLibrary(false);setError('');setPlan(null)}},'首次使用，在新版目录创建资料库')):
        h(v.Fragment,null,h('p',{className:'wl-caption'},newLibrary?'新资料库位置':'补装到资料库'),
          h('div',{className:'wl-location'},h(LTIcon,{name:'folder'}),h('span',{},libraryChoice),
            h('button',{type:'button',className:'data-text-action',onClick:()=>{setPickLibrary(true);setNewLibrary(false);setPlan(null);setError('')}},'更换')))),
    !active&&scope==='reconnect'&&h(LTFolderField,{en:'',zh:'旧软件或资料库目录',value:librarySource,onChange:x=>change(setLibrarySource,x),placeholder:'选择已有资料的文件夹'}),
    scope==='repair'&&busy&&h('p',{role:'status'},'正在定位旧资料库…'),
    scope==='repair'&&!active&&!job&&plan?.spec?.preview?.choices?.length>0&&plan.spec.preview.choices.map(path=>h('button',{key:path,type:'button',className:'data-text-action',onClick:()=>prepare(true,true,path)},path)),
    !active&&!bundledDocs&&scope!=='reconnect'&&scope!=='repair'&&h(v.Fragment,null,
    scope==='whole'&&defaults.discovery&&h('div',{},h('p',{className:'wl-caption'},[defaults.discovery.base,defaults.discovery.synonyms].filter(Boolean).join(' · ')),h('button',{type:'button',className:'data-text-action',onClick:()=>showTask('reconnect')},'接入其他位置的资料库'),'　',h('button',{type:'button',className:'data-text-action',onClick:()=>showTask('documents')},'仅补装文献与报告')),
    h('p',{className:'wl-caption'},'安装位置'),
    h('div',{className:'wl-location'},h(LTIcon,{name:'folder'}),h('span',{},finalPath||'正在读取项目目录…')),
    scope==='pubchem'&&h('p',{className:'wl-caption'},'从 PubChem 取得当前发布的分子结构，生成本机 CID 查询索引。'),
    scope==='synonyms'&&h('p',{className:'wl-caption'},'从 PubChem 下载当前同义词表，在本机生成名称检索索引。'),
    scope==='synonyms-local'&&h('p',{className:'wl-caption'},'使用所选资料位置已下载完整的同义词文件，核对原版本摘要后建立索引。'),
    (scope==='documents'||scope==='public')&&h('p',{className:'wl-caption wl-doc-note'},defaults.bundled_documents?'本版自带 66 份文献，可离线安装。“已有原件”一栏可以留空。':'部分官方文献来源曾返回 403。已有原件可在安装选项中选择。'),
    scope==='base'&&h('p',{className:'wl-caption'},'请选择用本人获准账户从 Harvard 下载的文件所在目录。'),
    h('details',{className:'wl-options',open:scope==='base'?true:undefined},h('summary',{},'安装选项'),
    h('fieldset',{disabled:active||busy},
      h(LTFolderField,{en:'Library location',zh:'资料存放目录',value:dest,onChange:x=>change(setDest,x),placeholder:'选择存放资料的父目录'}),
      h('p',{className:'wl-field-hint'},'沿用资料时可直接选 FishToxicology-Library 或它的上级目录。'),
      (!publicTitles[scope]||scope==='documents'||scope==='public')&&h(LTFolderField,{en:'Existing originals',zh:'已有原件或发行介质目录（选填）',value:media,onChange:x=>change(setMedia,x),placeholder:'选择已解压的原件文件夹'}),
      (scope==='whole'||scope==='documents')&&h('label',{className:'wl-online'},h('input',{type:'checkbox',checked:online,onChange:e=>{
        if(!e.target.checked)setKeggAccess(false);change(setOnline,e.target.checked)}}),'联网下载并校验资料'),
      online&&media.trim()&&scope==='whole'&&h('div',{},h('label',{className:'wl-online'},h('input',{type:'checkbox',checked:keggAccess,
        onChange:e=>change(setKeggAccess,e.target.checked)}),'我符合 KEGG 学术使用条件或持有适用的 REST 许可，允许本机直接读取'),
        h('a',{href:'https://www.kegg.jp/kegg/rest/',target:'_blank',rel:'noopener noreferrer'},'KEGG REST 使用条件')),
      h('button',{type:'button',className:'data-text-action',disabled:!dest.trim(),onClick:()=>prepare(false)},'检查来源和空间')))),
    !active&&plan&&scope!=='reconnect'&&scope!=='repair'&&h('p',{role:'status'},'目标盘可用 '+E9(plan.spec.space.free)+'，保留 '+E9(plan.spec.space.reserve)+'。'+
      (plan.spec.personal_media?'已识别本人整库迁移介质。14 组登记资料和索引的逻辑体积为 '+E9(plan.spec.space.media_logical_bytes)+'，续作会复用已校验文件。':
      plan.spec.space.catalog_input_bytes?'已登记的输入共 '+E9(plan.spec.space.catalog_input_bytes)+'，解包和索引另计。':'')+(plan.spec.space.note||'')),
    !active&&plan?.spec?.blockers?.length>0&&h('div',{role:'status'},
      h('p',{},'开始前需要解决以下问题。'),
      h('ul',{},plan.spec.blockers.map(reason=>h('li',{key:reason},reason))),
      scope==='repair'&&h('button',{type:'button',onClick:()=>showTask('reconnect')},'接入其他位置的资料库'),
      scope==='whole'&&online&&!media.trim()&&plan.spec.current_public&&h('p',{},
        h('label',{},'可单独安装的资料　',h('select',{value:availableScope,onChange:e=>setAvailableScope(e.target.value)},
          Object.entries(publicTitles).map(([key,title])=>h('option',{key,value:key},title)))),
        '　',h('button',{type:'button',className:'data-text-action',onClick:()=>showTask(availableScope)},'选择这些资料'))),
    !active&&!bundledDocs&&Object.entries(publicQueries).map(([key,[href,label]])=>
      (defaults['current_'+key+'_installed']||(job?.result?.business_status==='complete'&&
       (job.result.scope==='current-public'||job.result.scope==='current-'+key)))&&
      h('p',{key},h('a',{href,target:'_blank',rel:'noopener'},label))),
    error&&h('p',{className:'lt-error',role:'alert'},error),
    active&&h('section',{className:'wl-progress','aria-label':'安装进度'},
      h('div',{className:'wl-stage'},h('strong',{role:'status'},job.status==='running'?(phases[progress.phase]||progress.phase||'正在准备资料'):labels[job.status]),
        measurable&&h('span',{},Math.floor(100*meter.done/meter.total)+'%')),
      h('progress',{max:measurable?meter.total:undefined,value:measurable?meter.done:undefined,'aria-label':'当前步骤进度'}),
      h('div',{className:'wl-count'},[measurable?(meter.unit==='bytes'?'当前文件 ':'当前步骤 ')+units(meter.done)+' / '+units(meter.total):'正在统计当前步骤',
        Number.isInteger(progress.verified_items)?'已核验 '+progress.verified_items.toLocaleString()+' 项':''].filter(Boolean).join(' · ')),
      h('div',{className:'wl-object',title:progress.object},progress.object||progress.group||'准备任务')),
    (active||events.length>0)&&h('section',{className:'wl-log-section'},h('h3',{},'任务日志'),
      h('div',{className:'wl-log',ref:logBox,tabIndex:0,role:'region','aria-label':'最近任务日志',
        onScroll:e=>{const el=e.currentTarget;follow.current=el.scrollHeight-el.clientHeight-el.scrollTop<12}},
        events.length?events.map((e,i)=>h('div',{className:'wl-log-entry',key:e.time+'-'+e.label+'-'+i},
          h('time',{},new Date(e.time*1000).toLocaleTimeString('zh-CN',{hour12:false})),
          h('span',{'data-status':e.status},labels[e.status]||e.status),h('span',{},e.label+(e.reason?' · '+e.reason:'')))):h('p',{},'等待第一条任务记录…'))),
    job&&!active&&h('div',{role:'status'},h('strong',{},labels[job.result?.business_status||job.status]||job.status),
      job.error&&h('p',{},job.error.message),job.result&&h('p',{},job.result.reason),
      job.result?.issues?.length>0&&h('ul',{},job.result.issues.map((reason,i)=>h('li',{key:i},reason))),
      job.result?.skipped?.length>0&&h('p',{className:'wl-caption'},'没有发现安装记录，本次未检查 '+job.result.skipped.join('、')+'。'),
      job.result?.restart_required&&h('p',{},'有新登记的资料需要重启。请完全退出软件后重新打开。')),
    job&&!active&&scope==='repair'&&h(FishReadbackPanel,{job,defaults,key:job.job_id}),
    job&&!active&&scope==='repair'&&h('div',{className:'wl-repair-actions'},
      h('button',{type:'button',className:'data-text-action',onClick:()=>showTask('base')},'导入基础库文件'),
      h('button',{type:'button',className:'data-text-action',onClick:()=>showTask('reconnect')},'更换资料库')),
    job&&!active&&h('details',{className:'wl-options wl-job-details',open:details,onToggle:e=>setDetails(e.currentTarget.open)},
      h('summary',{},'查看任务明细'),details&&h(v.Fragment,null,
      h('p',{style:{overflowWrap:'anywhere'}},'资料目录　'+(job.intent?.target?.effective_path||finalPath)),
      active&&progress.object&&h('p',{},'当前对象　'+progress.object),
    groups.length>0&&h('ul',{className:'wl-groups'},groups.map(g=>h('li',{key:g.group},h('b',{},g.label+'　'),
      Object.entries(g.counts).map(([k,n])=>(labels[k]||k)+' '+n).join(' / '),
      (g.reasons?.length>0)&&h('p',{},g.reasons.join('；'))))),
    rows.length>0&&h('details',{className:'wl-results'},h('summary',{},'查看逐项结果和原件（'+rows.length+'）'),
      h('label',{},'筛选资料　',h('input',{type:'search',value:filter,onChange:e=>{setFilter(e.target.value);setLimit(40)},placeholder:'题名、状态或缺件原因'})),
      h('ul',{},shown.slice(0,limit).map(r=>h('li',{key:r.group+'/'+r.id},
        h('strong',{},r.label),' · '+(labels[r.status]||r.status),h('div',{},r.reason),
        r.path&&h('div',{style:{overflowWrap:'anywhere'}},r.path),
        ['blocked','failed'].includes(r.status)&&/^https:\/\/www\.regulations\.gov\/document\/EPA-HQ-[A-Z]+-\d{4}-\d{4}-\d{4}$/.test(r.source_page||'')&&h('p',{},
          h('a',{href:r.source_page,target:'_blank',rel:'noopener noreferrer'},'打开官方档案页'),
          '。取得 PDF 后，在安装选项中选择保存它的文件夹，继续安装。'),
        (r.group==='sources'||r.document_kind==='pdf')&&r.status==='verified'&&r.path?.toLowerCase().endsWith('.pdf')&&h('a',{
          href:base+'/jobs/'+job.job_id+'/document/'+r.sha256,target:'_blank',rel:'noopener'},'打开原件')))),
      shown.length>limit&&h('button',{type:'button',onClick:()=>setLimit(limit+60)},'显示更多')),
    rows.some(r=>r.sha256==='f5a125e036b5978140f4e4c413f2a8439789778ea01cee00d1d63bb2d4d567da'&&r.status==='verified'&&r.path)&&
      h('div',{},h('h3',{},'EPA 原始报告'),h('label',{},'名称或来源　',h('input',{type:'search',value:query,onChange:e=>setQuery(e.target.value)})),
        h('button',{type:'button',onClick:()=>browseArchive(0)},'浏览或检索原报告'),
        reports&&h('div',{},h('p',{},'匹配 '+reports.total+' 份报告'),
          h('ul',{},reports.items.map(a=>h('li',{key:a.id},h('a',{href:base+'/jobs/'+job.job_id+'/archive-documents/'+encodeURIComponent(a.id),target:'_blank',rel:'noopener'},a.label||a.member)))),
          reports.offset>0&&h('button',{type:'button',onClick:()=>browseArchive(Math.max(0,reports.offset-40))},'上一页'),
          reports.offset+reports.items.length<reports.total&&h('button',{type:'button',onClick:()=>browseArchive(reports.offset+40)},'下一页'))),
    job?.result?.receipt&&h('p',{className:'lt-scope',style:{overflowWrap:'anywhere'}},'完整回执　'+job.result.receipt)))),h('footer',{className:'wl-foot'},
      active?h('button',{type:'button',onClick:stop,disabled:job.status==='cancel-requested'},'停止任务'):h('button',{type:'button',onClick:closeDialog},job?'关闭':'取消'),
      active?h('button',{type:'button',className:'is-primary',onClick:closeDialog},'收起到后台'):
      scope!=='repair'&&h('button',{type:'button',className:'data-download-link is-primary',disabled:busy||!(scope==='reconnect'?librarySource:bundledDocs?libraryChoice:dest).trim(),onClick:()=>prepare(true)},busy?'正在检查…':scope==='reconnect'?'使用此目录':bundledDocs?'补装文献':job?'继续安装':'开始安装'))
  )));
}

function BaseDistribution(){
  const h=LTh, dialog=v.useRef(null);
  return h(v.Fragment,null,
    h('button',{type:'button',className:'data-text-action cm-install-entry','aria-haspopup':'dialog',
      onClick:()=>dialog.current.showModal()},'基础分发库'),
    h('dialog',{ref:dialog,className:'cm-dialog wl-dialog','aria-labelledby':'base-distribution-title'},
      h('div',{className:'cm'},
        h('header',{className:'wl-head'},h('h2',{id:'base-distribution-title'},'基础分发库')),
        h('div',{className:'wl-body'},h('p',{},'本版含 98 个归档、1 份恢复清单和 1 份使用与许可指南，共 23.48 GB，可恢复 399 个基础文件。'),
          h('p',{},'用已获准的账户在 Harvard 下载本版文件，然后选择保存目录。软件会重拼并核验分片。'),
          h('button',{type:'button',className:'data-download-link is-primary',onClick:()=>{dialog.current.close();window.dispatchEvent(new Event('fish-open-base'))}},'选择下载文件所在目录'),
          h('p',{},h('a',{href:'/api/release-reference/harvard-base-browser-downloads.html',target:'_blank',rel:'noopener'},'用浏览器分批下载基础库')),
          h('p',{},h('a',{href:'/api/release-reference/fish-base-current-release.json',download:'fish-base-current-release.json'},'下载本版恢复清单（399 项）')),
          h('p',{},h('a',{href:'/api/release-reference/project-research-notes.html',target:'_blank',rel:'noopener'},'查看项目研究笔记（89 条）')),
          h('p',{},'仅使用本版数据时，请阅读随数据附带的指南。个人历史版 99 项介质可在同一安装窗口单独识别。')),
        h('footer',{className:'wl-foot'},h('button',{type:'button',onClick:()=>dialog.current.close()},'关闭')))));
}
