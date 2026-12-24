/* Interactive controls for the local service. The offline reader uses its own snapshot. */
(() => {
  const labels = {
    op: '操作', target: '记录', project: '项目', rev: '当前修订', applies: '适用条件',
    verify: '验收办法', text: '说明正文', source: '固定版本来源', reason: '理由',
    decision: '决定', statement: '更正内容', basis: '依据',
    name: '名称', location: 'Git 仓库地址或本地路径', description: '适用场景（可选）',
    path: '仓库子目录（留空使用根目录）', item: '附件序号',
  };
  const actionNames = {
    project: '新建项目', guide: '发布操作说明', withdraw_guide: '撤下说明',
    correct: '追加更正', decide: '记录决定',
    attach_skill: '挂载 Skill', update_skill: '修改 Skill', withdraw_skill: '撤下 Skill',
  };

  async function api(path, body) {
    const options = body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    };
    const response = await fetch(path, options);
    const content = await response.json();
    if (!response.ok || content.ok === false) throw new Error(content.error?.message || '请求未完成');
    return content;
  }

  function button(text, handler, primary = false) {
    const control = document.createElement('button');
    control.type = 'button';
    control.className = 'action-button' + (primary ? ' primary-action' : '');
    control.textContent = text;
    control.addEventListener('click', handler);
    return control;
  }

  function bar() {
    const box = document.createElement('div');
    box.className = 'action-bar';
    return box;
  }

  function dialog(title) {
    const el = document.createElement('dialog');
    const heading = document.createElement('h2');
    heading.id = 'dialog-title';
    heading.textContent = title;
    el.setAttribute('aria-labelledby', heading.id);
    const body = document.createElement('div');
    const actions = bar();
    const error = document.createElement('p');
    error.className = 'form-error';
    error.setAttribute('role', 'status');
    el.append(heading, body, error, actions);
    el.addEventListener('close', () => el.remove(), {once: true});
    document.body.append(el);
    el.showModal();
    return {el, body, actions, error};
  }

  function control(parent, name, {type = 'text', value = '', required = false, limit} = {}) {
    const label = document.createElement('label');
    label.className = 'owner-field';
    label.textContent = labels[name] || name;
    const input = document.createElement(type === 'textarea' ? 'textarea' : 'input');
    if (type !== 'textarea') input.type = type;
    if (type === 'checkbox') input.checked = value;
    else input.value = value;
    input.required = required;
    input.name = name;
    if (limit) input.maxLength = limit;
    label.append(input);
    parent.append(label);
    return input;
  }

  async function refresh() {
    const updated = await api('/api/data');
    Object.assign(data, updated);
    $('stamp').textContent = '本机服务 · ' + data.time;
    $('inbox').textContent = '工具改进建议 ' + data.suggestions.filter(s => ['待审', '暂缓'].includes(s.decision)).length;
    route();
  }

  function previewSummary(change) {
    return Object.entries(change).map(([key, val]) => {
      const text = Array.isArray(val) ? val.map(value => labels[value] || value).join('、') :
        typeof val === 'boolean' ? (val ? '是' : '否') : key === 'op' ? actionNames[val] : val;
      return (labels[key] || key) + '　' + (text || '—');
    }).join('\n');
  }

  async function preview(panel, request) {
    panel.error.textContent = '';
    const review = await api('/api/owner/preview', request);
    const description = document.createElement('p');
    description.textContent = review.label;
    const impact = document.createElement('p');
    impact.textContent = review.impact;
    const summary = document.createElement('pre');
    summary.textContent = previewSummary(review.change);
    panel.body.replaceChildren(description, impact, ...(Object.keys(review.change).length?[summary]:[]));
    const cancel = button('取消', () => panel.el.close());
    const confirm = button('确认', async () => {
      confirm.disabled = true;
      panel.error.textContent = '';
      try {
        const result = await api('/api/owner/confirm', {token: review.token});
        if (result.project || request.op === 'dismiss_samples') {
          projectFilter = result.project || null;
          const query = result.project ? '?' + new URLSearchParams({project: result.project}) : '';
          history.replaceState(null, '', '#records' + query);
        }
        panel.el.close();
        await refresh();
      } catch (error) {
        panel.error.textContent = error.message;
        confirm.disabled = false;
      }
    }, true);
    panel.actions.hidden = false;
    panel.actions.replaceChildren(cancel, confirm);
    cancel.focus();
  }

  function formPanel(title, getRequest) {
    const panel = dialog(title);
    const form = document.createElement('form');
    const actions = bar();
    const proceed = document.createElement('button');
    proceed.className = 'action-button primary-action';
    proceed.textContent = '预览变更';
    actions.append(button('取消', () => panel.el.close()), proceed);
    form.append(actions);
    panel.body.append(form);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      proceed.disabled = true;
      try {
        await preview(panel, getRequest(form));
      } catch (error) {
        panel.error.textContent = error.message;
        proceed.disabled = false;
      }
    });
    return {form, actions};
  }

  function ownerForm(op, target, rev, fields, preset = {}) {
    const defaults = {target, rev, op, ...preset};
    const {form, actions} = formPanel(actionNames[op], form => {
      const request = Object.fromEntries(Object.entries(defaults).filter(([, val]) => val !== undefined));
      for (const [key, val] of new FormData(form)) {
        if (val.trim()) request[key] = val.trim();
      }
      return request;
    });
    for (const [name, options] of fields) control(form, name, options);
    form.append(actions);
  }

  function projects() {
    const host = $('project-actions');
    host.hidden = mode !== 'records';
    host.replaceChildren();
    if (host.hidden) return;
    const choices = workspaceProjects();
    if (!choices.length) return;
    const actions = bar();
    const select = document.createElement('select');
    select.className = 'project-filter';
    select.setAttribute('aria-label', '当前项目');
    if (choices.length > 1) select.add(new Option('全部项目', ''));
    for (const project of choices) select.add(new Option(project, project));
    select.value = projectFilter;
    select.onchange = () => {
      projectFilter = select.value;
      const query = new URLSearchParams({project: projectFilter});
      history.pushState(null, '', '#records?' + query);
      route();
    };
    const label = document.createElement('label');
    label.textContent = '项目';
    label.htmlFor = select.id = 'project-select';
    actions.append(label, select, button('新建项目', newProject));
    host.append(actions);
    if (data.starter) {
      const note = document.createElement('div');
      note.className = 'starter-note';
      note.textContent = '当前展示示例数据。';
      note.append(button('清除示例数据', async () => {
        const panel = dialog('清除示例数据');
        panel.actions.append(button('取消', () => panel.el.close()));
        try {
          await preview(panel, {op: 'dismiss_samples'});
        } catch (error) {
          panel.error.textContent = error.message;
        }
      }));
      host.append(note);
    }
  }

  function newProject() {
    ownerForm('project', undefined, undefined, [['project', {required: true, limit: 50}]]);
  }

  function startProject() {
    $('start-project')?.append(button('新建项目', newProject, true));
  }

  function detail(record) {
    if (data.starter) return;
    const correct = target => ownerForm('correct', target, record.rev, [
      ['statement', {required: true, limit: 500}], ['basis', {required: true, limit: 500}],
    ]);
    if (record.id.startsWith('A')) {
      const actions = bar();
      actions.append(button('追加更正', () => correct(record.id)));
      const editSkill = (skill = {}, item) => ownerForm(item ? 'update_skill' : 'attach_skill',
        record.id, record.rev, [
          ['name', {value: skill.name, required: true, limit: 80}],
          ['location', {value: skill.location, required: true, limit: 1000}],
          ['path', {value: skill.path, limit: 500}],
          ['description', {value: skill.description, limit: 500}],
        ], {item});
      actions.append(button('挂载 Skill', () => editSkill()));
      record.sections[0].attachments.forEach((skill, i) => {
        if (skill.type !== 'skill') return;
        const item = i + 1;
        const controls = bar();
        controls.append(button('修改 Skill', () => editSkill(skill, item)),
          button('撤下 Skill', () => ownerForm('withdraw_skill', record.id, record.rev, [], {item})));
        $(record.id + '-report-' + item).append(controls);
      });
      if (['代码', '环境'].includes(field(record, '类型'))) {
        const section = record.sections[0];
        const current = section.guides?.find(g => g.rev === section.guide_rev);
        actions.prepend(button(current ? '修订说明' : '发布说明', () => ownerForm('guide', record.id, record.rev, [
          ['applies', {value: current?.applies, required: true, limit: 500}],
          ['verify', {value: current?.verify, required: true, limit: 500}],
          ['text', {value: current?.text, type: 'textarea', limit: 4000}],
          ['source', {value: current?.source, limit: 500}],
        ])));
        if (current) actions.append(button('撤下说明', () => ownerForm('withdraw_guide', record.id, record.rev,
          [['reason', {required: true, limit: 500}]])));
      }
      $('record-title').after(actions);
    } else if (record.id.startsWith('E')) {
      for (const section of record.sections.slice(1)) {
        $(section.key).querySelector('.flex').append(button('追加更正', () => correct(section.key)));
      }
    }
  }

  function copySuggestion(item) {
    const refs = [...new Set([...item.example.matchAll(ids)].map(match => match[1]))];
    const text = [
      '请核对 Research Box 工具改进建议 ' + item.id + '。',
      refs.length ? '相关记录　' + refs.join('、') : '',
      '问题　' + item.problem, '实例　' + item.example, '建议　' + item.proposal,
      '请复现工具问题，核对适用范围，再提出可验证的改法。',
    ].filter(Boolean).join('\n');
    navigator.clipboard.writeText(text).catch(() => {
      const panel = dialog('复制给 Agent');
      const input = control(panel.body, '内容', {type: 'textarea', value: text});
      panel.actions.append(button('关闭', () => panel.el.close()));
      input.select();
    });
  }

  function inbox() {
    for (const item of data.suggestions) {
      const host = document.querySelector('[data-suggestion="' + item.id + '"]');
      if (!host) continue;
      const actions = bar();
      if (['待审', '暂缓'].includes(item.decision)) {
        for (const decision of ['采纳', '暂缓', '不采纳']) {
          actions.append(button(decision, () => ownerForm('decide', item.id, item.rev,
            [['reason', {limit: 500}]], {decision})));
        }
      }
      actions.append(button('复制给 Agent', () => copySuggestion(item)));
      host.append(actions);
    }
  }

  window.rbWeb = {projects, detail, inbox, startProject};
  $('stamp').textContent = '本机服务 · ' + data.time;
  const connect = document.createElement('a');
  connect.className = 'action-button';
  connect.href = '/connect';
  connect.textContent = '连接 Agent';
  $('stamp').after(connect);
  $('stamp').after(button('刷新', async () => {
    try {
      await refresh();
    } catch (error) {
      $('stamp').textContent = error.message;
    }
  }));
  route();
})();
