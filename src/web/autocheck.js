import { $, api, button, bar, draftFor, resume, dialog, control, choice } from './controls.js';

const modes = {off: '不检查', advisory: '建议', required: '强制', invalid: '配置损坏'};
const readPolicy = () => api('/api/owner/autocheck/read', {});

const warning = button('',()=>settings(2));
warning.className='autocheck-warning';
warning.hidden=true;
document.querySelector('header').after(warning);
let warningRequest=0;
async function refreshWarning() {
  const token=++warningRequest;
  let message;
  try {
    message=(await api('/api/owner/autocheck/warning',{})).warning;
  } catch { message='无法读取 AutoCheck 状态，请检查本机服务。'; }
  if (token!==warningRequest) return;
  warning.textContent=message;
  warning.hidden=!message;
}
window.addEventListener('focus',refreshWarning);
refreshWarning();

function editPolicy(rule) { settings(2, rule); }

function settings(index = 0, rule) {
  const draft = draftFor('settings');
  if (resume('settings')) return draft.selectPage(index, rule);
  const panel = dialog('Research Box 设置', 'settings');
  panel.el.classList.add('settings-dialog');
  panel.body.className = 'settings-body';
  const tabs = document.createElement('div');
  tabs.className = 'settings-tabs';
  tabs.setAttribute('role', 'navigation');
  tabs.setAttribute('aria-label', '设置分类');
  panel.body.append(tabs);
  const panes = ['连接 Agent', '模型配置', 'AutoCheck 规则'].map((title, i) => {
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
  function selectPage(page, id) {
    panes.forEach((pane, i) => {
      pane.hidden = i !== page;
      tabs.children[i].setAttribute('aria-pressed', String(i === page));
    });
    panes[page].scrollTop = 0;
    panel.el.rule = id;
    if (id) panel.el.focusRule?.(id);
  }
  panel.el.selectPage = selectPage;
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
  readPolicy().then(policy => policyForm(panel, panes, selectPage, policy))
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

function modelForm(pane, models, onAdded) {
  pane.append('AutoCheck 支持本机和远程模型。启用后，Agent 提交的待审内容和规则会发送到所选接口。请使用可信服务，远程连接建议使用 HTTPS。');
  const tip = document.createElement('small');
  tip.textContent = '模型默认不传强度参数。可用档位取决于接口。测试连接会发送一次虚构样本，可能产生费用，不保存设置。';
  pane.append(tip);
  const aliases = document.createElement('ul');
  aliases.className = 'model-connections';
  function display(entry) {
    const row = document.createElement('li');
    const title = document.createElement('strong');
    title.textContent = entry.alias + (entry.available ? ' · 已配置' : ' · 配置不可用');
    row.append(title);
    const effort = effortChoice(row, entry.reasoning_effort);
    const status = document.createElement('small');
    const request = () => ({alias:entry.alias, reasoning_effort:effort.value});
    const apply = button('保存强度', async () => {
      apply.disabled = test.disabled = effort.disabled = true;
      try {
        const saved = await api('/api/owner/autocheck/models/effort', {
          ...request(), previous:entry.reasoning_effort || ''
        });
        entry.reasoning_effort = saved.reasoning_effort;
        apply.hidden = true;
        status.className = 'muted';
        status.textContent = '推理强度已保存。';
      } catch (error) {
        status.className = 'form-error';
        status.textContent = error.message;
      } finally {
        apply.disabled = test.disabled = effort.disabled = false;
      }
    });
    apply.hidden = true;
    const test = testButton(request, status, apply);
    effort.onchange = () => {
      apply.hidden = effort.value === (entry.reasoning_effort || '');
      status.textContent = '';
    };
    row.append(test, apply, status);
    aliases.append(row);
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
  const key = control(form, 'API Key（可选）', {type:'password', limit:4096});
  key.autocomplete = 'new-password';
  key.placeholder = '使用当前 Windows 账户加密保存';
  const token = control(form, '使用环境变量 RB_REVIEW_TOKEN', {type:'checkbox'});
  token.onchange = () => {
    key.disabled = token.checked;
    if (token.checked) key.value = '';
  };
  pane.closest('dialog').addEventListener('close', () => {
    key.value = '';
    error.textContent = '';
  });
  const save = document.createElement('button');
  save.textContent = '保存连接';
  save.className = 'action-button primary-action';
  const error = document.createElement('p');
  error.className = 'form-error';
  const hint = document.createElement('small');
  hint.textContent = '密钥仅在本机加密保存。WebUI 与 stdio 请使用同一 Windows 账户，或为两个进程配置环境变量。';
  const draft = () => ({
    url:url.value.trim(), model:name.value.trim(), reasoning_effort:effort.value,
    timeout:Number(timeout.value), use_token:token.checked,
    ...(key.value ? {api_key:key.value} : {})
  });
  const test = testButton(() => url.reportValidity() && name.reportValidity() &&
    timeout.reportValidity() && draft(), error, save);
  const actions = bar();
  actions.append(test, save);
  form.append(hint, actions, error);
  form.oninput = () => { error.textContent = ''; };
  form.hidden = true;
  const expand = () => { add.hidden = true; form.hidden = false; alias.focus(); };
  const add = button('添加模型', expand);
  pane.append(aliases, add, form);
  form.onsubmit = async event => {
    event.preventDefault();
    if (save.disabled) return;
    save.disabled = test.disabled = true;
    try {
      const entry = await api('/api/owner/autocheck/models/add', {
        alias:alias.value.trim(), ...draft()
      });
      if (!models.some(m => m.alias === entry.alias)) {
        models.push(entry);
        display(entry);
      }
      form.reset();
      warning.hidden = true;
      key.disabled = false;
      timeout.value = '20';
      add.hidden = false;
      form.hidden = true;
      error.textContent = '';
      onAdded(entry);
    } catch (e) { error.className = 'form-error'; error.textContent = e.message; }
    finally { save.disabled = test.disabled = false; }
  };
  return expand;
}

function policyForm(panel, panes, selectPage, policy) {
  const form = document.createElement('form');
  panel.error.before(form);
  const status = document.createElement('p');
  status.textContent = policy.config_error || '仅检查 Agent 提交，网页人工编辑免检 · 全库策略 ' + policy.policy_rev;
  status.className = 'muted';
  if (policy.config_error) status.className='form-error';
  form.append(status);
  const fallback=control(form,'故障时允许未经审查写入（立即生效）',{type:'checkbox',value:policy.fallback_enabled});
  const explanation=document.createElement('small');
  explanation.textContent='适用于策略损坏、模型不可用或返回格式错误，包括强制档。明确拒绝仍按原档位处理。';
  form.append(explanation);
  fallback.onchange=async()=>{
    fallback.disabled=true;
    try {
      await api('/api/owner/autocheck/fallback',{enabled:fallback.checked});
      await refreshWarning();
    } catch(error) {
      fallback.checked=!fallback.checked;
      panel.error.textContent=error.message;
    } finally { fallback.disabled=false; }
  };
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
  model.value = policy.model;
  const expand = modelForm(panes[1], policy.models, entry => {
    if (![...model.options].some(o => o.value === entry.alias))
      model.add(new Option(entry.alias + ' · 已配置', entry.alias));
    model.options[0].textContent = '未选择';
    model.value = entry.alias;
    status.textContent = '连接配置已保存。保存策略后启用。';
    selectPage(2);
  });
  const disclosure = document.createElement('small');
  disclosure.textContent = '审查时会向所选模型发送启用规则和待审内容。删除规则在保存策略后生效。';
  options.append(button('添加模型', () => { selectPage(1); expand(); }));
  form.append(disclosure);
  const table = document.createElement('table');
  table.className = 'compact policy-rules';
  table.innerHTML = '<thead><tr><th>启用</th><th>编号</th><th>规则内容</th><th>操作</th></tr></thead>';
  const list = table.createTBody();
  form.append(table);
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
    row.insertCell().append(text);
    const remove = button('删除', () => {
      if (!rule.id) return row.remove();
      const pending = row.classList.toggle('pending-delete');
      enabled.disabled = text.disabled = pending;
      remove.textContent = pending ? '撤销' : '删除';
      remove.setAttribute('aria-label', label + ' · ' + remove.textContent);
    });
    remove.setAttribute('aria-label', label + ' · 删除');
    row.insertCell().append(remove);
    row.readRule = () => ({id: rule.id, enabled: enabled.checked, text: text.value});
    if (!rule.id) {
      text.focus();
      row.scrollIntoView({block:'nearest'});
    }
  }
  policy.rules.forEach(add);
  panel.el.focusRule = id => {
    const row = [...list.children].find(r => r.readRule().id === id);
    if (row) row.querySelector('textarea').focus();
    else panel.error.textContent = '当前策略已没有这条规则。';
  };
  if (panel.el.rule) panel.el.focusRule(panel.el.rule);
  const save = document.createElement('button');
  save.className = 'action-button primary-action';
  save.textContent = '保存策略';
  const actions = bar();
  actions.classList.add('policy-actions');
  actions.append(button('添加规则', () => add({enabled: true, text: ''})), save);
  form.append(actions);
  form.onsubmit = async event => {
    event.preventDefault();
    save.disabled = true;
    try {
      const saved = await api('/api/owner/autocheck/save', {policy_rev: policy.policy_rev, mode: mode.value,
        model: model.value, rules: [...list.rows].filter(row => !row.classList.contains('pending-delete'))
          .map(row => row.readRule())});
      panel.el.close();
      $('policy-mode')?.refresh?.(saved);
      refreshWarning();
    } catch (error) {
      panel.error.textContent = error.message;
      panel.error.scrollIntoView({block:'nearest'});
      if (error.response?.error?.code === 'REV_CONFLICT') {
        const current = await readPolicy();
        const comparison = document.createElement('pre');
        comparison.textContent = '已保存的策略 ' + current.policy_rev + ' · ' + modes[current.mode] +
          ' · ' + current.model + '\n' + current.rules.map(r =>
            r.id + (r.enabled ? ' ' : '（停用）') + r.text).join('\n');
        panel.error.append(comparison, button('保留草稿，按此版本继续编辑', () => {
          policy.policy_rev = current.policy_rev;
          status.textContent = '正在合并策略 ' + current.policy_rev;
          for (const rule of current.rules)
            if (![...list.children].some(row => row.readRule().id === rule.id)) add(rule);
          panel.error.replaceChildren();
          save.disabled = false;
        }));
      } else save.disabled = false;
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
