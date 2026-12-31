import {button,choice,api} from '../controls.js';

const policy="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'; img-src 'none'; font-src 'none'; media-src 'none'; object-src 'none'; frame-src 'none'; worker-src 'none'; base-uri 'none'; form-action 'none'";
let bundle;
async function library(){
  const response=await fetch('/echarts.min.js',{redirect:'error'});
  if(!response.ok)throw Error();
  const bytes=await response.arrayBuffer();
  const hash=await crypto.subtle.digest('SHA-256',bytes);
  const hex=Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('');
  if(hex!=='baa8dfe7e1d9336b98e8986ba7e20ea15e7cdbea1ef42a59d59478632fa45a1d')throw Error();
  return new TextDecoder().decode(bytes);
}

const endpoint='/api/owner/html-mode';
let auto=false,warning='',generation=0;
const hosts=new Set();
async function mode(body){
  const id=++generation;
  try{
    const result=await api(endpoint,body);
    if(id!==generation)return;
    auto=result.auto;
    warning='';
  }catch(error){
    if(id!==generation)return;
    if('auto' in body)throw error;
    auto=false;
    warning=error.message;
  }
  for(const update of hosts)update();
}
const ready=mode({});
export async function htmlSettings(pane){
  if(pane.querySelector('select'))return;
  await ready;
  const select=choice(pane,'HTML 图表运行方式','html-mode',['手动运行','进入可视区域时自动运行']);
  select.selectedIndex=auto?1:0;
  const note=document.createElement('p'),status=document.createElement('small');
  note.textContent='仅在确认库内图表来源可信时开启。沙箱会执行文件内脚本，脚本错误和资源消耗仍可能影响页面。历史内容始终手动运行。';
  status.textContent=warning;
  const save=button('保存',async()=>{
    save.disabled=true;
    try{await mode({auto:select.selectedIndex===1});status.textContent='已保存';}
    catch(error){status.textContent=error.message;select.selectedIndex=auto?1:0;}
    finally{save.disabled=false;}
  },true);
  select.onchange=()=>status.textContent='';
  pane.append(note,save,status);
}

// This function runs inside the opaque iframe before author code. Send only geometry.
function measure(token){
  let raf,last,overflow,visible=false;
  const schedule=()=>{
    cancelAnimationFrame(raf);
    if(!visible)return;
    raf=requestAnimationFrame(()=>{
      // Wait for responsive charts to resize their canvases before reading overflow.
      raf=requestAnimationFrame(()=>{
        const body=document.body;
        if(!body)return;
        const style=getComputedStyle(body);
        let width=innerWidth,height=0;
        const range=document.createRange();
        for(const el of body.childNodes){
          if(el.nodeType===3){
            range.selectNodeContents(el);
            height=Math.max(height,range.getBoundingClientRect().bottom);
            continue;
          }
          if(el.nodeType!==1||!el.getClientRects().length)continue;
          const css=getComputedStyle(el);
          if(css.position==='fixed'||el.matches('[role=tooltip]'))continue;
          const r=el.getBoundingClientRect();
          width=Math.max(width,r.right,r.left+(el.scrollWidth||0));
          height=Math.max(height,r.bottom+(parseFloat(css.marginBottom)||0),r.top+(el.scrollHeight||0));
        }
        height+=parseFloat(style.paddingBottom)||0;
        height+=parseFloat(style.marginBottom)||0;
        const size=[Math.ceil(width),Math.max(1,Math.ceil(height))];
        // A newly narrowed grid can still contain the previous frame's wide
        // canvases. Confirm overflow before enlarging the iframe permanently.
        const candidate=size[0]>innerWidth?innerWidth+':'+size[0]:null;
        if(candidate&&candidate!==overflow){
          overflow=candidate;
          schedule();
          return;
        }
        overflow=null;
        if(last!==size.join()){
          last=size.join();
          parent.postMessage({token,viewport:innerWidth,width:size[0],height:size[1]},'*');
        }
      });
    });
  };
  addEventListener('resize',()=>{last=null;schedule();});
  addEventListener('DOMContentLoaded',()=>{
    // Offscreen sandbox frames can retain pre-resize canvases. Never promote
    // that transient overflow to a fixed width before the frame is visible.
    new IntersectionObserver(([entry])=>{
      visible=entry.isIntersecting;
      overflow=null;
      schedule();
    }).observe(document.documentElement);
    const resize=new ResizeObserver(schedule);
    function observe(){
      resize.disconnect();
      resize.observe(document.body);
      for(const el of document.body.children)resize.observe(el);
      schedule();
    }
    new MutationObserver(records=>{
      if(records.some(r=>r.target===document.body&&r.type==='childList'))observe();
      else schedule();
    }).observe(document.body,{attributes:true,childList:true,subtree:true,characterData:true});
    document.fonts.ready.then(schedule);
    observe();
  },{once:true});
}

function fit(host,slot,frame,token,status){
  let width=0,height=360,raf,previous=0,burst=0;
  const layout=()=>{
    cancelAnimationFrame(raf);
    raf=requestAnimationFrame(()=>{
      const available=slot.clientWidth;
      if(!available||!frame.isConnected)return;
      const w=Math.max(width,available);
      const full=host.matches(':popover-open');
      const room=full?Math.max(100,innerHeight-slot.getBoundingClientRect().top-12):Infinity;
      const scale=Math.min(available/w,room/height);
      frame.style.width=w+'px';
      frame.style.height=height+'px';
      frame.style.transform='scale('+scale+')';
      slot.style.height=Math.ceil(height*scale)+'px';
    });
  };
  const receive=e=>{
    if(e.source!==frame.contentWindow||!frame.isConnected||e.data?.token!==token||
       Object.keys(e.data).length!==4||e.data.viewport!==frame.clientWidth)return;
    const {width:w,height:h}=e.data;
    const now=performance.now();
    burst=now-previous<150?burst+1:0;
    previous=now;
    if(![w,h].every(n=>Number.isSafeInteger(n)&&n>0&&n<=16384)||burst>16){
      status.textContent='尺寸异常，请停止并检查图表源码';
      window.removeEventListener('message',receive);
      return;
    }
    width=w;
    height=h;
    layout();
  };
  let last=0;
  const observer=new ResizeObserver(()=>{
    if(slot.clientWidth!==last){width=0;last=slot.clientWidth;}
    layout();
  });
  observer.observe(slot);
  window.addEventListener('message',receive);
  host.addEventListener('toggle',layout);
  window.addEventListener('resize',layout);
  layout();
  return ()=>{
    observer.disconnect();
    cancelAnimationFrame(raf);
    window.removeEventListener('message',receive);
    host.removeEventListener('toggle',layout);
    window.removeEventListener('resize',layout);
  };
}

// Encode for a script literal in the child only. Never parse author markup in the reader.
const literal=text=>JSON.stringify(text).replaceAll('<','\\u003c');
function sandbox(title,code,source,token){
  const frame=document.createElement('iframe');
  if(!('srcdoc' in frame && 'sandbox' in frame))throw Error();
  frame.title=title;
  frame.setAttribute('sandbox','allow-scripts');
  frame.referrerPolicy='no-referrer';
  frame.srcdoc=`<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${policy}">
    <meta name="referrer" content="no-referrer"><style>html,body{height:100%;margin:0;overflow:clip}</style>
    <script>
    (${measure.toString()})(${literal(token)});
    addEventListener('error',()=>{
      const message=document.createElement('p');
      message.textContent='图表脚本运行出错，请检查源码';
      if(document.body)document.body.prepend(message);
      else addEventListener('DOMContentLoaded',()=>document.body.prepend(message),{once:true});
    },{once:true});
    (()=>{
      const lib=document.createElement('script');
      lib.textContent=${literal(code)};
      document.head.append(lib);
      if(window.echarts?.version!=='6.0.0')throw Error();
      addEventListener('load',()=>requestAnimationFrame(()=>dispatchEvent(new Event('resize'))),{once:true});
      document.write(${literal(source)});
    })();
    </script>`;
  return frame;
}

export function mountHTML(host){
  const {title,path,src}=host.dataset;
  const head=document.createElement('span');
  head.className='chart-head';
  const name=document.createElement('strong'),note=document.createElement('small');
  name.textContent=title;
  note.textContent='自定义 HTML · 含脚本';
  const download=document.createElement('a');
  download.href=src;
  download.download=path.split('/').pop();
  download.textContent='下载源码';
  const status=document.createElement('small');
  const full=button('全屏',()=>{
    if(!host.showPopover){status.textContent='当前浏览器无法全屏';return;}
    if(host.hasAttribute('popover'))host.hidePopover();
    else {
      host.popover='auto';
      host.showPopover();
      full.textContent='退出全屏';
    }
  });
  host.onbeforetoggle=e=>{
    if(e.newState==='closed'){
      full.textContent='全屏';
      setTimeout(()=>{if(!host.matches(':popover-open'))host.removeAttribute('popover');},0);
    }
  };
  full.hidden=true;
  const slot=document.createElement('span');
  slot.className='html-stage';
  let loading,frame,release,visible=false,automatic=false,stopped=false;
  function update(){
    if(!auto&&automatic)stop();
    if(warning&&!loading)status.textContent=warning;
    if(!auto||loading||stopped||!visible||document.hidden||!host.isConnected||
       !host.getClientRects().length||!host.closest('#detail,#drawer-content')||
       host.closest('dialog:not(.asset-drawer),[data-historical]')||rbReader.page.trash)return;
    start(true);
  }
  const observer=new IntersectionObserver(([entry])=>{
    visible=entry.isIntersecting&&entry.intersectionRect.height>0;
    update();
  });
  function stop(){
    loading?.abort();
    loading=null;
    release?.();
    release=null;
    automatic=false;
    slot.remove();
    frame?.remove();
    frame=null;
    if(host.hasAttribute('popover'))host.hidePopover();
    full.hidden=true;
    run.textContent='运行图表';
    status.textContent='';
  }
  const run=button('运行图表',()=>{
    if(loading){stopped=true;return stop();}
    start(false);
  },true);
  async function start(fromAuto){
    stopped=false;
    automatic=fromAuto;
    const request=loading=new AbortController();
    run.textContent='停止';
    status.textContent='正在加载…';
    try{
      bundle??=library().catch(error=>{bundle=null;throw error;});
      const file=fetch(src,{signal:request.signal,redirect:'error'}).then(response=>{
        if(!response.ok || response.headers.get('Content-Type')!=='application/octet-stream')throw Error();
        return response.text();
      });
      const [code,source]=await Promise.all([bundle,file]);
      if(loading!==request)return;
      if(!host.isConnected || host.dataset.src!==src || !host.getClientRects().length ||
         (fromAuto&&(!auto||!visible||document.hidden)))return stop();
      const token=crypto.randomUUID();
      frame=sandbox(title,code,source,token);
      release=fit(host,slot,frame,token,status);
      slot.append(frame);
      host.append(slot);
      status.textContent='';
      full.hidden=false;
    }catch{
      if(loading!==request)return;
      stopped=true;
      stop();
      status.textContent='图表加载失败，请核对原件、浏览器和本地 ECharts 版本。';
    }
  }
  head.append(name,note,run,full,download);
  host.replaceChildren(head,status);
  host.locate=()=>head.getBoundingClientRect();
  hosts.add(update);
  observer.observe(host);
  document.addEventListener('visibilitychange',update);
  host.stopHTML=()=>{visible=false;stop();};
  host.disposeChart=()=>{
    stop();
    hosts.delete(update);
    observer.disconnect();
    document.removeEventListener('visibilitychange',update);
    delete host.stopHTML;
    delete host.locate;
    host.onbeforetoggle=null;
  };
}
