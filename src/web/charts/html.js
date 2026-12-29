import {button} from '../controls.js';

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

// Encode for a script literal in the child only. Never parse author markup in the reader.
const literal=text=>JSON.stringify(text).replaceAll('<','\\u003c');
function sandbox(title,code,source){
  const frame=document.createElement('iframe');
  if(!('srcdoc' in frame && 'sandbox' in frame))throw Error();
  frame.title=title;
  frame.setAttribute('sandbox','allow-scripts');
  frame.referrerPolicy='no-referrer';
  frame.srcdoc=`<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${policy}">
    <meta name="referrer" content="no-referrer"><style>html,body{height:100%;margin:0}</style>
    <script>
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
      queueMicrotask(()=>host.removeAttribute('popover'));
    }
  };
  full.hidden=true;
  let loading,frame;
  function stop(){
    loading?.abort();
    loading=null;
    frame?.remove();
    frame=null;
    if(host.hasAttribute('popover'))host.hidePopover();
    full.hidden=true;
    run.textContent='运行图表';
    status.textContent='';
  }
  const run=button('运行图表',async()=>{
    if(loading)return stop();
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
      if(!host.isConnected || host.dataset.src!==src || !host.getClientRects().length)return stop();
      frame=sandbox(title,code,source);
      host.append(frame);
      status.textContent='';
      full.hidden=false;
    }catch{
      if(loading!==request)return;
      stop();
      status.textContent='图表加载失败，请核对原件、浏览器和本地 ECharts 版本。';
    }
  },true);
  head.append(name,note,run,full,download);
  host.replaceChildren(head,status);
  host.locate=()=>head.getBoundingClientRect();
  host.stopHTML=stop;
  host.disposeChart=()=>{
    stop();
    delete host.stopHTML;
    delete host.locate;
    host.onbeforetoggle=null;
  };
}
