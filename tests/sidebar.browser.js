const list=page.locator('#list');
await page.locator('#E001-body').waitFor();
await page.locator('#order').selectOption('id-asc');
const settle=()=>page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
const samples=[];
const detail=page.locator('#detail');
async function header(){
  const ok=await page.evaluate(()=>{
    const head=document.querySelector('header');
    return !scrollY && !scrollX && head.getBoundingClientRect().top===0 &&
      document.documentElement.scrollWidth<=innerWidth && ['.brand','#records','#inbox'].every(sel=>{
        const item=head.querySelector(sel),r=item.getBoundingClientRect();
        return item.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2));
      });
  });
  if(!ok)throw Error('header or document overflow');
}
async function bottom(width,height,y,query=''){
  await page.setViewportSize({width,height});
  await page.locator('#query').fill(query);
  await list.evaluate((el,y)=>{el.scrollTop=0;document.getElementById('detail').scrollTop=y},y);
  await settle();
  const before=await page.locator('#detail').evaluate(el=>el.scrollTop);
  const box=await list.boundingBox();
  await page.mouse.move(box.x+25,box.y+25);
  await page.mouse.wheel(0,5000);
  await page.waitForFunction(()=>{
    const l=document.getElementById('list');
    return l.scrollHeight-l.scrollTop-l.clientHeight<2;
  });
  await page.mouse.wheel(0,600);
  await settle();
  const sample=await list.evaluate(el=>{
    const row=Array.from(el.querySelectorAll('[data-record]')).at(-1);
    const visible=node=>{
      const r=node.getBoundingClientRect();
      return node.contains(document.elementFromPoint(r.left+r.width/2,r.bottom-3));
    };
    const link=row.matches('a')?row:row.querySelector('a'),pin=row.querySelector('.pin'),star=row.querySelector('.favorite');
    return {bottom:row.getBoundingClientRect().bottom,list:el.getBoundingClientRect().bottom,
      link:visible(link),pin:!pin||visible(pin),star:!pin||!!star&&visible(star),scrollY,reading:document.getElementById('detail').scrollTop};
  });
  samples.push({width,height,before,...sample});
  await header();
  if(sample.bottom>height||sample.bottom>sample.list+1||!sample.link||!sample.pin||!sample.star||sample.scrollY!==0||sample.reading!==before||before!==y)
    throw Error(JSON.stringify(samples));
}
await bottom(1440,900,0);
await bottom(1440,900,1250);
if(await page.locator('#favorite-filter').count()){
  await page.locator('.brand').click();
  await page.locator('.settings-dialog[open]').waitFor();
  await page.keyboard.press('Escape');
  if(await detail.evaluate(el=>el.scrollTop)!==1250)throw Error('settings reset reading position');
  const quote=detail.getByText('长文内容第46段',{exact:true});
  await quote.evaluate(p=>{
    p.scrollIntoView({block:'center'});
    const r=new Range();
    r.selectNodeContents(p);
    getSelection().removeAllRanges();
    getSelection().addRange(r);
  });
  await detail.locator('.question-float').click();
  await page.locator('dialog[open] textarea').fill('核对此处');
  await page.getByText('保存评论',{exact:true}).click();
  const marker=detail.locator('.question-mark');
  await marker.waitFor();
  const pos=await marker.boundingBox();
  await detail.evaluate(el=>el.scrollTop+=120);
  await settle();
  if(Math.abs(pos.y-(await marker.boundingBox()).y-120)>1)throw Error('marker detached from text');
  await detail.evaluate(el=>el.scrollTop=el.scrollHeight);
  await settle();
  await header();
  await page.locator('header .question-list').click();
  await page.getByText('定位',{exact:true}).click();
  await settle();
  if(!await marker.evaluate(el=>{
    const r=el.getBoundingClientRect();
    return el.contains(document.elementFromPoint(r.left+5,r.top+5));
  }))throw Error('comment location');
}
const left=await list.evaluate(el=>el.scrollTop);
const right=await detail.boundingBox();
await page.mouse.move(right.x+80,right.y+120);
await page.mouse.wheel(0,20000);
await page.waitForFunction(()=>{
  const d=document.getElementById('detail');
  return d.scrollTop>1250&&d.scrollHeight-d.scrollTop-d.clientHeight<2;
});
await page.mouse.wheel(0,600);
await settle();
await header();
if(await list.evaluate(el=>el.scrollTop)!==left||
   !await detail.evaluate(el=>el.querySelector('#E001-body p:last-child').getBoundingClientRect().bottom<=el.getBoundingClientRect().bottom))
  throw Error('detail end or list moved');
await bottom(1440,900,await detail.evaluate(el=>el.scrollTop));
await detail.focus();
await page.keyboard.press('PageUp');
await page.waitForFunction(()=>document.getElementById('detail').scrollTop<document.getElementById('detail').scrollHeight-document.getElementById('detail').clientHeight-20);
await bottom(780,540,0);
await bottom(780,540,750,'列表实验');
await bottom(780,540,750);
const lastStar=list.locator('[data-favorite="E026"]');
if(await lastStar.count()){
  const top=await list.evaluate(el=>el.scrollTop);
  await lastStar.click();
  await list.locator('[data-favorite="E026"][aria-pressed=true]').waitFor();
  if(await list.evaluate(el=>el.scrollTop)!==top||await page.locator('#detail').evaluate(el=>el.scrollTop)!==750)
    throw Error('star scrolled the page');
}else if(await page.locator('#favorite-filter').count())throw Error('missing star');
await list.locator('[data-record="E026"] a').click();
await page.locator('#E026-body').waitFor();
if(await detail.evaluate(el=>el.scrollTop)!==0||!await list.evaluate(el=>el.scrollTop>0))throw Error('switch');
await bottom(1440,900,0);
const aside=page.locator('aside');
const shortSizes=[[730,320]];
if(await lastStar.count())shortSizes.push([691,461]);
for(const [width,height] of shortSizes){
  await page.setViewportSize({width,height});
  await page.locator('#project-select').evaluate(el=>el.style.width='100%');
  await aside.evaluate(el=>el.scrollTop=0);
  await settle();
  const bounds=await aside.boundingBox();
  await page.mouse.move(bounds.x+40,bounds.y+40);
  await page.mouse.wheel(0,5000);
  await page.waitForFunction(()=>{
    const el=document.querySelector('aside');
    return el.scrollTop>0 && el.scrollTop+el.clientHeight>=el.scrollHeight-1;
  });
  if(await list.evaluate(el=>!el.clientHeight||el.getBoundingClientRect().bottom>innerHeight || scrollY!==0))
    throw Error('short viewport');
}
await page.locator('#project-select').evaluate(el=>el.style.width='');
await page.setViewportSize({width:390,height:760});
await settle();
if(await list.evaluate(el=>getComputedStyle(el.closest('aside')).position!=='static'||el.clientHeight>195))
  throw Error('mobile layout');
await list.locator('[data-record="E001"] a').click();
await page.locator('#E001-body').waitFor();
await page.mouse.move(190,675);
await page.mouse.wheel(0,1050);
await page.waitForFunction(()=>document.querySelector('main').scrollTop>0);
if(await detail.evaluate(el=>el.scrollTop))throw Error('nested mobile scroll');
await header();
await page.setViewportSize({width:1200,height:640});
await page.locator('#inbox').click();
await detail.locator('.review').first().waitFor();
await page.mouse.move(550,350);
await page.mouse.wheel(0,8000);
await page.waitForFunction(()=>{
  const d=document.getElementById('detail');
  return d.scrollTop>0&&d.scrollHeight-d.scrollTop-d.clientHeight<2;
});
await header();
return samples;
