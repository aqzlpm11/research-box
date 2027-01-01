import {api,button,dialog} from './controls.js';

const load = body => api('/api/owner/autocheck/history',body);
const operations = {experiment:'登记实验',run:'登记运行',asset:'登记资产',edit:'编辑',update:'更新',
  report:'报告',attach:'附件',location:'位置',delete:'删除',restore:'恢复',handoff:'交接'};
const reused=row=>row.verdict==='reused';

function historyScopes(value){
  if(!value)return '未限定或未记录';
  return Object.entries(value).map(([id,list])=>id+' · '+list.join('、')).join(' / ');
}

function add(parent,tag,text) {
  const el=document.createElement(tag);
  el.textContent=text;
  parent.append(el);
  return el;
}
function result(host,row) {
  const [type,icon,label]=row.paired?['forced','↗','拒绝后强行写入']:forced(row)?['forced','↗','强行写入']:
    reused(row)?['reused','↻','复用通过']:
    row.written && row.outcome==='fallback'?['fallback','⚠','故障放行']:
    row.verdict==='reject'?['reject','×','拒绝']:
    row.verdict==='allow'?['allow','✓','通过']:
    ['failed','!',row.verdict==='skipped'?'跳过后未写入':'检查失败'];
  const badge=add(host,'strong','');
  badge.className='review-badge '+type;
  add(badge,'span',icon).setAttribute('aria-hidden','true');
  badge.append(' '+label);
  const state=add(host,'span',row.written?'已写入':'未写入');
  state.className='review-state'+(row.written?'':' unwritten');
}
function forced(row) {
  return row.written && row.outcome==='overridden';
}
const shortTime=value=>value?.slice(0,19).replace('T',' ')||'未记录';
function duration(row) {
  const ms=row.elapsed_ms;
  return reused(row)?'本次未调用':row.ledger?'未记录':ms==null?'未调用':ms<1000?ms+' ms':ms/1000+' s';
}
function tokens(row,key) {
  if(reused(row))return '未调用';
  if(row.ledger)return '未记录';
  return row.elapsed_ms==null?'未调用':row.usage?.[key]?.toLocaleString('en-US')??'未提供';
}
function line(host,label,text){
  const el=add(host,'span','');
  el.className='review-line';
  add(el,'b',label);
  add(el,'span',text);
}
function batchLabel(batch){
  return '批次 '+batch.id.slice(0,8).toUpperCase()+' · 第 '+batch.position+'/'+batch.total+' 项';
}
function blocker(item){
  return item.position?'第 '+item.position+' 项 '+(item.target||''):'整批';
}
function batchSummary(batch){
  const {first,count,total,position}=batch;
  const who=!first.position?'':first.position===position?'本项':('同批 '+(first.target||blocker(first)));
  const why=first.rule?'被 '+first.rule+' 拒绝':first.label;
  return [who,why].filter(Boolean).join(' ')+(count>1?'，另有 '+(count-1)+' 项失败':'')+'，'+total+' 项均未写入';
}
function batchReasons(host,row,issues,paired){
  const {batch,failures}=row;
  add(host,'strong',(paired?'首次':'')+'整批未写入原因');
  if(!failures?.length){
    add(host,'p',batchSummary(batch)+'。批次明细缺失。');
    return;
  }
  for(const item of failures){
    const here=item.position===batch.position;
    line(host,blocker(item),item.label+(here?'（本项）':''));
    if(here&&issues.length)continue;
    for(const issue of item.issues||[])line(host,issue.rule_id+' · '+issue.field,issue.reason);
  }
}
function detail(host,row,modes,override) {
  const issues=row.output?.issues||[];
  const batchFailure=row.batch?.first;
  if(override&&row.batch)add(host,'p','首次'+batchLabel(row.batch));
  if(batchFailure)batchReasons(host,row,issues,override);
  const reason=row.reason==='该项通过，整批未写入'?'整批未写入，旧记录未保存批次号和具体失败原因':row.reason;
  const reasons=[...new Set([!batchFailure&&reason,row.error].filter(value=>value && value!=='模型拒绝'))];
  for(const reason of reasons)line(host,row.written?(reused(row)?'复用说明':'检查故障'):'未写入原因',reason);
  if(!batchFailure&&!issues.length&&!reasons.length&&!row.written)line(host,row.verdict==='reject'?'拒绝原因':'未写入原因','未记录');
  for(const issue of issues){
    const section=add(host,'section','');
    section.className='review-issue';
    add(section,'strong',[issue.rule_id,issue.field].filter(Boolean).join(' · '));
    line(section,'拒绝原因',issue.reason);
    line(section,'修改建议',issue.suggestion);
  }
  if(row.ledger||row.compact)
    add(host,'p',row.ledger?'由入账记录补充，未保存完整审查明细。调用、输入和输出未记录。':'明细已精简');
  const last=override||row;
  if(forced(last)){
    if(override?.batch)add(host,'p','重提'+batchLabel(override.batch)+' · 已写入');
    line(host,'Agent 强行写入理由',last.override_reason||(last.legacy?'旧版未记录':'未保存理由'));
    add(host,'p',override?'模型调用 1 次，强行写入沿用原请求。':'沿用前次请求，本次未调用模型。');
  }
  if(reused(row))add(host,'p','复用已有审查通过结果，本次未调用模型，不产生新的用量或模型响应。');
  const call=add(host,'details','');
  add(call,'summary','调用详情');
  const fields=add(call,'dl','');
  function field(label,value){
    add(fields,'dt',label);
    add(fields,'dd',value||'未记录');
  }
  for(const item of override?[row,override]:[row]){
    if(!item.batch)continue;
    const prefix=override?(item===row?'首次':'重提'):'';
    field(prefix+'批次号',item.batch.id);
    if(item.batch_request)field(prefix+'批请求号',item.batch_request);
  }
  field(row.batch?'本项请求号':'请求号',row.request_id);
  field(override?'拒绝时间':'记录时间',row.at);
  if(override)field('强写时间',override.at);
  field('模型别名',row.alias);
  field('检查模式',modes[row.mode]);
  field('策略版本',row.policy_rev?.toString());
  field('历史范围',historyScopes(row.scopes));
  field('耗时',duration(row));
  field('输入 Token',tokens(row,'prompt_tokens'));
  field('输出 Token',tokens(row,'completion_tokens'));
  field('合计 Token',tokens(row,'total_tokens'));
  if(reused(row)||row.ledger||row.compact||forced(row))return;
  function block(title,text){
    const section=add(host,'details','');
    add(section,'summary',title);
    add(section,'pre',typeof text==='string'?text:JSON.stringify(text,null,2));
  }
  if(Array.isArray(row.messages)){
    block('输入 · 系统提示与规则',row.messages[0]?.content||'旧版未记录');
    const text=row.messages[1]?.content;
    try{block('输入 · 待审材料',JSON.parse(text));}catch{block('输入 · 待审材料',text);}
  }else field('输入',row.messages||(row.elapsed_ms==null?'未调用模型':'未记录'));
  if(row.output)block('输出 · 模型判断',row.output);
  else field('输出',row.elapsed_ms==null?'未调用模型':'未收到有效响应');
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
  const heading=add(summary,'span',[row.project,row.target,operations[row.op]||row.op].filter(Boolean).join(' · '));
  heading.className='review-title';
  const state=add(summary,'span','');
  state.className='review-status';
  result(state,row);
  const meta=add(summary,'span','');
  meta.className='review-meta';
  add(meta,'span',shortTime(row.at));
  if(reused(row))add(meta,'span','本次未调用');
  else if(forced(row)&&!row.paired)add(meta,'span',row.ledger?'调用未记录':'模型未调用');
  else{
    add(meta,'span',duration(row));
    add(meta,'span',tokens(row,'total_tokens')+' Token');
  }
  if(row.rule_ids?.length)add(meta,'span',row.rule_ids.join(' · '));
  if(row.batch)add(meta,'span',batchLabel(row.batch));
  if(row.batch?.first)add(summary,'span',batchSummary(row.batch)).className='review-blocker';
  if(row.paired||mark){
    const note=add(summary,'span','');
    note.className='review-note';
    if(row.paired)add(note,'span',shortTime(row.rejected_at)+' 拒绝 · 未写入 · 模型调用 1 次');
    for(const issue of row.issues||[])line(note,[issue.rule_id,issue.field].filter(Boolean).join(' · ')||'原拒绝',
      [issue.reason,issue.suggestion].filter(Boolean).join(' · '));
    if(row.paired)line(note,'Agent 理由',row.override_reason||'未保存理由');
    if(mark)add(meta,'span',[modes[row.mode],row.alias,'策略版本 '+row.policy_rev,{valid:'有效',mistaken:'误判'}[row.mark]].filter(Boolean).join(' · '));
  }else if(forced(row))add(meta,'span',row.rule_ids?.length?'未能关联原拒绝':'检查故障后跳过');
  const body=add(el,'div','');
  el.ontoggle=async()=>{
    if(!el.open || body.childElementCount || body.textContent==='读取中…')return;
    body.textContent='读取中…';
    try{
      const ids=row.paired?[row.original_id,row.id]:[row.id];
      const records=await Promise.all(ids.map(id=>load({id})));
      body.replaceChildren();
      if(mark)for(const [value,label] of [['valid','有效'],['mistaken','误判'],['','撤销标记']])
        body.append(button(label,()=>mark(row,value)));
      detail(body,records[0],modes,records[1]);
      el.classList.add('loaded');
    }catch(error){body.textContent=error.message;}
  };
}

function pages(host,modes,action,mark){
  const info=add(host,'div','');
  info.className='review-info';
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
      if(action==='history'){
        info.textContent='全库 '+data.total+' 条记录 · '+data.attempts+' 次尝试';
        const storage=add(info,'details','');
        add(storage,'summary','存储详情');
        add(storage,'p','最早 '+(data.first||'—')+' · 明细 '+size(data.detail_bytes)+' · 数据库 '+size(data.database_bytes)+
          (data.migrated!=null?' · 已迁移 '+data.migrated+' 条':' · 无已导入快照')+'。每页 100 条。请注意磁盘空间和备份。');
      }else info.textContent='按动作触发 · '+(Object.entries(data.distribution).map(([op,n])=>(operations[op]||op)+' '+n).join(' / ')||'—');
      if(data.warning)add(info,'div',data.warning).className='form-error';
      area.querySelector('.more')?.remove();
      if(!data.items.length&&!cursor)add(area,'p','暂无匹配记录');
      for(const row of data.items)appendRow(area,row,modes,mark);
      if(data.cursor){
        const more=button('显示更多',()=>show(params,update,data.cursor));
        more.classList.add('more');area.append(more);
      }
    }catch(error){if(token===generation){info.replaceChildren();add(info,'div',error.message).className='form-error';}}
  };
}

export function reviewHistory(pane,modes){
  const f=filters(pane,refresh);
  f.controls.append(button('刷新',refresh));
  add(pane,'small','仅库主可见。含未入账材料，长期保存在本机，不自动淘汰。');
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
      note.textContent='按已保存文字归组，仅调整范围仍合并统计。最早可统计日 '+(data.earliest||'—')+'。参与表示随有效审查送出。'+(data.warning||'');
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
