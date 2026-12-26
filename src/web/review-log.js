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
function result(row) {
  const verdict={allow:'通过',reject:'拒绝',skipped:'按建议跳过',unavailable:row.error?.split('，')[0]||'检查失败'};
  return [verdict[row.verdict],row.elapsed_ms==null && '未调用模型',row.outcome==='fallback' && '故障放行',
    row.written?'已写入':'未写入'].filter(Boolean).join(' · ');
}
function duration(row) {
  const ms=row.elapsed_ms;
  return ms==null?'未调用':ms<1000?ms+' ms':(ms/1000).toFixed(1)+' s';
}
function tokens(row,key) {
  return row.elapsed_ms==null?'未调用':row.usage[key]??'未提供';
}
function detail(host,row,modes) {
  host.replaceChildren();
  add(host,'strong',result(row));
  add(host,'p',[row.at,row.project,row.target,operations[row.op]||row.op,row.request_id].filter(Boolean).join(' · '));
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
  if(Array.isArray(row.messages)) {
    block('输入 · 系统提示与规则',row.messages[0].content);
    block('输入 · 待审材料',JSON.parse(row.messages[1].content));
  } else add(host,'p','输入 · '+(row.messages||'未调用模型'));
  if(row.output) block('输出 · 模型判断',row.output);
  else add(host,'p','输出 · '+(row.elapsed_ms==null?'未调用模型':row.error||'未收到有效响应'));
}

export function reviewHistory(pane,modes) {
  const refresh=button('刷新',show);
  pane.append(refresh);
  add(pane,'small','仅库主可见。本机保留最近 50 条、合计最多 8 MiB，含未入账的待审材料。');
  const area=add(pane,'div','');
  area.className='review-log';
  let generation=0;
  async function show() {
    const token=++generation;
    area.textContent='读取中…';
    try {
      const {items}=await load({});
      if(token!==generation)return;
      area.replaceChildren();
      if(!items.length) area.textContent='暂无 AutoCheck 记录。开启建议或强制检查后，Agent 提交科研记录时会在这里留下记录。';
      for(const row of items) {
        const el=add(area,'details','');
        const summary=add(el,'summary','');
        add(summary,'small',row.at.slice(5,19).replace('T',' '));
        add(summary,'span',[row.target,operations[row.op]||row.op].filter(Boolean).join(' · '));
        add(summary,'strong',result(row));
        add(summary,'small',duration(row)+'　Token '+tokens(row,'total_tokens'));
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
