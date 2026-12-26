  const modes = {off: '不检查', advisory: '建议', required: '强制', invalid: '配置损坏'};
  const readPolicy = () => api('/api/owner/autocheck/read', {});

  // The confirmation dialog holds a frozen request. Returning to the editor discards the choice.
  async function reviewedWrite(path, request) {
    let skip = false;
    while (true) {
      try {
        return await api(path, skip ? {...request, skip_autocheck: true} : request);
      } catch (error) {
        const review = error.response?.autocheck;
        if (!review) throw error;
        const panel = dialog('AutoCheck · ' + (modes[review.mode] || '检查未完成'));
        const info = document.createElement('p');
        info.textContent = '尚未写入。' + error.message;
        panel.body.append(info);
        for (const issue of review.issues) {
          const block = document.createElement('pre');
          block.textContent = issue.rule_id + ' · ' + issue.rule + '\n' + issue.field + '　' +
            issue.reason + '\n建议　' + issue.suggestion;
          panel.body.append(block);
        }
        const note = document.createElement('p');
        note.textContent = review.retry || '';
        panel.body.append(note);
        panel.actions.append(button('返回修改', () => panel.el.close()));
        if (review.retry) panel.actions.append(button('重新检查', () => panel.el.close('retry')));
        if (review.can_skip) {
          const override = button('仍按原内容写入', () => panel.el.close('override'));
          panel.actions.append(override);
          const timer = setTimeout(() => override.remove(), (review.skip_seconds ?? 1800) * 1000);
          panel.el.addEventListener('close', () => clearTimeout(timer), {once: true});
        }
        await new Promise(resolve => panel.el.addEventListener('close', resolve, {once: true}));
        if (!panel.el.returnValue) throw error;
        skip = panel.el.returnValue === 'override';
      }
    }
  }

  function editPolicy(rule) { settings(2, rule); }

  function settings(index = 0, rule) {
    const draft = paused.get('settings');
    if (resume('settings')) return draft.selectPage(index, rule);
    const panel = dialog('Research Box 设置', 'settings');
    const tabs = bar();
    tabs.classList.add('settings-tabs');
    panel.body.append(tabs);
    const panes = ['连接 Agent', '模型配置', 'AutoCheck 规则'].map((title, i) => {
      tabs.append(button(title, () => selectPage(i)));
      const pane = document.createElement('section');
      pane.className = 'settings-pane';
      panel.body.append(pane);
      return pane;
    });
    function selectPage(page, id) {
      panes.forEach((pane, i) => {
        pane.hidden = i !== page;
        tabs.children[i].setAttribute('aria-pressed', String(i === page));
      });
      panel.el.scrollTop = 0;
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
    panes[0].append(actions, '连接后请调用 describe 核对项目和可用操作。');
    readPolicy().then(policy => policyForm(panel, panes, selectPage, policy))
      .catch(error => { for (const pane of panes.slice(1)) pane.textContent = error.message; });
  }

  function modelForm(pane, models, onAdded) {
    pane.append('本机模型仅供 AutoCheck 使用，连接科研 Agent 无需配置。');
    const aliases = document.createElement('ul');
    function display(entry) {
      const row = document.createElement('li');
      row.textContent = entry.alias + (entry.available ? ' · 已配置' : ' · 配置不可用');
      aliases.append(row);
    }
    models.forEach(display);
    const form = document.createElement('form');
    const alias = control(form, '别名', {required:true, limit:80});
    const url = control(form, '完整 Chat Completions 地址', {required:true, type:'url'});
    url.placeholder = 'http://127.0.0.1:8080/v1/chat/completions';
    const name = control(form, '模型名', {required:true});
    const timeout = control(form, '超时（秒）', {type:'number', value:'20', required:true});
    timeout.step = 'any';
    timeout.max = '120';
    const token = control(form, '使用服务进程的 RB_REVIEW_TOKEN', {type:'checkbox'});
    const save = document.createElement('button');
    save.textContent = '保存连接';
    save.className = 'action-button primary-action';
    const error = document.createElement('p');
    error.className = 'form-error';
    form.append('如需认证，请提前设置专用环境变量，让 WebUI 和 stdio 服务进程继承。请勿填写密钥。', bar(), save, error);
    form.hidden = true;
    const expand = () => { add.hidden = true; form.hidden = false; alias.focus(); };
    const add = button('添加模型', expand);
    pane.append(aliases, add, form);
    form.onsubmit = async event => {
      event.preventDefault();
      save.disabled = true;
      try {
        const entry = await api('/api/owner/autocheck/models/add', {
          alias:alias.value.trim(), url:url.value.trim(), model:name.value.trim(),
          timeout:Number(timeout.value), use_token:token.checked
        });
        if (!models.some(m => m.alias === entry.alias)) {
          models.push(entry);
          display(entry);
        }
        form.reset();
        timeout.value = '20';
        add.hidden = false;
        form.hidden = true;
        error.textContent = '';
        onAdded(entry);
      } catch (e) { error.textContent = e.message; }
      finally { save.disabled = false; }
    };
    return expand;
  }

  function policyForm(panel, panes, selectPage, policy) {
    const form = document.createElement('form');
    panes[2].append(form);
    const status = document.createElement('p');
    status.textContent = policy.config_error || '全库共用 · 策略 ' + policy.policy_rev;
    form.append(status);
    const mode = choice(form, '检查方式', 'mode', ['off', 'advisory', 'required'], policy.mode);
    for (const option of mode.options) option.textContent = modes[option.value];
    if (policy.config_error) mode.value = 'off';
    const hint = document.createElement('small');
    mode.onchange = () => {
      hint.textContent = {
        off: '不调用模型。程序校验仍然生效。',
        advisory: '拒绝或故障时不写入。30 分钟内可以明确坚持原内容。',
        required: '每次都要模型通过。拒绝或故障时不能跳过。'
      }[mode.value];
    };
    mode.onchange();
    form.append(hint);
    const model = choice(form, '本机模型', 'model', [''], '');
    model.options[0].textContent = policy.models.length ? '未选择' : '尚未配置本机模型';
    for (const entry of policy.models)
      model.add(new Option(entry.alias + (entry.available ? ' · 已配置' : ' · 配置不可用'), entry.alias));
    model.value = policy.model;
    const expand = modelForm(panes[1], policy.models, entry => {
      if (![...model.options].some(o => o.value === entry.alias))
        model.add(new Option(entry.alias + ' · 已配置', entry.alias));
      model.options[0].textContent = '未选择';
      model.value = entry.alias;
      status.textContent = '连接配置已保存，尚未测试。保存策略后启用';
      selectPage(2);
    });
    const disclosure = document.createElement('small');
    disclosure.textContent = '审查时会向所选本机接口发送启用规则和待审文字。';
    form.append(button('添加模型', () => { selectPage(1); expand(); }), disclosure);
    const list = document.createElement('div');
    form.append(list);
    function add(rule) {
      const row = document.createElement('fieldset');
      const enabled = control(row, (rule.id || '新规则') + ' · 启用', {type: 'checkbox', value: rule.enabled});
      const text = control(row, '规则内容', {type: 'textarea', required: true, value: rule.text, limit: 2000});
      if (!rule.id) row.append(button('移除新规则', () => row.remove()));
      row.readRule = () => ({id: rule.id, enabled: enabled.checked, text: text.value});
      list.append(row);
      if (!rule.id) text.focus();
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
    actions.append(button('添加规则', () => add({enabled: true, text: ''})), save);
    form.append(actions);
    form.onsubmit = async event => {
      event.preventDefault();
      save.disabled = true;
      try {
        const saved = await api('/api/owner/autocheck/save', {policy_rev: policy.policy_rev, mode: mode.value,
          model: model.value, rules: [...list.children].map(row => row.readRule())});
        panel.el.close();
        $('policy-mode')?.refresh?.(saved);
      } catch (error) {
        panel.error.textContent = error.message;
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
      for (const item of data.suggestions.filter(s => s.rule_id)) {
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
