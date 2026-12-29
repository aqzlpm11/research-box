async page=>{
  page.setDefaultTimeout(7000);
  const run=page.locator('.run').first();
  await run.waitFor();
  const check=(ok,msg)=>{if(!ok)throw Error(msg)};
  const links=run.locator('.attachment-file a');
  const text=await run.textContent();
  check(text.includes('仅位置'),'reference');
  if(text.includes('请回工作台查看或下载')){
    check(await links.count()===0,'offline link');
    return;
  }
  check(text.includes('已存文件缺失或损坏') && text.includes('仅可下载'),'states');
  check(await run.getByText('编辑报告',{exact:true}).count()===1,'report controls');
  check(await links.count()===5 && await run.locator('.attachment-file img').count()===1,'files');
  const preview=run.locator('.attachment-file button');
  await preview.focus();await preview.press('Enter');
  await page.waitForFunction(()=>document.querySelector('.image-view img')?.naturalWidth===36);
  await page.locator('.image-view button').click();
  const names=['原 图.png','样本 表.csv','附件.pdf','fake.html','fake.svg'];
  for(const [i,name] of names.entries()){
    const event=page.waitForEvent('download');
    await links.nth(i).click();
    const download=await event;
    check(download.suggestedFilename()===name,download.suggestedFilename());
    await download.saveAs('attachment-'+i);
  }
  check(!await page.evaluate(()=>window.executed),'unsafe preview');
}
