import { proposals } from './rule-proposals.js';
import { createRuleTestEntry, loadTestSummary, openRuleTests } from './rule-tests.js';
import { reviewHistory, statistics } from './review-log.js';
import { $, api, button, bar, dialog, control, choice } from './controls.js';

const modes = {off: '不检查', advisory: '建议', required: '强制', invalid: '配置损坏'};
const readPolicy = () => api('/api/owner/autocheck/read', {});

function editPolicy(rule) { settings(2, rule); }

function settings(index = 0, rule, openProposals=false) {
  const panel = dialog('Research Box 设置');
  panel.el.classList.add('settings-dialog');
  panel.body.className = 'settings-body';
  const tabs = document.createElement('div');
  tabs.className = 'settings-tabs';
  tabs.setAttribute('role', 'navigation');
  tabs.setAttribute('aria-label', '设置分类');
  panel.body.append(tabs);
  const panes = ['连接 Agent', '模型配置', 'AutoCheck 规则', 'AutoCheck 记录', '阅读与图表'].map((title, i) => {
    tabs.append(button(title, () => selectPage(i)));
    const pane = document.createElement('section');
    pane.className = 'settings-pane';
    const heading = document.createElement('h3');
    heading.textContent = title;
    pane.append(heading);
    panel.body.append(pane);
    return pane;
  });
  panes[2].append(panel.error);
  const loadHistory = reviewHistory(panes[3],modes);
  function selectPage(page, id) {
    if (page!==1) panes[1].clearKey?.();
    panes.forEach((pane, i) => {
      pane.hidden = i !== page;
      tabs.children[i].setAttribute('aria-pressed', String(i === page));
    });
    if (page===3) loadHistory();
    if (page===4&&!panes[4].loading) {
      panes[4].loading=true;
      import('./charts/html.js').then(mod=>mod.htmlSettings(panes[4]))
        .catch(()=>panes[4].append('缺少 HTML 阅读模块'));
    }
    panel.el.rule = id;
    if (id) panel.el.focusRule?.(id);
  }
  selectPage(index, rule);
  const actions = bar();
  const guide = document.createElement('a');
  guide.href = '/connect';
  guide.target = '_blank';
  guide.rel = 'noopener';
  guide.textContent = '完整连接指南';
  const copy = button('复制给 Agent', async () => {
    const text = document.createElement('textarea');
    try {
      const response = await fetch('/connect');
      if (!response.ok) throw Error();
      const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
      text.value = doc.getElementById('agent-prompt').value;
      await navigator.clipboard.writeText(text.value);
      copy.textContent = '已复制';
    } catch {
      if (!text.value) { copy.textContent = '读取失败，重试'; return; }
      text.readOnly = true;
      panes[0].append(text);
      text.select();
    }
  }, true);
  actions.append(copy, guide);
  panes[0].append('将连接说明交给本机 Agent，配置后调用 describe 核对项目和可用操作。', actions);
  readPolicy().then(policy => policyForm(panel, panes, selectPage, policy, openProposals))
    .catch(error => { for (const pane of panes.slice(1)) pane.textContent = error.message; });
}

function effortChoice(parent, value = '') {
  const levels = {'':'模型默认', none:'关闭 · none', minimal:'最低 · minimal', low:'低 · low',
    medium:'中 · medium', high:'高 · high', xhigh:'极高 · xhigh'};
  const field = choice(parent, '推理强度', 'reasoning_effort', Object.keys(levels), value);
  for (const option of field.options) option.textContent = levels[option.value];
  return field;
}

function testButton(read, status, save) {
  const test = button('测试连接', async () => {
    const config = read();
    if (!config) return;
    test.disabled = save.disabled = true;
    status.className = 'muted';
    status.textContent = '测试中…';
    try {
      await api('/api/owner/autocheck/models/test', config);
      if (status.textContent) status.textContent = '连接成功，返回格式符合 AutoCheck 要求。';
    } catch (error) {
      if (status.textContent) {
        status.className = 'form-error';
        status.textContent = error.message;
      }
    } finally {
      test.disabled = save.disabled = false;
    }
  });
  status.setAttribute('role', 'status');
  return test;
}

function modelForm(pane, models, onSaved) {
  pane.append('AutoCheck 支持本机和远程模型。启用后，Agent 提交的待审内容和规则会发送到所选接口。请使用可信服务，远程连接建议使用 HTTPS。');
  const tip = document.createElement('small');
  tip.textContent = '模型默认不传强度参数。可用档位取决于接口。测试连接会发送一次虚构样本，可能产生费用，不保存设置。';
  pane.append(tip);
  const aliases = document.createElement('ul');
  aliases.className = 'model-connections';
  const rows = new Map();
  let editing, generation = 0;
  function display(entry) {
    const row = rows.get(entry.alias) || document.createElement('li');
    if (!rows.has(entry.alias)) {
      aliases.append(row);
      rows.set(entry.alias,row);
    }
    const title = document.createElement('strong');
    title.textContent = entry.alias + (entry.available ? ' · 已配置' : ' · 配置不可用') +
      (entry.reasoning_effort ? ' · '+entry.reasoning_effort : '');
    const status = document.createElement('small');
    const edit = button('编辑', async () => {
      reset();
      const token = generation;
      try {
        const draft = await api('/api/owner/autocheck/models/read',{alias:entry.alias});
        if (token === generation) show(draft);
      } catch (e) {
        status.className='form-error';
        status.textContent=e.message;
      }
    });
    row.replaceChildren(title,edit,testButton(()=>({alias:entry.alias}),status,edit),status);
  }
  models.forEach(display);
  const form = document.createElement('form');
  const alias = control(form, '别名', {required:true, limit:80});
  const url = control(form, '完整 Chat Completions 地址', {required:true, type:'url'});
  url.placeholder = 'https://api.example.com/v1/chat/completions';
  const warning = document.createElement('small');
  warning.textContent = 'HTTP 会明文传输待审内容和认证信息。';
  warning.hidden = true;
  url.oninput = () => { warning.hidden = !/^http:/i.test(url.value.trim()); };
  form.append(warning);
  const name = control(form, '模型名', {required:true});
  const effort = effortChoice(form);
  const timeout = control(form, '超时（秒）', {type:'number', value:'20', required:true});
  timeout.step = 'any';
  timeout.max = '120';
  const key = control(form, 'API Key', {type:'password', limit:4096});
  key.autocomplete = 'new-password';
  key.placeholder = '使用当前 Windows 账户加密保存';
  const auth = document.createElement('small');
  form.append(auth);
  const token = control(form, '使用环境变量 RB_REVIEW_TOKEN', {type:'checkbox'});
  token.onchange = () => {
    key.disabled = token.checked;
    if (token.checked) key.value = '';
  };
  pane.closest('dialog').addEventListener('close',reset);
  pane.clearKey = () => { key.value=''; error.textContent=''; };
  const save = document.createElement('button');
  save.textContent = '保存连接';
  save.className = 'action-button primary-action';
  const error = document.createElement('p');
  error.className = 'form-error';
  const hint = document.createElement('small');
  hint.textContent = '密钥仅在本机加密保存。WebUI 与 stdio 请使用同一 Windows 账户，或为两个进程配置环境变量。';
  function draft() {
    const fields = {url:url.value.trim(), model:name.value.trim(), reasoning_effort:effort.value,
      timeout:Number(timeout.value), ...(key.value ? {api_key:key.value} : {})};
    if (!editing) return {...fields,use_token:token.checked};
    if (!key.value && editing.auth !== 'none' && fields.url !== editing.url) {
      if (!window.confirm('将沿用原凭据访问新地址，请确认你信任该服务。\n原地址 '+editing.url+'\n新地址 '+fields.url)) return;
      fields.confirm_reuse = true;
    }
    return {...fields,alias:editing.alias,revision:editing.revision};
  }
  const test = testButton(() => url.reportValidity() && name.reportValidity() &&
    timeout.reportValidity() && draft(), error, save);
  const actions = bar();
  actions.append(button('取消',reset),test,save);
  form.append(hint, actions, error);
  form.oninput = () => { error.textContent = ''; };
  form.hidden = true;
  function reset() {
    generation++;
    editing = null;
    form.reset();
    pane.clearKey();
    key.disabled = false;
    form.hidden = true;
    add.hidden = false;
  }
  function show(entry) {
    editing = entry;
    alias.value = entry?.alias || '';
    alias.readOnly = !!entry;
    url.value = entry?.url || '';
    url.oninput();
    name.value = entry?.model || '';
    effort.value = entry?.reasoning_effort || '';
    timeout.value = entry?.timeout ?? 20;
    key.value = '';
    key.placeholder = entry ? '' : '使用当前 Windows 账户加密保存';
    token.parentElement.hidden = !!entry;
    hint.hidden = !!entry;
    auth.hidden = !entry;
    auth.textContent = entry ? ({stored:'已保存密钥',env:'使用环境变量',none:'未配置密钥'}[entry.auth] +
      (entry.auth==='env' ? ' · 留空继续使用环境变量，填写将改用本机密钥' : ' · 留空保留原密钥，填写新密钥后保存即可替换')) : '';
    save.textContent = entry ? '保存修改' : '保存连接';
    add.hidden = !entry;
    form.hidden = false;
    (entry ? url : alias).focus();
  }
  const expand = () => { reset(); show(null); };
  const add = button('添加模型', expand);
  pane.append(aliases, add, form);
  form.onsubmit = async event => {
    event.preventDefault();
    if (save.disabled) return;
    const config = draft();
    if (!config) return;
    const update = !!editing, token = generation;
    save.disabled = test.disabled = true;
    try {
      const entry = await api('/api/owner/autocheck/models/'+(update?'update':'add'),
        {alias:alias.value.trim(), ...config});
      display(entry);
      const active = token === generation;
      if (active) reset();
      onSaved(entry,update || !active);
    } catch (e) {
      if (token===generation) {error.className='form-error';error.textContent=e.message;}
    } finally { save.disabled = test.disabled = false; }
  };
  return expand;
}

function policyForm(panel, panes, selectPage, policy, openProposals) {
  const scopes = policy.scope_options;
  const scopeKey = value => (value ?? scopes).join(',');
  const form = document.createElement('form');
  panel.error.before(form);
  const status = document.createElement('p');
  const version = document.createElement('small');
  form.append(version);
  status.textContent = policy.config_error;
  status.className = 'muted';
  if (policy.config_error) status.className='form-error';
  form.append(status);
  const fallback=control(form,'故障时允许未经审查写入',{type:'checkbox',value:policy.fallback_enabled});
  const explanation=document.createElement('small');
  explanation.textContent='适用于策略损坏、模型不可用或返回格式错误，包括强制档。明确拒绝仍按原档位处理。';
  form.append(explanation);
  const options = document.createElement('div');
  options.className = 'policy-options';
  form.append(options);
  const mode = choice(options, '检查方式', 'mode', ['off', 'advisory', 'required'], policy.mode);
  for (const option of mode.options) option.textContent = modes[option.value];
  if (policy.config_error) mode.value = 'off';
  const hint = document.createElement('small');
  mode.onchange = () => {
    hint.textContent = {
      off: '不调用模型。程序校验仍然生效。',
      advisory: '退回后，Agent 可在 30 分钟内明确坚持原内容。',
      required: '每次检查，模型明确拒绝时不能跳过。'
    }[mode.value];
  };
  mode.onchange();
  form.append(hint);
  const model = choice(options, '审查模型', 'model', [''], '');
  model.options[0].textContent = policy.models.length ? '未选择' : '尚未配置模型';
  for (const entry of policy.models)
    model.add(new Option(entry.alias + (entry.available ? ' · 已配置' : ' · 配置不可用'), entry.alias));
  function selectModel() {
    if (policy.model && ![...model.options].some(o=>o.value===policy.model))
      model.add(new Option(policy.model+' · 配置不可用',policy.model));
    model.value = policy.model;
  }
  selectModel();
  const expand = modelForm(panes[1], policy.models, (entry,update) => {
    const option = [...model.options].find(o=>o.value===entry.alias) || new Option('',entry.alias);
    option.textContent = entry.alias + (entry.available ? ' · 已配置' : ' · 配置不可用');
    if (!option.parentElement) model.add(option);
    model.options[0].textContent = '未选择';
    const stored = policy.models.find(m=>m.alias===entry.alias);
    if (stored) Object.assign(stored,entry);
    else policy.models.push(entry);
    if (update) {
      if (!unavailable()) status.textContent='';
      recount();
      return;
    }
    model.value = entry.alias;
    recount();
    status.textContent = '连接配置已保存。保存策略后启用。';
    selectPage(2);
  });
  const disclosure = document.createElement('small');
  disclosure.textContent = '只发送适用于本次变更的启用规则和待审内容。多选任一匹配即审查，其他含状态、来源等。删除规则在保存策略后生效。';
  options.append(button('添加模型', () => { selectPage(1); expand(); }));
  form.append(disclosure);
  const table = document.createElement('table');
  table.className = 'compact policy-rules';
  table.innerHTML = '<thead><tr><th>启用</th><th>编号</th><th>规则内容</th><th>操作</th></tr></thead>';
  const list = table.createTBody();
  const count = document.createElement('strong');
  count.setAttribute('aria-live','polite');
  form.append(count,table);
  const stats=statistics(table,list,modes);
  const rules = () => [...list.rows].filter(row => !row.classList.contains('pending-delete'))
    .map(row => row.readRule());
  const save = document.createElement('button');
  save.className = 'action-button primary-action';
  save.textContent = '保存策略';
  const feedback = document.createElement('small');
  feedback.setAttribute('role','status');
  let saving=false, conflict=false;
  const testEntries = new Map();
  let testToken = 0;
  function applyTestSummary(data) {
    for (const entry of testEntries.values()) entry.update(data);
  }
  async function refreshTests() {
    const token = ++testToken;
    try {
      const data = await loadTestSummary();
      if (token === testToken) applyTestSummary(data);
    } catch (error) {
      if (token === testToken) for (const entry of testEntries.values()) entry.error(error.message);
    }
  }
  function policyChanged(rows) {
    return mode.value !== (policy.config_error?'off':policy.mode) || model.value !== policy.model ||
      rows.length !== policy.rules.length || rows.some((row,i) => {
        const saved = policy.rules[i];
        return row.id !== saved.id || row.enabled !== saved.enabled || row.text !== saved.text ||
          scopeKey(row.scope) !== scopeKey(saved.scope);
      });
  }
  function unavailable() {
    return policy.config_error || (policy.mode!=='off' && !policy.models.find(m=>m.alias===policy.model)?.available);
  }
  function recount(message) {
    const rows = rules();
    const changed = policyChanged(rows) || fallback.checked!==policy.fallback_enabled;
    count.textContent = '规则 '+rows.length+' 条 · 已启用 '+rows.filter(r=>r.enabled).length+' 条';
    version.textContent = '全库策略 · 版本 '+policy.policy_rev+' · 仅检查 Agent 提交，网页人工编辑免检';
    if (unavailable()) {
      status.className='form-error';
      status.textContent=(policy.config_error || '所选模型不可用，请修复连接。')+
        (policy.fallback_enabled?' 当前故障时放行。':' 当前故障时拦截。');
    }
    save.disabled = saving || conflict || !changed;
    feedback.className = '';
    feedback.textContent = saving?'保存中…':message || (changed?'有未保存的修改':'已保存');
  }
  form.addEventListener('input',()=>recount());
  // Collapse after click so leaving a long rule cannot move a button under the pointer.
  function foldRules() {
    for (const input of list.querySelectorAll('.expanded')) {
      if (input !== document.activeElement) {
        input.classList.remove('expanded');
        input.scrollTop = 0;
      }
    }
  }
  form.addEventListener('click', foldRules);
  form.addEventListener('keyup', foldRules);
  function add(rule) {
    const row = list.insertRow();
    const label = rule.id || '新规则';
    const enabled = document.createElement('input');
    enabled.type = 'checkbox';
    enabled.checked = rule.enabled;
    enabled.setAttribute('aria-label', label + ' · 启用');
    row.insertCell().append(enabled);
    const id = row.insertCell();
    id.textContent = label;
    const text = document.createElement('textarea');
    text.setAttribute('aria-label', label + ' · 规则内容');
    text.value = rule.text;
    text.required = true;
    text.maxLength = 2000;
    text.rows = 2;
    text.placeholder = '输入规则';
    text.onfocus = () => text.classList.add('expanded');
    const cell=row.insertCell();
    cell.append(text);
    const picked = rule.scope ?? scopes;
    const scopeBox = document.createElement('div');
    scopeBox.className = 'rule-scope';
    scopeBox.setAttribute('role', 'group');
    scopeBox.setAttribute('aria-label', label + ' · 适用范围');
    const all = document.createElement('input');
    all.type = 'checkbox';
    all.setAttribute('aria-label', label + ' · 适用范围 · 全部');
    const allLabel = document.createElement('label');
    allLabel.className = 'rule-scope-all';
    allLabel.append(all, ' 全部');
    const more = document.createElement('details');
    more.className = 'rule-scope-more';
    const summary = document.createElement('summary');
    const summaryAction = document.createElement('span');
    summaryAction.textContent = '适用范围';
    const summaryValue = document.createElement('span');
    summaryValue.className = 'rule-scope-summary';
    summary.append(summaryAction, summaryValue);
    const choices = document.createElement('fieldset');
    choices.className = 'rule-scope-options';
    const legend = document.createElement('legend');
    legend.textContent = '适用范围（可多选）';
    choices.append(legend);
    const boxes = new Map();
    for (const scope of scopes) {
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.value = scope;
      box.checked = picked.includes(scope);
      box.setAttribute('aria-label', label + ' · 适用范围 · ' + scope);
      const option = document.createElement('label');
      option.append(box, scope === '其他' ? '其他（状态等）' : scope);
      choices.append(option);
      boxes.set(scope, box);
    }
    function syncScope() {
      const chosen = scopes.filter(scope => boxes.get(scope).checked);
      all.checked = chosen.length === scopes.length;
      all.indeterminate = chosen.length > 0 && chosen.length < scopes.length;
      summaryValue.textContent = chosen.length === 0 ? ' · 未选择' :
        chosen.length === scopes.length ? ' · 全部' : ' · ' + chosen.join('、');
    }
    all.addEventListener('change', () => {
      for (const box of boxes.values()) box.checked = all.checked;
      syncScope();
      recount();
    });
    for (const box of boxes.values()) box.addEventListener('change', () => {
      syncScope();
      recount();
    });
    syncScope();
    more.append(summary, allLabel, choices);
    scopeBox.append(more);
    cell.append(scopeBox);
    row.savedText=rule.text;
    row.stats=document.createElement('div');
    row.stats.className='rule-stats';
    cell.append(row.stats);
    if(!rule.id)row.stats.textContent='保存后统计';
    text.addEventListener('input',stats.paint);
    const remove = button('删除', () => {
      if (!rule.id) {row.remove();recount();return;}
      const pending = row.classList.toggle('pending-delete');
      enabled.disabled = text.disabled = pending;
      all.disabled = pending;
      for (const box of boxes.values()) box.disabled = pending;
      id.textContent = pending ? label+' · 待删除' : label;
      recount();
      remove.textContent = pending ? '撤销' : '删除';
      remove.setAttribute('aria-label', label + ' · ' + remove.textContent);
    });
    remove.setAttribute('aria-label', label + ' · 删除');
    row.insertCell().append(remove);
    row.readRule = () => {
      const chosen = scopes.filter(scope => boxes.get(scope).checked);
      const read = {id: rule.id, enabled: enabled.checked, text: text.value};
      if (chosen.length < scopes.length) read.scope = chosen;
      else if (rule.scope) read.scope = [...scopes];
      return read;
    };
    if (rule.id) {
      const entry = createRuleTestEntry(rule.id, () => openRuleTests({
        ruleId: rule.id,
        getDraft: () => row.readRule(),
        onSummaryChange: data => { testToken++; applyTestSummary(data); },
      }));
      cell.append(entry.el);
      testEntries.set(rule.id, entry);
    }
    if (!rule.id) {
      recount();
      text.focus();
      row.scrollIntoView({block:'nearest'});
    }
  }
  policy.rules.forEach(add);
  stats.refresh();
  recount();
  panel.el.focusRule = id => {
    const row = [...list.children].find(r => r.readRule().id === id);
    if (row) row.querySelector('textarea').focus();
    else panel.error.textContent = '当前策略已没有这条规则。';
  };
  if (panel.el.rule) panel.el.focusRule(panel.el.rule);
  const actions = bar();
  actions.classList.add('policy-actions');
  actions.append(button('添加规则', () => add({enabled: true, text: ''})), feedback, save);
  form.append(actions);
  function displayPolicy(saved) {
    Object.assign(policy,saved);
    status.className='muted';
    status.textContent='';
    mode.value=saved.config_error?'off':saved.mode;
    mode.onchange();
    selectModel();
    fallback.checked=saved.fallback_enabled;
    testEntries.clear();
    list.replaceChildren();
    saved.rules.forEach(add);
    stats.refresh();
    $('policy-mode')?.refresh?.(saved);
    recount();
    refreshTests();
  }
  proposals(form,()=>saving||conflict||policyChanged(rules())||fallback.checked!==policy.fallback_enabled,
    async()=>{const saved=await readPolicy();displayPolicy(saved);return saved;},openProposals);
  refreshTests();
  async function compare() {
    const current = await readPolicy();
    const comparison = document.createElement('pre');
    comparison.textContent = '已保存的策略 ' + current.policy_rev + ' · ' + modes[current.mode] +
      ' · ' + current.model + (current.fallback_enabled?' · 故障放行':' · 故障拦截')+'\n' + current.rules.map(r =>
        r.id + (r.enabled ? ' ' : '（停用）') + r.text +
        (r.scope ? ' 〔范围：'+r.scope.join('、')+'〕' : '')).join('\n');
    conflict=true;
    panel.error.append(comparison,button('保留草稿，按此版本继续编辑',()=>{
      Object.assign(policy,current);
      for(const rule of current.rules)
        if (![...list.children].some(row=>row.readRule().id===rule.id)) add(rule);
      conflict=false;
      panel.error.replaceChildren();
      recount();
    }));
    panel.error.scrollIntoView({block:'nearest'});
  }
  form.onsubmit = async event => {
    event.preventDefault();
    if (save.disabled) return;
    const empty=[...list.querySelectorAll('textarea:enabled')].find(el=>!el.value.trim());
    if (empty) { empty.focus(); feedback.textContent='请填写规则内容'; return; }
    const emptyScope=[...list.rows].filter(row=>!row.classList.contains('pending-delete')).find(row=>{
      const scope=row.readRule().scope;
      return Array.isArray(scope)&&!scope.length;
    });
    if (emptyScope) {
      emptyScope.querySelector('.rule-scope-more').open=true;
      emptyScope.querySelector('.rule-scope-options input')?.focus();
      feedback.className='form-error';
      feedback.textContent='请为 '+(emptyScope.readRule().id||'新规则')+' 选择适用范围，至少选择一项，或设为“全部”';
      return;
    }
    const rows=rules();
    const changes={policy_rev:policy.policy_rev, fallback_enabled:fallback.checked};
    if (!unavailable() || policyChanged(rows))
      Object.assign(changes,{mode:mode.value, model:model.value, rules:rows});
    const scroll=panes[2].scrollTop;
    saving=true;
    form.inert=true;
    panel.error.replaceChildren();
    recount();
    let message;
    try {
      const saved=await api('/api/owner/autocheck/save',changes);
      displayPolicy(saved);
      if(saved.fallback_only) message='故障放行设置已保存，原策略仍需修复';
      panes[2].scrollTop=scroll;
    } catch (error) {
      message='保存失败，请检查设置';
      panel.error.textContent=error.message;
      if (error.response?.error?.code==='REV_CONFLICT') {
        try { await compare(); } catch { panel.error.append(' 请重开设置核对。'); }
      }
      panel.error.scrollIntoView({block:'nearest'});
    } finally {
      saving=false;
      form.inert=false;
      recount(message);
    }
  };
}

async function policyBar() {
  const host = bar();
  const label = document.createElement('span');
  label.id = 'policy-mode';
  host.append(label, button('编辑规则', () => editPolicy()));
  $('detail').querySelector('h1').after(host);
  try {
    const policy = await readPolicy();
    if (!host.isConnected) return;
    label.refresh = current => {
      label.textContent = 'AutoCheck · ' + modes[current.mode];
      for (const badge of $('detail').querySelectorAll('[data-policy-rev]'))
        badge.hidden = Number(badge.dataset.policyRev) === current.policy_rev;
    };
    const cards = [...$('detail').querySelectorAll('[data-suggestion]')];
    for (const item of rbReader.suggestions.filter(s => s.rule_id)) {
      const card = cards.find(c => c.dataset.suggestion === item.id);
      if (!card) continue;
      card.dataset.rule = item.rule_id;
      const actions = bar();
      if (item.policy_rev) {
        const badge = document.createElement('span');
        badge.dataset.policyRev = item.policy_rev;
        badge.textContent = '策略已变化';
        actions.append(badge);
      }
      actions.append(button('查看当前规则', () => editPolicy(item.rule_id)));
      card.append(actions);
    }
    label.refresh(policy);
    if (cards.some(card => card.dataset.rule)) {
      const filter = button('只看规则异议', () => {
        const active = filter.getAttribute('aria-pressed') !== 'true';
        filter.setAttribute('aria-pressed', String(active));
        filter.textContent = active ? '全部建议' : '只看规则异议';
        cards.forEach(card => { card.hidden = active && !card.dataset.rule; });
      });
      host.append(filter);
    }
  } catch (error) { label.textContent = error.message; }
}

export { settings, policyBar };
