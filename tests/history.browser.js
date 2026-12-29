async page=>{
  page.setDefaultTimeout(7000);
  await page.reload();
  const button=name=>page.getByRole('button',{name,exact:true}).first();
  const open=async()=>{
    await button('Research Box 设置').click();
    await button('AutoCheck 记录').click();
  };
  await open();
  const count=page.getByLabel(/最近保留/);
  await count.fill('5000');
  await button('保存数量').click();
  await page.getByText('已保存 · 最近 5000 条').waitFor();
  await page.keyboard.press('Escape');
  await open();
  const rows=page.locator('.review-log>details');
  await rows.first().waitFor();
  if(await count.inputValue()!=='5000'||await rows.count()!==100)throw Error('batch');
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
  await check(1,'强行写入','已写入','本次未调用模型');
  await check(2,'拒绝','未写入','限定样本范围');
  await check(3,'检查失败','未写入','old-99');
  await button('显示更多').click();
  if(await rows.count()!==104)throw Error('more');
  await check(103,'通过','已写入','580');
  if(colors.size!==5)throw Error('badge colors');
}
