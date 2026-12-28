import {api, bar, button} from './controls.js';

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

export function proposals(form,dirty,reload,open){
  const panel=document.createElement('details');
  panel.className='rule-proposals';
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
      const rows=[];
      if(pending)body.append(button('全选可用项',()=>{
        for(const row of rows)row.check.checked=!row.check.disabled;
        recount();
      }));
      for(const change of item.changes){
        const block=add(body,'section','');
        const title=change.index+'. '+(change.id?'修改 '+change.id:'新增'+(pending?' · 保存后启用':''));
        const label=add(block,'label','');
        const check=document.createElement('input');
        check.type='checkbox';
        check.disabled=!!change.blocked;
        if(pending)label.append(check);
        label.append(title);
        if(change.id){
          add(block,'p','提交时原文 · '+change.original);
          if(pending)add(block,'p','当前文字 · '+(change.current??'不可用'));
        }
        add(block,'p','建议 · '+change.text);
        if(!pending){
          const result=item.results[change.index-1];
          add(block,'p',result.accepted?'已采用 '+result.id+' · '+result.text:'未采用');
          continue;
        }
        if(change.blocked)add(block,'small',change.blocked,'form-error');
        const edit=button('修改文字',()=>{text.hidden=false;text.focus();});
        const text=add(block,'textarea','');
        text.value=change.text;
        text.setAttribute('aria-label','第 '+change.index+' 项最终文字');
        text.maxLength=2000;
        text.hidden=true;
        block.append(edit);
        rows.push({check,text,edit,change});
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
        for(const {check,text,edit} of rows){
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
