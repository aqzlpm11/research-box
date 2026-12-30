import {$,api,button,dialog,refresh} from './controls.js';

const endpoint='/api/owner/experiments/';
const unread=r=>r.read_error||r.read_rev<(r.latest||r.rev);
const snapshot=r=>({id:r.id,rev:r.rev});
let only=false, current;
const filtered=()=>only && !$('read-filter')?.hidden;


function directory(rows,query,visible){
  let bar=$('read-filter');
  if(!bar){
    bar=document.createElement('div');
    bar.id='read-filter';
    $('ordering').after(bar);
  }
  bar.hidden=!visible;
  bar.replaceChildren();
  if(!visible)return false;
  const pending=rows.filter(unread);
  const toggle=button('仅看未阅 '+pending.length,()=>{
    only=!only;
    rbReader.showList();
    $('read-filter').firstChild.focus({preventScroll:true});
    if(only&&!unread(rbReader.record(rbReader.page.selected)||{})){
      $('list').querySelector('.hit, tr[data-record] a')?.click();
    }
  });
  toggle.setAttribute('aria-pressed',String(only));
  bar.append(toggle);
  if(!query&&pending.length&&!pending.some(r=>r.read_error)){
    bar.append(button('全部标为已阅',()=>{
      const project=rbReader.page.projectFilter;
      const items=pending.map(snapshot);
      const panel=dialog('全部标为已阅');
      panel.body.textContent='确认「'+project+'」当前显示版本的 '+items.length+' 项未阅实验？之后的更新仍会提醒。';
      const confirm=button('确认已阅',async()=>{
        confirm.disabled=true;
        try{
          const result=await submit(project,items);
          panel.body.textContent='已确认 '+(result.length-result.filter(x=>x.skipped).length)+' 项 · 跳过 '+
            result.filter(x=>x.skipped).length+' 项 · 仍有更新 '+result.filter(x=>x.unread).length+' 项';
          panel.actions.replaceChildren(button('关闭',()=>panel.el.close()));
        }catch(error){panel.error.textContent=error.message;confirm.disabled=false;}
      },true);
      panel.actions.append(button('取消',()=>panel.el.close()),confirm);
    }));
  }
  return only;
}

async function submit(project,items){
  const results=[];
  for(let i=0;i<items.length;i+=500){
    let batch;
    try{
      batch=(await api(endpoint+'read',{project,items:items.slice(i,i+500)})).items;
    }catch(error){
      if(!i)throw error;
      const skipped=results.filter(x=>x.skipped).length;
      throw Error('已确认 '+(i-skipped)+' 项，跳过 '+skipped+' 项。剩余批次可重试。'+error.message);
    }
    results.push(...batch);
    if(rbReader.page.projectFilter!==project||rbReader.page.trash||rbReader.page.mode!=='records')continue;
    for(const state of batch){
      const row=rbReader.record(state.id);
      if(!row||row.project!==project)continue;
      if(state.skipped)row.skipped=true;
      else{
        row.read_rev=Math.max(row.read_rev||0,state.read_rev);
        row.latest=Math.max(row.rev,row.latest||0,state.rev);
      }
      if(current?.row===row)current.update();
    }
    rbReader.showList();
  }
  return results;
}

// Longest common subsequence of blocks, with a bounded number of duplicate candidates.
export function edits(old,next){
  let start=0,a=old.length,b=next.length;
  while(start<a&&start<b&&old[start]===next[start])start++;
  while(a>start&&b>start&&old[a-1]===next[b-1]){a--;b--;}
  const positions=new Map(),tails=[];
  for(let j=b-1;j>=start;j--){
    if(!positions.has(next[j]))positions.set(next[j],[]);
    positions.get(next[j]).push(j);
  }
  let budget=200000;
  for(let i=start;i<a;i++){
    const matches=positions.get(old[i])||[];
    if((budget-=matches.length)<0)return [{index:start,old:old.slice(start,a),next:next.slice(start,b),group:true}];
    for(const j of matches){
      let lo=0,hi=tails.length;
      while(lo<hi){
        const mid=(lo+hi)>>1;
        if(tails[mid].j<j)lo=mid+1;else hi=mid;
      }
      tails[lo]={i,j,prev:tails[lo-1]};
    }
  }
  const anchors=[{i:a,j:b}];
  for(let t=tails.at(-1);t;t=t.prev)anchors.push(t);
  const result=[];
  let x=start,y=start;
  for(const {i,j} of anchors.reverse()){
    if(x<i||y<j)result.push({index:y,old:old.slice(x,i),next:next.slice(y,j)});
    x=i+1;y=j+1;
  }
  return result;
}

function node(tag,text,cls){
  const el=document.createElement(tag);
  if(cls)el.className=cls;
  el.textContent=text;
  return el;
}
const display=value=>typeof value==='string'?value:JSON.stringify(value,null,2);
function evidence(host,change,base){
  const {before,after,fields,original,key,item,path}=change;
  if(before!=null)host.append(node('small','上次已阅 · 第 '+base+' 版'),node('pre',display(before)));
  if(fields)host.append(node('pre',display(fields)));
  if(after!=null)host.append(node('small','当前'),node('pre',display(after)));
  if(original){
    const params=new URLSearchParams({id:key,rev:base});
    if(item)params.set('item',item);
    if(path)params.set(original,path);
    const link=node('a','下载第 '+base+' 版原件');
    link.href='/api/'+original+'?'+params;
    link.download=path?.split('/').pop()||'';
    host.append(link);
  }
}

function clear(){
  const detail=$('detail');
  detail.querySelectorAll('.read-tag').forEach(el=>el.remove());
  detail.querySelectorAll('[data-read-change]').forEach(el=>delete el.dataset.readChange);
  detail.classList.remove('hide-changes');
}

function highlight(row,changes,bar,base){
  const points=[];
  const updated=new Set();
  let added=0,reports=0;
  function point(target,label,change,green=false,position='before',paint=true){
    const tag=node('button','', 'read-tag');
    tag.type='button';
    tag.dataset.label=label;
    tag.setAttribute('aria-label',label);
    tag.onclick=()=>{
      const panel=dialog(change.key+' · '+label);
      panel.body.classList.add('reading-evidence');
      evidence(panel.body,change,base);
      if(!panel.body.childNodes.length)panel.body.textContent='第 '+base+' 版没有此项。';
    };
    if(position==='inside')target.prepend(tag);
    else if(position==='end')target.append(tag);
    else target.before(tag);
    if(paint&&position!=='end')target.dataset.readChange=green?'new':'changed';
    for(let el=tag.closest('details');el;el=el.parentElement.closest('details')){
      const head=el.querySelector(':scope>summary');
      if(head&&!head.dataset.readChange)head.dataset.readChange='updated';
    }
    points.push(tag);
  }
  for(const change of changes){
    const {key,item,kind,label,before,after}=change;
    const run=key.includes('/');
    const host=item?$(key+'-report-'+item):run?$(key):$('detail');
    const summary=host?.querySelector(':scope>summary');
    const doc=item?host?.querySelector('article.md'):$(key+'-body');
    if(kind==='out'||kind==='deleted'||!host){
      point($('detail'),label,change,false,'end');
      continue;
    }
    if(kind==='new_run'||kind==='in')added++;
    else if(run)updated.add(key);
    if(kind==='new_report')reports++;
    if(kind==='markdown'||change.path)rbReader.hydrate(doc);
    if(kind==='markdown'){
      try{
        const blocks=text=>rbReader.blocks(text,run&&!item);
        const groups=edits(blocks(before),blocks(after));
        if(!groups.length){
          point(doc||host,'正文源码有变化 · 原文',change,false,'end');
          continue;
        }
        for(const group of groups){
          const {old,next,index}=group;
          const target=doc?.querySelector('[data-read-block="'+index+'"]');
          const title=group.group?'区域有变化 · 原文':!next.length?'已删除 · 原文':!old.length?'新增':'已修改 · 原文';
          const info={key,before:old.join('\n\n'),after:next.join('\n\n')};
          if(!target){
            point(doc||host,title,info,false,'end');
            continue;
          }
          point(target,title,info,!old.length,target.matches('li')?'inside':'before',next.length>0);
          for(let i=1;i<next.length;i++){
            const other=doc.querySelector('[data-read-block="'+(index+i)+'"]');
            if(other)other.dataset.readChange=old.length?'changed':'new';
          }
        }
      }catch{point(host,'正文无法逐段比较 · 查看原文',change,false,'end');}
    }else if(kind==='media'){
      const media=[...doc?.querySelectorAll('[data-path]')||[]].find(el=>el.dataset.path===change.path);
      if(media)point(media.closest('.comment-media')||media,label,change,!change.original);
      else point(doc||host,label,change,false,'end');
    }else if(kind==='field'){
      const caption=label==='状态'?before+' → '+after:label+' · 已修改';
      const field=[...host.querySelectorAll(':scope>.detail-data th')].find(th=>th.textContent===(label==='使用'?'登记的输入':label));
      if(field)point(field.nextElementSibling,caption,change,false,'inside');
      else if(summary)point(summary,caption,change,false,'inside');
      else point($('record-title'),caption,change);
    }else if(summary){
      point(summary,label,change,kind.startsWith('new_')||kind==='in','inside');
    }
  }
  if(!points.length){
    bar.append(node('span','期间有更新，当前内容与上次已阅时相同'));
    return;
  }
  const totals=[added&&'新增或移入 '+added+' 次运行',updated.size&&'修改 '+updated.size+' 次运行',reports&&'新增 '+reports+' 份报告'];
  if(totals.some(Boolean))bar.append(node('small',totals.filter(Boolean).join(' · ')));
  points.sort((a,b)=>a.compareDocumentPosition(b)&Node.DOCUMENT_POSITION_FOLLOWING?-1:1);
  const count=node('small','0 / '+points.length);
  let index=-1;
  function navigate(step){
    index=index===-1?(step>0?0:points.length-1):(index+step+points.length)%points.length;
    const target=points[index];
    for(let el=target.closest('details');el;el=el.parentElement.closest('details'))el.open=true;
    count.textContent=(index+1)+' / '+points.length;
    target.scrollIntoView({block:'center'});
    target.focus({preventScroll:true});
  }
  const prev=button('上一处',()=>navigate(-1)),next=button('下一处',()=>navigate(1));
  const toggle=button('隐藏高亮',()=>{
    const hide=$('detail').classList.toggle('hide-changes');
    prev.disabled=next.disabled=hide;
    toggle.textContent=hide?'显示高亮':'隐藏高亮';
  });
  bar.append(prev,count,next,toggle);
}

function open(row,actions){
  clear();
  const status=node('div','','read-status');
  status.setAttribute('aria-live','polite');
  actions.after(status);
  const mark=button('标记已阅',async()=>{
    mark.disabled=true;
    try{await submit(row.project,[snapshot(row)]);}
    catch(error){status.append(node('small',error.message,'form-error'));mark.disabled=false;}
  });
  mark.title='确认整项实验 '+row.id+' 至第 '+row.rev+' 版';
  actions.prepend(mark);
  const update=async()=>{
    if(!status.isConnected)return;
    clear();
    status.replaceChildren();
    mark.hidden=!!row.read_error||!!row.skipped||!unread(row)||row.latest>row.rev;
    if(row.read_error||row.skipped||row.latest>row.rev){
      status.append(node('span',row.read_error||(row.skipped?'此实验已删除或不存在':
        '已阅至第 '+row.read_rev+' 版，'+(unread(row)?'另有新进展':'页面版本已过期'))),button('刷新',refresh));
      return;
    }
    if(!unread(row)){status.append(node('small','已阅'));return;}
    const base=row.read_rev;
    if(!base){status.append(node('small','未阅 · 标记已阅将确认整项实验'));return;}
    status.append(node('strong','自上次已阅以来更新 '+(row.rev-base)+' 次 · 第 '+base+' 版 → 第 '+row.rev+' 版'));
    const bar=node('div','','read-navigation');
    status.append(bar);

    try{
      const result=await api(endpoint+'changes',{project:row.project,id:row.id,rev:row.rev,read_rev:base});
      if(bar.isConnected&&row.read_rev===base)highlight(row,result.changes,bar,base);
    }catch(error){
      if(bar.isConnected)bar.append(node('span',error.message,'form-error'),button('重试',update),button('刷新',refresh));
    }
  };
  current={row,update};
  update();
}

export const reading={open,directory,unread,filtered,
  dot:row=>row.id.startsWith('E')&&!row.deleted&&rbReader.page.tab==='E'&&!rbReader.starter&&unread(row)?'data-unread aria-description="未阅"':''};
