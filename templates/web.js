/* Interactive controls for the local service. The offline reader uses its own snapshot. */
(() => {
  const labels = {
    title: '标题', purpose: '目的 / 用途', handoff: '交接', actor: '经手人', method: '做法', result: '结果',
    origin: '来源运行编号', version: '版本', day: '发生日期（可清空）',
    time: '具体时刻（可选）', zone: '时区（可选，如 +08:00 或 Z）', ref: '编号', detail: '细节', guide_rev: '说明版本',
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

  // Keep the actual form, selection and original revision only for this page session.
  const paused = new Map();
  let dialogId = 0;
  function resume(key) {
    const el = paused.get(key);
    if (!el) return false;
    paused.delete(key);
    document.body.append(el);
    el.showModal();
    return true;
  }

  function dialog(title, key) {
    const el = document.createElement('dialog');
    const heading = document.createElement('h2');
    heading.id = 'dialog-title-' + ++dialogId;
    heading.textContent = title;
    el.setAttribute('aria-labelledby', heading.id);
    const body = document.createElement('div');
    const actions = bar();
    const error = document.createElement('p');
    error.className = 'form-error';
    error.setAttribute('role', 'status');
    const header = document.createElement('div');
    header.className = 'dialog-head';
    const close = button('×', () => el.close());
    close.className = 'dialog-close';
    close.setAttribute('aria-label', key ? '关闭并放弃草稿' : '关闭窗口');
    header.append(heading, close);
    el.append(header, body, error, actions);
    function hide() {
      if (key && body.querySelector('form')) paused.set(key, el);
      el.close();
      el.remove();
    }
    onBackdrop(el, hide);
    el.oncancel = event => { event.preventDefault(); hide(); };
    el.addEventListener('close', () => {
      if (el.open) return;
      el.remove();
      if (paused.get(key) !== el) el.cleanup?.();
    });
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
    $('stamp').textContent = '本机服务';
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

  async function copyText(text, message, panel) {
    try {
      await navigator.clipboard.writeText(text);
      if (panel) panel.error.textContent = message;
      else notice(message);
    } catch {
      const fallback = panel || dialog('复制检查请求 · 尚未执行');
      const input = control(fallback.body, '请手动复制', {type: 'textarea', value: text});
      input.readOnly = true;
      input.select();
    }
  }

  function checkEnvironment(record) {
    const panel = dialog('检查一次');
    const request = {op: 'check_environment', target: record.id, rev: record.rev};
    const close = button('关闭', () => panel.el.close());
    const again = button('重新检查', () => {
      panel.el.close();
      checkEnvironment(record);
    });
    panel.body.textContent = '正在核对检查范围…';
    panel.actions.append(close);
    panel.el.addEventListener('close', () => panel.body.replaceChildren(), {once:true});
    preview(panel, request, {close, again}).catch(error => {
      panel.body.textContent = error.message;
    });
  }

  function environmentAction(record, actions) {
    const section = record.sections[0];
    if (record.check_bound) {
      actions.prepend(button('检查一次', () => checkEnvironment(record)));
    } else if (section.guide_rev || section.attachments.some(a => ['script', 'skill'].includes(a.type))) {
      const text = '请读取 Research Box 环境 ' + record.id +
        '，按本次授权核对相关任务和剩余资源，说明范围、时间及不能确认之处。仅检查，不更新记录。此请求本身不授予远程访问权限。';
      actions.prepend(button('复制检查请求', () => copyText(text, '已复制，尚未执行')));
    }
  }

  async function preview(panel, request, check) {
    panel.error.textContent = '';
    const review = await api('/api/owner/preview', request);
    if (!panel.el.open) return;
    const description = document.createElement('p');
    description.textContent = review.label;
    const impact = document.createElement('p');
    impact.textContent = review.impact;
    const summary = document.createElement('pre');
    summary.textContent = previewSummary(review.change);
    panel.body.replaceChildren(description, impact, ...(Object.keys(review.change).length?[summary]:[]));
    const cancel = button('取消', () => panel.el.close());
    const confirm = button(check ? '确认并检查一次' : '确认', async () => {
      confirm.disabled = true;
      if (check) {
        confirm.textContent = '检查中…';
        panel.actions.replaceChildren(check.close, confirm);
      }
      panel.error.textContent = '';
      try {
        const result = await api('/api/owner/confirm', {token: review.token});
        if (check) {
          if (!panel.el.open) return;
          const text = [review.label, '查询完成时间　' + result.checked_at,
            '检查范围　' + result.scope, '', result.text].join('\n');
          const output = document.createElement('pre');
          output.textContent = text;
          panel.body.replaceChildren(output);
          panel.actions.replaceChildren(check.close, button('复制结果', () =>
            copyText(text, '已复制结果', panel)), check.again);
          return;
        }
        if (result.project || request.op === 'dismiss_samples') {
          projectFilter = result.project || null;
          const query = result.project ? '?' + new URLSearchParams({project: result.project}) : '';
          history.replaceState(null, '', '#records' + query);
        }
        panel.el.close();
        await refresh();
      } catch (error) {
        panel.error.textContent = error.message;
        if (check) {
          if (panel.el.open) panel.actions.replaceChildren(check.close, check.again);
        } else confirm.disabled = false;
      }
    }, true);
    panel.actions.hidden = false;
    panel.actions.replaceChildren(cancel, confirm);
    cancel.focus();
  }

  function formPanel(title, key, getRequest) {
    const panel = dialog(title, key);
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
    const key = JSON.stringify([op, target, preset]);
    if (resume(key)) return;
    const {form, actions} = formPanel(actionNames[op], key, form => {
      const request = Object.fromEntries(Object.entries(defaults).filter(([, val]) => val !== undefined));
      for (const [key, val] of new FormData(form)) {
        if (val.trim()) request[key] = val.trim();
      }
      return request;
    });
    for (const [name, options] of fields) control(form, name, options);
    form.append(actions);
  }

  function projects(host, actions) {
    actions.append(button('新建项目', newProject));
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

  function choice(parent, label, name, choices, selected) {
    const input = control(parent, label);
    const select = document.createElement('select');
    select.name = name;
    for (const value of choices) select.add(new Option(value, value));
    if (selected) select.value = selected;
    input.replaceWith(select);
    return select;
  }

  function dateControls(form, original) {
    const date = original && original !== '未知' ? original : '';
    const day = control(form, 'day', {type: 'date', value: date.slice(0, 10)});
    const clock = control(form, 'time', {type: 'time', value: date.slice(11, 19).split(/[Z+-]/)[0]});
    clock.step = '1';
    const zone = control(form, 'zone', {value: date.slice(11).match(/Z|[+-]\d\d:?\d\d$/)?.[0] || ''});
    const initial = [day.value, clock.value, zone.value].join('|');
    day.onchange = () => { if (!day.value) clock.value = zone.value = ''; };
    return () => {
      if (initial === [day.value, clock.value, zone.value].join('|')) return original;
      if ((!day.value && clock.value) || (!clock.value && zone.value)) throw Error('请先填写日期和对应的时刻。');
      return day.value ? day.value + (clock.value ? 'T' + clock.value + zone.value.trim() : '') : null;
    };
  }

  function inputControls(form, original) {
    const group = document.createElement('div');
    function add(item = {}) {
      const row = document.createElement('fieldset');
      row.className = 'input-entry';
      choice(row, '输入角色', 'role', data.enums.roles, item.role);
      for (const key of ['ref', 'detail', 'guide_rev']) control(row, key, {value: item[key]});
      row.append(button('移除此项', () => row.remove()));
      group.append(row);
    }
    for (const item of original || []) add(item);
    form.append(group, button('添加输入', () => add()));
    return () => [...group.children].map(row => {
      const item = {};
      for (const input of row.querySelectorAll('select,input')) {
        const value = input.value.trim();
        if (value) item[input.name] = input.name === 'guide_rev' ? Number(value) : value;
      }
      return item;
    });
  }

  function notice(message, undo) {
    const host = $('notice');
    host.textContent = message;
    if (undo) host.append(button('撤销', undo));
    host.append(button('关闭', () => host.replaceChildren()));
  }

  async function moveRecord(record, op, rev = record.rev) {
    const target = record.id;
    try {
      const result = await api('/api/submit', {op, target, rev, request_id: crypto.randomUUID()});
      history.pushState(null, '', result.deleted ? '#records' : '#records/' + target);
      await refresh();
      notice((result.deleted ? target + ' 已移入回收站' : target + ' 已恢复') +
        (result.warning ? ' · ' + result.warning : '') + (result.view_status ? ' · 副本待刷新' : ''),
        result.deleted ? () => moveRecord(record, 'restore', result.rev) : null);
    } catch (error) { notice(error.message); }
  }

  function locationControls(parent, kind, places) {
    const title = document.createElement('strong');
    const list = document.createElement('div');
    const hint = document.createElement('p');
    hint.className = 'muted place-preview';
    hint.setAttribute('aria-live', 'polite');
    const add = button('添加位置', () => insert({}).focus());
    parent.append(title, list, add, hint);

    function preview() {
      const environment = kind.value === '环境';
      title.textContent = environment ? '访问入口（可选）' : '存放位置';
      add.textContent = environment ? '添加入口' : '添加位置';
      [...list.children].forEach((row, index) => {
        row.querySelector('strong').textContent = environment ? '入口' : index ? '副本' : '主位置';
        row.querySelector('.promote').hidden = environment || !index;
      });
      const first = list.querySelector('input')?.value.trim();
      hint.textContent = environment ? '可粘贴多行入口，每行一处。' :
        first ? '保存后主位置为 ' + first : '请填写主位置。可粘贴多行地址，每行一处。';
    }

    function insert(item, before = null) {
      const row = document.createElement('div');
      row.className = 'input-entry place-editor';
      list.insertBefore(row, before);
      const actions = bar();
      const promote = button('设为主位置', () => {
        list.prepend(row);
        preview();
        address.focus();
      });
      promote.classList.add('promote');
      actions.append(document.createElement('strong'), promote, button('移除', () => {
        row.remove();
        preview();
      }));
      row.append(actions);
      const address = control(row, '地址', {value: item.location, required: true, limit: 1000});
      address.placeholder = '机器名或存储名及路径，可粘贴多行';
      const info = document.createElement('div');
      info.className = 'place-info';
      row.append(info);
      control(info, '简称（可选）', {value: item.name, limit: 80});
      const description = control(info, '说明（可选）', {value: item.description, limit: 500});
      description.placeholder = '来源、加工或未回传的改动';
      address.oninput = preview;
      address.onpaste = event => {
        const text = event.clipboardData.getData('text/plain');
        if (!/[\r\n]/.test(text)) return;
        event.preventDefault();
        const lines = text.split(/[\r\n]+/).map(s => s.trim()).filter(Boolean);
        if (!lines.length) return;
        const next = row.nextSibling;
        if (!address.value || address.selectionEnd - address.selectionStart === address.value.length) {
          address.value = lines.shift();
        }
        lines.forEach(location => insert({location}, next));
        preview();
      };
      preview();
      return address;
    }

    places.forEach(item => insert(item));
    kind.addEventListener('change', preview);
    preview();
    return () => {
      if (!list.children.length && kind.value !== '环境') throw Error('非环境资产请保留主位置。');
      return [...list.children].map(row => {
        const [location, name, description] = [...row.querySelectorAll('input')].map(input => input.value.trim());
        if (!location) throw Error('请填写地址或移除空行。');
        return {location, name: name || null, description: description || null};
      });
    };
  }

  function editRecord(record, section, creating = false, report = null) {
    const target = section.key;
    const run = creating || target.includes('/');
    const asset = target.startsWith('A');
    const draftKey = (creating ? 'run:' : 'edit:') + target + (report ? ':' + report.item : '');
    if (resume(draftKey)) return;
    const panel = dialog(report ? '编辑报告 · ' + report.name : (creating ? '补录运行 · ' : '编辑 · ') + target, draftKey);
    const form = document.createElement('form');
    panel.body.append(form);
    const fields = {};
    const current = label => creating ? '' : field({sections: [section]}, label);
    const add = (key, value, required = false, type = 'text') => {
      const input = control(meta, key, {value, required, type});
      fields[key] = () => input.value.trim() || null;
      return input;
    };
    panel.el.classList.add('editor');
    const doc = control(form, 'markdown', {type: 'textarea', value: creating ? '' : (report || section).markdown});
    doc.parentNode.firstChild.textContent = 'Markdown';
    doc.placeholder = '# 本次运行';
    fields.markdown = () => doc.value;
    const rendered = document.createElement('article');
    rendered.className = 'md';
    rendered.hidden = true;
    const toggle = button('预览', () => {
      rendered.hidden = !rendered.hidden;
      doc.parentNode.hidden = !rendered.hidden;
      toggle.textContent = rendered.hidden ? '预览' : '继续编辑';
      if (rendered.hidden) doc.focus();
      else rendered.innerHTML = renderMarkdown(doc.value, target, false, creating ? null :
        {id: target, rev: record.rev, item: report?.item, images: (report || section).images});
    });
    form.prepend(toggle);
    const meta = document.createElement('details');
    meta.innerHTML = '<summary>元数据</summary>';
    form.append(rendered, meta);
    doc.focus();
    if (!asset && !report) fields.occurred_at = dateControls(meta, creating ? null : section.occurred_at);
    if (report) meta.hidden = true;
    else if (run) {
      const state = choice(meta, '状态', 'state', data.enums.states, current('状态') || '未知');
      fields.state = () => state.value;
      add('actor', current('经手'));
      if (!creating && !section.inputs && current('使用')) {
        const legacy = document.createElement('p');
        legacy.textContent = '原始输入：' + current('使用') + '。添加输入后将替换这段旧记录。';
        meta.append(legacy);
      }
      fields.inputs = inputControls(meta, creating ? [] : section.inputs);
    } else if (asset) {
      const kind = choice(meta, '资产类型', 'kind', data.enums.kinds, current('类型'));
      fields.kind = () => kind.value;
      add('version', current('版本'));
      add('origin', section.origin, false);
      add('source', section.source, false).parentNode.firstChild.textContent = '外部来源';
      const places = section.locations || section.body.split('\n')
        .filter(line => line.startsWith('- 位置：')).map(line => ({location: line.slice(5)}));
      fields.locations = locationControls(meta, kind, places);
    }
    const values = () => Object.fromEntries(Object.entries(fields).map(([k, read]) => [k, read()]));
    const initial = values();
    const actions = bar();
    const save = document.createElement('button');
    save.className = 'action-button primary-action';
    save.textContent = creating ? '保存补录' : '保存';
    const dirty = () => {
      try { return JSON.stringify(values()) !== JSON.stringify(initial); }
      catch { return true; }
    };
    const guard = event => { if (dirty()) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', guard);
    panel.el.cleanup = () => window.removeEventListener('beforeunload', guard);
    actions.append(button('取消', () => panel.el.close()), save);
    form.append(actions);
    const ids = new Map();
    form.onsubmit = async event => {
      event.preventDefault();
      save.disabled = true;
      try {
        const next = values();
        const changes = Object.fromEntries(Object.entries(next).filter(([k, v]) =>
          JSON.stringify(v) !== JSON.stringify(initial[k])));
        if (!creating && !Object.keys(changes).length) throw Error('还没有改动。');
        if (creating) {
          for (const [key, value] of Object.entries(next)) {
            if (value == null || (Array.isArray(value) && !value.length)) delete next[key];
          }
          if (next.state === '未知') delete next.state;
        }
        const request = report ? {op: 'report', item: report.item, markdown: next.markdown} :
          creating ? {op: 'run', ...next} : {op: 'edit', changes};
        const key = JSON.stringify(request);
        if (!ids.has(key)) ids.set(key, crypto.randomUUID());
        const result = await api('/api/submit', {...request, target, rev: record.rev, request_id: ids.get(key)});
        panel.el.close();
        history.replaceState(null, '', url(result.id, {report: report?.item}));
        await refresh();
        if (result.view_status) notice('已入账，副本待刷新。');
      } catch (error) {
        panel.error.textContent = error.message;
        save.disabled = false;
      }
    };
  }

  function revisions(record, id = record.id, item = null) {
    const panel = dialog(id + ' · 历史版本');
    const select = choice(panel.body, '修订', 'revision',
      Array.from({length: record.rev}, (_, i) => String(record.rev - i)));
    const note = document.createElement('p');
    const content = document.createElement('div');
    content.className = 'md';
    panel.body.append(note, content);
    panel.actions.append(button('关闭', () => panel.el.close()));
    select.onchange = async () => {
      const rev = select.value;
      content.replaceChildren();
      panel.error.textContent = '';
      const change = record.history?.find(x => x.rev === Number(rev));
      note.textContent = change ? [change.target, change.at, change.source, change.actor].join(' · ') : '';
      try {
        const params = new URLSearchParams({id, rev});
        if (item) params.set('item', item);
        const doc = await api('/api/document?' + params);
        if (rev !== select.value) return;
        if (item) note.textContent = doc.title + (doc.location ? ' · ' + doc.location : '');
        if (doc.markdown) content.innerHTML = renderMarkdown(doc.markdown, id, false, doc);
        else content.textContent = doc.summary || '该修订仅登记了位置。';
      } catch (error) { panel.error.textContent = error.message; }
    };
    select.onchange();
  }

  function pinButton(record) {
    if (typeof record.pinned !== 'boolean') return '';
    const label = (record.pinned ? '取消置顶 ' : '置顶 ') + record.id;
    return '<button type="button" class="pin" data-pin="' + record.id + '" aria-pressed="' + record.pinned +
      '" title="' + label + '" aria-label="' + label + '">' +
      '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
      'stroke-linejoin="round" stroke-linecap="round" stroke-width="1.7" transform="rotate(35)">' +
      '<path d="M6 3h12l-2 2v6l3 3v1H5v-1l3-3V5zM12 15v7"/></svg></button>';
  }

  const pendingPins = new Set();
  document.addEventListener('click', async event => {
    const control = event.target.closest('button.pin');
    if (!control) return;
    const target = control.dataset.pin;
    if (pendingPins.has(target)) return;
    pendingPins.add(target);
    try {
      const result = await api('/api/owner/pin', {target, pinned: control.getAttribute('aria-pressed') !== 'true'});
      const record = byId[target];
      if (typeof record?.pinned !== 'boolean') return;
      record.pinned = result.pinned;
      if (mode !== 'records') return;
      const host = control.closest('#list, #detail');
      const focused = document.activeElement === control;
      showList();
      const selector = 'button[data-pin="' + target + '"]';
      const detailPin = $('detail').querySelector(selector);
      if (detailPin) detailPin.outerHTML = pinButton(record);
      if (focused) host?.querySelector(selector)?.focus({preventScroll: true});
    } catch (error) { notice(error.message); }
    finally { pendingPins.delete(target); }
  });

  function assignAsset(record) {
    const panel = dialog('指定项目 · ' + record.id);
    const note = document.createElement('p');
    note.textContent = '请核对资产后选择项目。保存后不能再移动，旧记录的原文不会改写。';
    panel.body.append(note);
    const project = choice(panel.body, '归属项目', 'project', ['', ...data.projects]);
    const confirm = button('确认归属', async () => {
      if (!project.value) { panel.error.textContent = '请选择项目'; return; }
      confirm.disabled = true;
      try {
        await api('/api/submit', {op: 'edit', target: record.id, rev: record.rev,
          changes: {project: project.value}, request_id: crypto.randomUUID()});
        panel.el.close();
        history.replaceState(null, '', '#records/' + record.id);
        await refresh();
      } catch (error) { panel.error.textContent = error.message; confirm.disabled = false; }
    }, true);
    panel.actions.append(button('取消', () => panel.el.close()), confirm);
  }

  function detail(record) {
    if (data.starter) return;
    const correct = target => ownerForm('correct', target, record.rev, [
      ['statement', {required: true, limit: 500}], ['basis', {required: true, limit: 500}],
    ]);
    if (!/^[AE]/.test(record.id)) return;
    const actions = bar();
    $('record-title').after(actions);
    actions.append(button('历史版本', () => revisions(record)));
    if (record.deleted) {
      actions.prepend(button('恢复实验', () => moveRecord(record, 'restore'), true));
      return;
    }
    if (record.id.startsWith('A') && !record.project && data.projects.length) {
      actions.prepend(button('指定项目', () => assignAsset(record), true));
    }
    actions.prepend(button('编辑', () => editRecord(record, record.sections[0])));
    actions.insertAdjacentHTML('afterbegin', pinButton(record));
    if (record.id.startsWith('A')) {
      actions.append(button('追加更正', () => correct(record.id)));
      if (assetType(record) === '环境') environmentAction(record, actions);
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
    } else if (record.id.startsWith('E')) {
      for (const section of record.sections) {
        for (const entry of section.attachments || []) {
          if (!entry.saved) continue;
          const host = $(section.key + '-report-' + entry.item);
          const controls = bar();
          controls.append(button('编辑报告', () => editRecord(record, section, false, entry)),
            button('报告历史', () => revisions(record, section.key, entry.item)));
          host.querySelector('summary').after(controls);
        }
      }
      actions.append(button('补录运行', () => editRecord(record, record.sections[0], true)),
        button('移入回收站', () => moveRecord(record, 'delete')));
      for (const section of record.sections.slice(1)) {
        $(section.key).querySelector('.flex').append(button('编辑', () => editRecord(record, section)),
          button('历史版本', () => revisions(record, section.key)),
          button('追加更正', () => correct(section.key)));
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

  window.rbWeb = {projects, detail, inbox, startProject, pinButton};
  $('stamp').textContent = '本机服务';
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
