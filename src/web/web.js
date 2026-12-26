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
    if (!response.ok || content.ok === false) throw Object.assign(new Error(content.error?.message || '请求未完成'), {response: content});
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
    const draft = panel.body.querySelector("form");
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
        const result = await reviewedWrite('/api/owner/confirm', {token: review.token});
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
        } else if (draft && error.response?.autocheck) {
          panel.body.replaceChildren(draft);
          panel.actions.hidden = true;
          draft.querySelector('button:not([type])').disabled = false;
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

  function startProject(stage) {
    if (data.starter || $('query').value.trim()) return;
    const actions = bar();
    const create = button('新建项目', newProject, !stage);
    const connect = button('连接 Agent', () => settings(), !!stage);
    if (!stage) actions.append(create);
    actions.append(connect);
    if (stage === 'empty') actions.append(create);
    $('detail').querySelector('.empty').append(actions);
  }

  const chartRenderers = new Map();
  /*CHARTS*/
  let engine;
  function loadEngine() {
    if (!engine) engine = new Promise((resolve,reject)=>{
      const script = document.createElement('script');
      script.src = '/echarts.min.js';
      script.onload = () => window.echarts?.version === '6.0.0' ? resolve() : reject();
      script.onerror = () => reject();
      document.head.append(script);
    });
    return engine;
  }

  // Closed reports do not fetch plugin data.
  const loadChart = new ResizeObserver(entries => {
    for (const entry of entries) {
      const host = entry.target;
      if (!host.isConnected) {loadChart.unobserve(host);continue;}
      if (!host.getClientRects().length || !entry.contentRect.width) continue;
      loadChart.unobserve(host);
      host.dataset.loaded = '1';
      const draw = chartRenderers.get(host.dataset.plugin);
      if (!draw) {
        host.textContent = host.dataset.title + ' · 缺少可视化插件 ' + host.dataset.plugin;
        return;
      }
      const abort=new AbortController();
      host.disposeChart=()=>abort.abort();
      const file=fetch(host.dataset.src,{signal:abort.signal}).then(response=>{
        if (!response.ok) throw Error();
        return response.json();
      });
      Promise.all([loadEngine(), file]).then(([,data])=>{
        if (host.isConnected && !abort.signal.aborted) draw(host,data);
      }).catch(()=>{
        if (abort.signal.aborted || !host.isConnected) return;
        host.disposeChart?.();
        const link=document.createElement('a');
        link.href=host.dataset.src;
        link.download=host.dataset.path.split('/').pop();
        link.textContent='下载原始数据';
        host.replaceChildren(host.dataset.title+(window.echarts ? ' · 图表不可用 ' : ' · ECharts 加载失败 '),link);
      });
    }
  });
  new MutationObserver(records=>{
    function visit(nodes, handle) {
      for (const node of nodes) {
        if (node.nodeType !== 1) continue;
        if (node.matches('.chart')) handle(node);
        node.querySelectorAll('.chart').forEach(handle);
      }
    }
    for (const record of records) {
      visit(record.removedNodes, host=>{
        if (host.isConnected) return;
        loadChart.unobserve(host);
        host.disposeChart?.();
        delete host.dataset.loaded;
      });
      visit(record.addedNodes, host=>{
        if (host.isConnected && !host.dataset.loaded) loadChart.observe(host);
      });
    }
  }).observe(document.body,{childList:true,subtree:true});

  /*AUTOCHECK*/
  /*EDITOR*/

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
        await reviewedWrite('/api/submit', {op: 'edit', target: record.id, rev: record.rev,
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
    policyBar();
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

  window.rbWeb = {hasPlugin:name=>chartRenderers.has(name), projects, detail, inbox, startProject, pinButton};
  $('stamp').textContent = '本机服务';
  const brand = document.querySelector('.brand');
  const trigger = button('', () => settings());
  trigger.className = brand.className;
  trigger.title = '设置';
  trigger.setAttribute('aria-label', 'Research Box 设置');
  trigger.append(...brand.childNodes);
  brand.replaceWith(trigger);
  /*QUESTIONS*/
  route();
})();
