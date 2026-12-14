// Run on the disposable hosted runner with an isolated React shell and fixture API.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright-core');
const {buildSync} = require('esbuild');

const ui = name => fs.readFileSync('portable/app/'+name, 'utf8');
const shell = [
  "const v=require('react'), LTh=v.createElement;",
  "const {createRoot}=require('react-dom/client');",
  "const I7=()=>null, LTIcon=()=>null, E9=String;",
  "const LTFolderField=({zh,value,onChange})=>LTh('label',{},zh,LTh('input',{value,onChange:e=>onChange(e.target.value)}));",
  ui('whole_library_ui.js'),ui('receipt_checks.js'),
  "createRoot(document.getElementById('app')).render(LTh(WholeLibraryDownload));"
].join('\n');
const script = buildSync({stdin:{contents:shell,resolveDir:process.cwd()},bundle:true,
                          platform:'browser',write:false,define:{'process.env.NODE_ENV':'"production"'}}).outputFiles[0].text;
const record={taxon_id:734,scientific_name:'Oryzias melastigma'};
const library='X:\\private-folder\\FishToxicology-Library';
const job={job_id:'2'.repeat(32),adapter:'whole-library',status:'blocked',
  intent:{source:{scope:'repair'},target:{effective_path:library}},
  result:{scope:'repair',business_status:'partial',reason:'仍缺 1 项。',issues:['example.pdf · HTTP 403'],
    skipped:['Reactome'],groups:[{group:'sources',counts:{verified:65,blocked:1},reasons:['example.pdf']}],
    component_status:{base:'verified',synonyms:'verified'},receipt:'X:\\private-folder\\receipt.json'}};

async function test() {
  const browser=await chromium.launch({executablePath:execFileSync('which',['google-chrome'],{encoding:'utf8'}).trim()});
  try{
    const page=await browser.newPage({viewport:{width:1060,height:780},acceptDownloads:true});
    page.setDefaultTimeout(8000);
    const errors=[],requests=[];
    page.on('pageerror',e=>{errors.push(String(e));console.error(e)});
    let scenario='multiple', completed=false, wrong=false, other=false;
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url()),p=url.pathname;
      assert.equal(url.origin,'http://127.0.0.1:8000');
      requests.push(p);
      const json=value=>route.fulfill({json:value});
      if(p==='/')return route.fulfill({contentType:'text/html',body:'<!doctype html><html><head><meta charset="utf-8"><style>'+ui('whole_library_dialog.css')+'</style></head><body><main id="app"></main></body></html>'});
      if(p.endsWith('/capabilities'))return json({csrf_token:'fixture',jobs:completed?[job]:[],
        adapters:{'whole-library':{default_target:'X:\\new',bundled_documents:true,current_synonyms_installed:completed,
          synonyms_directory:library,nearby_libraries:[library],
          discovery:{directory:other?'Y:\\previous':library,base_id:'verified-id'}}}});
      if(p.endsWith('/plans')){
        const data=req.postDataJSON().request;
        assert.equal(data.scope,'repair');
        const ready=scenario==='single'||data.target===library;
        const choices=scenario==='none'?[]:[library,'X:\\elsewhere\\FishToxicology-Library'];
        return json({ready,plan_id:'one',plan_digest:'example',confirmation_token:'example',
          spec:{preview:{choices},blockers:ready?[]:['请选择资料库']}});
      }
      if(p.endsWith('/execute')){
        completed=true;
        return json({job});
      }
      if(p.endsWith(job.job_id))return json(job);
      if(p.endsWith('/items')||p.endsWith('/log'))return json({items:[],total:0});
      if(p==='/api/workspace/search'){
        assert.equal(url.searchParams.get('kind'),'species');
        assert.equal(url.searchParams.get('term'),record.scientific_name);
        return json({matches:[record]});
      }
      if(p.endsWith('export.xlsx'))return route.fulfill({path:wrong?'wrong.xlsx':'fixture.xlsx'});
      if(p.endsWith('export.sql'))return route.fulfill({body:"BEGIN;\nINSERT INTO catalog_records VALUES ('species','"+JSON.stringify(wrong?{...record,taxon_id:71}:record)+"');\nCOMMIT;\n"});
      if(p.endsWith('/query'))return json({matches:[{cid:4539,synonym:'Norfloxacin'}]});
      if(p.endsWith('/lookup.csv'))return route.fulfill({body:'cid,synonym,lookup_key,source\n'+(wrong?'1002':'4539')+',Norfloxacin,norfloxacin,x\n'});
      return route.fulfill({status:404,body:''});
    });
    async function start(){
      await page.goto('http://127.0.0.1:8000/');
      await page.addScriptTag({content:script});
    }
    const button=name=>page.getByRole('button',{name,exact:true});
    const click=name=>button(name).click();
    async function summary(){
      const download=page.waitForEvent('download');
      await click('保存检查摘要');
      const file=await download;
      const body=fs.readFileSync(await file.path(),'utf8');
      assert.doesNotMatch(body,/private-folder|example\.pdf|receipt\.json|Oryzias|4539|HTTP|token/i);
      return JSON.parse(body);
    }
    await start();
    await click('检查并补齐已有资料');
    await button(library).waitFor();
    assert(!requests.some(p=>p.endsWith('/execute')));
    await click(library);
    await page.getByText('仍缺 1 项。',{exact:true}).waitFor();
    assert.equal((await summary()).readback.xlsx,'not_run');
    await click('核对查询和导出');
    await page.locator('dd').last().waitFor();
    const result=await summary();
    assert.deepEqual(Object.values(result.readback),Array(5).fill('pass'));
    assert.equal(result.whole_library_accepted,false);
    assert.equal(result.groups.sources.blocked,1);
    assert.equal(result.components.pathways,'not_checked');
    assert.equal(result.components.synonyms,'verified');
    await page.setViewportSize({width:390,height:660});
    assert(await page.locator('.wl-body').evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    wrong=true;
    await click('核对查询和导出');
    await page.getByText('记录不匹配',{exact:true}).first().waitFor();
    const second=await summary();
    for(const key of ['sql','xlsx','csv'])assert.equal(second.readback[key],'mismatch');
    await click('导入基础库文件');
    await page.getByText('导入基础分发库',{exact:true}).waitFor();
    assert.equal(await page.locator('.wl-location').textContent(),library);
    other=true;wrong=false;
    await start();
    await click('查看上次任务结果');
    await page.getByText(/请先完全退出并重启软件/).waitFor();
    const oldSearches=requests.filter(path=>path.endsWith('/search')).length;
    await click('核对查询和导出');
    await page.locator('dd').last().waitFor();
    const switched=await summary();
    for(const key of ['species','sql','xlsx'])assert.equal(switched.readback[key],'skipped');
    assert.equal(switched.readback.synonyms,'pass');
    assert.equal(requests.filter(path=>path.endsWith('/search')).length,oldSearches);
    await click('关闭');
    other=false;
    scenario='none'; completed=false;
    await start();
    await click('检查并补齐已有资料');
    await click('接入其他位置的资料库');
    await page.getByText('接入已有资料库',{exact:true}).waitFor();
    scenario='single';
    await start();
    await click('检查并补齐已有资料');
    await button('核对查询和导出').waitFor();
    assert.equal(requests.filter(p=>p.endsWith('/execute')).length,2);
    assert.deepEqual(errors,[]);
    console.log('PASS: 0/1/2 libraries, mobile overflow, reopen, matching and wrong XLSX/SQL/CSV, private summary');
  }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1});
