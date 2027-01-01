import {api, bar, button} from './controls.js';
import {textEdits} from './reading.js';
import {openRuleTests} from './rule-tests.js';

const post=(action,body)=>api('/api/owner/autocheck/proposals/'+action,body);
const read=body=>post('read',body);
let generation=0;

export async function updateBadge(){
  const badge=document.getElementById('rule-badge');
  if (!badge || document.hidden) return;
  const token=++generation;
  try {
    const {count}=await read({count_only:true});
    if (token!==generation) return;
    badge.hidden=!count;
    badge.textContent=count+' 份规则提案待审 · 查看审批';
    badge.title='';
  } catch {
    if (token===generation) badge.title='查询失败，点击查看或重新聚焦后重试';
  }
}

export function installBadge(trigger,open){
  const badge=button('',open);
  badge.id='rule-badge';
  badge.hidden=true;
  trigger.after(badge);
  window.addEventListener('focus',updateBadge);
  document.addEventListener('visibilitychange',updateBadge);
  setInterval(updateBadge,30000);
  updateBadge();
}

function add(host,tag,text,style){
  const el=document.createElement(tag);
  el.textContent=text;
  if (style) el.className=style;
  host.append(el);
  return el;
}

function compare(host,change,next,show){
  host.replaceChildren();
  if(!show){
    host.textContent=next;
    return;
  }
  if(!change.id){
    add(host,'ins',next);
    return;
  }
  const before=change.original;
  if(typeof before!=='string'||!before){
    host.textContent=next;
    return;
  }
  const ranges=textEdits(before,next);
  if(!ranges){
    add(host,'small','无法逐字比较 · 原文');
    add(host,'del',before);
    add(host,'small','新稿');
    add(host,'ins',next);
    return;
  }
  let cursor=0;
  for(const {start,end,old} of ranges){
    host.append(next.slice(cursor,start));
    if(old)add(host,'del',old);
    if(end>start)add(host,'ins',next.slice(start,end));
    cursor=end;
  }
  host.append(next.slice(cursor));
}

function disclosure(block,title){
  const details=add(block,'details','');
  add(details,'summary',title);
  return add(details,'p','','rule-preview');
}

function comparison(block,change,result,toggle){
  const original=typeof change.original==='string'&&change.original.length>0;
  if(change.id&&!original)add(block,'small','缺少提交时原文，无法比较。');
  if(result){
    add(block,'strong',result.accepted?'已采用 '+result.id+(result.edited?' · 修改后采用':''):'未采用 · 仅为建议');
  }
  const caption=add(block,'small','');
  const preview=add(block,'p','','rule-preview');
  if(change.id&&original)disclosure(block,'提交时原文').textContent=change.original;
  if(change.current!=null&&change.current!==change.original){
    add(block,'small','当前规则');
    add(block,'p',change.current);
  }
  let suggestion,suggestionMode;
  return (draft,selected)=>{
    const next=result?.accepted?result.text:draft??change.text;
    const show=toggle.getAttribute('aria-checked')==='true';
    caption.textContent=draft===undefined?'':selected?'拟采用预览':'未勾选 · 草稿不会采用';
    compare(preview,change,next,show);
    if(next!==change.text){
      suggestion??=disclosure(block,'Agent 原建议');
      if(suggestionMode!==show)compare(suggestion,change,change.text,show);
      suggestionMode=show;
    }else if(suggestion){
      suggestion.parentElement.remove();
      suggestion=null;
      suggestionMode=undefined;
    }
  };
}

function copyPreview(event){
  const selection=window.getSelection();
  if(!selection?.rangeCount||selection.isCollapsed||event.target.closest('textarea'))return;
  const range=selection.getRangeAt(0);
  const root=range.commonAncestorContainer;
  const element=root.nodeType===1?root:root.parentElement;
  if(!element?.closest('.rule-preview'))return;
  event.preventDefault();
  if(element.closest('del,small'))return;
  const fragment=range.cloneContents();
  fragment.querySelectorAll('del,small').forEach(node=>node.remove());
  event.clipboardData.setData('text/plain',fragment.textContent);
}

export function proposals(form,dirty,reload,open){
  const panel=document.createElement('details');
  panel.className='rule-proposals';
  panel.oncopy=copyPreview;
  form.before(panel);
  add(panel,'summary','规则提案');
  const controls=bar();
  panel.append(controls);
  const message=add(panel,'p','');
  message.setAttribute('role','status');
  const body=add(panel,'div','');
  let version=0;
  controls.append(button('待审提案',()=>list(false)),button('处理历史',()=>list(true)));
  panel.ontoggle=()=>{
    body.replaceChildren();
    message.textContent='';
    version++;
    if(panel.open) list(false);
  };
  panel.open=open;

  async function list(history,expand=true){
    const token=++version;
    body.textContent='读取中…';
    try{
      const {proposals}=await read(history?{status:'全部'}:{});
      if(token!==version)return;
      const rows=proposals.filter(r=>!history || r.status!=='待审');
      body.textContent=rows.length?'':history?'暂无处理记录':'暂无待审提案';
      for(const row of rows){
        const link=button(row.id+' · '+row.status+' · '+row.count+' 条 · '+row.reason,()=>show(row.id));
        body.append(link);
      }
      if(!history && expand && rows.length===1)await show(rows[0].id);
    }catch(error){if(token===version)body.textContent=error.message;}
  }

  async function show(id){
    const token=++version;
    body.textContent='读取中…';
    message.textContent='';
    try{
      const item=await read({id});
      if(token!==version)return;
      body.replaceChildren();
      const pending=item.status==='待审';
      add(body,'strong',id+' · '+item.status+' · '+item.count+' 条');
      add(body,'p',item.reason);
      add(body,'small',item.at+' · 提交时版本 '+item.policy_rev+
        (pending?' · 当前版本 '+(item.current_rev??'不可用'):' · '+item.at_decided+
          (item.applied_rev?' · 批准版本 '+item.applied_rev:'')));
      const rows=[],previews=[];
      const toggle=button('显示差异',()=>{
        toggle.setAttribute('aria-checked',String(toggle.getAttribute('aria-checked')!=='true'));
        key.hidden=toggle.getAttribute('aria-checked')!=='true';
        for(const render of previews)render();
      });
      toggle.setAttribute('role','switch');
      toggle.setAttribute('aria-checked','true');
      toggle.onmousedown=e=>e.preventDefault();
      const toolbar=bar();
      toolbar.append(toggle);
      body.append(toolbar);
      const key=add(body,'small','','rule-key');
      add(key,'del','删除');
      add(key,'ins','新增');
      if(item.evaluation_id){
        body.append(button('查看评测 '+item.evaluation_id,()=>{
          const alternatives=item.changes.map((change,i)=>({
            ruleId:change.id||'NEW',
            candidate:{text:pending?rows[i].text.value:(item.results[i]?.text||change.text)}
          }));
          openRuleTests({ruleId:alternatives[0].ruleId,evaluationId:item.evaluation_id,
            expectedCandidates:alternatives,referenceLabel:'规则提案 '+id+' 的当前文字'});
        }));
      }
      if(pending)toolbar.append(button('全选可用项',()=>{
        for(const row of rows)row.check.checked=!row.check.disabled;
        recount();
      }));
      for(const change of item.changes){
        const block=add(body,'section','');
        const title=change.index+'. '+(change.id?'建议修改 '+change.id:'新增'+(pending?' · 保存后启用':''));
        const label=add(block,'label','');
        const check=document.createElement('input');
        check.type='checkbox';
        check.disabled=!!change.blocked;
        if(pending)label.append(check);
        label.append(title);
        if(change.blocked)add(block,'small',change.blocked,'form-error');
        const render=comparison(block,change,pending?null:item.results[change.index-1],toggle);
        render();
        if(!pending){
          previews.push(()=>render());
          continue;
        }
        const text=add(block,'textarea','');
        text.value=change.text;
        text.setAttribute('aria-label','第 '+change.index+' 项最终文字');
        text.maxLength=2000;
        text.hidden=true;
        const refresh=()=>render(text.hidden?undefined:text.value,check.checked);
        previews.push(refresh);
        text.oninput=refresh;
        const edit=button('修改文字',()=>{text.hidden=false;refresh();text.focus();});
        block.append(edit);
        if(!change.blocked)block.append(button('试跑此建议',()=>{
          const currentText=text.hidden?change.text:text.value;
          const candidate=Object.assign({text:currentText},change.scope?{scope:change.scope}:{});
          openRuleTests({ruleId:change.id||'NEW',candidate,candidateOrigin:'来自待审规则提案 '+id});
        }));
        rows.push({check,text,edit,change,refresh});
        check.onchange=recount;
      }
      if(!pending)return;
      const count=add(body,'p','');
      const actions=bar();
      const approve=button('',()=>decide(false),true);
      actions.append(approve,button('全部不接受',()=>decide(true)),button('稍后处理',()=>{panel.open=false;}));
      body.append(actions);
      const error=add(body,'p','','form-error');
      function recount(){
        const chosen=rows.filter(r=>r.check.checked).length;
        for(const {check,text,edit,refresh} of rows){
          if(!text.hidden&&text.disabled===check.checked)refresh();
          edit.hidden=!check.checked;
          text.disabled=!check.checked;
        }
        count.textContent='已选 '+chosen+'/'+rows.length+'，保存后另外 '+(rows.length-chosen)+' 条将不采用';
        approve.textContent='批准并保存 '+chosen+' 条';
        approve.disabled=!chosen;
      }
      recount();
      async function decide(reject){
        if(!reject && dirty()){
          error.textContent='请先保存策略或关闭设置放弃手动修改，再重新查看提案。';
          return;
        }
        const accept=rows.filter(r=>r.check.checked).map(({change,text})=>
          text.value===change.text?{index:change.index}:{index:change.index,text:text.value});
        error.textContent='';
        panel.inert=true;
        form.inert=true;
        try{
          const result=await post('decide',reject?{id,reject:true}:{id,policy_rev:item.current_rev,accept});
          updateBadge();
          message.textContent=id+' · '+result.status;
          if(!reject){
            const saved=await reload();
            message.textContent+=' · 规则已保存'+(saved.mode==='off'?'，当前仍不检查':'');
          }
          await list(false,false);
          panel.scrollIntoView({block:'nearest'});
        }catch(e){
          error.textContent=e.message;
          error.append(button('重新查看',()=>show(id)));
        }finally{
          panel.inert=false;
          form.inert=false;
        }
      }
    }catch(e){if(token===version)body.textContent=e.message;}
  }
}
