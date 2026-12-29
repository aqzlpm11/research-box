import {api,button} from './controls.js';

const load = body => api('/api/owner/autocheck/history',body);
const operations = {experiment:'登记实验',run:'登记运行',asset:'登记资产',edit:'编辑',update:'更新',
  report:'报告',attach:'附件',location:'位置',delete:'删除',restore:'恢复',handoff:'交接'};

function add(parent,tag,text) {
  const el=document.createElement(tag);
  el.textContent=text;
  parent.append(el);
  return el;
}
function result(host,row) {
  const [type,icon,label]=forced(row)?['forced','↗','强行写入']:
    row.written && row.outcome==='fallback'?['fallback','⚠','故障放行']:
    row.verdict==='reject'?['reject','×','拒绝']:
    row.verdict==='allow'?['allow','✓','通过']:
    ['failed','!',row.verdict==='skipped'?'跳过后未写入':'检查失败'];
  const badge=add(host,'strong','');
  badge.className='review-badge '+type;
  add(badge,'span',icon).setAttribute('aria-hidden','true');
  badge.append(' '+label);
  const state=add(host,'span',row.written?'已写入':'未写入');
  if(!row.written)state.className='form-error';
}
function forced(row) {
  return row.written && row.outcome==='overridden';
}
function duration(row) {
  if(row.ledger)return '未记录';
  const ms=row.elapsed_ms;
  return ms==null?'未调用':ms<1000?ms+' ms':(ms/1000).toFixed(1)+' s';
}
function tokens(row,key) {
  if(row.ledger)return '未记录';
  return row.elapsed_ms==null?'未调用':row.usage[key]??'未提供';
}
function detail(host,row,modes) {
  host.replaceChildren();
  result(host,row);
  add(host,'p',[row.at,row.project,row.target,operations[row.op]||row.op,row.request_id].filter(Boolean).join(' · '));
  if(forced(row)) {
    add(host,'p',[modes[row.mode],'策略版本 '+row.policy_rev,'沿用前次请求，本次未调用模型。'].join(' · '));
    if(row.ledger)add(host,'p','由入账记录补充');
    return;
  }
  add(host,'p',[row.alias,modes[row.mode],'策略版本 '+row.policy_rev,duration(row)].filter(Boolean).join(' · '));
  add(host,'p','Token　输入 '+tokens(row,'prompt_tokens')+' · 输出 '+tokens(row,'completion_tokens')+' · 合计 '+tokens(row,'total_tokens'));
  if (row.reason || row.error) add(host,'p',[row.reason,row.error].filter(Boolean).join(' · ')).className='form-error';
  for (const issue of row.output?.issues||[])
    add(host,'p',[issue.rule_id,issue.field,issue.reason,issue.suggestion].join(' · '));
  function block(title,text) {
    const section=add(host,'details','');
    add(section,'summary',title);
    add(section,'pre',typeof text==='string'?text:JSON.stringify(text,null,2));
  }
  if(row.ledger || row.compact) {
    add(host,'p',row.ledger?'由入账记录补充，未保存完整审查明细。调用、输入和输出未记录。':'明细已精简');
    return;
  }
  if(Array.isArray(row.messages)) {
    block('输入 · 系统提示与规则',row.messages[0].content);
    block('输入 · 待审材料',JSON.parse(row.messages[1].content));
  } else add(host,'p','输入 · '+(row.messages||'未调用模型'));
  if(row.output) block('输出 · 模型判断',row.output);
  else add(host,'p','输出 · '+(row.elapsed_ms==null?'未调用模型':row.error||'未收到有效响应'));
}

export function reviewHistory(pane,modes) {
  const refresh=button('刷新',show);
  const controls=add(pane,'div','');
  const label=add(controls,'label','最近保留 ');
  const count=add(label,'input','');
  Object.assign(count,{type:'number',min:1,step:1,required:true});
  count.style.width='12em';
  count.oninput=()=>count.setCustomValidity('');
  label.append(' 条 ');
  const status=add(pane,'small','');
  const save=button('保存数量',async()=>{
    if(!/^\d+$/.test(count.value)||!Number.isSafeInteger(count.valueAsNumber))
      count.setCustomValidity('请输入正整数，最大安全整数为 9007199254740991');
    if(!count.reportValidity())return;
    save.disabled=true;
    try {
      const {limit}=await api('/api/owner/autocheck/history/limit',{limit:count.valueAsNumber});
      await show();
      status.textContent='已保存 · 最近 '+limit+' 条';
    } catch(error){status.textContent=error.message;}
    finally {save.disabled=false;}
  });
  controls.append(save,refresh);
  add(pane,'p','仅库主可见，含未入账材料。按数量保留摘要。输入输出明细合计最多 8 MiB，较早的明细会精简。调小后淘汰的明细无法恢复，账本不变。调大可补回强行写入和故障放行摘要。');
  const area=add(pane,'div','');
  area.className='review-log';
  let generation=0;
  async function show() {
    const token=++generation;
    area.textContent='读取中…';
    try {
      status.textContent='';
      const {items,limit,warning}=await load({});
      if(token!==generation)return;
      area.replaceChildren();
      count.value=limit;
      count.setCustomValidity('');
      if(warning)add(area,'p',warning).className='form-error';
      if(!warning&&!items.length) area.textContent='暂无 AutoCheck 记录。开启建议或强制检查后，Agent 提交科研记录时会在这里留下记录。';
      let start=0;
      const more=button('显示更多',batch);
      function batch() {
        more.remove();
        for(const row of items.slice(start,start+100))appendRow(row);
        start+=100;
        if(start<items.length)area.append(more);
      }
      batch();
      function appendRow(row) {
        const el=add(area,'details','');
        const summary=add(el,'summary','');
        add(summary,'small',row.at.slice(5,19).replace('T',' '));
        add(summary,'span',[row.target,operations[row.op]||row.op].filter(Boolean).join(' · '));
        result(summary,row);
        add(summary,'small',forced(row)?'模型未调用':duration(row)+'　Token '+tokens(row,'total_tokens'));
        const body=add(el,'div','');
        el.ontoggle=async()=>{
          if(!el.open || body.childElementCount)return;
          body.textContent='读取中…';
          try {detail(body,await load({id:row.id}),modes);}
          catch(error){body.textContent=error.message;}
        };
      }
    } catch(error) {if(token===generation)area.textContent=error.message;}
  }
  return show;
}
