async page=>{
  page.setDefaultTimeout(7000);
  await page.reload();
  const button=name=>page.getByRole('button',{name,exact:true}).first();
  const open=async()=>{
    await button('Research Box 设置').click();
    await button('AutoCheck 记录').click();
  };
  await open();
  const rows=page.locator('.review-log>details');
  await rows.first().waitFor();
  if(await rows.count()!==100)throw Error('batch');
  const colors=new Set();
  async function check(index,label,state,text) {
    const row=rows.nth(index);
    const summary=row.locator('summary').first();
    const badge=summary.locator('.review-badge');
    if(!(await badge.innerText()).includes(label)||!(await summary.innerText()).includes(state))throw Error(await summary.innerText());
    colors.add(await badge.evaluate(el=>getComputedStyle(el).backgroundColor));
    await summary.click();
    await row.locator('div .review-badge').filter({hasText:label}).waitFor();
    if(!(await row.innerText()).includes(text))throw Error(await row.innerText());
    await summary.click();
  }
  await check(0,'故障放行','已写入','429');
  await check(1,'拒绝后强行写入','已写入','已限定抽样范围');

  await check(2,'检查失败','未写入','old-99');
  await button('显示更多').click();
  await rows.nth(102).waitFor();
  if(await rows.count()!==103)throw Error('more');
  await check(102,'通过','已写入','580');
  if(colors.size!==4)throw Error('badge colors');
  await button('AutoCheck 规则').click();
  const draft=page.getByLabel('AC03 · 规则内容');
  await draft.fill('未保存的文字');
  await page.locator('.settings-pane:visible select[aria-label="统计时间"]').selectOption('7');
  const row=draft.locator('xpath=ancestor::tr');
  await row.getByText(/触发 1/).click();
  const cases=page.locator('dialog[open]').last();
  await cases.locator('.review-log>details>summary').first().click();
  await cases.getByRole('button',{name:'误判',exact:true}).click();
  await cases.getByText(/误判 1/).first().waitFor();
  await cases.getByLabel('规则文字版本').selectOption('');
  await page.setViewportSize({width:390,height:844});
  await page.keyboard.press('Escape');
  if(await draft.inputValue()!=='未保存的文字')throw Error('lost draft');
  await page.route('**/api/owner/autocheck/stats',r=>r.fulfill({status:409,json:{error:{message:'模拟统计故障'}}}));
  await button('刷新统计').click();
  await page.getByText('模拟统计故障').waitFor();
  if(await draft.inputValue()!=='未保存的文字')throw Error('draft lost after error');
  await page.unrouteAll();
  await button('刷新统计').click();
  await row.getByText(/触发 1/).waitFor();
}
