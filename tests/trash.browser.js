async page=>{
  page.setDefaultTimeout(6000);
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  const check=(ok,msg)=>{if(!ok)throw Error(msg)};
  const detail=page.locator('#detail');
  const btn=(name,scope=page)=>scope.getByRole('button',{name,exact:true});
  const notice=page.locator('#notice');
  const trash=page.locator('#trash-link');
  const run=page.locator('.run').first();
  const visit=async id=>{
    await page.goto(new URL('/#records/'+id,page.url()).href);
    await page.locator('#detail[data-record="'+id.split('/')[0]+'"]').waitFor();
  };
  async function remove(id) {
    await btn('移入回收站',id.includes('/')?run:detail).click();
    await notice.filter({hasText:id+' 已移入回收站'}).waitFor();
    if(id.startsWith('A'))check((await notice.textContent()).includes('外部文件不受影响'),'file warning');
  }
  async function restore(id,kind,query) {
    await trash.click();
    await page.locator('#query').fill(query);
    await page.locator('#list a.hit[data-record="'+id+'"]').click();
    await btn('恢复'+kind).waitFor();
    check(!await btn('编辑',detail).count(),'trash is editable');
    await btn('恢复'+kind).click();
    await notice.filter({hasText:id+' 已恢复'}).waitFor();
    check(page.url().includes('#records/'+id),'restore destination');
    await btn('关闭',notice).click();
  }
  await visit('A002');
  await remove('A002');
  await btn('撤销',notice).click();
  await notice.filter({hasText:'A002 已恢复'}).waitFor();
  await remove('A002');
  await visit('E001/R1');
  await run.getByText('A002 · 资产已移入回收站').waitFor();
  await run.locator('summary').filter({hasText:'A002 · 资产已移入回收站'}).last().click();
  await run.locator('.input-asset[data-asset=A002]').click();
  await page.locator('#drawer-content').getByText('旧代码',{exact:true}).waitFor();
  await page.locator('#drawer-close').click();
  await page.locator('[data-tab=A]').click();
  await restore('A002','资产','新代码');
  await visit('E001/R1');
  await remove('E001/R1');
  check(!await detail.locator('.run').count() && await btn('补录运行').isVisible(),'wrong target');
  await btn('撤销',notice).click();
  await notice.filter({hasText:'E001/R1 已恢复'}).waitFor();
  await remove('E001/R1');
  await restore('E001/R1','运行','观察结果');
  check(await run.evaluate(el=>el.open),'run not expanded');
  await visit('A002');
  await remove('A002');
  await visit('A001');
  await remove('A001');
  check(await trash.isVisible(),'empty asset directory');
  await trash.click();
  const project=page.getByLabel('当前项目',{exact:true});
  const current=await project.inputValue();
  await project.selectOption('空项目');
  check(!await page.locator('#list [data-record]').count(),'cross-project trash');
  await project.selectOption(current);
  await page.locator('#list [data-record=A001] a').click();
  await btn('恢复资产').click();
  await notice.filter({hasText:'A001 已恢复'}).waitFor();
  await restore('A002','资产','新代码');
  // A concurrent edit of E must invalidate the undo token for its run.
  await visit('E001/R1');
  await remove('E001/R1');
  await page.evaluate(async()=>{
    const res=await fetch('/api/submit',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({op:'edit',request_id:'concurrent',target:'E001',rev:rbReader.record('E001').rev,
        changes:{markdown:'# 并行修改'}})});
    if(!res.ok)throw Error('parallel edit');
  });
  await btn('撤销',notice).click();
  await notice.filter({hasText:'已更新'}).waitFor();
  await detail.getByText('并行修改',{exact:true}).waitFor();
  check(!await run.count(),'stale undo');
  await restore('E001/R1','运行','观察结果');
  check(!errors.length,errors.join(' / '));
}
