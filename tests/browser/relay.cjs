// From the repository root with local Playwright and Chromium already installed.
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const {createInterface} = require("node:readline");
const {resolve} = require("node:path");
const fs = require("node:fs");
const output = process.argv[2];
const widths = [375,390,430,768,1280,1440];
const origin = "https://testserver";
const service = spawn(".venv/bin/python", ["tests/browser/fixture.py"], {
  env: {...process.env, PYTHONPATH: "src:tests"}, stdio: ["pipe","pipe","inherit"]
});
const lines = createInterface({input:service.stdout})[Symbol.asyncIterator]();
async function ask(input) {
  if (input) service.stdin.write(JSON.stringify(input)+"\n");
  const line = await lines.next();
  assert(!line.done, "TestClient closed");
  return JSON.parse(line.value);
}
async function verify(browser) {
  const password = await ask();
  const page = await browser.newPage({viewport:{width:1440,height:1100},colorScheme:"light",reducedMotion:"reduce"});
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("requestfailed",r=>errors.push(r.url()));

  page.on("pageerror", error => errors.push(error.message));
  page.on("console", msg => { if(msg.text().includes("Content Security Policy")) errors.push(msg.text()); });
  await page.route("**/*", async route => {
    const r = route.request(), url = new URL(r.url());
    if (url.origin !== origin) return route.abort();
    const response = await ask({method:r.method(), url:url.pathname+url.search,
      content:r.postData(),headers:{accept:r.headers()["accept"] || (r.isNavigationRequest()?"text/html":"*/*"),"content-type":r.headers()["content-type"] || ""}});
    if (response.status === 303) {
      const path = response.headers.location;
      assert(path.startsWith("/") && !path.startsWith("//"));
      // A browser-handled redirect would bypass the request interception.
      return route.fulfill({contentType:"text/html",
        body:'<meta http-equiv="refresh" content="0;url='+encodeURI(path)+'">'});
    }
    await route.fulfill(response);
  });
  const go = async path => {
    const res = await page.goto(origin+path);
    assert.equal(res.status(),200,path);
    await page.locator("h1").first().waitFor();
  };
  const shot = async name => {
    if (!output) return;
    fs.mkdirSync(output,{recursive:true});
    await page.screenshot({path:resolve(output,name+".png"),fullPage:true});
  };
  const fit = async (name,width) => {
    await page.setViewportSize({width,height:1000});
    const overflow = await page.evaluate(() => {
      if (document.documentElement.scrollWidth <= innerWidth) return [];
      return [...document.querySelectorAll("body *")].filter(e=>e.getBoundingClientRect().right>innerWidth+1)
        .slice(0,4).map(e=>e.tagName+"."+e.className);
    });
    if (overflow.length) errors.push({name,width,overflow});
  };
  await go("/login");
  await page.fill("[name=password]","invalid");
  await page.click(".login button");
  await page.locator("[role=alert]").waitFor();
  await page.fill("[name=password]",password);
  await page.click(".login button");
  await page.locator(".stats").waitFor();
  await shot("empty");
  for(const path of ["/devices","/notifications","/rules","/tools","/targets","/deliveries","/retention"]) {
    await go(path);
    await fit(path,375);
  }
  await ask("seed");
  const reference = await browser.newPage({reducedMotion:"reduce"});
  await reference.route(/^https?:/,route=>route.abort());
  const measure = p => p.evaluate(()=>["header",".word","h1",".stat",".chart",".platforms",".sectionhead",".record:not(.caption)"].map(sel=>{
    const e=document.querySelector(sel), b=e.getBoundingClientRect(), s=getComputedStyle(e);
    return [sel,...[b.x,b.y,b.width,b.height].map(Math.round),s.fontSize,s.color,s.backgroundColor];
  }));
  await reference.goto("file://"+resolve("docs/m4/design/original/relay.html"));
  await reference.click("[data-live]");
  await go("/");
  for (const width of widths) {
    await fit("/",width);
    await reference.setViewportSize({width,height:1000});
    await page.locator("#probe").waitFor({state:"attached"});
    const [ref,actual]=await Promise.all([measure(reference),measure(page)]);
    const diff=actual.map((v,i)=>v.filter((val,j)=>j && val!==ref[i][j]).length?[ref[i],v]:null).filter(Boolean);
    console.log(width, "differences",JSON.stringify(diff.map(([a,b])=>[a[0],...b.slice(1).map((x,i)=>x===a[i+1]?0:typeof x==="number"?x-a[i+1]:x)])));
    assert.deepEqual(diff,[], "dashboard geometry and colors at "+width);
    await page.waitForFunction(()=>{
      const tip=document.querySelector(".tip").getBoundingClientRect();
      return tip.top >= document.querySelector(".rate").getBoundingClientRect().bottom;
    });
    if ([390,1440].includes(width)) await shot("dashboard-"+width);
  }
  await reference.close();
  await page.emulateMedia({colorScheme:"dark"});
  await shot("dashboard-dark");
  await page.emulateMedia({colorScheme:"light"});
  await page.click('a[href="/?period=7d"]');
  await page.waitForSelector('input[type=range][max="6"]');
  await page.focus("input[type=range]");
  await page.keyboard.press("Home");
  assert.equal(await page.inputValue("input[type=range]"),"0");
  await page.click(".settings");
  await page.keyboard.press("Escape");
  assert(await page.locator(".settings").evaluate(e => e===document.activeElement && !e.parentElement.open));
  for(const path of ["/devices","/notifications","/notifications/1","/rules","/rules/1/edit","/rules/1/versions","/rules/1/past?revision=1","/tools?edit=1","/targets?edit=1","/deliveries","/retention","/rules?applied=1&revision=1"]) {
    await go(path);
    for (const width of widths) {
      await fit(path,width);
      if (path.includes("applied")) {
        assert(await page.locator("dialog").evaluate(e=>e.matches(":modal") && e.contains(document.activeElement) && e.scrollWidth<=e.clientWidth+1));
      }
      if ([390,1440].includes(width) && ["/rules","/rules/1/edit"].includes(path))
        await shot((path==="/rules"?"rules-":"editor-")+width);
    }
  }
  await page.keyboard.press("Escape");
  await page.locator("dialog").waitFor({state:"hidden"});
  await go("/devices");
  await page.click('a[href="/devices/1/receipts"]');
  await page.getByText("전체 601건").waitFor();
  for (const width of widths) await fit("receipts",width);
  await page.click('.segment a[href="?errors=1"]');
  await page.getByText(/입력 항목 오류/).waitFor();
  assert.equal(await page.locator(".entry").count(),1);
  await fit("receipt errors",390);
  await shot("receipt-errors-390");
  await page.click('.segment a[href="?errors=0"]');
  await page.getByText("다음 →").click();
  await page.getByText("2쪽",{exact:true}).waitFor();
  await page.locator(".entry a").first().click();
  await page.getByText("수신 로그",{exact:true}).click();
  await page.getByText("전체 601건").waitFor();
  await fit("forms",390);
  await go("/devices");
  await page.fill("[name=name]","시험용 기기");
  await page.click("form.filters button");
  await page.getByText("기기 인증키",{exact:true}).waitFor();
  await fit("issued",375);
  await go("/devices");
  await page.locator(".entry summary").first().click();
  await page.locator(".entry .danger").first().click();
  await page.getByText(/폐기됨/).waitFor();
  await go("/rules/1/edit");
  await page.selectOption("[name=recent_id]","600");
  await page.click("button[formaction]");
  await page.getByText("12345",{exact:true}).waitFor();
  await page.click("button[name=review]");
  await page.getByText("연결 영향",{exact:true}).waitFor();
  for (const width of widths) await fit("review",width);
  await page.getByText("변경 취소").click();
  await page.locator(".rule-grid").first().waitFor();
  await go("/rules/1/past?revision=1");
  await page.locator("[name=selected]").first().check();
  await page.getByText("결과 비교").click();
  await page.getByText("선택한 원본 재처리").waitFor();
  for (const width of widths) await fit("compare",width);
  await page.click("form[action$='/past/run'] button");
  await page.getByText("상태 새로고침").waitFor();
  await fit("batch",375);
  await go("/tools?edit=1");
  await page.fill("[name=fields]","missing");
  await page.click("#editor button");
  await page.locator("[role=alert]").waitFor();
  await fit("validation",375);
  await go("/targets?edit=1");
  await page.click("button[name=preview]");
  await page.getByText("가상 요청 · 저장 및 발송 없음").waitFor();
  await fit("target-preview",375);
  await go("/retention");
  await page.fill("[name=capacity]","1");
  await page.click(".filters button");
  await page.getByText(/되돌릴 수 없습니다/).waitFor();
  await fit("retention-confirm",375);
  await page.getByText("취소",{exact:true}).click();
  await page.getByText("보관 한도 변경",{exact:true}).waitFor();
  await page.click(".settings");
  await page.click("form[action='/logout'] button");
  await page.waitForURL(origin+"/login");
  assert.deepEqual(errors,[]);
  console.log("PASS — six widths, empty states, authentication, keyboard and modal checks");
}
(async()=>{
  const browser = await chromium.launch({args:["--disable-background-networking","--host-resolver-rules=MAP * ~NOTFOUND"]});
  try {await verify(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>service.stdin.end());
