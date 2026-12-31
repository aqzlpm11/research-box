import { $, api, button, bar, resume, dialog, control, choice, refresh } from './controls.js';
const { field, assetType, renderMarkdown, url } = rbReader;

function dateControls(form, original, creating) {
  const date = original && original !== '未知' ? original : '';
  const day = control(form, 'day', {type: 'date', value: date.slice(0, 10)});
  const clock = control(form, 'time', {type: 'time', value: date.slice(11).match(/^\d{2}:\d{2}(?::\d{2})?/)?.[0] || ''});
  clock.step = '1';
  const zone = control(form, 'zone', {value: date.slice(11).match(/Z|[+-]\d\d:?\d\d$/)?.[0] || ''});
  const unknown = creating && control(form, '开始时间未知', {type: 'checkbox'});
  if (creating) {
    day.parentElement.firstChild.textContent = '开始日期（必填或勾选未知）';
    unknown.onchange = () => { day.disabled = clock.disabled = zone.disabled = unknown.checked; };
  }
  const initial = [day.value, clock.value, zone.value].join('|');
  day.onchange = () => { if (!day.value) clock.value = zone.value = ''; };
  return () => {
    if (unknown.checked) return '未知';
    if (initial === [day.value, clock.value, zone.value].join('|')) return original;
    if ((!day.value && clock.value) || (!clock.value && zone.value)) throw Error('请先填写日期和对应的时刻。');
    if (!clock.value) return day.value || null;
    const offset = zone.value.trim();
    if (!/^(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(offset))
      throw Error('开始时刻需要时区，如 +08:00 或 Z。只知道日期时请留空时刻和时区。');
    const time = clock.value.length === 5 ? clock.value + ':00' : clock.value;
    return day.value + 'T' + time + offset;
  };
}

function inputControls(form, original, project, creating) {
  const group = document.createElement('div');
  function add(item = {}) {
    const row = document.createElement('fieldset');
    row.className = 'input-entry';
    const role = choice(row, '输入角色', 'role', rbReader.enums.roles, item.role);
    const ref = control(row, 'ref', {value: item.ref});
    const environment = document.createElement('select');
    environment.name = 'ref';
    environment.add(new Option('请选择本项目环境', ''));
    for (const asset of rbReader.records) {
      if (asset.project === project && asset.id.startsWith('A') && assetType(asset) === '环境')
        environment.add(new Option(asset.id + ' · ' + asset.title, asset.id));
    }
    if (item.role === '环境' && item.ref) {
      if (![...environment.options].some(option => option.value === item.ref))
        environment.add(new Option(item.ref + (rbReader.record(item.ref)?.deleted ? ' · 已移入回收站' : ''), item.ref));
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

async function moveRecord(record, op, rev = record.rev, target = record.id) {
  try {
    const result = await api('/api/submit', {op, target, rev, request_id: crypto.randomUUID()});
    const asset = target.startsWith('A');
    const project = encodeURIComponent(record.project);
    const back = target.includes('/') ? '#records/' + target.split('/')[0] :
      '#records?project=' + project + (asset ? '&kind=A' : '');
    history.pushState(null, '', result.deleted ? back : '#records/' + result.id);
    await refresh();
    notice((result.deleted ? target + ' 已移入回收站' : target + ' 已恢复') +
      (result.deleted && asset ? '，外部文件不受影响' : '') +
      (result.warning ? ' · ' + result.warning : '') + (result.view_status ? ' · 副本待刷新' : ''),
      result.deleted ? () => moveRecord(record, 'restore', result.rev, result.id) : null);
  } catch (error) {
    if (error.response?.error?.code === 'REV_CONFLICT') {
      try { await refresh(); }
      catch (readError) { notice(readError.message); return; }
    }
    notice(error.message);
  }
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
  let confirmed;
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
  if (!asset && !report) fields.occurred_at = dateControls(meta, creating ? null : section.occurred_at, creating);
  if (report) meta.hidden = true;
  else if (run) {
    if (!creating) {
      const experiments = rbReader.records.filter(r=>r.id.startsWith('E') && r.project===record.project);
      const parent = choice(meta,'所属实验','parent',experiments.map(r=>r.id),record.id);
      for (const [i,r] of experiments.entries()) parent.options[i].textContent = r.id+' · '+r.title;
      const hint = document.createElement('small');
      hint.textContent = '保存后运行及报告一起移动，旧编号保留，可在历史版本中撤销。';
      hint.hidden = true;
      parent.onchange = () => {hint.hidden = parent.value===record.id;};
      meta.append(hint);
      fields.parent = () => parent.value;
      fields.parent_rev = () => experiments.find(r=>r.id===parent.value).rev;
    }
    const planned = current('状态') === '待执行';
    const state = choice(meta, '状态', 'state', rbReader.enums.states, creating ? '进行中' : current('状态') || '未知');
    if (planned) {
      state.add(new Option('保留历史计划，未计入实际使用', '', true, true), 0);
      confirmed = control(meta, '已核对以下全部实际输入和环境', {type:'checkbox'});
      state.onchange = () => {
        confirmed.checked = false;
        confirmed.parentNode.hidden = !state.value;
      };
      state.onchange();
    }
    fields.state = () => state.value;
    add('actor', current('经手'));
    if (!creating && !section.inputs && current('使用')) {
      const legacy = document.createElement('p');
      legacy.textContent = '原始输入：' + current('使用') + '。添加输入后将替换这段旧记录。';
      meta.append(legacy);
    }
    if (creating) {
      meta.open = true;
      meta.querySelector('summary').textContent = '元数据 · 开始时间和环境必填，其他输入可选';
    }
    fields.inputs = inputControls(meta, creating ? [] : section.inputs, record.project, creating);
  } else if (asset) {
    const kind = choice(meta, '资产类型', 'kind', rbReader.enums.kinds, current('类型'));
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
      if (creating && !form.elements.day.disabled && !form.elements.day.value) {
        meta.open = true;
        form.elements.day.focus();
        throw Error('请填写开始日期，无法确认时勾选「开始时间未知」。');
      }
      const next = values();
      const changes = Object.fromEntries(Object.entries(next).filter(([k, v]) =>
        JSON.stringify(v) !== JSON.stringify(initial[k])));
      if (confirmed && changes.state) {
        if (!confirmed.checked) throw Error('请核对实际输入和环境，再勾选确认。');
        changes.inputs = next.inputs;
      }
      if (changes.parent) changes.parent_rev = next.parent_rev;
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
      const result = await api('/api/submit', {...request, target, rev: record.rev, request_id: ids.get(key)});
      panel.el.close();
      history.replaceState(null, '', url(result.id, {report: report?.item}));
      await refresh();
      if (result.previous_id) {
        notice(result.previous_id+' 已移至 '+result.id+(result.view_status?' · 副本待刷新':''),
          () => undoMove(result.id,result.rev,result.previous_id,result.previous_parent_rev));
      } else if (result.view_status) notice('已入账，副本待刷新。');
    } catch (error) {
      panel.error.textContent = error.message;
      save.disabled = false;
    }
  };
}

async function undoMove(target,rev,previous,parentRev,panel) {
  try {
    const changes = {parent:previous.split('/')[0],parent_rev:parentRev};
    const result = await api('/api/submit',
      {op:'edit',target,rev,changes,request_id:crypto.randomUUID()});
    panel?.el.close();
    history.replaceState(null,'',url(result.id));
    await refresh();
    notice('已移回 '+result.id+(result.view_status?' · 副本待刷新':''));
  } catch (error) {
    if (panel) panel.error.textContent=error.message;
    else notice(error.message);
  }
}

function revisions(record, id = record.id, item = null) {
  const panel = dialog(id + ' · 历史版本');
  const moves = record.sections.find(s=>s.key===id)?.moves || [];
  const versions = [];
  let lastRev = record.rev;
  for (const move of [...moves].reverse()) {
    for (let r=lastRev;r>=move.rev;r--) versions.push({id:move.id,rev:r});
    lastRev = move.previous_parent_rev-1;
  }
  for (let r=lastRev;r>=1;r--) versions.push({id:moves[0]?.previous_id||id,rev:r});
  const select = choice(panel.body,'修订','revision',versions.map(v=>moves.length?v.id+' · rev '+v.rev:String(v.rev)));
  if (moves.length && !item) {
    const recent = moves.at(-1);
    const parent = rbReader.record(recent.previous_id.split('/')[0]);
    const historyBox = document.createElement('details');
    const title = document.createElement('summary');
    title.textContent = '归属历史 · '+moves.length;
    historyBox.append(title);
    for (const move of [...moves].reverse()) {
      const row = document.createElement('p');
      const actor = move.actor==='未署名' ? (move.source==='web.submit'?'工作台':move.source==='mcp.submit'?'MCP':'命令行') : move.actor;
      row.textContent = [move.previous_id+' → '+move.id,move.at.slice(0,19).replace('T',' '),actor].join(' · ');
      historyBox.append(row);
    }
    if (record.deleted) historyBox.append('请先恢复运行。');
    else if (parent && !parent.deleted) {
      historyBox.append(button('撤销上次移动，移回 '+recent.previous_id,
        ()=>undoMove(id,record.rev,recent.previous_id,parent.rev,panel)));
    } else historyBox.append('原实验已删除，请先恢复。');
    panel.body.append(historyBox);
  }
  const note = document.createElement('p');
  const content = document.createElement('div');
  content.className = 'md';
  panel.body.append(note, content);
  panel.actions.append(button('关闭', () => panel.el.close()));
  select.onchange = async () => {
    const selected = select.selectedIndex;
    const {id:versionId,rev} = versions[selected];
    content.replaceChildren();
    panel.error.textContent = '';
    const change = rbReader.record(versionId.split('/')[0])?.history?.find(x => x.rev === rev);
    const patches = (change?.attachments || []).map(a => (a.archived ? '归档' : '恢复') + '附件 ' + a.item);
    note.textContent = change ? [change.target, change.at, change.source, change.actor, ...patches].join(' · ') : '';
    try {
      const params = new URLSearchParams({id:versionId, rev});
      if (item) params.set('item', item);
      const doc = await api('/api/document?' + params);
      if (selected !== select.selectedIndex) return;
      if (item) note.textContent = [doc.title, doc.location, doc.archived ? '已归档' : '',
        change?.target === versionId ? note.textContent : ''].filter(Boolean).join(' · ');
      if (doc.markdown) content.innerHTML = renderMarkdown(doc.markdown, versionId, false, doc);
      else content.textContent = doc.summary || '该修订仅登记了位置。';
    } catch (error) { if (selected === select.selectedIndex) panel.error.textContent = error.message; }
  };
  select.onchange();
}

export { notice, moveRecord, editRecord, revisions };
