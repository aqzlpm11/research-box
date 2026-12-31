async page=>{
  page.setDefaultTimeout(5000);
  await page.setViewportSize({width:1400,height:900});
  await page.evaluate(()=>location.hash='records/E002');
  const host=name=>page.locator('.chart[data-path^="'+name+'."]');
  const bar=host('dense'),grid=host('grid'),pie=host('pieces');
  const check=(ok,key)=>{if(!ok)throw Error(key)};
  const wait=()=>page.waitForTimeout(140);
  async function move(el,a){
    const canvas=el.locator('canvas');
    await canvas.scrollIntoViewIfNeeded();
    const p=await el.evaluate((h,a)=>{
      const pos=h.locate(a);
      if(!pos)return null;
      const target=document.elementFromPoint(pos.right,pos.top);
      return {name:h.dataset.path,bounds:h.querySelector("canvas").getBoundingClientRect(),x:pos.right,y:pos.top,hits:h.hits({target,clientX:pos.right,clientY:pos.top,detail:1})};
    },a);
    check(p?.hits.some(x=>Object.keys(a).every(k=>x[k]===a[k])),JSON.stringify([a,p]));
    await page.mouse.move(p.x,p.y);
    return p;
  }
  const A=index=>({series:'A',index});
  async function comment(el,anchor){
    const frame=el.locator('..');
    await el.hover();await frame.locator('.question-icon').click();
    if(anchor){
      const p=await move(el,anchor);
      await page.mouse.click(p.x,p.y);
    }else await el.locator('table tr').first().click();
    const dialog=page.locator('dialog[open]').last();
    await dialog.locator('textarea').fill('原值核对');
    await dialog.getByText('保存评论').click();
    await dialog.waitFor({state:'hidden'});
  }
  async function state(){
    return bar.evaluate(el=>{
      const view=el.querySelector('.ec-view'),chart=echarts.getInstanceByDom(view);
      const names=chart.getOption().xAxis[0].data;
      const box=view.getBoundingClientRect(),plot=el.querySelector('.chart-plot').getBoundingClientRect();
      if(Math.abs(box.left-plot.left)>1||Math.abs(box.width-plot.width)>1||document.body.scrollWidth>innerWidth)throw Error('overflow');
      return [names[0],names.at(-1),chart.getModel().getSeriesByIndex(0).getData().getItemLayout(0).height];
    });
  }
  const drag=async(el,a,b)=>{
    const p=await move(el,a),q=await move(el,b);
    await page.mouse.move(p.x,p.y);await page.mouse.down();
    await page.mouse.move(q.x,q.y,{steps:5});await page.mouse.up();await wait();
  };
  const expect=async(first,last)=>{
    const [a,b,h]=await state();
    check(a==='C'+first&&b==='C'+last&&Math.abs(h-initial)<1,JSON.stringify([a,b,h,first,last]));
  };
  const resize=async width=>{await page.setViewportSize({width,height:850});await wait()};
  await bar.locator('canvas').waitFor();
  const initial=(await state())[2];
  await move(bar,A(5));

  await page.waitForTimeout(500);
  const scroll=await page.evaluate(()=>{
    window.addEventListener('wheel',e=>window.readWheel=!e.defaultPrevented,{once:true});
    return document.getElementById('detail').scrollTop;
  });
  await page.mouse.wheel(0,120);await page.waitForTimeout(450);
  check(await page.evaluate(()=>window.readWheel && !scrollY && document.getElementById("detail").scrollTop)>scroll,'page wheel');
  await move(bar,A(5));await page.mouse.wheel(360,0);await wait();await expect(0,47);
  for(const width of [390,1400]){
    await resize(width);await expect(0,47);
    for(const i of [0,22,47])await move(bar,A(i));
  }
  await drag(bar,A(15),A(4));await expect(4,15);
  await drag(bar,A(6),A(11));await expect(6,11);
  const wheel=async x=>{await page.mouse.wheel(x,0);await wait()};
  const step=((await bar.locator('canvas').boundingBox()).width-80)/6;
  await wheel(step*.55);await expect(6,11);
  await wheel(step*.55);await expect(7,12);
  await page.keyboard.down('Shift');await page.mouse.wheel(0,step*2);await page.keyboard.up('Shift');
  await wait();await expect(9,14);
  await wheel(10000);await expect(42,47);
  for(const w of [390,1400]){
    await resize(w);await expect(42,47);await move(bar,A(47));
    await bar.locator('output').filter({hasText:'C47'}).waitFor();
  }
  await bar.screenshot({path:'last-group.png'});
  await comment(bar,A(47));await move(bar,A(44));await wheel(-10000);await expect(0,5);
  await bar.getByLabel('还原缩放').click();await expect(0,47);
  for(const name of ['counts','boxes']){
    await move(host(name),A(0));await move(host(name),A(name==='counts'?47:39));
  }
  await move(host('negative'),A(0));
  const cell=(index,column)=>({index,column});
  for(const i of [0,17])for(const j of [0,47])await move(grid,cell(i,j));
  await drag(grid,cell(15,40),cell(4,8));
  await grid.getByLabel('查找行').fill('C17');await grid.getByLabel('查找列').fill('C47');
  await grid.getByText('定位',{exact:true}).click();
  await move(grid,cell(17,47));
  await grid.locator('output').filter({hasText:'863'}).waitFor();
  await grid.getByLabel('查找行').fill('unknown');await grid.getByText('定位',{exact:true}).click();
  await comment(grid,cell(17,47));await resize(390);await move(grid,cell(17,47));
  await grid.getByLabel('还原缩放').click();await move(grid,cell(0,0));
  await move(host('ratio'),A(0));
  await host('ratio').locator('output').filter({hasText:'16.67%'}).waitFor();
  await move(host('one'),A(1));await move(host('many'),A(47));
  for(const i of [1,2,3])await move(pie,A(i));
  check(!await pie.evaluate(el=>el.locate({series:'A',index:0})),'zero sector');
  await pie.getByText('查看数据',{exact:true}).click();
  await comment(pie,null);
  const download=page.waitForEvent('download');
  await pie.locator('a[download]').click();
  await (await download).saveAs('saved.pie.json');
}
