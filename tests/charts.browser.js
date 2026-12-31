// Playwright CLI run-code fixture: LineQuestions.mixed(), #records/E001/R1.
async page => {
  page.setDefaultTimeout(6000);
  const check=(ok,msg)=>{if(!ok)throw Error(msg);};
  const errors=[];
  page.on('pageerror',error=>errors.push(String(error)));
  const report=page.locator('details[data-item="3"]');
  // Aim at the disclosure, clear of the material actions on narrow screens.
  const toggleReport=host=>host.locator(':scope > summary').click({position:{x:8,y:10}});
  const chart=kind=>report.locator('.chart[data-plugin="'+kind+'"]');
  async function pick(host) {
    const frame=host.locator('..');
    const icon=frame.locator('.question-icon');
    const whole=frame.getByText('评论整图',{exact:true});
    const top=await host.evaluate(el=>el.getBoundingClientRect().top+document.getElementById('detail').scrollTop+document.querySelector('main').scrollTop);
    await host.hover();
    check(!await whole.isVisible() && await icon.evaluate(el=>getComputedStyle(el.parentNode).opacity==='1'),'hover');
    await icon.click();
    check(await whole.isVisible() && Math.abs(top-await host.evaluate(el=>el.getBoundingClientRect().top+document.getElementById('detail').scrollTop+document.querySelector('main').scrollTop))<1,'pick layout');
    return whole;
  }
  const dialog=page.locator('dialog[open]').last();
  const resources=()=>page.evaluate(()=>performance.getEntriesByType('resource').map(r=>r.name));
  await report.waitFor();
  check(!await report.locator('.chart').count(),'collapsed report rendered chart markup');
  check(!(await resources()).some(url=>url.includes('/api/file')),'collapsed report loaded files');
  check(!(await resources()).some(url=>url.endsWith('/echarts.min.js') || url.endsWith('charts/line.js')),
    'closed report loaded renderer');
  await toggleReport(report);
  await chart('line').locator('canvas').waitFor({state:'attached'});
  const samples={
    pie:[{series:'样本数',index:1},'30'],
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
    await dialog.getByText('保存评论').click();
    await dialog.waitFor({state:'hidden'});
  }
  const types={pie:'pie',line:'line',bar:'bar',scatter:'scatter',heatmap:'heatmap',histogram:'line',boxplot:'boxplot'};
  const options=host=>host.evaluate(el=>echarts.getInstanceByDom(el.querySelector('.ec-view')).getOption().series);
  for(const [kind,type] of Object.entries(types)){
    await chart(kind).locator('canvas').waitFor({state:'attached'});
    const list=await options(chart(kind));
    check(list.length && list.every(s=>s.type===type),kind+' ECharts series');
  }
  const line=chart('line'),view=line.locator('.ec-view'),tip=line.locator('output');
  const obs={series:'基线',x:500,value:1.25};
  await line.evaluate(el=>el.scrollIntoView({block:'center'}));
  await line.getByLabel('平滑系数').fill('0.6');
  await line.getByLabel('平滑系数').press('Enter');
  const ema=async()=>{
    const opts=await options(line);
    check(opts.length===4 && opts.every(s=>!s.smooth && !s.connectNulls),'raw + EMA');
    const data=opts[1].data;
    check(Math.abs(data[1][1]-1.68125)<1e-9 && Math.abs(data[2][1]-1.2877551)<1e-7,'EMA');
  };
  await ema();
  await view.press('Home');
  for (const [step,label] of [[0,'2.4'],[400,'基线 · —'],[500,'增强 · —'],[1000,'0.84']]){
    await view.press('ArrowRight');
    const t=await tip.innerText();
    check(t.includes('step '+step+' ') && t.includes(label),'alignment '+t);
  }
  await view.press('ArrowLeft');
  check((await tip.innerText()).includes('1.68125'),'reverse');
  await view.press('Escape');
  check(await tip.isHidden(),'dismiss');
  const p=await point(line,obs);
  await line.locator('canvas').hover({position:p});
  check((await tip.innerText()).includes('1.68125'),'hover');
  const touch=await page.context().newCDPSession(page);
  const rect=await view.boundingBox();
  await touch.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:rect.x+p.x,y:rect.y+p.y}]});
  await touch.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  await touch.detach();
  check((await tip.innerText()).includes('1.68125') && await tip.isVisible(),'touch');
  await line.screenshot({path:'line.png'});
  await pick(line);
  await line.locator('canvas').click({position:p});
  check((await dialog.innerText()).includes('1.25'),'original annotation');
  await save('line value');
  const toggle=line.getByRole('button',{name:'基线',exact:true});
  await toggle.hover();
  check((await options(line))[2].lineStyle.opacity<.5,'legend highlight');
  await toggle.click();
  check(!await point(line,obs) && (await options(line)).length===2,'line hidden');
  await toggle.click();
  const bounds=await view.boundingBox();
  await page.mouse.move(bounds.x+p.x-16,bounds.y+110);
  await page.mouse.down();
  await page.mouse.move(bounds.x+bounds.width-23,bounds.y+110,{steps:6});
  await page.mouse.up();
  await ema();
  check(await point(line,obs) && !await point(line,{series:'基线',x:0,value:2.4}),'line zoom');
  await line.getByLabel('还原全程').click();
  await line.getByLabel('平滑系数').fill('0');
  await line.getByLabel('平滑系数').press('Enter');
  check((await options(line)).length===2 && await point(line,obs),'reset raw');
  check((await resources()).filter(url=>url.endsWith('/echarts.min.js')).length===1,'engine load');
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
    await pick(host);
    await canvas.click({position});
    if(kind==='scatter'){
      const choices=dialog.locator('option');
      check((await choices.allTextContents()).join().includes('S2'),'coincident point');
      await dialog.locator('select').selectOption({index:2});
      check((await dialog.locator('option:checked').innerText()).includes('S3'),'select S3');
    }else check((await dialog.innerText()).includes(expected),kind+' annotation');
    await save(kind+' value');
    const whole=await pick(host);
    await whole.click();
    await save(kind+' whole');
    await host.getByText('查看数据',{exact:true}).click();
    check((await host.locator('table').innerText()).includes(expected),kind+' table');
    await host.locator('summary').click();
    if(anchor.series && kind!=='pie'){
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
  check(await point(line,obs),'line narrow');
  const original=page.locator('details[data-item="1"]').first();
  await toggleReport(original);
  const image=original.locator('.illustration');
  await image.scrollIntoViewIfNeeded();
  const icon=image.locator('..').locator('.question-icon');
  await page.mouse.move(1,1);
  check(await icon.evaluate(el=>getComputedStyle(el.parentNode).opacity==='0'),'idle image action');
  await icon.focus();
  check(await icon.evaluate(el=>getComputedStyle(el.parentNode).opacity==='1'),'keyboard');
  await icon.press('Enter');
  await page.keyboard.press('Escape');
  check(!await image.locator('..').getByText('评论整图').isVisible(),'cancel image');
  await image.locator('img').click();
  await dialog.waitFor();
  await page.keyboard.press('Escape');
  await dialog.waitFor({state:'hidden'});
  await (await pick(image)).click();
  await dialog.locator('textarea').waitFor();
  await dialog.locator('.dialog-close').click();
  await toggleReport(original);
  await matrix.screenshot({path:'matrix-mobile.png'});
  for (const [kind,[anchor]] of Object.entries(samples))
    check(await point(chart(kind),anchor),kind+' narrow');
  check(await page.evaluate(()=>document.body.scrollWidth<=innerWidth),'page overflow');
  check((await resources()).every(url=>new URL(url).origin===new URL(page.url()).origin),'external request');
  for(let i=0;i<2;i++){
    await toggleReport(report);
    await view.waitFor({state:'hidden'});
    await toggleReport(report);
    await view.waitFor();
    check(await report.locator('canvas').count()===7 && !await tip.isVisible(),'reopen');
  }
  const download=page.waitForEvent('download');
  await line.locator('a[download]').click();
  check((await download).suggestedFilename()==='loss.line.json','original download');
  await line.evaluate(el=>{window.testInstance=echarts.getInstanceByDom(el.querySelector('.ec-view'));});
  await page.evaluate(()=>location.hash='inbox');
  await page.waitForFunction(()=>window.testInstance.isDisposed());
  check(!errors.length,errors.join(' / '));
  return Object.keys(types).length;
}
