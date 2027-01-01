async page=>{
  page.setDefaultTimeout(9000);
  await page.getByRole('button',{name:'Research Box 设置'}).click();
  await page.getByRole('button',{name:'AutoCheck 记录'}).click();
  const pane=page.locator('.settings-pane:visible');
  await pane.getByLabel('筛选动作').selectOption('edit');
  const rows=pane.locator('.review-log>details');
  const allow=rows.filter({hasText:'同批 E002 被 AC03 拒绝'});
  const paired=rows.filter({hasText:'拒绝后强行写入'});
  await allow.waitFor();
  const reused=rows.filter({hasText:'复用通过'});
  await reused.getByText('本次未调用',{exact:true}).waitFor();
  await reused.locator('summary').first().click();
  await reused.getByText('调用详情',{exact:true}).waitFor();
  if(await reused.locator('pre').count())throw Error('reused output');
  await reused.locator('summary').first().click();
  const heading=await allow.innerText();
  for(const text of ['通过','未写入','第 1/3 项','3 项均未写入'])if(!heading.includes(text))throw Error(heading);
  await allow.locator('summary').first().click();
  await allow.getByText('整批未写入原因',{exact:true}).waitFor();
  await allow.getByText('结论超过抽样范围',{exact:true}).waitFor();
  await allow.locator('summary').first().click();
  await paired.locator('summary').first().click();
  await paired.getByText('首次整批未写入原因',{exact:true}).waitFor();
  await paired.getByText('调用详情',{exact:true}).click();
  const keys=await paired.locator('dd').allTextContents();
  if(keys[0]===keys[2]||keys[0].length!==32||keys[2].length!==32)throw Error('batch keys');
  for(const width of [1400,390]){
    await page.setViewportSize({width,height:900});
    await paired.locator('summary').first().evaluate(e=>e.scrollIntoView({block:'start'}));
    if(!await pane.evaluate(e=>e.scrollWidth<=e.clientWidth))throw Error('overflow '+width);
  }
  const old=[
    {verdict:'allow',written:false,reason:'该项通过，整批未写入',compact:true,elapsed_ms:10500},
    {verdict:'skipped',written:true,outcome:'overridden',rule_ids:['AC01'],legacy:true,ledger:true},
    {verdict:'allow',written:false,reason:'版本冲突，结果未采用',elapsed_ms:42,usage:{total_tokens:3437}},
    {verdict:'reject',written:false,reason:'模型拒绝',elapsed_ms:48,output:{issues:[
      {rule_id:'AC05',field:'目的',reason:'<b>仅抽样</b>',suggestion:'注明范围'}]}}
  ].map((r,i)=>({id:'old'+i,op:'edit',target:'A002',project:'演示'.repeat(40),at:'2026-01-01T02:03:04+08:00',...r}));
  await page.route('**/api/owner/autocheck/history',route=>{
    const id=route.request().postDataJSON().id;
    return route.fulfill({json:id?old.find(r=>r.id===id):{items:old,total:4,attempts:4,projects:[],ops:['edit'],database_bytes:0,detail_bytes:0}});
  });
  await pane.getByRole('button',{name:'刷新',exact:true}).click();
  await pane.getByText('未能关联原拒绝',{exact:true}).waitFor();
  for(const [index,value] of ['旧记录未保存批次号','旧版未记录','版本冲突','<b>仅抽样</b>'].entries()){
    const row=rows.nth(index);
    await row.locator('summary').first().click();
    await row.getByText(value).first().waitFor();
    if(!await pane.evaluate(e=>e.scrollWidth<=e.clientWidth)||await row.locator('.review-blocker').count())
      throw Error('legacy row '+index);
  }
}
