async page=>{
  page.setDefaultTimeout(5000);
  let requests=0;
  page.on('request',r=>{if(r.url().endsWith('/changes'))requests++});
  await page.reload();
  await page.evaluate(async()=>{
    const {edits}=await import(performance.getEntriesByType('resource').find(r=>new URL(r.name).pathname.endsWith('/reading.js')).name);
    const blocks=text=>rbReader.blocks(text,false);
    const original=['开头','<details><summary>展开</summary>\n旧段落\n</details>',
      '|列|\n|---|\n|原|','~~~\n原代码\n~~~','[链接](https://example.org/a)','末尾'].join('\n\n');
    const changed=original.replaceAll('旧','新').replaceAll('原','改').replace('/a','/b');
    const delta=edits(blocks(original),blocks(changed));
    if(delta.length!==1||delta[0].old.length!==4)throw Error(JSON.stringify(delta));
    const long=Array(15000).fill('重复');
    if(edits(long,['插入',...long])[0].next.length!==1||edits(['甲','乙'],['乙'])[0].next.length)
      throw Error('long prefix or deletion');
  });
  await page.getByText('下一处').waitFor();
  const body=page.locator('#E001-body');
  if(requests!==1||await body.locator('[data-read-change]').allTextContents().then(a=>a.join('').includes('重复')))
    throw Error('wrong alignment');
  await body.locator('p[data-read-change]').filter({hasText:'修订中文'}).waitFor();
  await body.locator('li[data-read-change]').waitFor();
  await page.getByText('下一处').click();
  await page.keyboard.press('Enter');
  await page.getByText('原始中文',{exact:true}).waitFor();
  await page.keyboard.press('Escape');
  await page.getByText('隐藏高亮').click();
  if(await body.locator('.read-tag:visible').count())throw Error('hidden');
  await page.getByText('显示高亮').click();
  await body.locator('[data-label*="c.html"]').waitFor();
  await body.locator('[data-label*="c.html"]').click();
  const download=page.waitForEvent('download');
  await page.getByText('下载第 2 版原件').click();
  await (await download).saveAs('old.html');
  await page.keyboard.press('Escape');
  if(await body.locator('audio,iframe').count())throw Error('autoplay');
  for(const label of ['隐藏高亮','显示高亮']){
    await body.evaluate(el=>{
      const [a,,b]=el.querySelectorAll('p');
      const range=document.createRange();
      range.setStart(a.firstChild,0);range.setEnd(b.firstChild,2);
      getSelection().removeAllRanges();getSelection().addRange(range);
    });
    await page.locator('.question-float').click();
    const panel=page.locator('dialog[open]');
    if(!(await panel.innerText()).includes('重复修订中文重复'))throw Error(await panel.innerText());
    await panel.getByText('取消',{exact:true}).click();
    await page.getByText(label).click();
  }
  await page.setViewportSize({width:390,height:810});
  await page.getByText('上一处').click();
  await page.setViewportSize({width:1200,height:800});
  await page.locator('#query').fill('新运行');
  await page.getByText('仅看未阅 2').click();
  if(await page.getByText('全部标为已阅').count()||await page.locator('#list .hit[data-record="E001/R1"]').count()!==1)
    throw Error('search scope');
  await page.getByText('仅看未阅 2').click();
  await page.locator('#query').fill('');
  let release,started;
  const gate=new Promise(resolve=>release=resolve);
  const pending=new Promise(resolve=>started=resolve);
  await page.route('**/api/owner/experiments/changes',async route=>{
    const response=await route.fetch();
    started();
    await gate;
    await route.fulfill({response});
  },{times:1});
  await page.locator('#timeline').click();
  await pending;
  await page.locator('#list tr[data-record="E002"] a').click();
  await page.locator('#E002-body').waitFor();
  const finished=page.waitForResponse(r=>r.url().endsWith('/changes'));
  release();
  await finished;
  if(await page.locator('.read-tag').count())throw Error('late markers');
  await page.locator('#list tr[data-record="E001"] a').click();
  await page.getByText('下一处').waitFor();
}