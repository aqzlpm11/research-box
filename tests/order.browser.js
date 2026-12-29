async page=>{
  page.setDefaultTimeout(6000);
  const select=page.locator('#order');
  const list=page.locator('#list [data-record]');
  const ids=()=>list.evaluateAll(els=>els.map(el=>el.dataset.record).join(' '));
  const expect=async(expected)=>{
    await page.waitForFunction(s=>Array.from(document.querySelectorAll('#list [data-record]'),el=>el.dataset.record).join(' ')===s,expected,{timeout:3000})
      .catch(async()=>{throw Error(expected+' got '+await ids())});
  };
  const sort=async(value,expected)=>{await select.selectOption(value);await expect(expected)};
  const asc='E002 E010 E999 E1000',desc='E1000 E999 E010 E002',recent='E999 E002 E1000 E010';
  await expect(recent);
  const url=page.url();
  await sort('id-asc',asc);
  await sort('id-desc',desc);
  if(page.url()!==url||!(await page.locator('#detail').textContent()).includes('排序 E010'))throw Error('selection');
  await sort('date','E002 E1000 E999 E010');
  await sort('recent',recent);
  if(!await page.locator('#list .pin').count()) {
    if(await page.locator('#trash-link').isVisible())throw Error('missing pin');
    return;
  }
  const pin=async key=>{
    const button=page.locator('#list [data-pin='+key+']');
    await button.hover();await button.click();
  };
  await sort('id-asc',asc);
  await pin('E010');await expect('E010 E002 E999 E1000');
  await pin('E999');await expect('E010 E999 E002 E1000');
  await sort('id-desc','E999 E010 E1000 E002');
  await pin('E010');await expect('E999 E1000 E010 E002');
  await pin('E999');await expect(desc);
  await page.locator('#query').fill('排序');
  await expect(recent);
  await sort('id-asc',recent);
  await page.locator('#query').fill('');await expect(asc);
  await page.locator('[data-tab=A]').click();
  await page.locator('#order').waitFor({state:'hidden'});
  await page.locator('[data-tab=E]').click();await expect(asc);
  await page.locator('#trash-link').click();
  await expect('E011 E012 E002/R1 E010/R1');
  await sort('id-desc','E012 E011 E002/R1 E010/R1');
}
