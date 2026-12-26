// Playwright CLI run-code fixture: LineQuestions.mixed(), #records/E001/R1.
async page => {
  page.setDefaultTimeout(6000);
  const check=(ok,msg)=>{if(!ok)throw Error(msg);};
  const report=page.locator('[data-item="3"]');
  const chart=kind=>report.locator('.chart[data-plugin="'+kind+'"]');
  const ask=page.locator('header').getByRole('button',{name:'标问题',exact:true});
  const dialog=page.locator('dialog[open]').last();
  const resources=()=>page.evaluate(()=>performance.getEntriesByType('resource').map(r=>r.name));
  await report.waitFor();
  check(!(await resources()).some(url=>url.includes('/api/file')),'collapsed report loaded files');
  await report.locator('summary').first().click();
  await chart('line').locator('canvas').waitFor({state:'attached'});
  const samples={
    bar:[{series:'增强',index:0},'5.9'],
    scatter:[{series:'小模型',index:2},'S3'],
    heatmap:[{index:0,column:1},'样本数 8'],
    histogram:[{series:'原始',index:3},'[6, 8]'],
    boxplot:[{series:'测试集 A',index:1},'中位数 16']
  };
  async function point(host,anchor) {
    await host.evaluate(el=>el.scrollIntoView({block:'center'}));
    return host.evaluate((el,a)=>{
      const p=el.locate(a),r=el.querySelector('canvas').getBoundingClientRect();
      return p && {x:p.right-r.left,y:p.top-r.top};
    },anchor);
  }
  async function save(label) {
    await dialog.locator('textarea').fill(label);
    await dialog.getByText('保存问题').click();
    await dialog.waitFor({state:'hidden'});
  }
  for(const [kind,[anchor,expected]] of Object.entries(samples)){
    const host=chart(kind), canvas=host.locator('canvas');
    await canvas.waitFor({state:'attached'});
    const position=await point(host,anchor);
    check(position,kind+' point');
    await canvas.hover({position});
    const tip=host.locator('output');
    await tip.waitFor();
    check((await tip.innerText()).includes(expected),kind+' tooltip '+await tip.innerText());
    await host.screenshot({path:kind+'.png'});
    await ask.click();
    await canvas.click({position});
    if(kind==='scatter'){
      const choices=dialog.locator('option');
      check((await choices.allTextContents()).join().includes('S2'),'coincident point');
      await dialog.locator('select').selectOption({index:2});
      check((await dialog.locator('option:checked').innerText()).includes('S3'),'select S3');
    }else check((await dialog.innerText()).includes(expected),kind+' annotation');
    await save(kind+' value');
    await ask.click();
    await host.locator('.chart-head strong').click();
    await save(kind+' whole');
    await host.getByText('查看数据',{exact:true}).click();
    check((await host.locator('table').innerText()).includes(expected),kind+' table');
    await host.locator('summary').click();
    if(anchor.series){
      const toggle=host.getByRole('button',{name:anchor.series,exact:true});
      await toggle.click();
      check(!await point(host,anchor),kind+' hidden');
      await toggle.click();
      check(await point(host,anchor),kind+' restored');
    }
  }
  const bar=chart('bar');
  await bar.locator('canvas').hover({position:await point(bar,{index:1,series:'基线'})});
  check((await bar.locator('output').innerText()).includes('缺失'),'bar missing');
  const matrix=chart('heatmap');
  await matrix.getByLabel('查找行').fill('静音');
  await matrix.getByLabel('查找列').fill('语音');
  await matrix.getByText('定位',{exact:true}).click();
  check((await matrix.locator('.chart-legend').innerText()).includes('样本数 3'),'find cell');
  const scatter=chart('scatter');
  await scatter.evaluate(el=>el.scrollIntoView({block:'center'}));
  const r=await scatter.locator('canvas').boundingBox();
  await page.mouse.move(r.x+80,r.y+32);
  await page.mouse.down();
  await page.mouse.move(r.x+r.width*.48,r.y+209,{steps:6});
  await page.mouse.up();
  check(!await point(scatter,{series:'大模型',index:0}),'zoom');
  await scatter.getByLabel('还原缩放').click();
  check(await point(scatter,{series:'大模型',index:0}),'reset');
  await page.setViewportSize({width:390,height:844});
  await matrix.screenshot({path:'matrix-mobile.png'});
  for (const [kind,[anchor]] of Object.entries(samples))
    check(await point(chart(kind),anchor),kind+' narrow');
  check(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),'page overflow');
  check((await resources()).every(url=>new URL(url).origin===new URL(page.url()).origin),'external request');
  return report.locator('canvas').count();
}
