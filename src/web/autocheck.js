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

  async function editPolicy(ruleId) {
    if (resume('autocheck')) return;
    const panel = dialog('AutoCheck 设置', 'autocheck');
    try {
      const policy = await readPolicy();
      if (!panel.el.open) return;
      const form = document.createElement('form');
      panel.body.append(form);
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
      const list = document.createElement('div');
      form.append(list);
      function add(rule) {
        const row = document.createElement('fieldset');
        const enabled = control(row, (rule.id || '新规则') + ' · 启用', {type: 'checkbox', value: rule.enabled});
        const text = control(row, '规则内容', {type: 'textarea', required: true, value: rule.text, limit: 2000});
        if (!rule.id) row.append(button('移除新规则', () => row.remove()));
        row.readRule = () => ({id: rule.id, enabled: enabled.checked, text: text.value});
        list.append(row);
        if (!rule.id || rule.id === ruleId) text.focus();
      }
      policy.rules.forEach(add);
      if (ruleId && !policy.rules.some(rule => rule.id === ruleId))
        panel.error.textContent = '当前策略已没有这条规则。';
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
          await api('/api/owner/autocheck/save', {policy_rev: policy.policy_rev, mode: mode.value,
            model: model.value, rules: [...list.children].map(row => row.readRule())});
          panel.el.close();
          route();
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
    } catch (error) { panel.error.textContent = error.message; }
  }

  async function policyBar() {
    const host = bar();
    const label = document.createElement('span');
    host.append(label, button('编辑规则', () => editPolicy()));
    $('detail').querySelector('h1').after(host);
    try {
      const policy = await readPolicy();
      if (!host.isConnected) return;
      label.textContent = 'AutoCheck · ' + modes[policy.mode];
      const cards = [...$('detail').querySelectorAll('[data-suggestion]')];
      for (const item of data.suggestions.filter(s => s.rule_id)) {
        const card = cards.find(c => c.dataset.suggestion === item.id);
        if (!card) continue;
        card.dataset.rule = item.rule_id;
        const actions = bar();
        if (item.policy_rev && item.policy_rev !== policy.policy_rev) actions.append('策略已变化');
        actions.append(button('查看当前规则', () => editPolicy(item.rule_id)));
        card.append(actions);
      }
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
