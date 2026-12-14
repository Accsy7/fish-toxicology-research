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
  const ctx=await browser.newContext({viewport:{width:1400,height:900},locale:"zh-CN",acceptDownloads:true});
  const page=await ctx.newPage(),errors=[];
  page.setDefaultTimeout(18000);
  page.on("pageerror",e=>{errors.push(e.message);console.error(e.message)});
  const failures=[];
  page.on("response",r=>{if(r.status()>=400)failures.push([new URL(r.url()).pathname,r.status()])});
  page.on("request",req=>{if(!req.url().startsWith(base+"/")&&!req.url().startsWith("blob:"))errors.push("Unexpected request")});
  const click=(a,id)=>page.locator('[data-act="'+a+'"]'+(id==null?"":'[data-id="'+id+'"]')).first().click();
  const visible=text=>page.getByText(text,{exact:true}).first().waitFor({state:"visible"});
  async function screenshot(name){
    await page.screenshot({path:path.join(folder,name+".jpg"),type:"jpeg",quality:85,fullPage:true});
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
    assert(overflow<=1,"Layout overflow "+name+" "+overflow);
  }
  try{
    await page.goto(base+"/?view=1&tab=data");
    await visible("从一份资料库开始");
    await screenshot("start");
    await page.setViewportSize({width:390,height:840});
    await screenshot("start-mobile");
    await click("attach");
    await page.fill("#location",location);
    await click("connect","attach");
    await page.locator("#issue .errorbox").waitFor();
    await screenshot("error-mobile");
    await click("close");
    await page.setViewportSize({width:1400,height:900});
    await click("new");
    await page.fill("#location",location);
    await click("connect","new");
    await visible("当前资料库");
    await screenshot("library");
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
    await click("switch");
    await click("example");
    await visible("查询示例");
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
    await page.selectOption("#kind","names");
    await page.fill("#term","Norfloxacin");
    await page.locator("#search-form button").click();
    await page.locator("td").filter({hasText:"4539"}).first().waitFor();
    const [csv]=await Promise.all([page.waitForEvent("download"),click("export","csv")]);
    assert(fs.readFileSync(await csv.path(),"utf8").includes("4539"));
    await page.setViewportSize({width:390,height:840});
    await screenshot("names-mobile");
    await click("accept");
    await visible("查询与导出回读通过");
    await screenshot("acceptance-mobile");
    await click("close");
    await click("goto","versions");
    await visible("数据版本");
    await page.locator('[data-act="verify"]').first().waitFor();
    await screenshot("versions-mobile");
    await page.setViewportSize({width:1280,height:840});
    await click("goto","settings");
    await page.selectOption("#connections","2");
    await visible("下载上限已更新。");
    await screenshot("settings");
    const [report]=await Promise.all([page.waitForEvent("download"),click("summary")]);
    const body=fs.readFileSync(await report.path(),"utf8");
    assert.equal(JSON.parse(body).example,true);
    assert(!/资料库接收区|Norfloxacin|Oryzias|[a-z]:\\/i.test(body));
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
