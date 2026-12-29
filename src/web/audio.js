// The reader never assigns a source until a reader asks to listen.
const players=new Map();
let pending;

function cancel(){
  if(!pending)return;
  pending.controller.abort();
  pending.button.textContent='播放';
  pending=null;
}

function select(selected){
  cancel();
  for(const audio of players.values())if(audio!==selected)audio.pause();
}

function release(host,audio){
  players.delete(host);
  audio.pause();
  URL.revokeObjectURL(audio.src);
  audio.removeAttribute('src');
  audio.load();
  audio.remove();
  host.querySelector('button').hidden=false;
}

function hidden(el){
  return !el.isConnected || el.closest('details:not([open]),dialog:not([open]),[hidden]') || !el.getClientRects().length;
}

function cleanup(){
  if(pending && hidden(pending.button))cancel();
  for(const [host,audio] of players)if(hidden(host))release(host,audio);
}

document.addEventListener('toggle',cleanup,true);
document.addEventListener('close',cleanup,true);
new MutationObserver(cleanup).observe(document.body,{childList:true,subtree:true});
window.addEventListener('pagehide',()=>{
  cancel();
  for(const pair of players)release(...pair);
});

document.addEventListener('click',async event=>{
  const button=event.target.closest('.sound>button');
  if(!button)return;
  if(button===pending?.button)return cancel();
  select();
  const host=button.parentNode;
  const note=host.querySelector('small');
  note.textContent='';
  const controller=new AbortController();
  pending={button,controller};
  button.textContent='取消加载';
  try{
    const response=await fetch(host.querySelector('a').href,{signal:controller.signal,redirect:'error'});
    if(!response.ok || response.headers.get('Content-Type')!=='application/octet-stream')throw Error();
    const data=await response.arrayBuffer();
    if(controller.signal.aborted || hidden(button))return;
    const audio=document.createElement('audio');
    audio.controls=true;
    audio.setAttribute('aria-label',host.dataset.title);
    audio.onplay=()=>{if(!audio.paused)select(audio);};
    audio.onerror=()=>{
      if(players.get(host)!==audio)return;
      release(host,audio);
      note.textContent='当前浏览器无法播放，可下载原件';
    };
    players.set(host,audio);
    audio.src=URL.createObjectURL(new Blob([data],{type:host.dataset.mime}));
    button.after(audio);
    button.hidden=true;
    audio.play().catch(error=>{
      if(error.name==='NotAllowedError')note.textContent='请按播放键试听';
    });
  }catch{
    if(!controller.signal.aborted)note.textContent='原件读取失败，请检查文件是否缺失或损坏';
  }finally{
    if(pending?.controller===controller)cancel();
  }
});
