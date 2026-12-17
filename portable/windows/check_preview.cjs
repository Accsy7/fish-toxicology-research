// Exercise the shipped, self-contained gallery from the exact preview folder.
const {chromium}=require("playwright-core");
const fs=require("node:fs"),path=require("node:path"),{pathToFileURL}=require("node:url");
const assert=require("node:assert/strict");
const [, ,folder,output]=process.argv;
if(process.env.RUNNER_ENVIRONMENT!=="github-hosted"||process.env.FISH_ISOLATED_LIBRARY_QA!=="1")
  throw Error("Requires the disposable GitHub-hosted job");
const executablePath=[process.env.PROGRAMFILES,process.env["ProgramFiles(x86)"]]
  .map(d=>path.join(d,"Google","Chrome","Application","chrome.exe")).find(f=>fs.existsSync(f));
async function run(){
  const images=fs.readdirSync(folder).filter(name=>name.endsWith(".png")).sort();
  assert.equal(images.length,15);
  const browser=await chromium.launch({executablePath,headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:900},locale:"zh-CN",offline:true});
    page.setDefaultTimeout(7000);
    const errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    page.on("request",q=>{if(!q.url().startsWith("file:")&&!q.url().startsWith("data:"))errors.push("unexpected request")});
    await page.goto(pathToFileURL(path.join(folder,"index.html")).href);
    async function check(key){
      await page.waitForFunction(k=>{
        const img=document.querySelector("#preview");
        return img.getAttribute("src")===k+".png"&&img.complete&&img.naturalWidth>0&&img.currentSrc.endsWith("/"+k+".png");
      },key);
      assert.equal(await page.locator("#raw").getAttribute("href"),key+".png");
      assert.equal(await page.locator("nav a[aria-current]").getAttribute("href"),"#"+key);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1&&document.querySelector("header img").naturalWidth>0));
    }
    const tabs=page.locator("nav a");
    const keys=await tabs.evaluateAll(all=>all.map(a=>a.hash.slice(1)));
    assert.deepEqual(keys.map(k=>k+".png").sort(),images);
    for(const [index,key] of keys.entries()){
      await tabs.nth(index).click();
      await check(key);
      if(key==="network-common")await page.screenshot({path:path.join(output,"wide.png"),fullPage:true});
    }
    assert(await page.locator("#next").isDisabled());
    await page.keyboard.press("Home");await check("home");
    await page.keyboard.press("ArrowRight");await check(keys[1]);
    await page.locator("#prev").click();await check("home");
    assert(await page.locator("#prev").isDisabled());
    await page.setViewportSize({width:360,height:800});
    await page.selectOption("#scope","catalog-mobile");await check("catalog-mobile");
    await page.screenshot({path:path.join(output,"narrow.png"),fullPage:true});
    await page.locator("#next").click();await check("network");
    await page.selectOption("#scope","handoff-check-narrow");await check("handoff-check-narrow");
    await page.locator("#prev").click();await check("handoff-check");
    assert.deepEqual(errors,[]);
    console.log("PASS: offline gallery, all 15 pictures, keyboard, narrow window, no network");
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
