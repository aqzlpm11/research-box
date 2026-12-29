import {api,button,dialog} from './controls.js';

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
  const [type,icon,label]=row.paired?['forced','↗','拒绝后强行写入']:forced(row)?['forced','↗','强行写入']:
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
    add(host,'p','Agent 理由 · '+(row.override_reason||(row.legacy?'旧版未记录':'未保存理由')));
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
    block('输入 · 系统提示与规则',row.messages[0]?.content||'旧版未记录');
    const text=row.messages[1]?.content;
    try{block('输入 · 待审材料',JSON.parse(text));}catch{block('输入 · 待审材料',text);}
  } else add(host,'p','输入 · '+(row.messages||'未调用模型'));
  if(row.output) block('输出 · 模型判断',row.output);
  else add(host,'p','输出 · '+(row.elapsed_ms==null?'未调用模型':row.error||'未收到有效响应'));
}

const request=(action,data)=>api('/api/owner/autocheck/'+action,data);
const ratio=r=>r.participated?(100*r.triggered/r.participated).toFixed(1)+'%':'—';
const size=n=>(n/1048576).toFixed(2)+' MiB';
function options(parent,title,values){
  const select=add(parent,'select','');
  select.setAttribute('aria-label',title);
  for(const [value,label] of values)select.add(new Option(label,value));
  return select;
}

function filters(host,refresh){
  const controls=add(host,'div','');
  controls.className='action-bar review-filter';
  const days=options(controls,'统计时间',[[0,'全部时间'],...[7,30,90].map(n=>[n,'近 '+n+' 天'])]);
  const project=options(controls,'筛选项目',[['','全部项目']]);
  const op=options(controls,'筛选动作',[['','全部动作']]);
  controls.onchange=event=>{event.stopPropagation();refresh();};
  return {controls,params(){
    return {days:Number(days.value),...(project.value&&{project:project.value}),...(op.value&&{op:op.value})};
  },update(data){
    for(const [select,list] of [[project,data.projects],[op,data.ops]]){
      const current=select.value;
      select.length=1;
      for(const value of list)select.add(new Option(select===op?operations[value]||value:value,value));
      select.value=current;
    }
  }};
}

function appendRow(area,row,modes,mark){
  const el=add(area,'details','');
  const summary=add(el,'summary','');
  add(summary,'small',row.at.slice(0,19).replace('T',' '));
  add(summary,'span',[row.project,row.target,operations[row.op]||row.op].filter(Boolean).join(' · '));
  result(summary,row);
  add(summary,'small',forced(row)&&!row.paired?'模型未调用':duration(row)+'　Token '+tokens(row,'total_tokens'));
  if(row.paired||mark){
    const note=add(summary,'small','');
    note.className='review-note';
    if(row.paired)add(note,'span',row.rejected_at+' 拒绝 · 未写入 · 模型调用 1 次');
    for(const issue of row.issues||[])add(note,'span',[issue.rule_id,issue.field,issue.reason,issue.suggestion].filter(Boolean).join(' · '));
    if(row.paired)add(note,'strong',row.at+' · Agent 理由 · '+(row.override_reason||'未保存理由'));
    if(mark)add(note,'span',[modes[row.mode],row.alias,'策略版本 '+row.policy_rev,{valid:'有效',mistaken:'误判'}[row.mark]].filter(Boolean).join(' · '));
  }else if(forced(row))add(summary,'small',row.rule_ids?.length?'未能关联原拒绝':'检查故障后跳过');
  const body=add(el,'div','');
  el.ontoggle=async()=>{
    if(!el.open || body.childElementCount)return;
    body.textContent='读取中…';
    try{
      const ids=row.paired?[row.original_id,row.id]:[row.id];
      const records=await Promise.all(ids.map(id=>load({id})));
      body.replaceChildren();
      if(mark)for(const [value,label] of [['valid','有效'],['mistaken','误判'],['','撤销标记']])
        body.append(button(label,()=>mark(row,value)));
      for(const item of records)detail(add(body,'section',''),item,modes);
    }catch(error){body.textContent=error.message;}
  };
}

function pages(host,modes,action,mark){
  const info=add(host,'p','');
  const area=add(host,'div','');
  area.className='review-log';
  let generation=0;
  return async function show(params,update,cursor){
    const token=++generation;
    if(!cursor)area.replaceChildren();
    info.textContent='读取中…';
    try{
      const data=await request(action,{...params,...(cursor&&{cursor})});
      if(token!==generation)return;
      update?.(data);
      info.textContent=action==='history'?
        '全库 '+data.total+' 条展示记录 · '+data.attempts+' 次尝试 · 最早 '+(data.first||'—')+
        ' · 明细 '+size(data.detail_bytes)+' · 数据库 '+size(data.database_bytes)+
        (data.migrated!=null?' · 已迁移 '+data.migrated+' 条':' · 无已导入快照'):
        '按动作触发 · '+(Object.entries(data.distribution).map(([op,n])=>(operations[op]||op)+' '+n).join(' / ')||'—');
      if(data.warning)add(info,'span',' '+data.warning).className='form-error';
      area.querySelector('.more')?.remove();
      if(!data.items.length&&!cursor)add(area,'p','暂无匹配记录');
      for(const row of data.items)appendRow(area,row,modes,mark);
      if(data.cursor){
        const more=button('显示更多',()=>show(params,update,data.cursor));
        more.classList.add('more');area.append(more);
      }
    }catch(error){if(token===generation)info.textContent=error.message;}
  };
}

export function reviewHistory(pane,modes){
  const f=filters(pane,refresh);
  f.controls.append(button('刷新',refresh));
  add(pane,'small','仅库主可见。含未入账材料，长期保存在本机，不自动淘汰。请注意磁盘空间和备份。每页 100 条。');
  const show=pages(pane,modes,'history');
  function refresh(){return show(f.params(),f.update);}
  return refresh;
}

export function statistics(table,list,modes){
  const host=document.createElement('div');
  table.before(host);
  const f=filters(host,refresh);
  f.controls.append(button('刷新统计',refresh));
  const note=add(host,'small','');
  const history=add(host,'div','');
  let generation=0,data;
  function paint(){
    for(const row of list.rows){
      const id=row.readRule().id;
      if(!id||!row.stats)continue;
      const record=data?.versions.find(r=>r.rule===id&&r.text===row.savedText);
      const unknown=data?.versions.some(r=>r.rule===id&&r.text===null&&r.version!=='unknown');
      const counts=record||{participated:0,triggered:0,overridden:0};
      const text=!data||(!record&&unknown)?'统计不可用':
        '参与 '+counts.participated+' · 触发 '+counts.triggered+' · '+ratio(counts)+' · 强写 '+counts.overridden;
      row.stats.replaceChildren(button(text,()=>cases(id,record?.version)));
      if(row.readRule().text!==row.savedText)add(row.stats,'small','按已保存文字统计');
    }
  }
  async function refresh(){
    const token=++generation;
    note.textContent='读取统计…';
    try{
      const result=await request('stats',f.params());
      if(token!==generation)return;
      data=result;f.update(data);
      note.textContent='按已保存文字归组 · 最早可统计日 '+(data.earliest||'—')+'。参与表示随有效审查送出。'+(data.warning||'');
      history.replaceChildren();
      const ids=[...new Set([...data.versions.map(r=>r.rule),...Object.keys(data.unpaired)])];
      if(ids.length){
        const select=options(history,'规则历史',ids.map(id=>[id,id]));
        history.append(button('查看规则历史',()=>cases(select.value)));
      }
      paint();
    }catch(error){if(token===generation){note.textContent=error.message;data=null;history.replaceChildren();paint();}}
  }
  function cases(rule,version){
    if(!data)return;
    const panel=dialog(rule+' · 触发案例');
    const scope=f.params();
    const versions=data.versions.filter(r=>r.rule===rule);
    const select=options(panel.body,'规则文字版本',[['','全部文字版本'],...versions.map(r=>[r.version,r.version==='unknown'?'历史版本未知':r.version.slice(0,8)])]);
    select.value=version||'';
    const compare=add(panel.body,'div','');
    const show=pages(panel.body,modes,'cases',async(row,mark)=>{
      try{
        await request('feedback',{rule,id:row.hit_id,previous:row.mark,mark});
        await refresh();
        if(data){versions.splice(0,versions.length,...data.versions.filter(r=>r.rule===rule));draw();}
      }catch(error){panel.error.textContent=error.message;}
    });
    function draw(){
      compare.replaceChildren();
      if(!select.value){
        const totals={participated:0,triggered:0,overridden:0,valid:0,mistaken:0};
        for(const r of versions)if(r.version!=='unknown')
          for(const k in totals)totals[k]+=r[k];
        add(compare,'p','已知版本合计 · 参与 '+totals.participated+' · 触发 '+totals.triggered+
          ' · '+ratio(totals)+' · 强写 '+totals.overridden+' · 有效 '+totals.valid+' · 误判 '+totals.mistaken);
      }
      for(const r of versions){
        const line=add(compare,'p','');
        if(select.value===r.version)line.className='selected-version';
        const count=r.version==='unknown'?'参与未知 · 触发 '+r.triggered:
          '参与 '+r.participated+' · 触发 '+r.triggered+' · '+ratio(r);
        add(line,'strong',r.version.slice(0,8)+' · '+(r.text||'文字未保存'));
        add(line,'div',[r.start,r.end,count,'强写 '+r.overridden,'有效 '+r.valid,'误判 '+r.mistaken].filter(Boolean).join(' · '));
      }
      if(data.unpaired[rule])add(compare,'p','未能关联的强行写入 '+data.unpaired[rule]+' 次');
      show({...scope,rule,...(select.value&&{version:select.value})});
    }
    select.onchange=draw;draw();
  }
  return {refresh,paint};
}
