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

  function inputControls(form, original, project, creating) {
    const group = document.createElement('div');
    function add(item = {}) {
      const row = document.createElement('fieldset');
      row.className = 'input-entry';
      const role = choice(row, '输入角色', 'role', data.enums.roles, item.role);
      const ref = control(row, 'ref', {value: item.ref});
      const environment = document.createElement('select');
      environment.name = 'ref';
      environment.add(new Option('请选择本项目环境', ''));
      for (const asset of data.records) {
        if (asset.project === project && asset.id.startsWith('A') && assetType(asset) === '环境')
          environment.add(new Option(asset.id + ' · ' + asset.title, asset.id));
      }
      if (item.role === '环境' && item.ref) {
        if (![...environment.options].some(option => option.value === item.ref))
          environment.add(new Option(item.ref, item.ref));
        environment.value = item.ref;
      }
      function showReference() {
        const isEnv = role.value === '环境';
        const active = isEnv ? environment : ref;
        const inactive = isEnv ? ref : environment;
        if (inactive.parentNode) inactive.replaceWith(active);
      }
      role.onchange = showReference;
      showReference();
      for (const key of ['detail', 'guide_rev']) control(row, key, {value: item[key]});
      row.append(button('移除此项', () => row.remove()));
      group.append(row);
    }
    if (creating) add({role: '环境'});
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
      const result = await reviewedWrite('/api/submit', {op, target, rev, request_id: crypto.randomUUID()});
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
        {id: target, rev: record.rev, item: report?.item, images: (report || section).images, files: (report || section).files});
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
      if (creating) {
        meta.open = true;
        meta.querySelector('summary').textContent = '元数据 · 环境必填，其他输入可选';
      }
      fields.inputs = inputControls(meta, creating ? [] : section.inputs, record.project, creating);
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
          if (!next.inputs.some(item => item.role === '环境' && item.ref))
            throw Error('请选择本项目的环境。没有可选项时，请先登记环境资产。');
          for (const [key, value] of Object.entries(next)) {
            if (value == null || (Array.isArray(value) && !value.length)) delete next[key];
          }
          if (next.state === '未知') delete next.state;
        }
        const request = report ? {op: 'report', item: report.item, markdown: next.markdown} :
          creating ? {op: 'run', ...next} : {op: 'edit', changes};
        const key = JSON.stringify(request);
        if (!ids.has(key)) ids.set(key, crypto.randomUUID());
        const result = await reviewedWrite('/api/submit', {...request, target, rev: record.rev, request_id: ids.get(key)});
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
