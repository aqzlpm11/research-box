async page=>{
  page.setDefaultTimeout(7000);
  const check=(ok,msg)=>{if(!ok)throw Error(msg)};
  await page.addInitScript(()=>{
    const play=HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play=function(){this.muted=true;return play.call(this)};
  });
  const requests=[];
  page.on('request',r=>{if(/api\/(file|attachment)\?/.test(r.url()))requests.push(r.url())});
  await page.reload();
  const report=page.locator('[data-item="1"]').first();
  const summary=report.locator('summary').first();
  await summary.click();
  const a=report.locator('.sound').first(),b=report.locator('.sound').last();
  const click=host=>host.locator('button').click();
  const playing=async host=>{
    const audio=host.locator('audio');
    await audio.waitFor();
    await page.waitForFunction(el=>el.currentTime>0.1&&!el.paused,await audio.elementHandle());
    return audio;
  };
  await b.scrollIntoViewIfNeeded();
  await page.waitForTimeout(300);
  check(!requests.length,'eager load');
  await a.hover();await a.locator('..').locator('.question-icon').click();
  const dialog=page.locator('dialog[open]').last();
  await dialog.locator('textarea').fill('核对频率');await dialog.getByText('保存评论').click();
  await dialog.waitFor({state:'hidden'});
  await click(a);
  const first=await playing(a);
  check(requests.length===1&&await first.evaluate(el=>el.duration===4),'first load');
  await first.evaluate(el=>el.pause());
  await first.scrollIntoViewIfNeeded();
  const rect=await first.boundingBox();
  const y=rect.y+rect.height/2;
  await page.mouse.move(rect.x+rect.width*.46,y);
  await page.mouse.down();
  await page.mouse.move(rect.x+rect.width*.64,y,{steps:8});
  await page.mouse.up();
  check(await first.evaluate(el=>el.paused&&el.currentTime>1),'native seek '+await first.evaluate(el=>el.currentTime));
  await first.evaluate(el=>el.currentTime=2);
  await first.evaluate(el=>el.play());
  await page.waitForFunction(el=>el.currentTime>2.1,await first.elementHandle());
  await click(b);await playing(b);
  check(await first.evaluate(el=>el.paused&&el.currentTime>2),'switch');
  const attachments=page.locator('.sound:not([data-path])');
  check(await page.getByText(/仅位置/).count(),'location');
  for(const host of await attachments.all()){
    await click(host);await playing(host);
    check(await page.evaluate(()=>Array.from(document.querySelectorAll('audio')).filter(el=>!el.paused).length===1),'multiple');
  }
  const attachment=page.waitForEvent('download');
  await attachments.first().getByText('下载原件').click();
  await (await attachment).saveAs('attachment.wav');
  const event=page.waitForEvent('download');
  await a.getByText('下载原件').click();
  await (await event).saveAs('saved.wav');
  await first.evaluate(el=>el.play());
  await summary.click();
  await first.waitFor({state:'detached'});
  await summary.click();
  await page.route('**/api/file?*440.wav*',async route=>{
    await page.waitForTimeout(800);await route.continue().catch(()=>{});
  });
  await click(a);await click(b);await playing(b);
  await page.waitForTimeout(900);
  check(!await a.locator('audio').count(),'late audio');
  await page.setViewportSize({width:390,height:844});
  check(await b.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'overflow');
  await page.unrouteAll();
  await page.route('**/api/file?*',route=>route.fulfill({status:404}));
  await click(a);await a.getByText(/缺失或损坏/).waitFor();
  await page.unrouteAll();
  await page.route('**/api/file?*',route=>route.fulfill({contentType:'application/octet-stream',body:'unsupported'}));
  await click(a);await a.getByText(/无法播放/).waitFor();
  await page.evaluate(()=>location.hash='inbox');
  await page.waitForFunction(()=>!document.querySelector('audio'));
}
