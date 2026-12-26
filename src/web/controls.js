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
  rbReader.onBackdrop(el, hide);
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

function choice(parent, label, name, choices, selected) {
  const input = control(parent, label);
  const select = document.createElement('select');
  select.name = name;
  for (const value of choices) select.add(new Option(value, value));
  if (selected) select.value = selected;
  input.replaceWith(select);
  return select;
}

const $ = id => document.getElementById(id);
const draftFor = key => paused.get(key);
async function refresh() {
  rbReader.refresh(await api('/api/data'));
}
export { $, api, button, bar, dialog, resume, draftFor, control, choice, refresh, labels, actionNames };
