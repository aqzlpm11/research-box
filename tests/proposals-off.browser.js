async page=>{
  page.setDefaultTimeout(6000);
  await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
  await page.getByRole('button',{name:'2 份规则提案待审 · 查看审批'}).click();
  const panel=page.locator('.rule-proposals');
  const btn=name=>panel.getByRole('button',{name});
  await btn(/RP002/).click();
  await btn('全部不接受').click();
  await panel.getByText('RP002 · 未接受').waitFor();
  await btn(/RP003/).click();
  await btn('全选可用项').click();
  await btn('批准并保存 2 条').click();
  await panel.getByText(/规则已保存，当前仍不检查/).waitFor();
  await page.getByLabel('AC08 · 规则内容').waitFor();
  await page.locator('#rule-badge').waitFor({state:'hidden'});
}
