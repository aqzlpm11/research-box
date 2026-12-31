const list=page.locator('#list');
await page.locator('#E001-body').waitFor();
await page.locator('#order').selectOption('id-asc');
const settle=()=>page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
const samples=[];
async function bottom(width,height,y,query=''){
  await page.setViewportSize({width,height});
  await page.locator('#query').fill(query);
  await list.evaluate((el,y)=>{el.scrollTop=0;window.scrollTo(0,y)},y);
  await settle();
  const before=await page.evaluate(()=>scrollY);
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
    const link=row.matches('a')?row:row.querySelector('a'),pin=row.querySelector('.pin');
    return {bottom:row.getBoundingClientRect().bottom,list:el.getBoundingClientRect().bottom,
      link:visible(link),pin:!pin||visible(pin),scrollY};
  });
  samples.push({width,height,before,...sample});
  if(sample.bottom>height||sample.bottom>sample.list+1||!sample.link||!sample.pin||sample.scrollY!==before||before!==y)
    throw Error(JSON.stringify(samples));
}
await bottom(1440,900,0);
await bottom(1440,900,1250);
await bottom(780,540,0);
await bottom(780,540,750,'列表实验');
await bottom(780,540,750);
await list.locator('[data-record="E026"] a').click();
await page.locator('#E026-body').waitFor();
await bottom(1440,900,0);
await page.setViewportSize({width:730,height:320});
await settle();
const aside=page.locator('aside');
const bounds=await aside.boundingBox();
await page.mouse.move(bounds.x+40,bounds.y+40);
await page.mouse.wheel(0,5000);
await page.waitForFunction(()=>{
  const el=document.querySelector('aside');
  return el.scrollTop>0 && el.scrollTop+el.clientHeight>=el.scrollHeight-1;
});
if(await list.evaluate(el=>el.getBoundingClientRect().bottom>innerHeight || scrollY!==0))
  throw Error('short viewport');
await page.setViewportSize({width:390,height:760});
await settle();
if(await list.evaluate(el=>getComputedStyle(el.parentElement).position!=='static'||el.clientHeight>195))
  throw Error('mobile layout');
return samples;
