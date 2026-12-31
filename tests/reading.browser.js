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
  if(requests!==1||await body.locator('[data-read-change]').allTextContents().then(a=>a.includes('重复')))
    throw Error('wrong alignment');
  await body.locator('p[data-read-change]').filter({hasText:'修订中文'}).waitFor();
  await body.locator('li[data-read-change]').waitFor();
  const metric=body.locator('p').filter({hasText:'其余配置保持不变'});
  const sentence=body.locator('p').filter({hasText:'重复验证'});
  const detailed=page.getByRole('button',{name:'详细 Diff',exact:true});
  if((await metric.locator('strong .read-ins').allTextContents()).join()!=='10.2%' ||
     (await body.locator('td .read-ins').allTextContents()).join()!=='85,34,12' ||
     await body.getByText('只改链接').locator('.read-ins,.read-del').count() ||
     (await sentence.locator('.read-ins').allTextContents()).join()!=='12,少量,二' ||
     (await sentence.locator('a').textContent())!=='第二版' ||
     (await body.locator('pre .read-ins').allTextContents()).join()!=='1.8,34,12' ||
     await body.locator('.read-del:visible').count() ||
     await metric.evaluate(p=>getComputedStyle(p).backgroundColor!=='rgba(0, 0, 0, 0)'))
    throw Error('simple view highlighted unchanged text');
  await detailed.click();
  const oldCells=await body.locator('td .read-del').evaluateAll(a=>a.map(el=>el.dataset.old));
  if(oldCells.join()!=='82,12,34')throw Error('values crossed cells '+oldCells);
  await body.getByText('补充证据').click();
  await body.locator('pre .read-del[data-old="1.5"]').waitFor();
  for(const old of ['10.8%','仅','82','这一段将被移除。']){
    const deleted=body.locator('.read-del[data-old="'+old+'"]');
    if(!await deleted.isVisible()||!await deleted.evaluate(el=>getComputedStyle(el).textDecorationLine.includes('line-through')))
      throw Error('missing deletion '+old);
  }
  if(await metric.textContent()!=='验证集 WER 从 12.3% 降到 10.2%，其余配置保持不变。')
    throw Error('old text in current document');
  await metric.evaluate(p=>{
    const range=document.createRange();range.selectNodeContents(p);
    getSelection().removeAllRanges();getSelection().addRange(range);
    if(getSelection().toString()!==p.textContent)throw Error('selection includes old text');
  });
  await page.locator('.question-float').click();
  const quote=await page.locator('dialog[open]').innerText();
  if(!quote.includes('从 12.3% 降到 10.2%')||quote.includes('10.8%'))throw Error(quote);
  await page.locator('dialog[open] textarea').fill('核对当前指标');
  await page.getByText('保存评论',{exact:true}).click();
  const marker=page.locator('.question-mark');
  await marker.waitFor();
  async function checkComment(){
    await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
    const distance=await metric.evaluate(p=>{
      const range=new Range();
      range.selectNodeContents(p);
      const last=[...range.getClientRects()].at(-1);
      const mark=document.querySelector('.question-mark')?.getBoundingClientRect();
      return mark?Math.abs(mark.left-last.right-3)+Math.abs(mark.top-last.top+9):Infinity;
    });
    if(distance>5)throw Error('comment moved away from quote '+distance);
  }
  await checkComment();
  await page.getByText('隐藏高亮').click();
  await checkComment();
  if(await body.locator('.read-del:visible').count()||
     await metric.locator('.read-ins').evaluate(el=>getComputedStyle(el).backgroundColor!=='rgba(0, 0, 0, 0)'))
    throw Error('diff still visible');
  await page.getByText('显示高亮').click();
  await checkComment();
  await body.locator('pre .read-del[data-old="1.5"]').waitFor();
  await page.getByRole('button',{name:'简易显示',exact:true}).click();
  if(await body.locator('.read-del:visible').count()||requests!==1)throw Error('mode switch');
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
