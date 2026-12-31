import {$,api,button,dialog,refresh} from './controls.js';

const endpoint='/api/owner/experiments/';
const unread=r=>r.read_error||r.read_rev<(r.latest||r.rev);
const snapshot=r=>({id:r.id,rev:r.rev});
let only=false, favorites=false, filterProject, current;
const filtered=()=>(only||favorites) && !$('read-filter')?.hidden;
const matches=row=>(!only||unread(row))&&(!favorites||row.favorite);
const empty=query=>favorites?'没有匹配的收藏实验，可关闭「只看收藏」。':
  query?'没有匹配的未阅实验':'当前项目没有未阅实验';


function directory(rows,query,visible){
  let bar=$('read-filter');
  if(!bar){
    bar=document.createElement('div');
    bar.id='read-filter';
    $('ordering').after(bar);
  }
  bar.hidden=!visible;
  bar.replaceChildren();
  if(filterProject!==rbReader.page.projectFilter){
    filterProject=rbReader.page.projectFilter;
    favorites=false;
  }
  if(!visible)return false;
  const pending=rows.filter(r=>unread(r)&&(!favorites||r.favorite));
  const toggle=button('仅看未阅 '+pending.length,()=>{
    only=!only;
    rbReader.showList();
    $('read-filter').firstChild.focus({preventScroll:true});
    if(only&&!unread(rbReader.record(rbReader.page.selected)||{})){
      $('list').querySelector('.hit, tr[data-record] a')?.click();
    }
  });
  toggle.setAttribute('aria-pressed',String(only));
  const stars=button('只看收藏',()=>{
    favorites=!favorites;
    rbReader.showList();
    $('favorite-filter').focus({preventScroll:true});
  });
  stars.id='favorite-filter';
  stars.setAttribute('aria-pressed',String(favorites));
  bar.append(toggle,stars);
  if(!favorites&&!query&&pending.length&&!pending.some(r=>r.read_error)){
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
  return filtered();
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

// Duplicate-heavy text can have millions of matching pairs but just a few edits.
// In that case follow short Myers edit paths, skipping equal runs in one step.
function sparseEdits(old,next,start,a,b){
  const frontier=new Map([[0,{x:start,y:start}]]);
  let budget=200000;
  for(let d=1;d<=128;d++){
    for(let k=-d;k<=d;k+=2){
      const left=frontier.get(k-1),up=frontier.get(k+1);
      const remove=!up||(left&&left.x>=up.x);
      const prev=remove?left:up;
      let x=prev.x+(remove?1:0),y=x-k;
      const last=prev.last;
      const span=last&&last.x===prev.x&&last.y===prev.y?
        {...last,x,y}:{x,y,oldIndex:prev.x,index:prev.y,prev:last};
      while(x<a&&y<b&&old[x]===next[y]){
        if(--budget<0)return null;
        x++;y++;
      }
      if(x===a&&y===b){
        const result=[];
        for(let s=span;s;s=s.prev)result.push({oldIndex:s.oldIndex,index:s.index,
          old:old.slice(s.oldIndex,s.x),next:next.slice(s.index,s.y)});
        return result.reverse();
      }
      frontier.set(k,{x,y,last:span});
    }
  }
  return null;
}

// Longest common subsequence of blocks or text tokens.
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
    if((budget-=matches.length)<0)return sparseEdits(old,next,start,a,b)||
      [{index:start,oldIndex:start,old:old.slice(start,a),next:next.slice(start,b),group:true}];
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
    if(x<i||y<j)result.push({index:y,oldIndex:x,old:old.slice(x,i),next:next.slice(y,j)});
    x=i+1;y=j+1;
  }
  return result;
}

// Keep a measurement together, but don't turn a one-character edit into a whole word.
const graphemes=Intl.Segmenter&&new Intl.Segmenter(undefined,{granularity:'grapheme'});
function tokens(text){
  const parts=[];
  // Extend a number only at grapheme boundaries (e.g. a digit keycap is one glyph).
  const number=/\d+(?:\.\d+)?(?:[eE][+-]?\d+)?[%‰]?/y;
  let end=0;
  for(const {segment,index} of graphemes.segment(text)){
    if(index<end){
      if(index+segment.length>end)parts[parts.length-1]+=segment.slice(end-index);
    }else if(/^\d/.test(segment)&&segment.length===1){
      number.lastIndex=index;
      parts.push(number.exec(text)[0]);
      end=number.lastIndex;
    }else parts.push(segment);
  }
  return parts;
}

// Offsets refer to the current text, in the UTF-16 units used by the DOM.
export function textEdits(before,after){
  if(before===after)return [];
  if(!before||!after)return [{start:0,end:after.length,old:before}];
  if(!graphemes)return null;
  // Trim before allocating tokens. Leave the full measurement and the grapheme
  // touching each boundary in the comparison, even for a single changed digit.
  let start=0,a=before.length,b=after.length;
  while(start<a&&start<b&&before[start]===after[start])start++;
  while(a>start&&b>start&&before[a-1]===after[b-1]){a--;b--;}
  const numeric=/[\d.eE+%‰-]/;
  while(start&&numeric.test(before[start-1]))start--;
  while(a<before.length&&numeric.test(before[a])){a++;b++;}
  if(start)start=graphemes.segment(before).containing(start-1).index;
  if(a<before.length){
    const left=graphemes.segment(before).containing(a);
    const right=graphemes.segment(after).containing(b);
    const x=left.index+left.segment.length,y=right.index+right.segment.length;
    if(before.length-x===after.length-y){
      before=before.slice(0,x);
      after=after.slice(0,y);
    }
  }
  before=before.slice(start);
  after=after.slice(start);
  const next=tokens(after),result=[];
  let cursor=0,offset=start;
  for(const change of edits(tokens(before),next)){
    if(change.group)return null;
    while(cursor<change.index)offset+=next[cursor++].length;
    result.push({start:offset,end:offset+change.next.join('').length,old:change.old.join('')});
  }
  return result;
}

function blocksByIndex(root){
  const blocks=[];
  for(const el of root?.querySelectorAll('[data-read-block]')||[]){
    blocks[Number(el.dataset.readBlock)]=el;
  }
  return blocks;
}

// Read the same visible text on both sides without flattening the live markup.
function textView(blocks){
  const nodes=[];
  let text='',last;
  for(const block of blocks){
    if(!block)continue;
    const root=block.matches('details')?block.querySelector('summary'):block;
    const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
    while(walker.nextNode()){
      const node=walker.currentNode,el=node.parentElement;
      if(!node.length||el.closest('button,.chart,.sound,.illustration,.comment-media,.question-mark,.muted'))continue;
      const region=el.closest('th,td,p,li')||root;
      if(last&&region!==last)text+='\n';
      last=region;
      nodes.push({node,start:text.length});
      text+=node.data;
    }
  }
  return {text,nodes};
}

// The quote/clipboard text must stay identical to the current revision.
function deletion(old){
  const el=document.createElement('del');
  el.className='read-del';
  el.dataset.old=old;
  el.setAttribute('aria-label','已删除 '+old);
  return el;
}

function markText(view,ranges,tag,empty){
  const {nodes}=view;
  if(!nodes.length){
    if(ranges[0]?.old){
      const el=deletion(ranges[0].old);
      if(empty)empty.append(el);else tag.after(el);
    }
    return;
  }
  // Work backwards so earlier offsets remain valid when a text node splits.
  let anchor=nodes.length-1;
  for(const {start,end,old} of ranges.reverse()){
    while(anchor>0&&nodes[anchor].start>start)anchor--;
    for(let i=anchor;i<nodes.length&&(i===anchor||nodes[i].start<end);i++){
      const {node,start:offset}=nodes[i];
      const left=Math.min(node.length,Math.max(0,start-offset));
      const right=Math.min(node.length,end-offset);
      if(right>left){
        if(right<node.length)node.splitText(right);
        const part=left?node.splitText(left):node;
        const ins=document.createElement('ins');
        ins.className='read-ins';
        part.replaceWith(ins);
        ins.append(part);
        if(!tag.destination||ins.compareDocumentPosition(tag.destination)&Node.DOCUMENT_POSITION_FOLLOWING)
          tag.destination=ins;
        if(i===anchor&&old)ins.before(deletion(old));
      }else if(i===anchor&&old){
        if(left===node.length)node.after(deletion(old));
        else node.splitText(left).before(deletion(old));
      }
    }
  }
}

// Adjacent changed cells and lines may contain each other's old values.
// Keep their offsets independent even if the surrounding Markdown is one block.
function compareBlocks(previous,present,tag){
  if(previous.length===present.length&&present.length>1){
    for(let i=0;i<present.length;i++)compareBlocks([previous[i]],[present[i]],tag);
    return;
  }
  const a=previous[0],b=present[0];
  if(previous.length===1&&present.length===1&&a&&b){
    if(a.matches('.table-scroll')&&b.matches('.table-scroll')){
      const rows=[...a.querySelectorAll('tr')],current=[...b.querySelectorAll('tr')];
      const keys=list=>list.map(r=>JSON.stringify([...r.cells].map(c=>c.textContent)));
      const groups=rows.length===current.length?[{oldIndex:0,index:0,old:rows,next:current}]:edits(keys(rows),keys(current));
      for(const group of groups){
        if(group.group||group.old.length&&group.old.length!==group.next.length)continue;
        group.next.forEach((_,i)=>{
          const cells=current[group.index+i].cells;
          const old=group.old.length?rows[group.oldIndex+i].cells:[];
          if(old.length&&old.length!==cells.length)return;
          [...cells].forEach((cell,j)=>compareBlocks(old[j]?[old[j]]:[],[cell],tag));
        });
      }
      return;
    }
    if(a.matches('pre')&&b.matches('pre')){
      const lines=a.textContent.split('\n'),now=b.textContent.split('\n');
      if(lines.length===now.length){
        const ranges=[];
        let offset=0;
        now.forEach((line,i)=>{
          for(const r of textEdits(lines[i],line)||[])
            ranges.push({...r,start:r.start+offset,end:r.end+offset});
          offset+=line.length+1;
        });
        markText(textView(present),ranges,tag);
        return;
      }
    }
  }
  const view=textView(present);
  const ranges=textEdits(textView(previous).text,view.text);
  if(ranges)markText(view,ranges,tag,b?.matches('td,th')?b:null);
}

function node(tag,text,cls){
  const el=document.createElement(tag);
  if(cls)el.className=cls;
  el.textContent=text;
  return el;
}
const display=value=>typeof value==='string'?value:JSON.stringify(value,null,2);
function evidence(host,change,base){
  if(change.kind==='archive'){
    host.append(node('p',change.label||'归档状态已变化'),node('small','仅归档状态变化，正文和原件仍保留。'));
    return;
  }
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
  detail.querySelectorAll('.read-tag,.read-del').forEach(el=>el.remove());
  detail.querySelectorAll('.read-ins').forEach(el=>el.replaceWith(...el.childNodes));
  detail.querySelectorAll('[data-read-change]').forEach(el=>delete el.dataset.readChange);
  detail.classList.remove('hide-changes','show-deletions');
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
    return tag;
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
    if(kind==='archive'){
      const tag=point(summary||host,label,change,false,'inside',false);
      tag.destination=host;
      continue;
    }
    if(kind==='new_report')reports++;
    if(kind==='markdown'||change.path)rbReader.hydrate(doc);
    if(kind==='markdown'){
      try{
        const omitTitle=run&&!item;
        const blocks=text=>rbReader.blocks(text,omitTitle);
        const groups=edits(blocks(before),blocks(after));
        if(!groups.length){
          point(doc||host,'正文源码有变化 · 原文',change,false,'end');
          continue;
        }
        const template=document.createElement('template');
        template.innerHTML=rbReader.renderMarkdown(before,key,omitTitle,{id:key,comparison:true});
        const previous=blocksByIndex(template.content),present=blocksByIndex(doc);
        for(const {old,next,index,oldIndex,group} of groups){
          const target=present[index];
          const changed=present.slice(index,index+next.length);
          const title=group?'区域有变化 · 原文':!next.length?'已删除 · 原文':!old.length?'新增':'已修改 · 原文';
          const info={key,before:old.join('\n\n'),after:next.join('\n\n')};
          const position=!target?'end':target.matches('li')?'inside':'before';
          const tag=point(target||doc||host,title,info,false,position,false);
          for(const el of changed)if(el)el.dataset.readChange='text';
          if(!group)compareBlocks(previous.slice(oldIndex,oldIndex+old.length),changed,tag);
        }
      }catch{point(host,'正文无法逐段比较 · 查看原文',change,false,'end');}
    }else if(kind==='media'){
      const media=[...doc?.querySelectorAll('[data-path]')||[]].find(el=>el.dataset.path===change.path);
      if(media)point(media.closest('.comment-media')||media,label,change,!change.original);
      else point(doc||host,label,change,false,'end');
    }else if(kind==='field'){
      const caption=label+' · 已修改';
      const field=[...host.querySelectorAll(':scope>.detail-data th')].find(th=>th.textContent===(label==='使用'?'登记的输入':label));
      const target=field?.nextElementSibling||summary;
      const tag=point(target||$('record-title'),caption,change,false,target?'inside':'before',false);
      const content=label==='状态'?summary?.querySelector('.state'):
        label==='运行标题'?summary?.querySelector('strong'):field?.nextElementSibling;
      if(content&&typeof before==='string'&&typeof after==='string'&&after){
        const view=textView([content]);
        if(view.text.endsWith(after)){
          const ranges=textEdits(view.text.slice(0,-after.length)+before,view.text);
          if(ranges)markText(view,ranges,tag);
        }
      }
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
    const destination=target.destination||target;
    for(let el=destination.closest('details');el;el=el.parentElement.closest('details'))el.open=true;
    count.textContent=(index+1)+' / '+points.length;
    destination.scrollIntoView({block:'center'});
    target.focus({preventScroll:true});
  }
  const prev=button('上一处',()=>navigate(-1)),next=button('下一处',()=>navigate(1));
  const modes=node('div','','switch');
  modes.setAttribute('role','group');
  modes.setAttribute('aria-label','变化显示方式');
  const simple=button('简易显示',()=>mode(false)),detailed=button('详细 Diff',()=>mode(true));
  function mode(showOld){
    $('detail').classList.toggle('show-deletions',showOld);
    simple.setAttribute('aria-pressed',String(!showOld));
    detailed.setAttribute('aria-pressed',String(showOld));
  }
  simple.className=detailed.className='';
  modes.append(simple,detailed);
  mode(false);
  const toggle=button('隐藏高亮',()=>{
    const hide=$('detail').classList.toggle('hide-changes');
    prev.disabled=next.disabled=simple.disabled=detailed.disabled=hide;
    toggle.textContent=hide?'显示高亮':'隐藏高亮';
  });
  bar.append(modes,prev,count,next,toggle);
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

export const reading={open,directory,matches,filtered,empty,
  dot:row=>row.id.startsWith('E')&&!row.deleted&&rbReader.page.tab==='E'&&!rbReader.starter&&unread(row)?'data-unread aria-description="未阅"':''};
