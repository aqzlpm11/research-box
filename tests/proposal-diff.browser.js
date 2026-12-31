const check=(ok,why)=>{if(!ok)throw Error(why)};
const panel=page.locator('.rule-proposals');
const sections=panel.locator('section');
const toggle=panel.getByRole('switch',{name:'显示差异'});
const btn=name=>panel.getByRole('button',{name});
const open=async()=>{
  await page.locator('#rule-badge').click();
  await btn(/RP001/).click();
  await toggle.waitFor();
};
await open();
const first=sections.first();
const previews=sections.locator(':scope > .rule-preview');
const read=async el=>el.evaluate(p=>{
  function without(selector){
    const copy=p.cloneNode(true);
    copy.querySelectorAll(selector+',small').forEach(n=>n.remove());
    return copy.textContent;
  }
  return [without('ins'),without('del')];
});
for(const [i,pair] of pairs.entries()){
  const preview=previews.nth(i);
  check(JSON.stringify(await read(preview))===JSON.stringify(pair),'reconstruct '+i);
}
check(await previews.first().locator('del').textContent()==='3','old digit');
check(await previews.first().locator('ins').textContent()==='1','new digit');
check(!await previews.nth(1).locator('ins').count(),'pure deletion');
check(!await previews.nth(2).locator('del').count(),'pure insertion');
check((await previews.nth(3).locator('ins').allTextContents()).includes('10.8%'),'full percentage');
check((await previews.nth(3).locator('del').allTextContents()).includes('👩‍🔬'),'emoji');
check(await previews.nth(4).locator('small').count()===2,'long fallback');
check(!await panel.locator('img').count(),'literal HTML');
check(await previews.last().locator('del').textContent()==='旧','one character');
await first.getByText('当前另有规则').waitFor();
for(const [i,reason] of ['原规则已更改','规则已停用','规则不存在或已删除'].entries()){
  const row=sections.nth(i);
  await row.getByText(reason,{exact:true}).waitFor();
  check(await row.locator('input').isDisabled(),'blocked '+i);
}
const copied=await previews.first().evaluate(el=>{
  const selection=getSelection();
  selection.selectAllChildren(el);
  const clipboardData=new DataTransfer();
  el.dispatchEvent(new ClipboardEvent('copy',{clipboardData,bubbles:true,cancelable:true}));
  selection.removeAllRanges();
  return clipboardData.getData('text/plain');
});
check(copied===pairs[0][1],'copy clean result');
const calls=[];
page.on('request',req=>{if(req.url().includes('/api/')&&!req.postData()?.includes('count_only'))calls.push(req.url())});
await btn('全选可用项').click();
await btn('批准并保存 4 条').waitFor();
await sections.last().getByText('修改文字').click();
const draft=sections.last().locator('textarea');
await draft.fill('草稿\n  文字');
await draft.evaluate(el=>{
  el.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));
  el.value+='甲';
  el.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true}));
  el.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true}));
});
check((await read(previews.last()))[1]==='草稿\n  文字甲','composition');
await toggle.click();
check(!await previews.locator('ins,del').count()&&!await panel.locator('.rule-key').isVisible(),'result mode');
check(await previews.nth(1).textContent()===pairs[1][1],'deletion hidden');
await toggle.click();
check(!calls.length,'unexpected calls '+calls.join());
await page.setViewportSize({width:360,height:800});
check(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1),'narrow overflow');
await page.setViewportSize({width:1200,height:850});
await btn('待审提案').click();
let release,started;
const barrier=new Promise(resolve=>release=resolve);
const pending=new Promise(resolve=>started=resolve);
const proposalRead='**/api/owner/autocheck/proposals/read';
await page.route(proposalRead,async route=>{
  if(route.request().postDataJSON().id!=='RP001')return route.continue();
  const response=await route.fetch();
  started();await barrier;await route.fulfill({response});
});
await btn(/RP001/).click();
await pending;
await btn('待审提案').click();
await btn(/RP002/).click();
await panel.getByText('另外一条',{exact:true}).first().waitFor();
release();
await page.unrouteAll({behavior:'wait'});
check(await previews.first().textContent()==='另外一条'&&await toggle.isChecked(),'stale result');
await page.addInitScript(()=>Object.defineProperty(Intl,'Segmenter',{value:undefined}));
await page.reload();
await open();
check(await previews.first().locator('small').count()===2,'no Segmenter');
check(JSON.stringify(await read(previews.first()))===JSON.stringify(pairs[0]),'fallback values');
await btn('待审提案').click();
await page.route(proposalRead,async route=>{
  const response=await route.fetch();
  const json=await response.json();
  if(json.changes)delete json.changes[0].original;
  await route.fulfill({response,json});
});
await btn(/RP001/).click();
await first.getByText(/缺少提交时原文/).waitFor();
check(!await previews.first().locator('del,ins').count()&&await previews.first().textContent()===pairs[0][1],'unknown original');
