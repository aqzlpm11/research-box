async page=>{
  page.setDefaultTimeout(5500);
  const check=(v,msg)=>{if(!v)throw Error(String(msg))};
  const wait=()=>page.waitForTimeout(330);
  const metrics={},errors=[];
  page.on('requestfailed',r=>errors.push(r.url()+r.failure()?.errorText));
  page.on('console',msg=>{if(msg.type()==='warning')errors.push(msg.text());});
  page.on('pageerror',e=>errors.push(String(e)));
  await page.setViewportSize({width:1580,height:1000});
  page.on('response',res=>{if(!res.ok())errors.push(res.url()+' '+res.status());});
  await page.reload();
  await page.waitForTimeout(900);
  const card=name=>page.locator('.chart[data-path="'+name+'"]');
  const group=card('training.chart.json');
  const plot=i=>group.locator('[data-plot="'+i+'"]');
  const view=i=>plot(i).locator('.ec-view');
  const tip=i=>plot(i).locator('output');
  await group.waitFor();
  await group.evaluate(el=>el.scrollIntoView({block:'start'}));
  await view(3).waitFor().catch(async error=>{throw Error(errors.join()+await page.evaluate(()=>window.echarts?.version)+await group.innerText()+' '+error);});
  const columns=()=>group.locator('.plot-grid').evaluate(el=>getComputedStyle(el).gridTemplateColumns.split(' ').length);
  check(await columns()===2,'columns');
  const spot=await group.evaluate(el=>el.locate({plot:0,series:'增强',index:1}));
  await page.mouse.move(spot.right,spot.top);
  await wait();
  check((await tip(1).textContent()).includes('未采样'),'mouse 100');
  await page.mouse.move(0,0);
  await view(0).focus();
  await page.keyboard.press('Escape');
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('ArrowRight');
  await wait();
  check((await tip(1).textContent()).includes('未采样')&&(await tip(2).textContent()).includes('缺失'),await group.innerText());
  await page.keyboard.press('ArrowRight');
  await wait();
  check((await tip(1).textContent()).includes('15.2'),'200');
  const box=await view(0).boundingBox();
  await page.mouse.move(box.x+box.width*.35,box.y+60);
  await page.mouse.down();
  await page.mouse.move(box.x+box.width-21,box.y+160,{steps:6});
  await page.mouse.up();
  const ranges=()=>group.locator('.ec-view').evaluateAll(els=>els.map(el=>echarts.getInstanceByDom(el).getModel().getComponent('xAxis').axis.scale.getExtent()));
  const zoom=await ranges();
  check(zoom.every(([min,max])=>min>0&&max===200),JSON.stringify(zoom));
  await page.mouse.wheel(-90,0);
  await wait();
  check((await ranges()).every(([min])=>min<zoom[0][0]),'pan');
  await view(0).press('Home');
  check((await ranges()).every(([min])=>min===0),'reset');
  await group.getByText('全屏',{exact:true}).click();
  await page.keyboard.press('Escape');
  await page.setViewportSize({width:390,height:820});
  await wait();
  check(await columns()===1,'narrow');
  await page.setViewportSize({width:1580,height:1000});
  await plot(1).locator('input[type=number]').fill('0.5');
  await plot(1).locator('input[type=number]').press('Enter');
  await plot(1).getByText('查看数据').click();
  await group.hover();
  await group.locator('..').locator('.question-icon').click();
  await plot(1).locator('tr').filter({hasText:'15.2'}).click();
  const dialog=page.locator('dialog[open]').last();
  await dialog.locator('textarea').fill('核对原值');
  await dialog.getByText('保存评论').click();
  await dialog.waitFor({state:'hidden'});
  const dynamic=card('dynamic.html'),fixed=card('fixed.html');
  await dynamic.scrollIntoViewIfNeeded();
  check(!await page.locator('iframe').count(),'auto by default');
  async function mode(n){
    await page.locator('.brand').click();
    await page.getByText('阅读与图表',{exact:true}).first().click();
    const pane=page.locator('.settings-pane:visible');
    await pane.locator('select').selectOption({index:n});
    await pane.getByText('保存',{exact:true}).click();
    await pane.getByText('已保存',{exact:true}).waitFor();
    await page.keyboard.press('Escape');
  }
  await mode(1);
  await dynamic.scrollIntoViewIfNeeded();
  const inside=dynamic.frameLocator('iframe');
  await inside.locator('#box').waitFor();
  async function size(h){
    await wait();
    const actual=await dynamic.locator('iframe').evaluate(el=>el.clientHeight);
    check(actual===h,'height '+actual+' expected '+h);
  }
  await size(600);
  await page.evaluate(()=>window.postMessage({token:'forged',width:65535,height:30000},'*'));
  await size(600);
  await inside.getByText('short').click();await size(90);
  await inside.getByText('tall').click();await size(760);
  await dynamic.evaluate(el=>el.scrollIntoView({block:'start'}));
  await wait();
  const y=await page.evaluate(()=>document.getElementById('detail').scrollTop);
  await dynamic.locator('iframe').hover();
  await page.mouse.wheel(0,180);
  await wait();
  metrics.wheel=(await page.evaluate(()=>document.getElementById('detail').scrollTop))-y;
  check(metrics.wheel>0&&await page.evaluate(()=>!scrollY),'wheel');
  for(const width of [390,320,1280]){
    await page.setViewportSize({width,height:840});
    await fixed.scrollIntoViewIfNeeded();
    const corner=fixed.frameLocator('iframe').locator('button');
    await corner.waitFor();
    await wait();
    metrics[width]=await fixed.locator('iframe').evaluate(el=>{
      const r=el.getBoundingClientRect();
      return [el.clientWidth,el.clientHeight,r.width,r.height,el.parentNode.clientHeight];
    });
    await corner.evaluate(el=>el.textContent='corner');
    const [w,h,a,b,c]=metrics[width];
    check(w>=900&&h===650&&Math.abs(b-c)<1&&Math.abs(a/b-w/h)<.01,JSON.stringify(metrics));
    await fixed.evaluate(el=>el.scrollIntoView({block:'center'}));
    await wait();
    const rect=await fixed.locator('iframe').boundingBox();
    await page.mouse.click(rect.x+rect.width*885/w,rect.y+rect.height*640/h);
    await wait();
    check((await corner.innerText())==='ok','corner '+JSON.stringify({rect,metrics}));
  }
  const panels=card('panels.html');
  await panels.scrollIntoViewIfNeeded();
  const inner=panels.frameLocator('iframe');
  await inner.locator('canvas').nth(3).waitFor();
  await inner.locator('button').click();
  // The grid, ECharts canvases and parent iframe settle on different frames.
  async function checkPanels(label){
    const deadline=Date.now()+5000;
    let previous,state,stage;
    do{
      await page.evaluate(()=>new Promise(requestAnimationFrame));
      state=await inner.locator('main').evaluate(el=>[el.getBoundingClientRect().bottom,innerHeight,
        el.scrollWidth,innerWidth,echarts.getInstanceByDom(el.firstChild).getOption().legend[0].selected['基线']]);
      stage=await panels.locator('.html-stage').evaluate(el=>el.clientWidth);
      const sample=JSON.stringify([...state,stage]);
      if(Math.abs(state[0]-state[1])<2 && state[2]<=state[3] && Math.abs(state[3]-stage)<=1 &&
         state[4]===false && previous===sample){
        metrics[label]=state;
        return;
      }
      previous=sample;
    }while(Date.now()<deadline);
    throw Error(label+' unstable panel [bottom,height,scrollWidth,width,legend,stage] '+previous);
  }
  for(const width of [1480,320,1480,320,1480]){
    await page.setViewportSize({width,height:820});
    // Reflow of earlier figures can push the sandbox out of the viewport.
    // Chrome throttles animation frames in offscreen cross-origin frames.
    await panels.locator('iframe').scrollIntoViewIfNeeded();
    await checkPanels('panel'+width);
  }
  await panels.getByText('全屏',{exact:true}).click();
  await panels.getByText('退出全屏',{exact:true}).waitFor();
  await checkPanels('full');
  await page.keyboard.press('Escape');
  await panels.getByText('全屏',{exact:true}).waitFor();
  await checkPanels('restored');
  const stop=fixed.getByText('停止',{exact:true});
  await stop.evaluate(el=>el.scrollIntoView({block:'center'}));
  await stop.click();
  await fixed.locator('iframe').waitFor({state:'detached'});
  await group.scrollIntoViewIfNeeded();await fixed.scrollIntoViewIfNeeded();await wait();
  check(!await fixed.locator('iframe').count(),'restart');
  const long=card('long.chart.json');
  const then=Date.now();
  await long.evaluate(el=>el.scrollIntoView({block:'start'}));
  await long.locator('canvas').first().waitFor();
  await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
  metrics.mounted=await long.locator('canvas').count();
  metrics.elapsed=Date.now()-then;
  check(metrics.mounted<12,metrics.mounted);
  await long.locator('.ec-view').first().press('ArrowRight');
  await long.locator('output').first().waitFor();
  metrics.requests=await page.evaluate(()=>performance.getEntriesByType('resource').filter(r=>r.name.includes('file=long.chart.json')).length);
  check(metrics.requests===1,'file loaded multiple times');
  const assetLink=page.locator('#detail article a.ref').filter({hasText:'A002'}).first();
  await assetLink.scrollIntoViewIfNeeded();
  await wait();
  await assetLink.click();
  const drawer=page.locator('#asset-drawer');
  const asset=drawer.locator('iframe');
  await asset.waitFor().catch(async e=>{throw Error('drawer '+page.url()+await assetLink.getAttribute('href')+await drawer.evaluate(d=>[d.open,d.textContent.slice(0,240),d.querySelector('.chart')?.getBoundingClientRect().top])+' '+errors.join());});
  await drawer.frameLocator('iframe').locator('canvas').nth(3).waitFor();
  await wait();
  metrics.drawer=await asset.evaluate(el=>[el.clientWidth,el.clientHeight]);
  await page.locator('#drawer-close').click();
  await asset.waitFor({state:'detached'});
  const report=page.locator('#E003-report-1');
  const title=report.locator('summary').first();
  check(!await report.locator('iframe').count(),'collapsed');
  await title.scrollIntoViewIfNeeded();
  await wait();
  await title.click();
  await report.locator('.chart').scrollIntoViewIfNeeded();
  await report.locator('iframe').waitFor().catch(async e=>{throw Error('report '+await report.innerText()+errors.join());});
  await title.click();
  await report.locator('iframe').waitFor({state:'detached'});
  await title.scrollIntoViewIfNeeded();
  await wait();
  await title.click();
  await report.locator('.chart').scrollIntoViewIfNeeded();
  await report.locator('iframe').waitFor().catch(async e=>{throw Error('report '+await report.innerText()+errors.join());});
  await mode(0);
  check(!await report.locator('iframe').count(),'close active report');
  check(!await dynamic.locator('iframe').count()&&!await panels.locator('iframe').count(),'stop auto');
  for(const [name,expected] of [['numeric','未采样'],['category','7'],['bins','3']]){
    const g=card(name+'.chart.json');
    await g.scrollIntoViewIfNeeded();
    await g.locator('canvas').last().waitFor();
    await wait();
    await g.locator('.ec-view').first().press('ArrowRight');
    await wait();
    check((await g.locator('output').last().textContent()).includes(expected),errors.join()+await g.innerText());
  }
  await page.evaluate(()=>{window.oldViews=[...document.querySelectorAll('.ec-view')];location.hash='records/E001'});
  await page.locator('#E001-body').waitFor();
  check(await page.evaluate(()=>oldViews.every(el=>!echarts.getInstanceByDom(el))),'dispose');
  return metrics;
}
