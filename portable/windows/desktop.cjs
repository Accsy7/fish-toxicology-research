// The only origin used by this test belongs to the freshly installed product.
const {chromium}=require("playwright-core");
const {gzipSync}=require("node:zlib");
const fs=require("node:fs"),path=require("node:path"),assert=require("node:assert/strict");
const [, ,base,location,folder]=process.argv;
if(!/^http:\/\/127\.0\.0\.1:[0-9]+$/.test(base)||process.env.RUNNER_ENVIRONMENT!=="github-hosted")throw Error("Expected hosted loopback");
const exe=[process.env.PROGRAMFILES,process.env["ProgramFiles(x86)"]]
  .map(d=>path.join(d,"Google","Chrome","Application","chrome.exe")).find(f=>fs.existsSync(f));
async function main(){
  const browser=await chromium.launch({executablePath:exe,headless:true});
  const ctx=await browser.newContext({viewport:{width:1440,height:960},locale:"zh-CN",acceptDownloads:true});
  const page=await ctx.newPage(),errors=[];
  page.setDefaultTimeout(18000);
  page.on("pageerror",e=>{errors.push(e.message);console.error(e.message)});
  const failures=[];
  page.on("response",r=>{if(r.status()>=400)failures.push([new URL(r.url()).pathname,r.status()])});
  page.on("request",req=>{if(!req.url().startsWith(base+"/")&&!req.url().startsWith("blob:"))errors.push("Unexpected request")});
  const click=(a,id)=>page.locator('[data-act="'+a+'"]'+(id==null?"":'[data-id="'+id+'"]')).first().click();
  const visible=text=>page.getByText(text,{exact:true}).first().waitFor({state:"visible"});
  async function screenshot(name,fullPage=true){
    await page.mouse.move(1,1);
    if(await page.locator("#modal[open]").count())fullPage=false;
    await page.screenshot({path:path.join(folder,name+".png"),type:"png",fullPage});
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
    assert(overflow<=1,"Layout overflow "+name+" "+overflow);
  }
  try{
    await page.goto(base+"/?view=1&tab=data");
    await visible("接入已有资料库");
    await page.locator(".brand img").evaluate(img=>img.decode());
    assert.equal(await page.locator("#nav [aria-current]").innerText(),"Data & versions");
    assert.equal(await page.locator("#subnav [aria-current] span").innerText(),"整库下载");
    const positions=await page.evaluate(()=>{
      const rect=s=>document.querySelector(s).getBoundingClientRect();
      return {bar:rect(".masthead").height,x:rect(".data-primary-format").left,
        y:rect(".data-primary-format").top,alt:rect(".data-alternate-formats").top};
    });
    assert(Math.abs(positions.bar-90)<2&&Math.abs(positions.x-120)<12);
    assert(Math.abs(positions.y-307)<4&&positions.y===positions.alt);
    assert.equal(await page.locator(".data-alternate-action button:disabled").count(),2);
    assert.deepEqual(await page.locator(".data-support-list .format").allTextContents(),
      ["sqlite3","gz","zip","tsv.gz","sdf.gz","txt · gaf","多格式"]);
    await screenshot("home",false);
    await screenshot("start");
    await click("about-source","ecotox");
    await page.locator("#modal[open]").getByText("EPA ECOTOX",{exact:true}).waitFor();
    await click("close");
    for(const width of [1100,921,761,760,551,550]){
      await page.setViewportSize({width,height:840});
      const problems=await page.evaluate(()=>{
        const controls=Array.from(document.querySelectorAll(".install-actions button,.data-page-nav button,.utilities button"));
        return document.documentElement.scrollWidth>innerWidth+1||controls.some(el=>el.scrollWidth>el.clientWidth+1);
      });
      assert(!problems,"Header or library overflow at "+width);
    }
    await page.setViewportSize({width:320,height:720});
    await screenshot("start-small");
    await page.setViewportSize({width:390,height:840});
    await screenshot("start-mobile");
    await click("attach");
    await page.fill("#location",location);
    await click("connect","attach");
    await page.locator("#issue .errorbox").waitFor();
    await screenshot("error-mobile");
    await click("close");
    await page.setViewportSize({width:1440,height:960});
    await click("new");
    await page.fill("#location",location);
    await click("connect","new");
    await visible("检查已有资料");
    await screenshot("library");
    const statusX=await page.locator(".data-support-list .status").evaluateAll(nodes=>nodes.map(n=>n.getBoundingClientRect().right));
    assert.equal(new Set(statusX).size,1);
    // Stub this single API only. A browser regression check never contacts a publisher.
    let estimateCalls=0;
    await page.route(base+"/api/estimate",async route=>{
      estimateCalls++;
      assert.equal(route.request().postDataJSON().kind,"pubchem");
      await route.fulfill({json:{files:100,bytes:100*2**30,budget:115*2**30,
                               free:30*2**30,rounded:true,indexes_extra:true}});
    });
    await click("source","pubchem");
    await visible("联网估算空间");
    assert.equal(estimateCalls,0);
    await click("estimate","pubchem");
    await page.locator("#estimate .amber").waitFor();
    assert.match(await page.locator("#estimate").innerText(),/85\.0 GiB/);
    assert.equal(await page.locator("#space-free").innerText(),"30.0 GiB");
    assert.equal(estimateCalls,1);
    await screenshot("estimate");
    await click("close");
    await click("audit");
    await visible("已检查 · 有待处理项");
    await screenshot("tasks");
    const local=path.join(location,"虚构同义词.gz");
    const startImport=async()=>{
      await click("goto","library");
      await click("import");
      await page.fill("#location",local);
      await click("connect","import");
    };
    fs.writeFileSync(local,"invalid-archive");
    await startImport();
    const issue=page.locator(".task .errorbox").first();
    await issue.waitFor();
    assert((await issue.innerText()).includes("检查同义词原件格式"));
    assert((await issue.innerText()).includes("hash_mismatch"));
    await screenshot("import-error");
    const [privateReport]=await Promise.all([page.waitForEvent("download"),click("summary")]);
    const reportText=fs.readFileSync(await privateReport.path(),"utf8");
    assert(!/虚构同义词|资料库接收区|[a-z]:\\/i.test(reportText));
    assert.equal(JSON.parse(reportText).tasks[0].error,"hash_mismatch");
    fs.writeFileSync(local,gzipSync("682\tExampleName\n"));
    await click("retry");
    await page.locator(".task").first().locator(".badge.green").waitFor();
    await click("goto","library");
    await click("look","names");
    await page.fill("#term","ExampleName");
    await page.locator("#search-form button").click();
    await page.locator("td").filter({hasText:"682"}).first().waitFor();
    console.log("PASS: audit gaps, corrupt import, local stage, private diagnostics, retry and query");
    await click("goto","library");
    await page.locator('.data-alternate-action [data-act="export"]').first().waitFor();
    await click("switch");
    await click("example");
    await visible("查询示例");
    assert.equal(await page.locator(".data-alternate-action [data-act=export]").count(),0);
    assert.equal(await page.locator(".data-primary-format .location").count(),0);
    await screenshot("sample");
    await screenshot("downloads-ready",false);
    for(const fmt of ["xlsx","sql","zip","sqlite3","dictionary","schema","manifest"]){
      await click("ws-download",fmt);
      if(fmt==="sqlite3")await click("ws-sqlite","0");
      await page.locator('[data-act="ws-start-export"]').waitFor();
      if(fmt==="xlsx"){
        await screenshot("export-plan");
        assert((await page.locator("dialog").innerText()).includes("全库资料"));
      }
      await click("ws-start-export");
      await page.locator(".task").first().locator('[data-id="exports"]').waitFor();
      const receipt=await page.locator(".task").first().innerText();
      assert(receipt.includes("SHA-256")&&receipt.includes("Sample-FishToxicology-"+fmt),receipt);
      if(fmt==="xlsx")await screenshot("export-complete",false);
      await click("goto","library");await visible("查询示例");
    }
    console.log("PASS: installed full export from Downloads, ZIP, SQLite, SQL, workbook, manifest, dictionary and schema");
    await click("goto","network");
    await page.locator("#network-canvas").waitFor();
    await page.locator('#node-detail [data-act="ws-graph-node"]').first().waitFor();
    assert(await page.locator("#node-picker option").count()>8);
    await screenshot("network",false);
    await screenshot("network-full");
    const [graph]=await Promise.all([page.waitForEvent("download"),click("ws-graph-png")]);
    const png=fs.readFileSync(await graph.path());
    assert.equal(png.readUInt32BE(0),0x89504e47);
    assert(png.readUInt32BE(16)>1600&&png.length>10000);
    await click("ws-graph-node");
    await click("ws-graph-fix");
    await visible("解除固定");
    await click("ws-graph-up");
    assert.equal(await page.locator("#graph-zoom").inputValue().catch(()=>page.locator("#graph-zoom").innerText()),"125%");
    await click("ws-graph-fit");
    await page.locator(".canvas-options summary").click();
    const [layout]=await Promise.all([page.waitForEvent("download"),click("ws-graph-json")]);
    const layoutFile=await layout.path();
    assert(Object.values(JSON.parse(fs.readFileSync(layoutFile,"utf8")).points).some(p=>p[2]));
    await page.setInputFiles("#graph-upload",layoutFile);
    await click("ws-graph-expand");
    await page.locator('[data-act="ws-graph-back"]').waitFor();
    await click("ws-graph-details");
    await page.locator("dialog[open] .record-fields").waitFor();
    await click("close");
    await click("ws-graph-back");
    await click("ws-graph-atlas");
    await page.locator("#atlas-canvas").waitFor();
    await page.selectOption("#atlas-mode","all");
    await page.waitForFunction(()=>document.querySelector("#atlas-canvas").width>500);
    await click("ws-graph-up");
    await screenshot("network-atlas",false);
    await click("ws-graph-return");
    await page.locator("#network-canvas").waitFor();
    await page.setViewportSize({width:390,height:840});
    await screenshot("network-mobile");
    await page.setViewportSize({width:1440,height:960});
    await click("goto","queries");
    await click("goto","browse");
    await page.locator(".browse-table").waitFor();
    assert.equal(await page.locator(".browse-table tbody tr").count(),25);
    await click("ws-add-condition");
    await page.selectOption(".condition .key","value");
    await page.selectOption(".condition .op","ge");
    await page.fill(".condition input","20");
    await page.locator("#browse-form button[type=submit]").click();
    await page.waitForFunction(()=>document.querySelectorAll(".browse-table tbody tr").length===18);
    await click("ws-sort","value");await page.locator('th[aria-sort="ascending"]').waitFor();
    await click("ws-sort","value");await page.locator('th[aria-sort="descending"]').waitFor();
    assert((await page.locator(".browse-table tbody tr").first().innerText()).includes("37.25"));
    await screenshot("sources",false);
    await click("ws-row","0");await screenshot("record");
    await click("ws-record-graph","0");
    await page.locator("#network-canvas").waitFor();
    assert((await page.locator("#node-detail").innerText()).includes("EX-038"));
    await click("goto","queries");await click("goto","browse");
    await page.setViewportSize({width:320,height:840});await screenshot("sources-mobile");
    await page.setViewportSize({width:1440,height:960});
    await click("ws-scope");await click("ws-filtered","csv");await click("ws-start-export");
    await page.locator(".task").first().locator('[data-id="exports"]').waitFor();
    assert((await page.locator(".task").first().innerText()).includes("18 条"));
    await click("goto","library");await click("goto","settings");await click("goto","inventory");
    await page.locator(".inventory-table tbody tr").first().waitFor();
    await click("ws-file-sort","size");
    await page.locator(".inventory-table [data-id=size] svg").waitFor();
    await click("ws-file","0");
    assert(await page.locator("#file-location").inputValue());
    await page.check('input[name="files"][value="0"]');
    await screenshot("files");
    await click("ws-files-zip");await click("ws-start-export");
    await page.locator(".task").first().locator('[data-id="exports"]').waitFor();
    console.log("PASS: installed network, rendered PNG and view layout, focus and history, source sort, filtered CSV, inventory and selected ZIP");
    await click("goto","library");

    await click("look","species");
    await page.locator("#search-form").waitFor();
    await page.locator("#search-form button").click();
    await page.locator("td").filter({hasText:"Oryzias melastigma"}).waitFor();
    await screenshot("species");
    for(const fmt of ["xlsx","sql"]){
      const [download]=await Promise.all([page.waitForEvent("download"),click("export",fmt)]);
      assert(download.suggestedFilename().endsWith("."+fmt));
      assert(fs.statSync(await download.path()).size>120);
    }
    await click("goto","library");
    await page.locator('.data-alternate-action [data-act="export"]').first().waitFor();
    await screenshot("downloads");
    for(const fmt of ["xlsx","sql"]){
      const [download]=await Promise.all([page.waitForEvent("download"),click("export",fmt)]);
      assert(download.suggestedFilename().startsWith("示例-species-")&&download.suggestedFilename().endsWith("."+fmt));
      assert(fs.statSync(await download.path()).size>120);
    }
    await click("goto","queries");
    await page.locator("td").filter({hasText:"Oryzias melastigma"}).waitFor();
    await page.fill("#term","New example");
    await visible("查询内容已更改，请重新查询。");
    assert.equal(await page.locator('[data-act="export"]').count(),0);
    await click("goto","library");
    await visible("查询示例");
    assert.equal(await page.locator(".data-alternate-action [data-act=export]").count(),0);
    await click("goto","queries");
    await click("look","names");
    await page.waitForFunction(()=>document.querySelector("#kind")?.value==="names");
    assert.equal(await page.locator("#results td").count(),0);
    await page.selectOption("#kind","species");
    await page.selectOption("#kind","names");
    await page.fill("#term","Norfloxacin");
    await page.locator("#search-form button").click();
    await page.locator("td").filter({hasText:"4539"}).first().waitFor();
    const [csv]=await Promise.all([page.waitForEvent("download"),click("export","csv")]);
    assert(fs.readFileSync(await csv.path(),"utf8").includes("4539"));
    await screenshot("names");
    await page.setViewportSize({width:390,height:840});
    // Compact table padding should keep both sample spellings intact.
    for(const width of [320,390]){
      await page.setViewportSize({width,height:840});
      const table=await page.locator(".tablewrap").evaluate(el=>{
        const cells=[...el.querySelectorAll("td:nth-child(2),td:nth-child(3)")];
        return {fits:el.scrollWidth<=el.clientWidth+1,unbroken:cells.length===4&&cells.every(cell=>{
          const text=document.createRange();
          text.selectNodeContents(cell);
          return text.getClientRects().length===1;
        })};
      });
      assert(table.fits&&table.unbroken,"Synonym table wrap at "+width+" "+JSON.stringify(table));
    }
    await screenshot("names-mobile");
    await click("accept");
    await visible("查询与导出回读通过");
    await screenshot("acceptance-mobile");
    await click("close");
    await click("goto","library");
    await click("goto","coverage");
    await visible("资料来源");
    await page.setViewportSize({width:1440,height:960});
    await screenshot("coverage");
    await page.setViewportSize({width:390,height:840});
    await screenshot("coverage-mobile");
    await click("goto","versions");
    await visible("数据版本");
    await page.locator('[data-act="verify"]').first().waitFor();
    await screenshot("versions-mobile");
    await page.setViewportSize({width:1280,height:840});
    await screenshot("versions");
    await click("goto","settings");
    await page.selectOption("#connections","2");
    await visible("下载上限已更新。");
    await page.locator("#toast").waitFor({state:"hidden"});
    await screenshot("settings");
    const [report]=await Promise.all([page.waitForEvent("download"),click("summary")]);
    const body=fs.readFileSync(await report.path(),"utf8");
    assert.equal(JSON.parse(body).example,true);
    assert(!/资料库接收区|Norfloxacin|Oryzias|[a-z]:\\/i.test(body));
    await click("goto","library");
    await visible("查询示例");
    await click("help");
    await visible("已有资料怎么接入？");
    await screenshot("guide");
    await click("close");
    await click("exit");
    await visible("退出软件");
    await page.locator('#modal [data-act="confirm-exit"]').waitFor();
    await click("close");
    console.log("PASS: original header and download layout, aligned components, stale and cross-library exports cleared, space estimate and navigation");
    assert.deepEqual(errors,[]);
    // Only the first deliberate attempt to attach a non-library should fail.
    assert.deepEqual(failures,[["/api/connect",409]]);
    console.log("PASS: installed Chrome UI on loopback, mobile and desktop layouts, query, exports, diagnostics");
  }catch(e){
    await screenshot("failure");
    console.log((await page.locator("body").innerText()).slice(-1700));
    throw e;
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1});
